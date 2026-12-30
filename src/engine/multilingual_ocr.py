"""Script-aware OCR using the official Tesseract language/script model library."""
from dataclasses import dataclass
import csv
from functools import lru_cache
import io
import json
from pathlib import Path
import re
import subprocess
import unicodedata

from PIL import Image, ImageOps
import search_control


@dataclass
class Reading:
    text: str
    confidence: float
    models: str


@lru_cache(maxsize=8)
def available_models(binary: str) -> frozenset[str]:
    folder = Path(binary).parent / 'tessdata'
    return frozenset(path.relative_to(folder).as_posix().removesuffix('.traineddata')
                     for path in folder.rglob('*.traineddata'))


def language_choices(binary: Path) -> dict[str, str]:
    folder = binary.parent / 'tessdata'
    try:
        labels = json.loads((folder / 'languages.json').read_text(encoding='utf-8'))['labels']
    except (OSError, ValueError, KeyError):
        labels = {}
    choices = {'Automatic (all scripts)': 'auto'}
    models = available_models(str(binary))
    named = [(f'{labels.get(code, code)} [{code}]', code) for code in models
             if not code.startswith('script/') and code not in {'osd', 'equ'}]
    choices.update(sorted(named))
    return choices


def invoke(binary: Path, image: Image.Image, arguments: list[str], model_dir: Path | None = None):
    stream = io.BytesIO()
    image.save(stream, format='PNG')
    return search_control.run_process([str(binary), 'stdin', 'stdout', '--tessdata-dir', str(model_dir or binary.parent / 'tessdata'), *arguments], stream.getvalue(), timeout=45,
                          creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))


def read_tsv(binary: Path, image: Image.Image, models: str, psm: str,
             *, username: bool = False, digits: bool = False, model_dir: Path | None = None) -> Reading:
    # Use an explicit parameter rather than relying on an external configs/tsv file.
    arguments = ['--oem', '1', '-l', models, '--psm', psm, '-c', 'tessedit_create_tsv=1']
    if username or digits:
        arguments += ['-c', 'load_system_dawg=0', '-c', 'load_freq_dawg=0']
    if digits:
        arguments += ['-c', 'tessedit_char_whitelist=0123456789']
    result = invoke(binary, image, arguments, model_dir=model_dir) if model_dir is not None else invoke(binary, image, arguments)
    if result.returncode:
        raise RuntimeError(result.stderr.decode('utf-8', errors='replace').strip())
    table = csv.DictReader(io.StringIO(result.stdout.decode('utf-8')), delimiter='\t')
    if not {'text', 'conf'}.issubset(table.fieldnames or []):
        raise RuntimeError('OCR did not return TSV output. Check the bundled OCR runtime.')
    words, weighted, length = [], 0.0, 0
    previous_box = None
    for row in table:
        text = (row.get('text') or '').strip()
        if not text:
            continue
        try:
            confidence = float(row.get('conf', '-1'))
        except ValueError:
            continue
        if confidence < 0:
            continue
        separator = ' ' if words else ''
        try:
            box = (int(row['left']), int(row['width']), int(row['height']))
        except (KeyError, ValueError, TypeError):
            box = None
        if words and box and previous_box:
            east_asian = lambda char: unicodedata.name(char, '').startswith(('CJK', 'HIRAGANA', 'KATAKANA', 'HANGUL'))
            gap = box[0] - previous_box[0] - previous_box[1]
            if east_asian(words[-1][-1]) and east_asian(text[0]) and 0 <= gap < max(box[2], previous_box[2]) * 0.45:
                separator = ''
        words.append(separator + text)
        previous_box = box
        count = len(text)
        weighted += confidence * count
        length += count
    return Reading(''.join(words), weighted / max(length, 1), models)


def detect_script(binary: Path, image: Image.Image, models: frozenset[str]) -> tuple[str, float]:
    if 'osd' not in models or ImageOps.invert(image.convert('L')).getbbox() is None:
        return '', 0.0
    # Short usernames need several copies for OSD's minimum character statistics.
    sheet = Image.new('L', (image.width, image.height * 3), 255)
    for row in range(3):
        sheet.paste(image.convert('L'), (0, row * image.height))
    result = invoke(binary, sheet, ['-l', 'osd', '--psm', '0', '-c', 'min_characters_to_try=5'])
    output = result.stdout.decode('utf-8', errors='replace')
    script = re.search(r'^Script: (.+)$', output, re.M)
    confidence = re.search(r'^Script confidence: ([\d.]+)$', output, re.M)
    return (script.group(1).strip(), float(confidence.group(1)) if confidence else 0.0) if script else ('', 0.0)


