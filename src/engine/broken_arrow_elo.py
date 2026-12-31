"""Read Broken Arrow map-vote screenshots and look up possible enemy ratings."""
from __future__ import annotations

import argparse
import csv
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from difflib import SequenceMatcher
from email.utils import parsedate_to_datetime
import gzip
import json
import math
import os
from pathlib import Path
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, ttk
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
import webbrowser

from PIL import Image, ImageFilter, ImageOps, ImageTk
from multilingual_ocr import Reading, recognize, recognize_readings, read_tsv
import search_control

ROOT = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[2]
APP_ID = '1604270'
ROW_TOPS = (330, 493, 655, 818, 980)
USER_AGENT = 'Mozilla/5.0'
BARMORY_CLIENT_VERSION = '1.2.1-4'
_BARMORY_VERSION_LOCK = threading.Lock()


class ToolError(Exception):
    pass


class ProviderUpgradeRequired(ToolError):
    pass


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def normalized(name: str) -> str:
    # Canonical equivalents may match, but decorative compatibility characters
    # (e.g. circled/fullwidth/mathematical letters) remain distinct names.
    return ' '.join(unicodedata.normalize('NFC', name).casefold().split())


def clean_ocr(text: str) -> str:
    text = ' '.join(text.split()).strip()
    # Tesseract separates Chinese characters with spaces, unlike Steam display names.
    return re.sub(r'(?<=[\u3400-\u9fff])\s+(?=[\u3400-\u9fff])', '', text)


def name_forms(text: str) -> list[str]:
    spaced = ' '.join(text.split()).strip()
    compact = re.sub(r'(?<=[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af])\s+(?=[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af])', '', spaced)
    return list(dict.fromkeys(value for value in (compact, spaced) if value))


def visible_prefix(text: str) -> tuple[str, bool]:
    text = text.strip()
    truncated = bool(re.search(r'(?:\.{2,}|…|⋯)$', text))
    return (re.sub(r'(?:\.{2,}|…|⋯)$', '', text).rstrip(), True) if truncated else (text, False)


def name_agrees(visible: str, full: str) -> bool:
    prefix, truncated = visible_prefix(visible)
    return (len(normalized(prefix)) >= 4 and normalized(full).startswith(normalized(prefix))) if truncated else normalized(visible) == normalized(full)


