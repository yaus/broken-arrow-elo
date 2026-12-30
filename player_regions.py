"""Locate repeated player UI markers without assuming screenshot dimensions."""
from itertools import combinations
import json
from statistics import median

from PIL import Image, ImageFilter
import broken_arrow_elo as core
import search_control
from game_card_ocr import read_card_name, read_visible_elo


def components(picture, green=False):
    mask = Image.new('L', picture.size)
    test = (lambda r, g, b: g > 70 and g > r * 1.2 and g > b * 1.15) if green else (
        lambda r, g, b: r > 125 and g > 105 and b < 115 and r > g * .85 and r < g * 2 and g > b * 1.3)
    mask.putdata([255 if test(*pixel) else 0 for pixel in picture.get_flattened_data()])
    mask = mask.filter(ImageFilter.MaxFilter(3 if green else 5))
    width = picture.width
    pending = {i for i, value in enumerate(mask.get_flattened_data()) if value}
    boxes = []
    while pending:
        search_control.checkpoint()
        first = pending.pop()
        stack = [first]
        left = right = first % width
        top = bottom = first // width
        visited = 0
        while stack:
            visited += 1
            if visited % 4096 == 0:
                search_control.checkpoint()
            index = stack.pop()
            x, y = index % width, index // width
            left, right, top, bottom = min(left, x), max(right, x), min(top, y), max(bottom, y)
            for neighbor in (index - width, index + width, index - 1 if x else -1,
                             index + 1 if x < width - 1 else -1):
                if neighbor in pending:
                    pending.remove(neighbor)
                    stack.append(neighbor)
        if 8 <= right - left + 1 <= 42 and 6 <= bottom - top + 1 <= 30:
            boxes.append((left, top, right + 1, bottom + 1))
    return boxes


def columns(boxes):
    found = {}
    for box in boxes:
        # Rank emblems can touch a level label at small stream resolutions.
        # Align the right edge so one merged emblem does not hide a whole row.
        group = sorted((q for q in boxes if abs(q[2] - box[2]) < 6 and
                        abs((q[2] - q[0]) - (box[2] - box[0])) < 35), key=lambda q: q[1])
        if not 5 <= len(group) <= 18:
            continue
        for sequence in combinations(group, 5):
            gaps = [sequence[i + 1][1] - sequence[i][1] for i in range(4)]
            spacing = median(gaps)
            if spacing > 30 and max(abs(g - spacing) for g in gaps) < spacing * .07:
                found[sequence] = sequence
                break
    return list(found.values())


def locate(picture):
    attempted = set()
    # Cropping changes the scale of the small detection image. At one scale a
    # level label may touch its rank badge; retry independent scales before
    # declaring the visible player rows missing. OCR still uses original pixels.
    fallback = None
    for size in (2048, 1920, 1720, 1600, 1280):
        search_control.checkpoint()
        small = picture.copy()
        small.thumbnail((size, size))
        if small.size in attempted:
            continue
        attempted.add(small.size)
        yellow = columns(components(small))
        green = columns(components(small, True))
        friendly = min(green, key=lambda seq: seq[0][0]) if green else None
        enemies = [seq for seq in yellow if friendly is None or seq[0][0] > friendly[0][0] + 80]
        if enemies:
            enemy = max(enemies, key=lambda seq: seq[0][0])
            if friendly:
                return small, enemy, friendly
            if fallback is None:
                fallback = small, enemy, None
            if small.width <= small.height:
                break
    if fallback:
        return fallback
    raise core.ToolError('Could not locate five aligned player rows. Include the player names and level markers in the image.')


def name_column_bounds(picture, rows, sx, sy):
    """Fit the shared gap after portraits and the flag boundary across cards."""
    anchor = median(box[0] for box in rows)
    gaps, start = [], None
    for x in range(max(0, round(anchor - 80 * sx)), min(picture.width, round(anchor - 15 * sx))):
        ink = 0
        for box in rows:
            for y in range(max(0, round(box[1] - 33 * sy)), min(picture.height, round(box[1] - 3 * sy))):
                pixel = picture.getpixel((x, y))
                ink += min(pixel) > 155 and max(pixel) - min(pixel) < 65
        if not ink and start is None:
            start = x
        elif ink and start is not None:
            if x - start >= 3:
                gaps.append((start, x))
            start = None
    left = max(gaps, key=lambda gap: (gap[1] - gap[0], gap[1]))[1] - 4 * sx if gaps else anchor - 50 * sx
    flags = []
    for box in rows:
        run = []
        for x in range(max(0, round(anchor + 65 * sx)), min(picture.width, round(anchor + 240 * sx))):
            white, blue, red = [], [], []
            for y in range(max(0, round(box[1] - 48 * sy)), min(picture.height, round(box[1] + 3 * sy))):
                r, g, b = picture.getpixel((x, y))
                if min(r, g, b) > 155 and max(r, g, b) - min(r, g, b) < 70:
                    white.append(y)
                if b > 100 and b > r * 1.3 and b > g * 1.1:
                    blue.append(y)
                if r > 100 and r > g * 1.4 and r > b * 1.2:
                    red.append(y)
            striped = min(len(white), len(blue), len(red)) >= 3 and min(white) < min(blue) < min(red) and min(red) - min(white) < 45 * sy
            if striped:
                run.append(x)
            elif run:
                if len(run) >= 15 * sx:
                    flags.append(run[0])
                    break
                run = []
        else:
            if len(run) >= 15 * sx:
                flags.append(run[0])
    right = median(flags) - 4 * sx if len(flags) >= 3 else anchor + 172 * sx
    return max(0, left), min(picture.width, right)


