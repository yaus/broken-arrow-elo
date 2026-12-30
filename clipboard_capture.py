"""Read clipboard images only; never clear or write the Windows clipboard."""
from dataclasses import dataclass
from datetime import datetime
import hashlib
from pathlib import Path

from PIL import Image, ImageGrab


@dataclass
class ClipboardCapture:
    image: Image.Image
    digest: str
    captured_at: datetime


def read_clipboard_image(previous_digest: str = '') -> ClipboardCapture | None:
    image = ImageGrab.grabclipboard()
    # Pillow can return a file list. Do not inspect paths or read clipboard text.
    if not isinstance(image, Image.Image):
        return None
    if image.width < 64 or image.height < 64 or image.width * image.height > 40_000_000:
        return None
    capture = capture_image(image)
    return None if capture.digest == previous_digest else capture


def capture_image(image: Image.Image, captured_at: datetime | None = None) -> ClipboardCapture:
    image = image.convert('RGB')
    digest = hashlib.sha256(str(image.size).encode('ascii') + image.tobytes()).hexdigest()
    return ClipboardCapture(image, digest, captured_at or datetime.now())


def save_capture(capture: ClipboardCapture, folder: Path) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    filename = capture.captured_at.strftime('%Y%m%d%H%M%S') + '_clipboard_' + capture.digest[:12] + '.png'
    target = folder / filename
    capture.image.save(target, format='PNG')
    return target