def steam_roots(override: Path | None = None) -> list[Path]:
    if override:
        if not override.is_dir():
            raise ToolError('Steam directory does not exist: ' + str(override))
        return [override]
    paths = []
    if os.name == 'nt':
        import winreg
        for hive, key in ((winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam'),
                          (winreg.HKEY_LOCAL_MACHINE, r'SOFTWARE\WOW6432Node\Valve\Steam')):
            try:
                with winreg.OpenKey(hive, key) as handle:
                    for field in ('SteamPath', 'InstallPath'):
                        try:
                            paths.append(Path(winreg.QueryValueEx(handle, field)[0]))
                        except OSError:
                            pass
            except OSError:
                pass
    paths.append(Path(os.environ.get('ProgramFiles(x86)', r'C:\Program Files (x86)')) / 'Steam')
    return list(dict.fromkeys(p for p in paths if p.is_dir()))


def latest_screenshot(roots: list[Path]) -> Path:
    screenshots = []
    for root in roots:
        for folder in (root / 'userdata').glob('*/760/remote/' + APP_ID + '/screenshots'):
            screenshots.extend(p for p in folder.iterdir()
                               if p.is_file() and p.suffix.lower() in {'.jpg', '.jpeg', '.png'})
    if not screenshots:
        raise ToolError('No local Broken Arrow Steam screenshot found. Press F12 in the game, '
                        'or start with --screenshot PATH.')
    return max(screenshots, key=lambda p: (p.stat().st_mtime_ns, str(p)))


def tesseract_binary(override: Path | None = None) -> Path:
    choices = [override, ROOT / 'tools' / 'tesseract' / 'tesseract.exe',
               Path(shutil.which('tesseract') or '__missing__'),
               Path(r'C:\Program Files\Tesseract-OCR\tesseract.exe')]
    for candidate in choices:
        if candidate and candidate.is_file():
            return candidate
    raise ToolError('Tesseract OCR is missing. Run python scripts/setup_ocr.py once.')


def run_ocr(binary: Path, picture: Image.Image, languages: str = 'auto', psm: str = '7') -> str:
    try:
        return clean_ocr(recognize(binary, picture, languages, psm))
    except RuntimeError as exc:
        raise ToolError('OCR failed: ' + str(exc)) from exc


def scaled_crop(picture: Image.Image, box: tuple[int, int, int, int], regions=None, kind='') -> Image.Image:
    sx, sy = picture.width / 2048, picture.height / 1152
    pixels = tuple(round(v * (sx if i % 2 == 0 else sy)) for i, v in enumerate(box))
    if regions is not None:
        regions.append((kind, pixels))
    return picture.crop(pixels)


def prepare_screenshot(original: Image.Image) -> Image.Image:
    picture = ImageOps.exif_transpose(original).convert('RGB')
    if picture.width * picture.height > 40_000_000:
        raise ToolError('Screenshot exceeds the 40 megapixel image limit.')
    if abs(picture.width / picture.height - 16 / 9) > .03:
        # Accept black letterboxing, without cutting arbitrary content to fit.
        mask = ImageOps.grayscale(picture).point(lambda v: 255 if v > 12 else 0)
        box = mask.getbbox()
        if box:
            width, height = box[2] - box[0], box[3] - box[1]
            if width >= 480 and abs(width / height - 16 / 9) <= .03:
                picture = picture.crop(box)
    return picture


def enhance_for_ocr(picture: Image.Image, target_width: int = 950) -> Image.Image:
    """All OCR inputs pass through local enhancement before recognition."""
    rgb = picture.convert('RGB')
    height = max(1, round(rgb.height * target_width / rgb.width))
    rgb = rgb.resize((target_width, height), Image.Resampling.LANCZOS)
    rgb = rgb.filter(ImageFilter.UnsharpMask(radius=1.2, percent=120, threshold=3))
    mask = Image.new('L', rgb.size)
    mask.putdata([255 if min(pixel) > 155 and max(pixel) - min(pixel) < 65 else 0
                  for pixel in rgb.get_flattened_data()])
    # At this scale a median filter removes isolated pixels without erasing letter strokes.
    mask = mask.filter(ImageFilter.MedianFilter(3))
    box = mask.getbbox()
    if box:
        mask = mask.crop(box)
    return ImageOps.expand(ImageOps.invert(mask), border=25, fill='white')


def balanced_text_variant(picture: Image.Image, height: int = 64) -> Image.Image:
    gray = ImageOps.grayscale(picture)
    box = gray.point(lambda value: 255 if value > 175 else 0).getbbox()
    if box:
        gray = gray.crop(box)
    gray = gray.resize((max(1, round(gray.width * height / max(1, gray.height))), height), Image.Resampling.LANCZOS)
    mask = gray.point(lambda value: 255 if value > 175 else 0)
    return ImageOps.expand(ImageOps.invert(mask), border=12, fill='white')


def enhance_card_text(crop, width=950):
    strict = enhance_for_ocr(crop, width)
    if ImageOps.invert(strict).getbbox():
        return strict
    # Only boost dim neutral strokes when the strict mask is empty.
    gray = ImageOps.grayscale(crop)
    low, high = gray.getextrema()
    if high < 85 or high - low < 45:
        return strict
    neutral = Image.new('L', crop.size)
    neutral.putdata([min(p) if max(p)-min(p) < 42 else 0 for p in crop.convert('RGB').get_flattened_data()])
    if neutral.getextrema()[1] < 85:
        return strict
    return enhance_for_ocr(ImageOps.autocontrast(neutral), width)


def read_name_candidates(binary: Path, crop: Image.Image, language: str = 'auto',
                          output: Path | None = None) -> list[Reading]:
    canonical = enhance_card_text(crop)
    box = ImageOps.invert(canonical).getbbox()
    if box is None:
        return []
    psm = '8' if (box[2] - box[0]) / max(1, box[3] - box[1]) < 3 else '7'
    readings = recognize_readings(binary, canonical, language, psm, username=True)
    variant = balanced_text_variant(crop)
    if output:
        canonical.save(output)
        variant.save(output.with_name(output.stem + '_balanced.png'))
    if language != 'auto':
        groups = [language + ('+eng' if language != 'eng' else '')]
    else:
        text = ''.join(reading.text for reading in readings)
        if re.search(r'[\u3040-\u30ff]', text):
            groups = ['jpn+eng']
        elif re.search(r'[\u3400-\u9fff]', text):
            groups = ['chi_sim+eng', 'chi_tra+eng']
        elif re.search(r'[\u0400-\u052f]', text):
            groups = ['rus+eng']
        else:
            groups = [readings[0].models if readings else 'eng']
    for group in groups:
        readings.append(read_tsv(binary, variant, group, '13', username=True))
    candidates = {}
    for reading in readings:
        for index, form in enumerate(name_forms(reading.text)):
            score = reading.confidence - index * 2
            if form not in candidates or candidates[form].confidence < score:
                candidates[form] = Reading(form, score, reading.models)
    ordered = sorted(candidates.values(), key=lambda item: item.confidence, reverse=True)
    if not ordered:
        return []
    return [reading for reading in ordered if reading.confidence >= max(35, ordered[0].confidence - 12)][:3] or ordered[:1]


def mapvote_banners(picture: Image.Image, top: int = 250) -> bool:
    """Recognize fixed team-color blocks independently of the UI language."""
    blue = scaled_crop(picture, (174, top, 208, top + 33)).resize((16, 16)).convert('RGB')
    red = scaled_crop(picture, (1540, top, 1573, top + 33)).resize((16, 16)).convert('RGB')
    blue_fraction = sum(b > 120 and b > r * 1.3 and g > r * 1.2
                        for r, g, b in blue.get_flattened_data()) / 256
    red_fraction = sum(r > 120 and r > g * 1.3 and r > b * 1.3
                       for r, g, b in red.get_flattened_data()) / 256
    return blue_fraction > 0.65 and red_fraction > 0.65


@dataclass(frozen=True)
class ScreenLayout:
    name: str
    tops: tuple[int, ...]
    name_left: int
    name_right: int
    level_left: int
    level_right: int
    card_left: int
    card_right: int


TEAM_CARDS = ScreenLayout('team cards (vote / battlegroup / loading)', ROW_TOPS, 1608, 1798, 1640, 1712, 1530, 1875)
PLANNING_CARDS = ScreenLayout('shifted planning cards', (245, 408, 570, 733, 895), 1608, 1798, 1640, 1712, 1530, 1875)
SCOREBOARD = ScreenLayout('in-game scoreboard', (207, 301, 395, 489, 583), 1167, 1355, 1205, 1250, 1090, 1435)
RESULTS = ScreenLayout('match results', (550, 644, 738, 832, 926), 1176, 1363, 1212, 1257, 1098, 1440)


def detect_layout(picture: Image.Image, binary: Path, enhancement_dir: Path | None = None) -> ScreenLayout:
    if picture.width < 480 or abs(picture.width / picture.height - 16 / 9) > 0.03:
        raise ToolError('OCR needs a complete 16:9 game view, at least 480 pixels wide. '
                        'Use the clipboard preview to select the game area. Larger original images read more accurately.')
    if mapvote_banners(picture, 164):
        return PLANNING_CARDS
    if mapvote_banners(picture):
        return TEAM_CARDS
    heading = enhance_for_ocr(scaled_crop(picture, (710, 40, 1350, 120)), 1280)
    if enhancement_dir:
        heading.save(enhancement_dir / 'header.png')
    text = run_ocr(binary, heading, 'eng').upper()
    if 'VOTE' in text and 'MAP' in text:
        return TEAM_CARDS
    # Require both team labels, rather than reading arbitrary text as player cards.
    for layout, y in ((SCOREBOARD, 144), (RESULTS, 490)):
        labels = []
        for side, box in (('friendly', (60, y, 420, y + 46)), ('enemy', (1055, y, 1410, y + 46))):
            strip = enhance_for_ocr(scaled_crop(picture, box), 1000)
            if enhancement_dir:
                strip.save(enhancement_dir / f'{layout.name.replace(" ", "_")}_{side}_header.png')
            labels.append(run_ocr(binary, strip, 'eng').upper())
        if 'FRIENDLY' in labels[0] and 'ENEMY' in labels[1]:
            return layout
    raise ToolError('No complete enemy player-card layout detected. Supported: map-vote, battlegroup selection, '
                    'battle loading, in-game scoreboard and match Scores. For History or normal gameplay, '
                    'open the scoreboard/Scores tab and capture it; History may omit or repeat players.')


def extract_names(path: Path, binary: Path, enhancement_dir: Path | None = None,
                  ocr_language: str = 'auto', diagnostics: list | None = None, regions=None) -> tuple[list[str], list[Image.Image]]:
    languages = subprocess.run([str(binary), '--list-langs'], capture_output=True, text=True,
                              timeout=15, creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
    available = set(languages.stdout.split())
    required = {'eng', 'chi_sim'} if ocr_language == 'auto' else {ocr_language}
    missing = required - available
    if missing:
        raise ToolError('Missing OCR languages: ' + ', '.join(sorted(missing))
                        + '. Run python scripts/setup_ocr.py.')
    with Image.open(path) as original:
        picture = prepare_screenshot(original)
    if enhancement_dir:
        enhancement_dir.mkdir(parents=True, exist_ok=True)
    layout = detect_layout(picture, binary, enhancement_dir)
    if enhancement_dir:
        (enhancement_dir / 'layout.json').write_text(json.dumps({'layout': layout.name}), encoding='utf-8')
    names, crops = [], []
    for index, top in enumerate(layout.tops, 1):
        crops.append(scaled_crop(picture, (layout.card_left, top - 3, layout.card_right, top + 74)))
        name = scaled_crop(picture, (layout.name_left, top + 3, layout.name_right, top + 31), regions, 'Name')
        try:
            readings = read_name_candidates(binary, name, ocr_language,
                                            enhancement_dir / f'enemy_{index}.png' if enhancement_dir else None)
            if readings and readings[0].confidence < 90:
                from game_card_ocr import read_card_name
                readings = read_card_name(binary, name, ocr_language,
                    enhancement_dir / f'enemy_{index}.png' if enhancement_dir else None, initial=readings)
        except RuntimeError as exc:
            raise ToolError('OCR failed: ' + str(exc)) from exc
        names.append(readings[0].text if readings else '')
        if diagnostics is not None:
            diagnostics.append([asdict(reading) for reading in readings])
    if enhancement_dir and diagnostics is not None:
        (enhancement_dir / 'ocr_candidates.json').write_text(json.dumps(diagnostics, ensure_ascii=False, indent=2), encoding='utf-8')
    return names, crops


def parse_level(text: str) -> int | None:
    text = text.strip(' .,:;\t\r\n')
    if not re.fullmatch(r'\d{1,3}', text):
        return None
    level = int(text)
    return level if 1 <= level <= 100 else None


def clean_level_strip(enhanced: Image.Image) -> Image.Image:
    ink = ImageOps.invert(enhanced).convert('L')
    # Tiny remnants of the yellow lvl label can force digit recognition to
    # discard the first/last digit. Keep columns containing real letter strokes.
    columns = [x for x in range(ink.width)
               if sum(ink.getpixel((x, y)) > 100 for y in range(ink.height)) > ink.height * .12]
    if not columns:
        return enhanced
    ink = ink.crop((min(columns), 0, max(columns) + 1, ink.height))
    box = ink.getbbox()
    return ImageOps.expand(ImageOps.invert(ink.crop(box)), border=15, fill='white') if box else enhanced


def extract_levels(path: Path, binary: Path, enhancement_dir: Path | None = None, regions=None) -> list[int | None]:
    with Image.open(path) as original:
        picture = prepare_screenshot(original)
    layout = detect_layout(picture, binary)
    levels = []
    for index, top in enumerate(layout.tops, 1):
        # The numeric level is white; the yellow lvl label/rank icons are removed
        # by enhancement. Stop above the white rank title on the following line.
        crop = scaled_crop(picture, (layout.level_left, top + 28, layout.level_right, top + 47), regions, 'Level')
        enhanced = clean_level_strip(enhance_card_text(crop, 600))
        if enhancement_dir:
            enhancement_dir.mkdir(parents=True, exist_ok=True)
            enhanced.save(enhancement_dir / f'enemy_{index}_level.png')
        try:
            readings = [read_tsv(binary, enhanced, 'eng', psm, digits=True) for psm in ('7', '8')]
        except RuntimeError as exc:
            raise ToolError('Level OCR failed: ' + str(exc)) from exc
        valid = [reading for reading in readings if parse_level(reading.text) is not None]
        levels.append(parse_level(max(valid, key=lambda reading: reading.confidence).text) if valid else None)
    return levels


def game_log_dirs(roots: list[Path]) -> list[Path]:
    libraries = list(roots)
    for root in roots:
        manifest = root / 'steamapps' / 'libraryfolders.vdf'
        if manifest.is_file():
            text = manifest.read_text(encoding='utf-8', errors='replace')
            libraries.extend(Path(value.replace('\\\\', '\\')) for value in
                             re.findall(r'"path"\s+"([^"]+)"', text))
    return list(dict.fromkeys(root / 'steamapps/common/broken_arrow/GameLogs' for root in libraries))


def correlate_roster(names: list[str], screenshot: Path, folders: list[Path],
                     alternatives: list[list[str]] | None = None) -> tuple[list[str], dict[str, dict], str]:
    """Require a nearby 5v5 roster and >=3 exact screen-name anchors on one team."""
    try:
        shot_time = datetime.strptime(screenshot.stem[:14], '%Y%m%d%H%M%S')
    except ValueError:
        shot_time = datetime.fromtimestamp(screenshot.stat().st_mtime)
    aliases = [list(dict.fromkeys(name_forms(name) + (alternatives[index] if alternatives and index < len(alternatives) else [])))
               for index, name in enumerate(names)]
    candidates = []
    for folder in folders:
        if not folder.is_dir():
            continue
        for log in sorted(folder.glob('*.log'), key=lambda p: p.stat().st_mtime, reverse=True)[:12]:
            if log.stat().st_size > 20_000_000:
                continue
            lines = log.read_text(encoding='utf-8', errors='replace').splitlines()
            stamp = None
            from roster_watch import FIGHT, local_candidates, match_player_name
            persona = game_name = ''
            for index, line in enumerate(lines):
                if FIGHT.match(line):
                    game_name = match_player_name(line)
                if line.startswith('Log: GetPersonaName '):
                    new_persona = line.removeprefix('Log: GetPersonaName ').strip()
                    if new_persona != persona:
                        game_name = ''
                    persona = new_persona
                if re.fullmatch(r'\[\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+\]', line):
                    stamp = datetime.strptime(line, '[%Y-%m-%d %H:%M:%S.%f]')
                if 'Log: Player list:' not in line or stamp is None:
                    continue
                delta = abs((stamp - shot_time).total_seconds())
                if delta > 300:
                    continue
                players = []
                for row in lines[index + 1:index + 12]:
                    match = re.fullmatch(r'ID: (\d+), Name: (.*), Team: (\w+)', row)
                    if not match:
                        break
                    pid, name, team = match.groups()
                    players.append({'id': int(pid), 'name': name, 'team': team})
                if len(players) != 10 or len({p['id'] for p in players}) != 10:
                    continue
                teams = {p['team'] for p in players}
                if teams != {'Alpha', 'Bravo'} or any(sum(p['team'] == t for p in players) != 5 for t in teams):
                    continue
                own = local_candidates(players, persona, game_name)
                if persona and len(own) != 1:
                    continue
                for team in teams:
                    if own and team == own[0]['team']:
                        continue
                    members = [p for p in players if p['team'] == team]
                    if len(members) != 5 or len({normalized(p['name']) for p in members}) != 5:
                        continue
                    anchors = sum(any(name_agrees(alias, player['name']) for row in aliases for alias in row)
                                  for player in members)
                    if anchors >= 3:
                        candidates.append((anchors, -delta, members, log))
    if not candidates:
        return names[:], {}, ''
    candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
    # Equally supported but different rosters are ambiguous; preserve raw OCR.
    best = candidates[0]
    if len(candidates) > 1 and candidates[1][:2] == best[:2] and candidates[1][2] != best[2]:
        return names[:], {}, ''
    members, log = best[2], best[3]
    assigned = {}
    remaining = {normalized(p['name']): p for p in members}
    corrected = names[:]
    unresolved = []
    for index, name in enumerate(names):
        matches = [player for player in remaining.values() if any(name_agrees(alias, player['name']) for alias in aliases[index])]
        player = matches[0] if len(matches) == 1 else None
        if player:
            remaining.pop(normalized(player['name']))
            corrected[index] = player['name']
            assigned[index] = player
        else:
            unresolved.append(index)
    for index in unresolved[:]:
        scores = sorted(((max((SequenceMatcher(None, normalized(alias), key).ratio() for alias in aliases[index]), default=0), key)
                         for key in remaining), reverse=True)
        if scores and scores[0][0] >= 0.8 and (len(scores) == 1 or scores[0][0] - scores[1][0] >= 0.15):
            player = remaining.pop(scores[0][1])
            corrected[index] = player['name']
            assigned[index] = player
            unresolved.remove(index)
    if len(unresolved) == len(remaining) == 1 and len(assigned) == 4:
        index = unresolved[0]
        player = next(iter(remaining.values()))
        corrected[index] = player['name']
        assigned[index] = player
    by_name = {normalized(p['name']): p for p in assigned.values()}
    return corrected, by_name, str(log)


BATRACE_HOSTS = ('bot.batrace.top', 'dash.batrace.top', 'app.batrace.top')


class ProviderConnectionError(ToolError):
    """A transient failure eligible for switching public endpoints."""


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class HttpClient:
    """Serial public requests, with timeouts and bounded retry/rate-limit handling."""
    def __init__(self, delay: float = 0.4, *, game_only=False):
        self.game_only = game_only
        self.opener = urllib.request.build_opener(NoRedirect()) if game_only else None
        self.delay = delay
        self.last_request = 0.0
        self.cooldowns: dict[str, float] = {}

    def get(self, url: str, headers: dict | None = None, data: dict | None = None):
        host = urllib.parse.urlsplit(url).netloc
        is_batrace = host in BATRACE_HOSTS
        is_report = host in ('s3.brokenarrowgame.tech', 'api.brokenarrowgame.tech')
        if self.game_only and (not is_report or urllib.parse.urlsplit(url).scheme != 'https'):
            raise ToolError('Third-party APIs are disabled.')
        single_attempt = is_batrace or is_report or host == 'battlegroup.website'
        timeout = 25 if host == 'battlegroup.website' else 8 if is_batrace or is_report else 20
        if self.cooldowns.get(host, 0) > time.monotonic():
            raise ToolError(host + ' is rate-limited; try again later.')
        for attempt in range(3):
            search_control.sleep(max(0, self.delay - (time.monotonic() - self.last_request)))
            request_headers = {'User-Agent': USER_AGENT, 'Accept': 'application/json', **(headers or {})}
            body = None if data is None else json.dumps(data).encode('utf-8')
            if body is not None:
                request_headers['Content-Type'] = 'application/json'
            self.last_request = time.monotonic()
            try:
                request = urllib.request.Request(url, data=body, headers=request_headers)
                open_url = self.opener.open if self.game_only else urllib.request.urlopen
                with open_url(request, timeout=timeout) as response:
                    raw = response.read(8_000_001)
                    search_control.checkpoint()
                    if len(raw) > 8_000_000:
                        raise ToolError(host + ' returned an unexpectedly large response.')
                    if response.headers.get('Content-Encoding') == 'gzip':
                        raw = gzip.decompress(raw)
                    try:
                        return json.loads(raw)
                    except (ValueError, UnicodeError) as exc:
                        raise ToolError(host + ' returned a non-JSON response; it may require browser verification.') from exc
            except urllib.error.HTTPError as exc:
                if exc.code == 403 and host in ('barmory.net', 'www.barmory.net'):
                    raise ToolError('BArmory denied access (HTTP 403 for '
                                    + urllib.parse.urlsplit(url).path
                                    + '). Current Elo and deserter statistics are unavailable. '
                                    'Historical match ratings may still be available from BATrace.') from exc
                if exc.code == 426 and host in ('barmory.net', 'www.barmory.net'):
                    raise ProviderUpgradeRequired('BArmory requires an updated API client (HTTP 426).') from exc
                if exc.code == 429:
                    retry = exc.headers.get('Retry-After', '5')
                    try:
                        wait = max(1.0, float(retry))
                    except ValueError:
                        try:
                            wait = max(1.0, parsedate_to_datetime(retry).timestamp() - time.time())
                        except (ValueError, TypeError):
                            wait = 5.0
                    self.cooldowns[host] = time.monotonic() + wait
                    if is_report or wait > 10 or attempt == 2:
                        raise ToolError(host + ' rate limit reached; retry after ' + retry + '.') from exc
                    search_control.sleep(wait)
                    continue
                if 500 <= exc.code < 600:
                    if single_attempt:
                        raise ProviderConnectionError(f'{host}: HTTP {exc.code}') from exc
                    if attempt < 2:
                        search_control.sleep(attempt + 1)
                        continue
                raise ToolError(f'{host}: HTTP {exc.code} for {urllib.parse.urlsplit(url).path}') from exc
            except (urllib.error.URLError, TimeoutError, OSError) as exc:
                if not single_attempt and attempt < 2:
                    search_control.sleep(attempt + 1)
                    continue
                raise ProviderConnectionError(host + ': network request failed: ' + str(exc)) from exc
        raise ToolError(host + ': retry limit reached.')


def number(value) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (ValueError, TypeError):
        return None


@dataclass
class Result:
    queried_name: str
    matched_name: str = ''
    player_id: str = ''
    steam_id: str = ''
    match_type: str = ''
    elo: float | None = None
    status: str = ''
    history_evidence: str = ''
    provider: str = ''
    data_timestamp: str = ''
    retrieved_at: str = ''
    profile_url: str = ''
    note: str = ''
    screenshot_level: int | None = None
    tracker_level: int | None = None
    level_match: str = 'not checked'
    match_confidence: int | None = None
    confidence_basis: str = ''
    ai_suggested: bool = False
    ranked_games: int | None = None
    ranked_leaves: int | None = None
    map_name: str = ''
    map_wins: int | None = None
    map_losses: int | None = None
    map_unknown: int = 0
    map_history_sample: int = 0
    map_history_note: str = ''
    winrate_source: str = ''
    winrate_days: int = 30
    winrate_wins: int | None = None
    winrate_losses: int | None = None
    winrate_note: str = ''
    deserter_note: str = ''
    ranked_wins: int | None = None
    ranked_total: int | None = None
    ranked_source: str = ''
    previous_games: int = 0
    watched: bool = False
    match_report_id: str = ''
    match_elo_before: float | None = None
    match_elo_after: float | None = None


def displayed_level(raw_level) -> int | None:
    value = number(raw_level)
    # BArmory's own commander and leaderboard clients display lvl/level + 1.
    return min(100, int(value) + 1) if value is not None and value.is_integer() and 0 <= value < 999 else None


def compare_level(result: Result, screenshot_level: int | None, confirmed_id: bool = False) -> Result:
    result.screenshot_level = screenshot_level
    if screenshot_level is None:
        result.level_match = 'not checked'
    elif result.tracker_level is None:
        result.level_match = 'unknown'
    elif screenshot_level == result.tracker_level:
        result.level_match = 'match'
    elif abs(screenshot_level - result.tracker_level) <= 2:
        result.level_match = 'possible match'
        result.note += ' Levels differ by at most 2; delayed tracker updates or recent progression may explain the difference.'
    else:
        result.level_match = 'mismatch'
        if confirmed_id:
            result.note += ' Level differs from the screenshot; a level change or stale data is possible. The local roster ID remains authoritative.'
        else:
            result.note += ' Level mismatch: this may be another same-name player, a later level, or stale tracker data.'
    return result


def _public_barmory_text(url):
    search_control.checkpoint()
    allowed = ('barmory.net', 'www.barmory.net')
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'https' or parsed.hostname not in allowed:
        raise ToolError('Invalid BArmory client metadata URL.')
    try:
        request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT, 'Accept': 'text/html,application/javascript'})
        with urllib.request.urlopen(request, timeout=20) as response:
            if urllib.parse.urlsplit(response.geturl()).hostname not in allowed:
                raise ToolError('Unexpected BArmory client metadata redirect.')
            raw = response.read(4_000_001)
            search_control.checkpoint()
            if len(raw) > 4_000_000:
                raise ToolError('BArmory client metadata is too large.')
            return raw.decode('utf-8', errors='replace')
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise ToolError('Could not read the current public BArmory client version.') from exc