def extract(path, binary, output, language='auto', preview_regions=None):
    with Image.open(path) as original:
        picture = original.convert('RGB')
    if picture.width * picture.height > 40_000_000:
        raise core.ToolError('Screenshot exceeds the 40 megapixel image limit.')
    small, enemy, friendly = locate(picture)
    output.mkdir(parents=True, exist_ok=True)
    factor_x, factor_y = picture.width / small.width, picture.height / small.height
    spacing = median(enemy[i + 1][1] - enemy[i][1] for i in range(4))
    sy = spacing / 163
    sx = max(.4, median(box[2] - box[0] - 4 for box in enemy) / 16)
    name_left, name_right = name_column_bounds(small, enemy, sx, sy)
    row_origin = median(enemy[i][1] - i * spacing for i in range(5))
    def crop(box, kind=''):
        pixels = tuple(round(value * (factor_x if i % 2 == 0 else factor_y)) for i, value in enumerate(box))
        if kind and preview_regions is not None:
            preview_regions.append((kind, pixels))
        return picture.crop(pixels)
    names, crops, levels, alternatives, regions = [], [], [], [], []
    for i, (left, top, right, bottom) in enumerate(enemy):
        search_control.checkpoint()
        # The level label shifts beside different rank emblems. Reserve the
        # complete static name line, including its leading characters.
        fitted_top = row_origin + i * spacing
        name_box = (name_left, max(0, fitted_top - 34 * sy), name_right, fitted_top - 2 * sy)
        name = crop(name_box, 'Name')
        name.save(output / f'enemy_{i + 1}_original.png')
        readings = read_card_name(binary, name, language, output / f'enemy_{i + 1}.png')
        names.append(readings[0].text if readings else '')
        alternatives.append([r.text for r in readings])
        crops.append(crop((left - 110 * sx, top - 34 * sy, left + 240 * sx, top + 45 * sy)))
        level_votes = {}
        for padding in (18, 6):
            level = core.enhance_card_text(crop((right - padding * sx, top - 2 * sy, right + 37 * sx, bottom + 2 * sy), 'Level'), 600)
            for psm in ('7', '8'):
                reading = core.read_tsv(binary, level, 'eng', psm, digits=True)
                value = core.parse_level(reading.text)
                if value is not None and reading.confidence >= 35:
                    level_votes.setdefault(value, []).append(reading.confidence)
        levels.append(max(level_votes, key=lambda value: (len(level_votes[value]), max(level_votes[value]))) if level_votes else None)
        regions.append([round(v * (factor_x if j % 2 == 0 else factor_y)) for j, v in enumerate(name_box)])
    own = [None] * 5
    if friendly:
        # The Elo line is fixed across all five cards. Fit it jointly so a
        # weapon/rank icon touching one label cannot shift that row's crop.
        right = median(box[2] for box in friendly)
        label_width = median(box[2] - box[0] for box in friendly)
        label_height = median(box[3] - box[1] for box in friendly)
        offset = median(friendly[i][1] - enemy[i][1] for i in range(5))
        fx = max(.4, (label_width - 2) / 20)
        for i in range(5):
            top = enemy[i][1] + offset
            bottom = top + label_height
            own[i] = read_visible_elo(binary, crop((right, top - 2 * sy, right + 48 * fx, bottom + 2 * sy), 'Own Elo'))
    (output / 'player-regions.json').write_text(json.dumps({'names': names, 'levels': levels,
        'name_regions': regions, 'own_elos': own, 'method': 'fitted static name line and flag boundaries'}), encoding='utf-8')
    return names, crops, levels, alternatives, own


def bounds(picture):
    small, enemy, friendly = locate(picture)
    sy = median(enemy[i + 1][1] - enemy[i][1] for i in range(4)) / 163
    sx = max(.4, median(box[2] - box[0] - 4 for box in enemy) / 16)
    left = enemy[0][0] - 110 * sx
    if friendly:
        left = min(left, friendly[0][0] - 210 * sx)
    right = enemy[0][0] + 245 * sx
    top = min(enemy[0][1], friendly[0][1] if friendly else enemy[0][1]) - 40 * sy
    bottom = max(enemy[-1][3], friendly[-1][3] if friendly else enemy[-1][3]) + 45 * sy
    x = max(0, round(left * picture.width / small.width))
    y = max(0, round(top * picture.height / small.height))
    r = min(picture.width, round(right * picture.width / small.width))
    b = min(picture.height, round(bottom * picture.height / small.height))
    # A previously trimmed two-column capture can lose green markers at
    # its left boundary. Never discard that column on a second trim.
    if not friendly and b - y >= picture.height * .97 and x > picture.width * .65:
        return dict(x=0, y=0, width=picture.width, height=picture.height)
    return {'x': x, 'y': y, 'width': r - x, 'height': b - y}
