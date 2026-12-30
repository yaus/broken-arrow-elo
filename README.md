# Broken Arrow Elo

A Windows companion for comparing Broken Arrow teams from game logs and screenshots. The WPF dashboard displays five players per side, each rating’s source, and how many players contributed to the averages.

[![Windows CI and build](https://github.com/yaus/broken-arrow-elo/actions/workflows/windows.yml/badge.svg)](https://github.com/yaus/broken-arrow-elo/actions/workflows/windows.yml)

## Download a Windows build

Open [Windows CI and build](https://github.com/yaus/broken-arrow-elo/actions/workflows/windows.yml), select a successful main-branch run, and download the Windows x64 artifact while signed in. Extract the entire ZIP and launch BrokenArrowElo.exe. Artifacts expire after 14 days.

CI compiles the desktop app, tests the Python engine, regenerates icons and runs the packaged app’s self-test on Windows. Pull requests use baseline OCR models. Pushes to main, version tags and manual runs produce the full portable build.

## Using the dashboard

- **Game log** loads a complete roster using game IDs. The last deck name before loading can suggest your faction. Check the suggestion before using it.
- **Lobby screenshot** lets you select player names and review OCR results before searching. Clipboard images require approval before processing.
- **Elo gap** compares two full teams with compatible ratings. Select both factions to include a community statistics adjustment.
- **Played together** compares earlier matches. Chain links mark opponents who may have queued together. Scores are heuristics and cannot establish party membership.
- **Settings** includes nine interface languages, independent OCR language selection, automatic checks and color schemes.

## Build on Windows x64

This repository contains source code. Install Python 3.14 with Tcl/Tk and the [.NET 10 SDK](https://dotnet.microsoft.com/download/dotnet/10.0). Make sure `dotnet` is on PATH. Run the following from the project root in PowerShell.

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller==6.22.3
.\.venv\Scripts\python.exe scripts/setup_ocr.py
.\.venv\Scripts\python.exe scripts/build_wpf.py
.\Start-BrokenArrowElo-WPF.cmd
```

OCR setup downloads Tesseract, 7-Zip and the language models into `tools`. Allow time and disk space for the full language catalog. The output is `dist/BrokenArrowEloWpf`. Keep the folder together.

## Repository layout

| Folder | Contents |
| --- | --- |
| src/desktop | C# WPF application, themes, translations and UI checks |
| src/engine | Python worker, OCR, log reader and tracker clients |
| tests | Python regression tests and synthetic fixtures |
| scripts | Windows packaging, OCR setup and the icon generator |
| assets | Generated theme icons and previews |
| docs | Dashboard guide and third-party notices |
| licenses | Third-party license texts |
| .github/workflows | Automated Windows build and tests |

Run commands from the repository root. Generated dependencies, build output and local results stay outside version control.

## Tests

After OCR setup, run the following commands.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -q
.\.venv\Scripts\python.exe scripts/generate_icons.py --check
.\dist\BrokenArrowEloWpf\BrokenArrowElo.exe --self-test results/wpf/check.json
```

## Data and privacy

Screen recognition runs locally. Depending on the lookup, player names, game IDs, Steam IDs or match IDs are sent to third-party services including BATrace, BArmory, BattleGroup and Broken Arrow statistics endpoints. Provider availability and coverage can change. No personal Steam Web API key is needed.

Local settings, screenshots and results can contain player information. Keep `%LOCALAPPDATA%/BrokenArrowElo` and game logs private. Review screenshots and reports before sharing them in an issue.

See the [dashboard guide](docs/README-WPF.md) for the calculations, controls and limitations, and [third-party notices](docs/THIRD-PARTY-NOTICES.md) for dependency information.

This is an independent community project with no official affiliation to Broken Arrow or the listed services.