def refresh_barmory_version(rejected_version):
    """Read version metadata from the official public client; never execute it."""
    global BARMORY_CLIENT_VERSION
    with _BARMORY_VERSION_LOCK:
        if BARMORY_CLIENT_VERSION != rejected_version:
            return BARMORY_CLIENT_VERSION
        html = _public_barmory_text('https://www.barmory.net/')
        entry = re.search(r'src=[\"\x27](/assets/index-[A-Za-z0-9_-]+\.js)[\"\x27]', html)
        if not entry:
            raise ToolError('BArmory requires an update; the current client entry could not be located.')
        client = _public_barmory_text('https://www.barmory.net' + entry[1])
        config = re.search(r'[\"\x27]\./(Server-[A-Za-z0-9_-]+\.js)[\"\x27]', client)
        if config:
            client = _public_barmory_text('https://www.barmory.net/assets/' + config[1])
        version = re.search(r'X-Barmory-Version[`\"\x27]\s*,\s*[\w$]+\s*=\s*[`\"\x27](\d+\.\d+\.\d+-\d+)[`\"\x27]', client)
        if not version or version[1] == rejected_version:
            raise ToolError('BArmory requires an update; no newer supported public client version was found.')
        BARMORY_CLIENT_VERSION = version[1]
        return BARMORY_CLIENT_VERSION


