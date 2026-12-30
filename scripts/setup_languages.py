"""Install the complete official Tesseract fast language and script model catalog."""
from concurrent.futures import ThreadPoolExecutor, as_completed
import hashlib
import json
from pathlib import Path
import re
import time
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
TESSDATA = ROOT / 'tools/tesseract/tessdata'


def fetch(url):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'}), timeout=90) as response:
                return response.read()
        except OSError:
            if attempt == 2:
                raise
            time.sleep(attempt + 1)


def install():
    commit = json.loads(fetch('https://api.github.com/repos/tesseract-ocr/tessdata_fast/git/ref/heads/main'))['object']['sha']
    files = []
    for folder in ('', 'script'):
        url = 'https://api.github.com/repos/tesseract-ocr/tessdata_fast/contents/' + folder + '?ref=' + commit
        files.extend(entry for entry in json.loads(fetch(url)) if entry['name'].endswith('.traineddata'))
    by_path = {entry['path']: entry for entry in files}
    TESSDATA.mkdir(parents=True, exist_ok=True)
    print(f'Installing {len(files)} official language/script models; existing models are retained.', flush=True)

    def save(entry):
        target = TESSDATA / entry['path']
        target.parent.mkdir(exist_ok=True)
        if not target.exists() or target.stat().st_size < 100_000:
            url = f'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{commit}/' + entry['path']
            content = fetch(url)
            blob_hash = hashlib.sha1(b'blob ' + str(len(content)).encode() + b'\0' + content).hexdigest()
            if blob_hash != entry['sha']:
                raise RuntimeError('Model checksum mismatch: ' + entry['path'])
            if len(content) < 100_000:
                # Git symlink aliases such as frk must contain model data on Windows.
                alias = content.decode('utf-8').strip()
                if not re.fullmatch(r'[A-Za-z_]+\.traineddata', alias) or alias not in by_path:
                    raise RuntimeError('Unexpected model alias: ' + entry['path'])
                content = fetch(f'https://raw.githubusercontent.com/tesseract-ocr/tessdata_fast/{commit}/' + alias)
                expected = by_path[alias]['sha']
                if hashlib.sha1(b'blob ' + str(len(content)).encode() + b'\0' + content).hexdigest() != expected:
                    raise RuntimeError('Alias model checksum mismatch: ' + alias)
            temporary = target.with_suffix('.download')
            temporary.write_bytes(content)
            temporary.replace(target)
        return {'code': entry['path'].removesuffix('.traineddata'), 'bytes': target.stat().st_size,
                'sha256': hashlib.sha256(target.read_bytes()).hexdigest()}

    models = []
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(save, entry) for entry in files]
        for future in as_completed(futures):
            models.append(future.result())
            if len(models) % 20 == 0 or len(models) == len(files):
                print(f'Models ready: {len(models)}/{len(files)}', flush=True)
    labels = {}
    url = 'https://raw.githubusercontent.com/tesseract-ocr/tessdoc/main/Data-Files-in-different-versions.md'
    document = fetch(url).decode('utf-8')
    for line in document.splitlines():
        columns = [column.strip() for column in line.strip().strip('|').split('|')]
        if len(columns) > 2 and re.fullmatch(r'[a-z_]{3,20}', columns[0]):
            labels[columns[0]] = columns[1]
    catalog = {'source': 'https://github.com/tesseract-ocr/tessdata_fast', 'commit': commit,
               'models': sorted(models, key=lambda item: item['code']), 'labels': labels}
    (TESSDATA / 'languages.json').write_text(json.dumps(catalog, ensure_ascii=False, indent=2), encoding='utf-8')
    print(f'Installed {len(models)} models ({sum(item["bytes"] for item in models)/1e6:.1f} MB).', flush=True)


if __name__ == '__main__':
    install()
