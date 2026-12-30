"""Generate Windows ICOs and preview PNGs from the WPF app's actual color schemes."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / 'assets' / 'companion-v4'


def generate_icons(output=OUTPUT, *, check=False):
    """Render into a temporary folder first. Leave unrelated files untouched."""
    local = ROOT / 'tools' / 'dotnet' / 'dotnet.exe'
    sdk = str(local) if local.is_file() else shutil.which('dotnet')
    if not sdk:
        raise RuntimeError('The Windows .NET 10 SDK is required. See docs/README-WPF.md.')
    output = Path(output).resolve()
    with tempfile.TemporaryDirectory(prefix='elo-icons-') as staging:
        subprocess.run([sdk, 'run', '--project', str(ROOT / 'scripts/icon-generator' / 'IconGenerator.csproj'),
                        '--configuration', 'Release', '--no-launch-profile', '--', staging],
                       env={**os.environ, 'DOTNET_CLI_TELEMETRY_OPTOUT': '1'}, cwd=ROOT, check=True)
        generated = sorted(Path(staging).iterdir())
        if not (Path(staging) / 'Universal.ico').is_file():
            raise RuntimeError('The generator did not produce a universal icon.')
        changed = [item for item in generated if not (output / item.name).is_file()
                   or item.read_bytes() != (output / item.name).read_bytes()]
        if check and changed:
            raise RuntimeError('Missing or outdated icons: ' + ', '.join(item.name for item in changed))
        if not check:
            output.mkdir(parents=True, exist_ok=True)
            for item in changed:
                with tempfile.NamedTemporaryFile(dir=output, delete=False) as temporary:
                    temporary.write(item.read_bytes())
                try:
                    os.replace(temporary.name, output / item.name)
                finally:
                    Path(temporary.name).unlink(missing_ok=True)
        count = sum(item.suffix == '.ico' for item in generated)
        print(f'Verified {count} icon sets and {len(generated)-count} PNG files. Updated {len(changed)} files.')
        print(output / 'all-schemes.png')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT, help='Destination folder for ICO and PNG files')
    parser.add_argument('--check', action='store_true', help='Check the destination without modifying it')
    args = parser.parse_args()
    try:
        generate_icons(args.output, check=args.check)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        parser.exit(1, str(exc) + '\n')