class Lookup:
    """BATrace discovers names; BArmory supplies current ratings when available."""
    def __init__(self, http: HttpClient | None = None):
        self.http = http or HttpClient()
        self.barmory_headers = None
        self.barmory_unavailable = ''
        self.cache: dict[str, Result] = {}
        self.identities = None
        self.batrace_host = BATRACE_HOSTS[0]
        self.battlegroup_connection_error = ''
    def batrace_request(self, path: str):
        errors = []
        hosts = (self.batrace_host, *(host for host in BATRACE_HOSTS if host != self.batrace_host))
        for host in hosts:
            try:
                data = self.http.get(f'https://{host}{path}')
            except ProviderConnectionError as exc:
                errors.append(str(exc))
                continue
            self.batrace_host = host
            return data
        raise ToolError('BATrace endpoints are unreachable: ' + '; '.join(errors))

    def personal_stats(self, result):
        sid = result.steam_id
        if not re.fullmatch(r'765\d{14}', sid or ''):
            return False
        if result.provider not in ('BattleGroup', 'BArmory') and (
                self.identities is None or self.identities.get(result.player_id) != sid):
            return False
        try:
            stats = self.http.get('https://api.brokenarrowgame.tech/statistic/personal/' + sid)
        except ToolError:
            return False
        if not isinstance(stats, dict) or str(stats.get('steamId', sid)) != sid:
            return False
        if not stats.get('name') or stats['name'] not in (result.queried_name, result.matched_name):
            return False
        lobby = stats.get('statisticByLobbyType')
        ranked = lobby.get('Rating') if isinstance(lobby, dict) else None
        if not isinstance(ranked, dict):
            return False
        total = ranked.get('fightsCount')
        if type(total) is not int or not 0 < total <= 2147483647:
            return False
        keys = ('winsCount','losesCount','leavesCount')
        if any(type(ranked[k]) is not int or not 0 <= ranked[k] <= total for k in keys if k in ranked):
            return False
        accounted = sum(ranked.get(k,0) for k in keys)
        if accounted > total:
            return False
        missing = 0 if accounted == total else None
        wins = ranked.get('winsCount',missing)
        leaves = ranked.get('leavesCount',missing)
        if wins is not None:
            result.ranked_total, result.ranked_wins = total, wins
            result.ranked_source = 'Broken Arrow ranked statistics'
        if leaves is not None:
            result.ranked_games, result.ranked_leaves = total, leaves
            result.deserter_note = 'Broken Arrow ranked statistics.' + (
                ' All games accounted for by wins and losses.' if 'leavesCount' not in ranked else '')
        return wins is not None and leaves is not None

    def ranked_winrate(self, result: Result):
        # The requested metric is BArmory-only, across all maps, over 30 days.
        # Never reinterpret BATrace's last N games or lifetime totals as that period.
        result.winrate_source = 'BArmory'
        result.winrate_days = 30
        result.winrate_wins = result.winrate_losses = None
        try:
            self.start_barmory()
        except ToolError as exc:
            result.winrate_note = '30-day ranked win rate unavailable from BArmory: ' + str(exc)
            if result.ranked_leaves is None:
                result.deserter_note = 'BArmory deserter history unavailable: ' + str(exc)
            return
        if result.provider == 'BattleGroup':
            try:
                profile, stats = self.barmory(result.steam_id)
                if str(profile['id']) != result.player_id:
                    raise ToolError('BArmory returned a different player ID.')
                self.read_deserter_counts(result, stats)
            except ToolError as exc:
                result.deserter_note = 'BArmory deserter history unavailable: ' + str(exc)
        result.winrate_note = ('BArmory session available, but a supported date-bounded history source has not been verified. '
                               'The known statistics endpoint supplies lifetime counters, not 30-day results. '
                               'No lifetime or third-party rate is substituted.')

    @staticmethod
    def read_deserter_counts(result: Result, stats: dict):
        lobbies = stats.get('statisticByLobbyType')
        ranked = lobbies.get('Rating') if isinstance(lobbies, dict) else None
        if isinstance(ranked, dict):
            games = number(ranked.get('fightsCount'))
            leaves = number(ranked.get('leavesCount'))
            if (games is not None and leaves is not None and games.is_integer()
                    and leaves.is_integer() and 0 <= leaves <= games and games > 0):
                result.ranked_games, result.ranked_leaves = int(games), int(leaves)
                return
        result.deserter_note = 'BArmory did not supply valid ranked game and leave counts.'

    def battlegroup(self, player_id: str, steam_id: str) -> Result:
        url = 'https://battlegroup.website/cgi-bin/api.py/players/search?' + urllib.parse.urlencode({'steam_id': steam_id})
        data = self.http.get(url)
        if not isinstance(data, dict) or not data.get('found'):
            raise ToolError('BattleGroup has no profile for this SteamID.')
        user = data.get('user')
        if (str(data.get('steam_id')) != steam_id or not isinstance(user, dict)
                or str(user.get('id')) != player_id or str(user.get('steamId')) != steam_id):
            raise ToolError('BattleGroup returned mismatched player IDs.')
        games, elo, level = number(user.get('ratedGames')), number(user.get('rating')), number(user.get('level'))
        if games is None or not games.is_integer() or games <= 0 or elo is None:
            raise ToolError('BattleGroup supplies no verified ranked rating/history.')
        if not isinstance(user.get('name'), str) or not user['name'].strip():
            raise ToolError('BattleGroup returned an invalid player name.')
        return Result('', matched_name=user['name'], player_id=player_id, steam_id=steam_id,
                      elo=elo, status='current_elo', provider='BattleGroup',
                      tracker_level=int(level) if level is not None and level.is_integer() and 1 <= level <= 100 else None,
                      history_evidence=f'{int(games)} ranked games', retrieved_at=utc_now(),
                      profile_url='https://battlegroup.website/en/player/?id=' + steam_id,
                      note='Rating from the BattleGroup public JSON API. Provider snapshot time is not supplied; the rating may be cached. Ranked leave counts are not supplied.')

    def start_barmory(self):
        if self.barmory_unavailable:
            raise ToolError(self.barmory_unavailable)
        if self.barmory_headers is None:
            self.barmory_headers = {'X-Barmory-ID': str(uuid.uuid4()), 'X-Barmory-Version': BARMORY_CLIENT_VERSION,
                                    'X-Type': 'BEZ'}
            try:
                try:
                    pulse = self.http.get('https://barmory.net/pulse', self.barmory_headers, {})
                except ProviderUpgradeRequired:
                    self.barmory_headers['X-Barmory-Version'] = refresh_barmory_version(self.barmory_headers['X-Barmory-Version'])
                    pulse = self.http.get('https://barmory.net/pulse', self.barmory_headers, {})
                if not isinstance(pulse, dict) or not pulse.get('token'):
                    raise ToolError('BArmory returned no public session token.')
                self.barmory_headers['X-Barmory-Attest'] = pulse['token']
                self.barmory_headers['X-Type'] = 'stb'
            except ToolError as exc:
                self.barmory_unavailable = str(exc)
                raise

    def barmory(self, steam_id: str) -> tuple[dict, dict]:
        self.start_barmory()
        base = 'https://barmory.net/stb/commander/' + urllib.parse.quote(steam_id, safe='')
        profile = self.http.get(base + '/steam', self.barmory_headers)
        if not isinstance(profile, dict) or 'id' not in profile or str(profile.get('steamId')) != steam_id:
            raise ToolError('BArmory returned an unexpected player profile.')
        try:
            stats = self.http.get(base + '/stats', self.barmory_headers)
        except ToolError:
            # The ranked match count in the profile independently proves history.
            if (number(profile.get('rtgms')) or 0) <= 0:
                raise
            stats = {}
        if not isinstance(stats, dict):
            raise ToolError('BArmory returned an unexpected statistics response.')
        return profile, stats

    def lookup_id(self, name: str, player_id: str, log_path: str = '', screenshot_level: int | None = None) -> list[Result]:
        player = {'id': player_id, 'name': name}
        cached_steam = self.identities.get(player_id) if self.identities is not None else ''
        try:
            if cached_steam:
                player['steam_id'] = cached_steam
            else:
                self.start_barmory()
                profile = self.http.get('https://barmory.net/stb/commander/'
                                        + urllib.parse.quote(player_id, safe='') + '/stb', self.barmory_headers)
                if not isinstance(profile, dict) or str(profile.get('id')) != player_id:
                    raise ToolError('BArmory returned a mismatched game player ID.')
                if not re.fullmatch(r'765\d{14}', str(profile.get('steamId') or '')):
                    raise ToolError('BArmory returned no valid Steam identity.')
                player['steam_id'] = profile.get('steamId')
                if self.identities is not None:
                    self.identities.put(player_id, player['steam_id'])
        except ToolError as exc:
            player['provider_error'] = str(exc)  # Preserve the actual cause in fallback details.
            # The search endpoint accepts exact game IDs as well as names. Use
            # only an exact numeric-ID hit; the profile provider validates the
            # resulting Steam/game-ID pair before it enters the identity cache.
            try:
                found, _ = self.search(player_id)
                exact = [p for p in found if str(p['id']) == player_id and
                         re.fullmatch(r'765\d{14}', str(p.get('steam_id', '')))]
                if len(exact) == 1:
                    player['steam_id'] = exact[0]['steam_id']
            except ToolError as search_error:
                player['provider_error'] += ' Identity search: ' + str(search_error)
        # A timeout for a previous player must not disable an exact roster lookup.
        # HTTP rate-limit cooldowns are still enforced by HttpClient.
        self.battlegroup_connection_error = ''
        result = self.candidate(player)
        if self.identities is not None:
            if result.status == 'current_elo':
                self.identities.remember(asdict(result))
            elif result.elo is None and result.status in ('lookup_failed', 'rating_unavailable'):
                saved = self.identities.recent(player_id, result.steam_id)
                if saved:
                    result = Result('', matched_name=name, player_id=player_id, steam_id=result.steam_id,
                                    status='saved_elo', **saved,
                                    note='Saved profile retrieved within 24 hours. ' + result.note)
        result.queried_name = name
        result.match_type = 'local roster ID'
        result.match_confidence = 100
        result.confidence_basis = 'Exact game player ID from the local roster.'
        source_note = 'Exact game player ID from a local match roster.'
        if log_path:
            source_note += ' Source: ' + Path(log_path).name
        result.note = ' '.join(s for s in (source_note, result.note) if s)
        return [compare_level(result, screenshot_level, confirmed_id=True)]

    def search(self, name: str) -> tuple[list[dict], str]:
        search_name, truncated = visible_prefix(name)
        if truncated and len(normalized(search_name)) < 4:
            search_name, truncated = name, False
        params = urllib.parse.urlencode({'q': search_name, 'limit': 20})
        data = self.batrace_request('/api/players/search?' + params)
        if not isinstance(data, dict) or not isinstance(data.get('players'), list):
            raise ToolError('BATrace nickname-search response changed.')
        players = data['players']
        if any(not isinstance(p, dict) or not str(p.get('id', '')).isdigit()
               or not isinstance(p.get('name'), str) for p in players):
            raise ToolError('BATrace returned an invalid player candidate.')
        seen = set()
        unique = []
        for player in players:
            if str(player['id']) not in seen:
                unique.append(player)
                seen.add(str(player['id']))
        note = ('Search reached its 20-candidate limit; narrow the name and retry.'
                if len(players) >= 20 or (number(data.get('count')) or 0) > len(players) else '')
        if truncated:
            note += ' Screenshot name is truncated; searched its visible prefix. Hidden characters were not inferred by OCR.'
        return unique, note

    def candidate(self, player: dict) -> Result:
        player_id = str(player['id'])
        if player_id in self.cache:
            return Result(**asdict(self.cache[player_id]))
        steam_id = str(player.get('steam_id') or '')
        result = Result('', matched_name=player['name'], player_id=player_id,
                        steam_id=steam_id, retrieved_at=utc_now())
        barmory_error = ''
        battlegroup_error = ''
        if re.fullmatch(r'765\d{14}', steam_id):
            try:
                if self.battlegroup_connection_error:
                    raise ToolError(self.battlegroup_connection_error)
                alternate = self.battlegroup(player_id, steam_id)
                if self.identities is not None:
                    self.identities.put(player_id, steam_id)
                self.cache[player_id] = Result(**asdict(alternate))
                return alternate
            except ToolError as exc:
                battlegroup_error = str(exc)
                if isinstance(exc, ProviderConnectionError):
                    self.battlegroup_connection_error = battlegroup_error
            try:
                profile, stats = self.barmory(steam_id)
                if str(profile['id']) != player_id:
                    raise ToolError('Provider player IDs do not agree.')
                ranked = number(profile.get('rtgms')) or 0
                lobby_stats = stats.get('statisticByLobbyType') or {}
                if not isinstance(lobby_stats, dict):
                    raise ToolError('BArmory returned malformed match counts.')
                fights = sum(number(value.get('fightsCount')) or 0
                             for value in lobby_stats.values()
                             if isinstance(value, dict))
                if ranked > 0 or fights > 0:
                    result.matched_name = str(profile.get('name') or player['name'])
                    result.elo = number(profile.get('rt'))
                    result.tracker_level = displayed_level(profile.get('lvl', stats.get('level')))
                    result.status = 'current_elo' if result.elo is not None else 'rating_unavailable'
                    result.history_evidence = (f'{int(ranked)} ranked games' if ranked > 0
                                               else f'{int(fights)} recorded games')
                    result.provider = 'BArmory'
                    result.profile_url = 'https://www.barmory.net/commander/' + steam_id
                    result.data_timestamp = str(stats.get('updateDate') or '')
                    if self.identities is not None:
                        self.identities.put(player_id, steam_id)
                    # Use the same lobby for numerator and denominator. Missing
                    # leavesCount is unknown, not a zero-desertion record.
                    self.read_deserter_counts(result, stats)
                    self.cache[player_id] = Result(**asdict(result))
                    return result
                barmory_error = 'BArmory reports no recorded games.'
            except ToolError as exc:
                barmory_error = str(exc)
        else:
            barmory_error = str(player.get('provider_error') or 'Candidate has no usable SteamID64.')
        # A concrete match is required for fallback; an old search rating alone is insufficient.
        try:
            data = self.batrace_request('/api/players/matches?'
                                 + urllib.parse.urlencode({'stbid': player_id, 'limit': 30}))
            if not isinstance(data, dict) or not isinstance(data.get('matches'), list):
                raise ToolError('BATrace match-history response changed.')
            matches = data['matches']
            if not matches:
                result.status = ('no_recorded_history' if barmory_error == 'BArmory reports no recorded games.'
                                 else 'lookup_failed')
                result.note = barmory_error + ' BATrace has no recorded matches for this candidate.'
            else:
                if not all(isinstance(m, dict) and isinstance(m.get('data'), dict) for m in matches):
                    raise ToolError('BATrace returned malformed match history.')
                relevant = [m for m in matches if isinstance(m['data'].get('Data'), dict)
                            and isinstance(m['data']['Data'].get(player_id), dict)
                            and (m['data']['Data'][player_id].get('Id') is None or
                                 str(m['data']['Data'][player_id]['Id']) == player_id)]
                if not relevant:
                    raise ToolError('BATrace history does not contain the requested player.')
                def rated(m):
                    d = m['data']; p = d['Data'][player_id]
                    old, new = number(p.get('OldRating')), number(p.get('NewRating'))
                    return (d.get('IsRanked') is not False and p.get('TeamId') != 100
                            and new is not None and not (old == new == 0 and d.get('IsRanked') is not True)
                            and (number(d.get('EndTime')) or 0) <= time.time() + 300)
                rated_matches = [m for m in relevant if rated(m)]
                latest = max(rated_matches or relevant, key=lambda m: number(m['data'].get('EndTime')) or 0)
                match = latest['data']
                participants = match.get('Data')
                if not isinstance(participants, dict) or not isinstance(participants.get(player_id), dict):
                    raise ToolError('BATrace history does not contain the requested player.')
                participant = participants[player_id]
                result.matched_name = str(participant.get('Name') or player['name'])
                result.elo = number(participant.get('NewRating')) if rated_matches else None
                result.status = 'historical_fallback' if result.elo is not None else 'rating_unavailable'
                result.history_evidence = 'Recorded match ' + str(latest.get('matchId', ''))
                result.provider = 'BATrace'
                result.profile_url = f'https://{self.batrace_host}/player/{player_id}'
                end_time = number(match.get('EndTime'))
                if end_time and 0 < end_time < 32_503_680_000:
                    result.data_timestamp = datetime.fromtimestamp(end_time, timezone.utc).isoformat()
                result.note = ('Current Elo unavailable: ' + barmory_error
                               + (' Showing latest recorded match rating.' if result.elo is not None
                                  else ' Recorded history exists but supplies no Elo.'))
        except ToolError as exc:
            result.status = 'lookup_failed'
            result.note = 'BArmory: ' + barmory_error + ' BATrace: ' + str(exc)
        if battlegroup_error:
            result.note += ' BattleGroup profile lookup: ' + battlegroup_error
        self.cache[player_id] = Result(**asdict(result))
        return result

    def lookup(self, name: str, screenshot_level: int | None = None,
               name_alternatives: list[str] | None = None) -> list[Result]:
        try:
            queries = list(dict.fromkeys([name, *(name_alternatives or [])]))[:3]
            players, notes, query_for_id = [], [], {}
            retry = name.replace('|', 'I')
            if len(queries) < 3 and retry not in queries:
                queries.append(retry)
            for query in queries:
                if query == retry and query != name and query not in (name_alternatives or []) and players:
                    break
                found, note = self.search(query)
                if note and note not in notes:
                    notes.append(note)
                for player in found:
                    if str(player['id']) not in query_for_id:
                        if len(players) >= 20:
                            if 'Combined searches reached the candidate limit.' not in notes:
                                notes.append('Combined searches reached the candidate limit.')
                            continue
                        players.append(player)
                        query_for_id[str(player['id'])] = query
            search_note = ' '.join(notes)
        except ToolError as exc:
            return [compare_level(Result(name, status='lookup_failed', note=str(exc), retrieved_at=utc_now()), screenshot_level)]
        if not players:
            return [compare_level(Result(name, status='no_matches', retrieved_at=utc_now()), screenshot_level)]
        results = []
        excluded = 0
        for player in players:
            used_query = query_for_id[str(player['id'])]
            result = self.candidate(player)
            result.queried_name = name
            if normalized(name) == normalized(result.matched_name):
                result.match_type = 'exact'
            elif visible_prefix(name)[1] and name_agrees(name, result.matched_name):
                result.match_type = 'prefix (truncated)'
            elif normalized(used_query) == normalized(result.matched_name):
                result.match_type = 'OCR alternative'
                result.note += ' Lookup used another plausible OCR reading: ' + used_query + '.'
            else:
                result.match_type = 'approximate'
            if result.status == 'no_recorded_history':
                excluded += 1
                continue
            result.note = ' '.join(s for s in (result.note, search_note) if s)
            results.append(compare_level(result, screenshot_level))
        if not results:
            return [compare_level(Result(name, status='no_recorded_history', retrieved_at=utc_now(),
                                         note=f'{excluded} candidate(s) excluded: no recorded match history. ' + search_note), screenshot_level)]
        level_order = {'match': 0, 'possible match': 1, 'unknown': 2, 'not checked': 2, 'mismatch': 3}
        exact_level = [r for r in results if r.match_type == 'exact' and r.level_match == 'match'
                       and r.status in ('current_elo', 'historical_fallback', 'rating_unavailable')]
        unresolved_same_name = any(r.match_type == 'exact' and
            (r.level_match in ('unknown', 'not checked') or r.status == 'lookup_failed') for r in results)
        if len(exact_level) == 1 and not unresolved_same_name and 'limit' not in search_note.lower():
            exact_level[0].match_confidence = 99
            exact_level[0].confidence_basis = ('99% estimated confidence: full name and displayed level both match; '
                'only one returned candidate matches both and has recorded history. This is a matching heuristic, not measured accuracy.')
            if screenshot_level == 100:
                exact_level[0].confidence_basis += ' Level 100 is capped and therefore provides less identifying detail.'
        elif len(exact_level) > 1:
            for row in exact_level:
                row.confidence_basis = 'Ambiguous: multiple player IDs have this exact name and displayed level.'
        for row in results:
            if row.confidence_basis:
                row.note += ' ' + row.confidence_basis
        level_matches = [row for row in results if row.level_match == 'match']
        if level_matches:
            omitted = len(results) - len(level_matches)
            if omitted:
                for row in level_matches:
                    row.note += f' {omitted} other candidate(s) ignored because their level does not exactly match screenshot level {screenshot_level}.'
            results = level_matches
        from profile_matcher import rank
        return rank(results, level_order, unresolved_same_name or 'limit' in search_note.lower()
                    or visible_prefix(name)[1])


