"""Build the C# WPF UI with a bundled .NET runtime and local Python OCR worker."""
from pathlib import Path
import hashlib
import json
import os
import shutil
import subprocess
import sys

from generate_icons import generate_icons

ROOT = Path(__file__).resolve().parents[1]


def main():
    sdk = ROOT / 'tools/dotnet/dotnet.exe'
    if not sdk.is_file():
        sdk = shutil.which('dotnet')
        if not sdk:
            raise RuntimeError('Install the .NET 10 SDK or place it in tools/dotnet.')
    bundle = ROOT / 'dist/BrokenArrowEloWpf'
    for path in (bundle, ROOT / 'dist/wpf-engine', ROOT / 'build/wpf-engine'):
        if not path.resolve().is_relative_to(ROOT.resolve()):
            raise RuntimeError('Build target escaped the project.')
    generate_icons()
    env = {**os.environ, 'DOTNET_CLI_TELEMETRY_OPTOUT': '1'}
    subprocess.run([str(sdk), 'publish', str(ROOT / 'src/desktop/BrokenArrowElo.csproj'), '-c', 'Release',
                    '-r', 'win-x64', '--self-contained', 'true', '-o', str(bundle), '--nologo'], cwd=ROOT, env=env, check=True)
    subprocess.run([sys.executable, '-m', 'PyInstaller', '--noconfirm', '--clean', '--onedir', '--console',
                    '--noupx', '--name', 'BrokenArrowEngine', '--distpath', str(ROOT / 'dist/wpf-engine'),
                    '--workpath', str(ROOT / 'build/wpf-engine'), '--specpath', str(ROOT / 'build/wpf-engine'),
                    str(ROOT / 'src/engine/engine_bridge.py')], cwd=ROOT, check=True)
    engine = bundle / 'Engine'
    shutil.copytree(ROOT / 'dist/wpf-engine/BrokenArrowEngine', engine, dirs_exist_ok=True)
    ocr = engine / 'tools/tesseract'
    ocr.mkdir(parents=True, exist_ok=True)
    for p in (ROOT / 'tools/tesseract').iterdir():
        if p.is_file() and (p.suffix.lower() == '.dll' or p.name == 'tesseract.exe'):
            shutil.copy2(p, ocr / p.name)
    for p in (ROOT / 'tools/tesseract/tessdata').rglob('*'):
        if p.is_file() and (p.suffix == '.traineddata' or p.name == 'languages.json'):
            target = ocr / 'tessdata' / p.relative_to(ROOT / 'tools/tesseract/tessdata')
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
    shutil.copytree(ROOT / 'assets', bundle / 'assets', dirs_exist_ok=True)
    best_models = ROOT / 'tools/tesseract/tessdata_best'
    if best_models.is_dir():
        shutil.copytree(best_models, ocr / 'tessdata_best', dirs_exist_ok=True)
    for source in (ROOT / 'licenses', ROOT / 'dist/BrokenArrowElo/licenses'):
        if source.is_dir():
            shutil.copytree(source, bundle / 'licenses', dirs_exist_ok=True)
    for name in ('LICENSE.txt', 'ThirdPartyNotices.txt'):
        p = ROOT / 'tools/dotnet' / name
        if p.is_file():
            target = bundle / 'licenses' / ('Microsoft.NET-' + name)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(p, target)
    for name in ('README-WPF.md', 'THIRD-PARTY-NOTICES.md'):
        shutil.copy2(ROOT / 'docs' / name, bundle / name)
    checksums = {p.relative_to(bundle).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                 for p in bundle.rglob('*') if p.is_file() and p.name != 'SHA256.json'}
    (bundle / 'SHA256.json').write_text(json.dumps(checksums, indent=2), encoding='utf-8')
    print('Built:', bundle / 'BrokenArrowElo.exe')


if __name__ == '__main__':
    main()
