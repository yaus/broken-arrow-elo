"""Split a fresh portable build into two archives with independent manifests."""
import json
from pathlib import Path


def split(dist):
    app = dist / "BrokenArrowEloWpf"
    pack = dist / "BrokenArrowOCR"
    manifest = app / "SHA256.json"
    hashes = json.loads(manifest.read_text(encoding="utf-8"))
    folder = "Engine/tools/tesseract"
    ocr = {k: v for k, v in hashes.items() if k.startswith(folder + "/")}
    if not {folder + "/tesseract.exe", folder + "/tessdata/eng.traineddata"} <= ocr.keys():
        raise ValueError("Build is missing required OCR files")
    pack.mkdir()
    target = pack / folder
    target.parent.mkdir(parents=True)
    (app / folder).rename(target)
    (pack / "OCR-SHA256.json").write_text(json.dumps(ocr, indent=2), encoding="utf-8")
    manifest.write_text(json.dumps({k: v for k, v in hashes.items() if k not in ocr}, indent=2), encoding="utf-8")


if __name__ == "__main__":
    split(Path(__file__).resolve().parents[1] / "dist")
