"""Freshness checks for automatic source loading, using capture/event time."""
from datetime import datetime
from pathlib import Path
import re
import time


MAX_AGE_SECONDS = 5 * 60
STALE_NOTICE = 'Source timestamp is outside the 5-minute window. Waiting for a new match or screenshot; manual loading is available.'


def event_timestamp(text: str) -> float | None:
    try:
        # Game log entries and Steam filename timestamps use Windows local time.
        # Explicit timezone offsets, when present, are honored by timestamp().
        return datetime.fromisoformat(text).timestamp()
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def is_recent(timestamp: float | None, now: float | None = None) -> bool:
    if timestamp is None:
        return False
    age = (time.time() if now is None else now) - timestamp
    # Reject badly future-dated sources as well as stale ones.
    return -MAX_AGE_SECONDS <= age <= MAX_AGE_SECONDS


def screenshot_timestamp(path: Path) -> float | None:
    try:
        modified = path.stat().st_mtime
        match = re.match(r'^(\d{14})(?:_|\.)', path.name)
        if match:
            stamp = datetime.strptime(match[1], '%Y%m%d%H%M%S')
            # Disambiguate the repeated local hour at a DST change using file time.
            return min((stamp.replace(fold=fold).timestamp() for fold in (0, 1)), key=lambda value: abs(value - modified))
        return modified
    except (ValueError, OSError, OverflowError):
        return None


def screenshot_is_recent(path: Path, now: float | None = None) -> bool:
    try:
        return is_recent(screenshot_timestamp(path), now) and is_recent(path.stat().st_mtime, now)
    except OSError:
        return False
