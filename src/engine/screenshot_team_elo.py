"""Read the friendly team's visible Elo numbers, never infer them from levels."""
import json
import re

from PIL import Image

import broken_arrow_elo as core


def extract_own_elos(path, binary, output=None, regions=None):
    with Image.open(path) as original:
        picture = core.prepare_screenshot(original)
    layout = core.detect_layout(picture, binary)
    values = [None] * 5
    # These layouts share the friendly card positions. Other views must have
    # their Elo coordinates verified before reading unrelated statistics.
    if layout not in (core.TEAM_CARDS, core.PLANNING_CARDS):
        return values
    if output:
        output.mkdir(parents=True, exist_ok=True)
    for index, top in enumerate(layout.tops):
        label_crop = core.scaled_crop(picture, (329, top + 28, 354, top + 47), regions, 'Own Elo').convert('RGB')
        label_mask = Image.new('RGB', label_crop.size)
        label_mask.putdata([(255, 255, 255) if g > 70 and g > r * 1.2 and g > b * 1.15 else (0, 0, 0)
                            for r, g, b in label_crop.get_flattened_data()])
        label = core.enhance_for_ocr(label_mask, 400)
        if 'elo' not in core.run_ocr(binary, label, 'eng', '7').lower().replace(' ', ''):
            continue
        digits = core.enhance_for_ocr(core.scaled_crop(picture, (353, top + 28, 405, top + 47), regions, 'Own Elo'), 600)
        if output:
            digits.save(output / f'own_{index + 1}_elo.png')
        readings = [core.read_tsv(binary, digits, 'eng', psm, digits=True) for psm in ('7', '8')]
        accepted = [r.text.strip() for r in readings if r.confidence >= 60 and re.fullmatch(r'\d{2,4}', r.text.strip())]
        if len(accepted) == 2 and accepted[0] == accepted[1]:
            values[index] = int(accepted[0])
    if output:
        valid = [v for v in values if v is not None]
        (output / 'own-team-elo.json').write_text(json.dumps({'source': str(path), 'elos': values,
            'count': len(valid), 'average': sum(valid) / len(valid) if valid else None}), encoding='utf-8')
    return values
