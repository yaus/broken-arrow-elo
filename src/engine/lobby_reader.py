"""OCR for a cropped lobby name column, independent of battle-card layouts."""
from pathlib import Path
from uuid import uuid4
from PIL import Image, ImageDraw, ImageOps
import broken_arrow_elo as core
import search_control


def name_boxes(image):
    # Project bright, low-saturation lettering onto the vertical axis.
    small = image.copy()
    small.thumbnail((900, 1600))
    w, h = small.size
    pixels = list(small.get_flattened_data())
    active = [y for y in range(h) if sum(min(p) > 130 and max(p)-min(p) < 85
              for p in pixels[y*w:(y+1)*w]) >= max(2, w//125)]
    bands = []
    for y in active:
        if not bands or y - bands[-1][1] > max(2,min(6,w//100)):
            bands.append([y,y])
        bands[-1][1] = y
    bands = [(a,b+1) for a,b in bands if b-a>=3]
    if not 1 <= len(bands) <= 5:
        raise core.ToolError('Select one column of 1–5 names only. Exclude level numbers, icons and headings.')
    for i,(a,b) in enumerate(bands):
        top = max((bands[i-1][1]+a)//2 if i else 0, a-(b-a)//2)
        bottom = min((bands[i+1][0]+b)//2 if i+1<len(bands) else h,b+(b-a)//2)
        yield (0,round(top*image.height/h),image.width,round(bottom*image.height/h))


def read_lobby(path, output, language):
    with Image.open(path) as original:
        if original.width*original.height>40000000 or min(original.size)<8:
            raise core.ToolError('Select a readable strip of lobby names under 40 megapixels.')
        image = ImageOps.exif_transpose(original).convert('RGB')
    binary = core.tesseract_binary()
    cards, names, regions = [], [], list(name_boxes(image))
    for box in regions:
        search_control.checkpoint()
        card = image.crop(box)
        cards.append(card)
        readings = core.read_name_candidates(binary,card,language)
        names.append(readings[0].text if readings else '')
    draw = ImageDraw.Draw(image)
    for x,y,r,b in regions:
        draw.rectangle((x,y,r-1,b-1),outline='#41F2E0',width=2)
    folder = output/'enhanced'/path.stem
    folder.mkdir(parents=True,exist_ok=True)
    preview = folder/('lobby-'+uuid4().hex+'.png')
    image.save(preview)
    names += ['']*(5-len(names))
    return dict(path=path,source_kind='lobby',names=names,raw=names[:],levels=[None]*5,
                crops=cards,analysis_preview=str(preview),players={},log='',alternatives=[[] for _ in names])