SCRIPT_MODELS = {
    'Latin': ['script/Latin'], 'Cyrillic': ['script/Cyrillic'], 'Arabic': ['script/Arabic'],
    'Hebrew': ['script/Hebrew'], 'Greek': ['script/Greek'], 'Han': ['script/HanS', 'script/HanT', 'script/Japanese'],
    'Japanese': ['script/Japanese'], 'Katakana': ['script/Japanese'], 'Hiragana': ['script/Japanese'],
    'Hangul': ['script/Hangul'], 'Devanagari': ['script/Devanagari'],
    'Bengali': ['script/Bengali'], 'Gurmukhi': ['script/Gurmukhi'], 'Gujarati': ['script/Gujarati'],
    'Oriya': ['script/Oriya'], 'Tamil': ['script/Tamil'], 'Telugu': ['script/Telugu'],
    'Kannada': ['script/Kannada'], 'Malayalam': ['script/Malayalam'], 'Sinhala': ['script/Sinhala'],
    'Thai': ['script/Thai'], 'Lao': ['script/Lao'], 'Khmer': ['script/Khmer'],
    'Myanmar': ['script/Myanmar'], 'Tibetan': ['script/Tibetan'], 'Ethiopic': ['script/Ethiopic'],
    'Armenian': ['script/Armenian'], 'Georgian': ['script/Georgian'], 'Cherokee': ['script/Cherokee'],
    'Canadian_Aboriginal': ['script/Canadian_Aboriginal'], 'Syriac': ['script/Syriac'],
    'Thaana': ['script/Thaana'], 'Fraktur': ['script/Fraktur'],
}


def script_fraction(text: str, script: str) -> float:
    letters = [char for char in text if char.isalpha()]
    if not letters:
        return 0.0
    prefixes = {'Han': ('CJK', 'HIRAGANA', 'KATAKANA'), 'Japanese': ('CJK', 'HIRAGANA', 'KATAKANA'),
                'Canadian_Aboriginal': ('CANADIAN SYLLABICS',)}.get(script, (script.upper(),))
    return sum(any(prefix in unicodedata.name(char, '') for prefix in prefixes) for char in letters) / len(letters)


def recognize_readings(binary: Path, image: Image.Image, language: str = 'auto', psm: str = '7',
                        *, username: bool = False) -> list[Reading]:
    models = available_models(str(binary))
    if language != 'auto':
        if language not in models or language in {'osd', 'equ'}:
            raise RuntimeError('OCR model is not installed: ' + language)
        group = language + ('+eng' if language != 'eng' and 'eng' in models else '')
        return [read_tsv(binary, image, group, psm, username=username)]
    script, script_confidence = detect_script(binary, image, models)
    groups = [model + ('+eng' if 'eng' in models else '')
              for model in SCRIPT_MODELS.get(script, []) if model in models]
    baseline = '+'.join(model for model in ('eng', 'rus', 'ell', 'ara', 'heb', 'chi_sim', 'chi_tra', 'jpn', 'kor') if model in models)
    if not baseline:
        raise RuntimeError('No usable OCR models installed. Run python scripts/setup_languages.py.')
    primary = groups[0] if groups else baseline
    readings = [read_tsv(binary, image, primary, psm, username=username)]
    if readings[0].confidence < 80 or not readings[0].text or script_confidence < 2.5:
        fallback_groups = groups[1:] + [baseline]
        ink = ImageOps.invert(image.convert('L')).getbbox()
        if ink and (ink[2] - ink[0]) / max(1, ink[3] - ink[1]) < 3:
            cjk = '+'.join(model for model in ('chi_sim', 'chi_tra', 'jpn', 'kor') if model in models)
            if cjk:
                fallback_groups.append(cjk)
        for group in dict.fromkeys(fallback_groups):
            if group != primary:
                readings.append(read_tsv(binary, image, group, psm, username=username))
    def score(reading):
        score = reading.confidence
        if not username and not any(char.isalnum() for char in reading.text):
            score -= 60
        if script_confidence >= 2.5:
            score += 8 * script_fraction(reading.text, script)
        return score if reading.text else -1
    # Tiny RTL/Greek/Cyrillic names can fool OSD. Compare independent models
    # before accepting a weak reading consisting of Latin lookalikes or symbols.
    if max(map(score, readings)) < 70:
        tried = {reading.models for reading in readings}
        for model in ('script/Arabic', 'script/Hebrew', 'script/Greek', 'script/Cyrillic'):
            group = model + ('+eng' if 'eng' in models else '')
            if model in models and group not in tried:
                readings.append(read_tsv(binary, image, group, psm, username=username))
    return sorted(readings, key=score, reverse=True)


def recognize(binary: Path, image: Image.Image, language: str = 'auto', psm: str = '7') -> str:
    return recognize_readings(binary, image, language, psm)[0].text
