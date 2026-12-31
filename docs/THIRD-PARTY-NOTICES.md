# Third-party software

This distribution contains Python, Tcl/Tk, Pillow, the PyInstaller runtime, and the University of Mannheim Windows build of Tesseract OCR with its bundled native libraries. OCR models are from the official Tesseract repositories. Source locations and license references:

- YamlDotNet 18.1.2 — MIT license in `licenses/YamlDotNet.txt`. https://github.com/aaubry/YamlDotNet
- Python: https://www.python.org/ — Python Software Foundation License; bundled license in `licenses`.
- Tcl/Tk: https://www.tcl.tk/ — BSD-style Tcl/Tk license; bundled runtime licensing files.
- Pillow: https://github.com/python-pillow/Pillow — MIT-CMU license; bundled license in `licenses`.
- PyInstaller: https://github.com/pyinstaller/pyinstaller — GPLv2 with bootloader exception, permitting distribution of the generated application under its own license; bundled license in `licenses`.
- Tesseract: https://github.com/tesseract-ocr/tesseract — Apache 2.0.
- Windows OCR build: https://github.com/UB-Mannheim/tesseract/releases/tag/v5.4.0.20240606 — bundled binaries are copied unchanged from this release.
- English model: https://github.com/tesseract-ocr/tessdata_fast — Apache 2.0.
- Chinese model: https://github.com/tesseract-ocr/tessdata_best — Apache 2.0.
- Player-card refinement models (English, simplified/traditional Chinese, Russian): https://github.com/tesseract-ocr/tessdata_best — Apache 2.0; source URLs and local hashes are recorded in `tools/tesseract/tessdata_best/models.json`.
- Full language and script model catalog: https://github.com/tesseract-ocr/tessdata_fast — Apache 2.0. The model catalog in `tools/tesseract/tessdata/languages.json` records the upstream commit and local file hashes. Existing English/Chinese/orientation models are retained when installing the complete catalog.
- Leptonica: https://github.com/DanBloomberg/leptonica — BSD-style license.
- Other native OCR dependencies: original upstream licensing applies; see https://github.com/UB-Mannheim/tesseract for the build and dependency sources.

Public player data is retrieved from BArmory and BATrace. This app is an independent community utility and is not affiliated with these providers or the game publisher.

## Service terms and privacy

Steam is a trademark of Valve Corporation. This build reads local screenshot folders and opens selected Steam Community profiles in the browser. It does not ship a Steam API key or call Steam Web APIs. See Valve’s [Steam Web API Terms of Use](https://steamcommunity.com/dev/apiterms), [Steam Subscriber Agreement](https://store.steampowered.com/subscriber_agreement/) and [Privacy Policy](https://store.steampowered.com/privacy_agreement/).

The [Broken Arrow EULA](https://store.steampowered.com/eula/1604270_eula_0) and [Slitherine terms](https://www.slitherine.com/terms-of-use) cover different services. No dedicated public API license has been verified for api.brokenarrowgame.tech or s3.brokenarrowgame.tech. These services may receive verified Steam IDs or match IDs even if optional community lookups are disabled.

Optional community services include [BATrace](https://dash.batrace.top/), [BArmory](https://www.barmory.net/), [BattleGroup](https://battlegroup.website/en/) and the [Born2Battle](https://born2battle.net/en/) browser link. No public API license was verified for these providers. Consult their current terms before use. This independent application grants no license to provider data and claims no affiliation or endorsement.
