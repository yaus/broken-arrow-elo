"""Install a private OCR copy from the Microsoft WinGet manifest and official tessdata."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
OCR_DIR = ROOT / 'tools' / 'tesseract'
MANIFEST = ('https://raw.githubusercontent.com/microsoft/winget-pkgs/master/'
            'manifests/u/UB-Mannheim/TesseractOCR/5.4.0.20240606/'
            'UB-Mannheim.TesseractOCR.installer.yaml')


def download(url: str) -> bytes:
    request = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    with urllib.request.urlopen(request, timeout=120) as response:
        return response.read()


def main(*, minimal: bool = False) -> None:
    OCR_DIR.parent.mkdir(parents=True, exist_ok=True)
    binary = OCR_DIR / 'tesseract.exe'
    if not binary.exists():
        print('Reading the Microsoft WinGet Tesseract manifest...', flush=True)
        manifest = download(MANIFEST).decode('utf-8-sig')
        # This pinned WinGet manifest labels the w64 installer as x86.
        match = re.search(r'InstallerUrl: (\S+/tesseract-ocr-w64-[^\s]+)\s+InstallerSha256: (\w+)', manifest)
        if not match:
            raise RuntimeError('The trusted manifest format changed; cannot verify installer.')
        url, expected = match.groups()
        if not url.startswith(('https://digi.bib.uni-mannheim.de/tesseract/',
                               'https://github.com/UB-Mannheim/tesseract/releases/download/')):
            raise RuntimeError('Unexpected installer origin in WinGet manifest.')
        print('Downloading Tesseract from the University of Mannheim...', flush=True)
        data = download(url)
        if hashlib.sha256(data).hexdigest().lower() != expected.lower():
            raise RuntimeError('Tesseract installer checksum does not match the WinGet manifest.')
        installer = OCR_DIR.parent / 'tesseract-setup.exe'
        installer.write_bytes(data)
        print('Extracting a private OCR copy (no administrator installation)...', flush=True)
        sevenzip = OCR_DIR.parent / '7zip' / 'Files' / '7-Zip' / '7z.exe'
        if shutil.which("7z.exe"):
            sevenzip = Path(shutil.which("7z.exe"))
        if not sevenzip.exists():
            # Administrative MSI extraction unpacks files into TARGETDIR without installing.
            package = OCR_DIR.parent / '7zip.msi'
            package.write_bytes(download('https://github.com/ip7z/7zip/releases/download/26.05/7z2605-x64.msi'))
            subprocess.run(['msiexec.exe', '/a', str(package), '/qn',
                            'TARGETDIR=' + str(OCR_DIR.parent / '7zip')], check=True, timeout=120)
        subprocess.run([str(sevenzip), 'x', str(installer), '-o' + str(OCR_DIR), '-y'],
                       check=True, timeout=180, stdout=subprocess.DEVNULL)
        if not binary.exists():
            raise RuntimeError('Installer did not create the private Tesseract copy.')
        (OCR_DIR.parent / 'tesseract-source.json').write_text(json.dumps({
            'manifest': MANIFEST, 'installer_url': url, 'sha256': expected,
        }, indent=2), encoding='utf-8')
    tessdata = OCR_DIR / 'tessdata'
    tessdata.mkdir(exist_ok=True)
    for language in ('eng', 'chi_sim'):
        target = tessdata / (language + '.traineddata')
        if not target.exists():
            print('Downloading official OCR language: ' + language, flush=True)
            repository = 'tessdata_best' if language == 'chi_sim' else 'tessdata_fast'
            data = download('https://raw.githubusercontent.com/tesseract-ocr/' + repository + '/main/'
                            + language + '.traineddata')
            if len(data) < 100_000:
                raise RuntimeError('Invalid language download for ' + language)
            target.write_bytes(data)
    if not minimal:
        from setup_languages import install
        install()
    subprocess.run([str(binary), '--list-langs'], check=True, timeout=15)


if __name__ == '__main__':
    try:
        import argparse
        cli = argparse.ArgumentParser(description=__doc__)
        cli.add_argument('--minimal', action='store_true', help='Only install baseline OCR languages for tests')
        main(minimal=cli.parse_args().minimal)
    except Exception as exc:
        print('Setup failed: ' + str(exc), file=sys.stderr)
        sys.exit(1)