def csv_safe(value):
    # Preserve literal player names in spreadsheets rather than interpreting formulas.
    return "'" + value if isinstance(value, str) and value.lstrip().startswith(('=', '+', '-', '@')) else value


def save_results(results: list[Result], screenshot: Path | None, output_dir: Path,
                 source: dict | None = None) -> tuple[Path, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = 'elo_' + datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    json_path, csv_path = output_dir / (stem + '.json'), output_dir / (stem + '.csv')
    rows = [asdict(result) for result in results]
    json_path.write_text(json.dumps({'screenshot': str(screenshot) if screenshot else None,
                                     'saved_at': utc_now(), 'results': rows, **({'source': source} if source else {})},
                                    ensure_ascii=False, indent=2), encoding='utf-8')
    with csv_path.open('w', encoding='utf-8-sig', newline='') as handle:
        writer = csv.DictWriter(handle, fieldnames=list(Result.__dataclass_fields__))
        writer.writeheader()
        writer.writerows({key: csv_safe(value) for key, value in row.items()} for row in rows)
    return json_path, csv_path


class Application:
    def __init__(self, root: tk.Tk, screenshot: Path, names: list[str], crops: list[Image.Image],
                 output_dir: Path, ocr_error: str = '', roster_players: dict | None = None, roster_log: str = '',
                 screenshot_levels: list[int | None] | None = None):
        self.root, self.screenshot, self.output_dir = root, screenshot, output_dir
        self.roster_players, self.roster_log = roster_players or {}, roster_log
        self.screenshot_levels = screenshot_levels or [None] * len(names)
        self.results: list[Result] = []
        self.images = []
        self.names = []
        self.enabled = []
        self.events: queue.Queue = queue.Queue()
        self.root.title('Broken Arrow — Enemy Elo')
        self.root.geometry('1050x730')
        self.root.minsize(850, 620)
        self.frame = ttk.Frame(root, padding=16)
        self.frame.pack(fill='both', expand=True)
        ttk.Label(self.frame, text='Review the five enemy names', font=('Segoe UI', 18, 'bold')).pack(anchor='w')
        ttk.Label(self.frame, text=str(screenshot), wraplength=990).pack(anchor='w', pady=(4, 8))
        review_hint = (f'{len(self.roster_players)}/5 names cross-checked against the matching local game roster; exact player IDs will be used.'
                       if self.roster_players else 'Verify every name against its image. Short Chinese names may need correction. Uncheck a player to skip.')
        ttk.Label(self.frame, text=ocr_error or review_hint,
                  wraplength=990, foreground='#a34b00' if ocr_error else '').pack(anchor='w', pady=(0, 8))
        rows = ttk.Frame(self.frame)
        rows.pack(fill='x')
        for index, (name, crop) in enumerate(zip(names, crops)):
            row = ttk.Frame(rows, padding=(0, 4))
            row.pack(fill='x')
            enabled = tk.BooleanVar(value=True)
            self.enabled.append(enabled)
            ttk.Checkbutton(row, text=str(index + 1), variable=enabled).pack(side='left')
            preview = crop.copy()
            preview.thumbnail((440, 86))
            picture = ImageTk.PhotoImage(preview)
            self.images.append(picture)
            ttk.Label(row, image=picture).pack(side='left', padx=8)
            value = tk.StringVar(value=name)
            self.names.append(value)
            ttk.Entry(row, textvariable=value, font=('Segoe UI', 12), width=28).pack(side='left', fill='x', expand=True)
        controls = ttk.Frame(self.frame)
        controls.pack(fill='x', pady=12)
        self.lookup_button = ttk.Button(controls, text='Look up enemy Elo', command=self.start_lookup)
        self.lookup_button.pack(side='left')
        ttk.Button(controls, text='Open screenshot', command=lambda: os.startfile(str(screenshot))).pack(side='left', padx=8)
        ttk.Button(controls, text='Close', command=root.destroy).pack(side='right')
        self.status = tk.StringVar(value='Ready. Only reviewed names are sent to the trackers; the image stays local.')
        ttk.Label(self.frame, textvariable=self.status, wraplength=990).pack(anchor='w')
        self.progress = ttk.Progressbar(self.frame, mode='indeterminate')
        self.progress.pack(fill='x', pady=6)
        self.result_frame = None
        root.after(100, self.poll)

    def start_lookup(self):
        queries = [(v.get().strip(), level) for v, selected, level in zip(self.names, self.enabled, self.screenshot_levels)
                   if selected.get()]
        names = [name for name, _ in queries]
        if not names or any(not value for value in names):
            messagebox.showerror('Review names', 'Enter a name for every selected player, or uncheck that row.')
            return
        queries = list(dict.fromkeys(queries))
        self.lookup_button.configure(state='disabled')
        self.progress.start()
        self.status.set('Searching players...')
        self.results = []

        def work():
            try:
                lookup = Lookup()
                for index, (name, level) in enumerate(queries, 1):
                    self.events.put(('status', f'Looking up {name} ({index}/{len(queries)})...'))
                    player = self.roster_players.get(normalized(name))
                    self.results.extend(lookup.lookup_id(name, str(player['id']), self.roster_log, level)
                                        if player else lookup.lookup(name, level))
                paths = save_results(self.results, self.screenshot, self.output_dir)
                self.events.put(('done', paths))
            except Exception as exc:
                self.events.put(('error', str(exc)))
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == 'status':
                    self.status.set(payload)
                else:
                    self.progress.stop()
                    self.lookup_button.configure(state='normal')
                    if kind == 'error':
                        self.status.set('Lookup could not finish: ' + payload)
                        messagebox.showerror('Lookup error', payload)
                    else:
                        self.status.set('Saved CSV and JSON in ' + str(self.output_dir))
                        self.show_results(payload)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def show_results(self, paths):
        window = tk.Toplevel(self.root)
        window.title('Possible enemy Elo — results')
        window.geometry('1250x600')
        frame = ttk.Frame(window, padding=12)
        frame.pack(fill='both', expand=True)
        ttk.Label(frame, text='Possible player matches with recorded history', font=('Segoe UI', 16, 'bold')).pack(anchor='w')
        ttk.Label(frame, text='Multiple rows are alternatives, not confirmed identities. Approximate names need extra care.').pack(anchor='w', pady=8)
        holder = ttk.Frame(frame)
        holder.pack(fill='both', expand=True)
        columns = ('query', 'match', 'elo', 'type', 'status', 'history', 'provider', 'timestamp')
        tree = ttk.Treeview(holder, columns=columns, show='headings', selectmode='browse')
        for column, title, width in zip(columns,
                ('Screenshot name', 'Matched name', 'Elo', 'Name match', 'Status', 'History', 'Source', 'Data timestamp'),
                (150, 150, 85, 100, 150, 190, 90, 200)):
            tree.heading(column, text=title)
            tree.column(column, width=width, minwidth=70)
        scrollbar = ttk.Scrollbar(holder, orient='vertical', command=tree.yview)
        horizontal = ttk.Scrollbar(holder, orient='horizontal', command=tree.xview)
        tree.configure(yscrollcommand=scrollbar.set, xscrollcommand=horizontal.set)
        tree.grid(row=0, column=0, sticky='nsew')
        scrollbar.grid(row=0, column=1, sticky='ns')
        horizontal.grid(row=1, column=0, sticky='ew')
        holder.rowconfigure(0, weight=1)
        holder.columnconfigure(0, weight=1)
        snapshot = list(self.results)
        for index, result in enumerate(snapshot):
            tree.insert('', 'end', iid=str(index), values=(result.queried_name, result.matched_name,
                f'{result.elo:.2f}' if result.elo is not None else '—', result.match_type,
                result.status.replace('_', ' '), result.history_evidence, result.provider, result.data_timestamp))
        details = tk.Text(frame, height=6, wrap='word', font=('Segoe UI', 10))
        details.pack(fill='x', pady=8)
        details.insert('1.0', 'Select a row for its player IDs, profile link and lookup notes.')
        details.configure(state='disabled')

        def selected(_event=None):
            ids = tree.selection()
            if not ids:
                return
            result = snapshot[int(ids[0])]
            details.configure(state='normal')
            details.delete('1.0', 'end')
            details.insert('1.0', f'Player ID: {result.player_id}    SteamID64: {result.steam_id}\n'
                           f'Level: {result.screenshot_level} → {result.tracker_level} ({result.level_match})\n'
                           f'Profile: {result.profile_url}\nRetrieved: {result.retrieved_at}\n{result.note}')
            details.configure(state='disabled')

        def open_profile(_event=None):
            ids = tree.selection()
            if ids and snapshot[int(ids[0])].profile_url:
                webbrowser.open(snapshot[int(ids[0])].profile_url)
        tree.bind('<<TreeviewSelect>>', selected)
        tree.bind('<Double-1>', open_profile)
        buttons = ttk.Frame(frame)
        buttons.pack(fill='x')
        ttk.Button(buttons, text='Open selected profile', command=open_profile).pack(side='left')
        ttk.Button(buttons, text='Open results folder', command=lambda: os.startfile(str(paths[0].parent))).pack(side='left', padx=8)
        ttk.Button(buttons, text='Close', command=window.destroy).pack(side='right')


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--screenshot', type=Path, help='Override the newest Steam screenshot')
    parser.add_argument('--steam-path', type=Path, help='Override the Steam installation directory')
    parser.add_argument('--tesseract', type=Path, help='Override the Tesseract executable')
    parser.add_argument('--output-dir', type=Path, default=ROOT / 'results')
    parser.add_argument('--names', nargs='+', help='Explicit reviewed names, for console lookup without OCR')
    parser.add_argument('--extract-only', action='store_true', help='Print OCR names without any network lookup')
    parser.add_argument('--auto', action='store_true', help='Process the screenshot and look up players without manual review')
    parser.add_argument('--ocr-language', default='auto', help='auto, or an installed Tesseract language code such as rus, ara, jpn')
    args = parser.parse_args()
    if hasattr(sys.stdout, 'reconfigure'):
        sys.stdout.reconfigure(encoding='utf-8')
    try:
        if args.names:
            lookup = Lookup()
            results = [result for name in args.names for result in lookup.lookup(name)]
            paths = save_results(results, args.screenshot, args.output_dir)
            print(json.dumps([asdict(result) for result in results], ensure_ascii=False, indent=2))
            print('Saved:', *paths)
            return 2 if any(r.status == 'lookup_failed' for r in results) else 0
        screenshot = args.screenshot.expanduser().resolve() if args.screenshot else latest_screenshot(steam_roots(args.steam_path))
        if not screenshot.is_file():
            raise ToolError('Screenshot does not exist: ' + str(screenshot))
        binary = tesseract_binary(args.tesseract)
        enhancement_dir = args.output_dir / 'enhanced' / screenshot.stem
        diagnostics = []
        ocr_names, crops = extract_names(screenshot, binary, enhancement_dir, args.ocr_language, diagnostics)
        alternatives = [[reading['text'] for reading in row] for row in diagnostics]
        levels = extract_levels(screenshot, binary, enhancement_dir)
        names, roster_players, roster_log = correlate_roster(ocr_names, screenshot,
                                                             game_log_dirs(steam_roots(args.steam_path)), alternatives)
        if args.extract_only:
            print(json.dumps({'screenshot': str(screenshot), 'ocr_names': ocr_names, 'names': names,
                              'levels': levels, 'alternatives': alternatives,
                              'roster_log': roster_log, 'roster_players': roster_players}, ensure_ascii=False, indent=2))
            return 0
        if args.auto:
            lookup = Lookup()
            results = []
            for name, level, aliases in zip(names, levels, alternatives):
                player = roster_players.get(normalized(name))
                if player:
                    rows = lookup.lookup_id(name, str(player['id']), roster_log, level)
                elif name:
                    rows = lookup.lookup(name, level, aliases)
                    for row in rows:
                        row.note = 'OCR-only name; no local roster confirmation. ' + row.note
                else:
                    rows = [Result('', status='name_unreadable', note='OCR could not read this enemy name.')]
                results.extend(rows)
            paths = save_results(results, screenshot, args.output_dir)
            print(json.dumps([asdict(row) for row in results], ensure_ascii=False, indent=2))
            print('Saved:', *paths)
            return 2 if any(row.status in ('lookup_failed', 'name_unreadable') for row in results) else 0
        root = tk.Tk()
        Application(root, screenshot, names, crops, args.output_dir,
                    roster_players=roster_players, roster_log=roster_log, screenshot_levels=levels)
        root.mainloop()
        return 0
    except (ToolError, OSError, subprocess.SubprocessError, Image.DecompressionBombError) as exc:
        if args.extract_only or args.names or args.auto:
            print('Error: ' + str(exc), file=sys.stderr)
        else:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror('Broken Arrow Match Intel', str(exc))
            root.destroy()
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
