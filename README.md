# Broken Arrow Match Intel

A Windows companion for comparing Broken Arrow teams from game logs and screenshots. The WPF dashboard displays five players per side, each rating’s source, and how many players contributed to the averages.

[![Windows CI and build](https://github.com/yaus/broken-arrow-match-intel/actions/workflows/windows.yml/badge.svg)](https://github.com/yaus/broken-arrow-match-intel/actions/workflows/windows.yml)

## Windows downloads

Download the **Match Intel** ZIP from [Releases](https://github.com/yaus/broken-arrow-match-intel/releases/latest) and extract it to a new folder. Game logs and manual player entry work without OCR. For screenshots and clipboard recognition, close the app and extract **BrokenArrow-OCR-win-x64.zip** into that same folder. Merge the Engine folders. Check that `Engine/tools/tesseract/tesseract.exe` exists beside the other engine files, then restart the app. Recognition runs locally. The pack is also linked under **Settings → Text recognition** when OCR is unavailable.

## Played together

Load a complete game-log roster and choose **Played together**. Both teams use only the current local log, even when community APIs are enabled. An identical five-player lineup in the immediately preceding completed game within 90 minutes is linked without a queue score. Likely cancellations do not count. Shared games cannot confirm a party.

## Privacy and API activity

In **Settings**, enable **Offline mode** to block all app API requests and web links. It also turns off automatic lookup, community APIs and automatic group checks. Returning online leaves those permissions off. Local OCR, logs, saved history and previously verified ratings remain available. Wait for a lookup to finish or stop it before switching modes.

**Privacy and API activity** shows request, failure and cache-hit counts for the current session by provider. The Windows app limits requests to one start per second per provider and respects longer rate-limit cooldowns. It reuses eligible responses in memory for up to 15 minutes. Completed match reports are fetched separately. Saved Elo used during outages or offline is labelled separately and may be up to 24 hours old.

- Review active permissions and revoke them individually. Confirmation dialogs follow the interface language.
- **Clear profile cache** removes cached API responses and verified ID links, and prevents old exports from restoring them.
- **Delete local history** stops recording and removes matches, notes and stars for all local accounts.
- Both actions preserve original game logs, screenshots and exported result files. Manage these separately when sharing or removing personal information.

## Download a Windows build

Download the Windows x64 ZIP from the [latest release](https://github.com/yaus/broken-arrow-match-intel/releases/latest). Extract the entire folder and launch **BrokenArrowElo.exe**.

CI compiles the desktop app, tests the Python engine, regenerates icons and runs the packaged app’s self-test on Windows. Pull requests use baseline OCR models. Pushes to main, version tags and manual runs produce separate app and OCR downloads.

## Using the dashboard

- **Game log** loads a complete roster using game IDs. The last deck name before loading can suggest your faction. Check the suggestion before using it.
- **Lobby screenshot** lets you select player names and review OCR results before searching. Clipboard images require approval before processing.
- **Elo gap** compares two full teams with compatible ratings. Select both factions to include a community statistics adjustment.
- **Played together** compares earlier matches. Chain links mark players on either team who may have queued together. Repeated lineups cannot establish party membership.
- **Online lookup** is manual by default. Use **Look up players**, **Refresh**, or press Enter after editing a player. Enabling automatic lookup authorizes background requests for new rosters, match endings and OCR results until switched off. Enabling community APIs separately allows those providers to receive lookup data.
- **Settings** includes nine interface languages, independent OCR language selection, opt-in monitoring and color schemes.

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

The Windows app processes screenshots locally. **Third-party APIs are off by default.** In this mode the app can still send a match ID to the Broken Arrow report server and verified Steam IDs to the game statistics server. Completed reports may provide Elo and known identities may return ranked wins and leaves.

Choose **Limited stats** on the status bar to open Settings. Enabling **Allow third-party APIs** shares names and identifiers with BATrace and BattleGroup for player searches, live ratings, map and faction statistics. Refresh the roster after switching. Disabling clears displayed community results and leaves previous exports on disk.

## Local player history

Press **Ctrl+H** or choose **Player history**. Enable **Save game log rosters locally** to record complete game-log rosters by match ID and local account in `%LOCALAPPDATA%\BrokenArrowElo\history.sqlite3`. Switch off **Save game log rosters locally** to stop automatic recording. Existing entries remain. **Import older logs** scans local Steam game logs on demand without requesting remote statistics.

Search by game ID, observed name, alias or a previously verified Steam ID. A game ID alone cannot identify a Steam account. Select a player to see their shared matches, then select a match to inspect its roster. Save a private note or watchlist star. On the next two-team lookup, ★ marks watched players and ↺ counts earlier completed encounters. Unconfirmed endings and likely cancellations are excluded from completed counts. The Elo graph uses up to 30 verified post-match ratings saved during lookups. Importing a log alone does not supply Elo.

Use **API terms and privacy** in History or Settings for Valve, game publisher and community provider references. [Service notices](docs/THIRD-PARTY-NOTICES.md#service-terms-and-privacy) ship with the Windows app. Local history and notes are unencrypted. Keep them private.

## Match overlay

Use the simulation beside the overlay controls in **Settings** to test each layout, theme, width, scale, text size and opacity. Fictional players are shown locally even when the live overlay is off. The preview scales to fit and reports the full overlay dimensions in Windows logical units. Enable **Show match overlay** in Settings. It starts off and stays inside the active Broken Arrow window by default. Turn off **Only while Broken Arrow is active** to preview on the desktop. Try borderless or windowed mode if exclusive fullscreen hides it.

| Shortcut | Action |
| --- | --- |
| Ctrl+Shift+O | Show or hide the panel |
| Ctrl+Shift+L | Unlock for editing or lock to pass clicks through |
| Ctrl+Shift+M | Cycle minimal, team summary, roster and detailed stats |

Use **Text size** (85–145%) to change the lettering while keeping the same width. Rows can wrap and increase the height. **Overall size** (90–160%) scales the entire panel. Adjust the background independently from transparent to solid. When unlocked, drag the header to move, the bottom right corner to scale or the right edge to change width.

The large numbers show average Elo. The adjacent percentages and bar estimate each side’s win probability. WR pools ranked games across identified players with available history. Detailed stats include level, Elo, ranked win rate and deserter rate. Red marks leave rates above the threshold in Settings (default 5%). OCR identifies a screenshot level when profile data is unavailable.

Starting another copy of v3.2.0 in the same Windows user session brings the existing window forward. Close earlier versions before upgrading. Automated self-tests run separately.

## Custom colors

**Settings → Background image** adds a local PNG, JPEG or BMP behind the main window. Adjust opacity up to 65% or enable **Fit entire image** to avoid cropping. The app remembers the original path across themes and restarts. It neither embeds the picture in YAML nor sends it to a statistics provider. **Remove** clears the path and leaves your file intact. Files must be at most 40 MB and 40 megapixels.

Select a starting palette under **Settings → Color scheme**, then choose **Customize theme**. Pick a color on the spectrum, adjust RGB sliders or enter a hex value. **Save and apply** adds a named copy to Settings and **Ctrl+T** immediately. **Open YAML folder** shows the portable files. The [theme guide](docs/README-WPF.md#custom-yaml-themes) explains validation and supported fields.

Local settings, screenshots and results can contain player information. Keep `%LOCALAPPDATA%/BrokenArrowElo` and game logs private. Review screenshots and reports before sharing them in an issue.

See the [dashboard guide](docs/README-WPF.md) for the calculations, controls and limitations, and [third-party notices](docs/THIRD-PARTY-NOTICES.md) for dependency information.

This is an independent community project with no official affiliation to Broken Arrow or the listed services.
