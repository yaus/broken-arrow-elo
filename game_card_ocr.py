"""OCR refinements for the game's fixed light-on-dark player-name line."""
import json
import re
import unicodedata

from PIL import Image, ImageFilter, ImageOps
import broken_arrow_elo as core


def soft_name_variant(crop):
    rgb = crop.convert('RGB')
    # Preserve anti-aliased letter edges from compressed streams. The strict
    # variant discards those edges; this variant suppresses colored card art
    # while retaining intermediate shades rather than thresholding them away.
    neutral = Image.new('L', rgb.size)
    neutral.putdata([max(0, min(255, round(min(p) - (max(p) - min(p)) * .5)))
                     for p in rgb.get_flattened_data()])
    box = neutral.point(lambda v: 255 if v > 150 else 0).getbbox()
    if box:
        neutral = neutral.crop(box)
    target_height = 64
    neutral = neutral.resize((max(1, round(neutral.width * target_height / max(1, neutral.height))), target_height), Image.Resampling.LANCZOS)
    neutral = neutral.point(lambda v: max(0, min(255, round((v - 70) * 255 / 160))))
    neutral = neutral.filter(ImageFilter.UnsharpMask(radius=.7, percent=70, threshold=3))
    return ImageOps.expand(ImageOps.invert(neutral), border=18, fill='white')


def language_groups(readings, language):
    if language != 'auto':
        return [language + ('+eng' if language != 'eng' else '')]
    text = readings[0].text if readings else ''
    for pattern, groups in [
        (r'[\u3040-\u30ff]', ['jpn+eng']),
        (r'[\u3400-\u9fff]', ['chi_sim+eng', 'chi_tra+eng']),
        (r'[\uac00-\ud7af]', ['kor+eng']),
        (r'[\u0400-\u052f]', ['rus+eng']),
        (r'[\u0600-\u06ff]', ['ara+eng']),
        (r'[\u0590-\u05ff]', ['heb+eng']),
        (r'[\u0370-\u03ff]', ['ell+eng'])]:
        if re.search(pattern, text):
            return groups
    if any(c.isalpha() for c in text) and all('LATIN' in unicodedata.name(c, '') for c in text if c.isalpha()):
        return ['eng']
    return [readings[0].models] if readings else ['eng']


def read_card_name(binary, crop, language='auto', output=None, initial=None):
    initial = core.read_name_candidates(binary, crop, language, output) if initial is None else initial
    if not initial:
        return []
    groups = language_groups(initial, language)
    if language == 'auto' and initial[0].confidence < 75:
        # Short static name lines can fool script detection. Probe an
        # independent CJK model before accepting weak Cyrillic/Latin noise.
        groups = list(dict.fromkeys([*groups, 'chi_sim+eng', 'eng']))
    soft = soft_name_variant(crop)
    strict = core.enhance_for_ocr(crop)
    observations = [(r, 'original') for r in initial]
    for group in groups:
        best_dir = binary.parent / 'tessdata_best'
        options = {'model_dir': best_dir} if all((best_dir / (model + '.traineddata')).is_file() for model in group.split('+')) else {}
        observations.append((core.read_tsv(binary, soft, group, '7', username=True, **options), 'soft line'))
        observations.append((core.read_tsv(binary, strict, group, '7', username=True, **options), 'strict line'))
    candidates = {}
    for reading, variant in observations:
        for form in core.name_forms(reading.text):
            key = unicodedata.normalize('NFC', form).casefold()
            item = candidates.setdefault(key, {'text': form, 'confidence': -1, 'models': reading.models, 'votes': set()})
            if reading.confidence > item['confidence']:
                item.update(text=form, confidence=reading.confidence, models=reading.models)
            if reading.confidence >= 35:
                item['votes'].add(variant)
    ranked = sorted(candidates.values(), key=lambda item: item['confidence'] + 12 * max(0, len(item['votes']) - 1), reverse=True)
    result = [core.Reading(item['text'], min(99, item['confidence'] + 12 * max(0, len(item['votes']) - 1)), item['models'])
              for item in ranked[:3] if item['confidence'] >= 20]
    if output:
        soft.save(output.with_name(output.stem + '_soft.png'))
        output.with_name(output.stem + '_votes.json').write_text(json.dumps([
            {**item, 'votes': sorted(item['votes'])} for item in ranked], ensure_ascii=False, indent=2), encoding='utf-8')
    return result or initial


def read_visible_elo(binary, crop):
    strict = core.enhance_for_ocr(crop, 600)
    readings = [core.read_tsv(binary, strict, 'eng', psm, digits=True) for psm in ('7', '8')]
    def votes():
        counted = {}
        for reading in readings:
            text = reading.text.strip()
            if reading.confidence >= 60 and re.fullmatch(r'\d{2,4}', text):
                counted[text] = counted.get(text, 0) + 1
        return counted
    if max(votes().values(), default=0) < 2:
        best_dir = binary.parent / 'tessdata_best'
        if (best_dir / 'eng.traineddata').is_file():
            readings.append(core.read_tsv(binary, strict, 'eng', '7', digits=True, model_dir=best_dir))
        readings.append(core.read_tsv(binary, soft_name_variant(crop), 'eng', '7', digits=True))
    counted = votes()
    highest = max(counted.values(), default=0)
    leaders = [text for text, count in counted.items() if count == highest]
    return int(leaders[0]) if highest >= 2 and len(leaders) == 1 else None
