# Broken Arrow Match Intel — C# WPF edition

Open `BrokenArrowElo.exe` in this folder, or the **Broken Arrow Match Intel** desktop shortcut. Keep the folder together. The .NET 10 desktop runtime, local OCR worker and full Tesseract language catalog are bundled. No runtime installer is needed. This is a native C# WPF interface using the existing, tested Python engine for OCR, log correlation and public tracker APIs.

The older Tk interface is available from source in src/engine/windows_app.py.

## Appearance in 3.1.0

Press **Ctrl+T** or click the color swatches in the title bar. Choose a scheme to see it immediately while keeping your selected player. Press **Esc** to close the picker. **Settings → Color scheme** shows larger previews. The app remembers your choice and applies it to the dashboard, editor, tooltips and image previews. The colors in the original screenshot and its analysis boxes stay unchanged.

| Scheme | Appearance |
| --- | --- |
| Cyber | Navy and cyan, the original default |
| Aurora | Forest green and mint |
| Ember | Warm copper on plum |
| Graphite | Linear-inspired charcoal and lilac |
| Harbor | Steam-inspired navy and sky blue |
| Iris | Discord-inspired slate and periwinkle |
| Pulse | Spotify-inspired black and green |
| Blackout | High-contrast black, white and yellow |
| Daylight | GitHub-inspired light gray and blue |
| Paper | Notion-inspired warm white and ink |
| Orchid | Slack-inspired light plum and violet |
| Tide | Sea glass and deep teal |

## Use

- **Match** opens the dashboard. Start from **Game log**, **Match image** or **Latest Steam**. A game log lets the app compare both teams. The header shows coverage, average Elo and the difference between the teams.
- **Lobby screenshot** opens a saved image. Drag a box around one column of one to five names, excluding level numbers and icons. Choose **Scan lobby names**. On **Review**, correct spellings and add levels if known. Choose **Look up players**. Blank slots are skipped. An ambiguous result may need a level or clearer spelling.
- **Clipboard** or **Ctrl+V** previews a copied image. Use **Use whole image** to undo an automatic crop. Choose **Scan lobby names** for a lobby strip or **Process match image** for the match view. **Discard** or closing the preview leaves the image unprocessed. The app keeps the original clipboard intact.
- **Review** lets you check each crop, edit names and levels, and deselect rows. On **Match**, double-click the player name or OCR level and press **Enter** to update that player. **Esc** cancels the edit.
- **Settings** contains the theme gallery, automatic capture and lookup switches, recognition language, version history and results folder. The menu button toggles the navigation labels.

Use **Settings → Offline mode** to block API requests and web links. **Privacy and API activity** shows per-provider session counts, active permissions and local deletion controls. Clearing the profile cache preserves exports and stops legacy ID import. Deleting the local history stops recording and removes all accounts’ matches, notes and stars.

Online lookup is manual by default. Loading a game log or screenshot prepares names for review. Choose **Look up players** or **Refresh** to request statistics. Pressing Enter after changing a player name or level requests an update for that player.

Automatic lookup requires explicit consent. It remains enabled until switched off, including across restarts. It can run after loading a roster, reading a match image or detecting the end of a match. Community providers, group checks, local recording, each monitoring source, the overlay and showing the overlay outside the game have separate warnings. Upgrading from versions before 3.3.2 resets these choices once. Existing history is preserved.

Automatic loading skips sources older than five minutes. The manual game-log and Steam buttons can load older matches. The app checks the local game log every three seconds when enabled. Partial or ambiguous rosters may have missing figures. Levels are capped at 100. Unicode names are supported, but OCR can confuse similar glyphs. Always check uncertain readings before lookup.

## Data and processes

Preferences are saved separately in `%LOCALAPPDATA%/BrokenArrowElo/wpf-settings.json`, initially imported from the older app's settings if available. Both versions use the same captures and results directories. The local worker is `Engine/BrokenArrowEngine.exe`, communicating only through its parent's stdin/stdout JSON lines. It reads ordinary game logs and screenshots and queries existing public trackers. It does not read game memory, inject code, hook the game or automate gameplay. Closing the UI stops only its own worker.

## Build

Install the official .NET 10 SDK privately into `tools/dotnet` using Microsoft's `dotnet-install.ps1 -Channel 10.0 -InstallDir <project>/tools/dotnet -NoPath`. The SDK is build-only and is not included in the distributable. Then run:

```powershell
.venv/Scripts/python.exe scripts/build_wpf.py
```

Close the WPF app before rebuilding. Output is `dist/BrokenArrowEloWpf`. The old application is not replaced. Project-local `src/desktop/NuGet.Config` uses the official NuGet feed for Microsoft runtime packages; no third-party UI framework is used.

## Read the dashboard

**Team A** corresponds to Alpha and **Team B** to Bravo. The team badges include letters as well as colors. **Your team** follows the identified local player. The game-log view shows both teams. A lobby crop shows only the reviewed names.

**Win rate** is the individual player’s overall ranked win percentage when verified counts are available. For a map identified in the log, the dashboard shows [BattleGroup side statistics](https://battlegroup.website/cgi-bin/api.py/meta/map-sides) for Alpha, Bravo and neutral outcomes. The provider does not state a time range. The app caches this public dataset in memory for 12 hours. A dash indicates missing data. Hover over a row for its source and counts.

**Left** is the percentage of ranked games the player left. Rates strictly above 5% mark the name with a warning triangle and red text. The threshold uses the original counts before rounding. Team deserter rates divide total leaves by total games for unique, identified players with valid counts. Coverage is shown out of five. These historical figures describe previous games.

**Profile Elo**, **Match Elo** and **Saved Elo** distinguish current, historical and cached results. Hover over a badge or Elo figure for details. Saved or historical figures are excluded from a current profile average. The app can retain a previous rating during a failed refresh. Source changes clear the previous roster. Missing provider data stays unknown.


## Rating sources

The game log identifies players by game ID. Where a Steam identity is available, the app checks the game and Steam IDs before using BattleGroup profile data. The app can also use BATrace name and ID searches, and previously verified local ID pairs. The personal statistics lookup can supply ranked results for verified identities. A provider may omit leave counts or the time of its last update. The details popup identifies the data source.

When a live profile is unavailable, the app can look through up to 30 recent BATrace match records for a usable ranked rating. This match count is independent of the map statistic. The app does not substitute an individual player's overall win rate for the map rate. Provider errors and unavailable fields are shown separately.

## Verify

```powershell
.venv/Scripts/python.exe -m unittest -q test_parallel_lookup.py test_freshness.py test_engine_bridge.py test_roster_watch.py test_lookup.py test_src/engine/windows_app.py test_multilingual_ocr.py
dist/BrokenArrowEloWpf/BrokenArrowElo.exe --self-test results/wpf/design-test.json
dist/BrokenArrowEloWpf/BrokenArrowElo.exe --self-test results/wpf/live/live-test.json --live
dist/BrokenArrowEloWpf/BrokenArrowElo.exe --self-test results/wpf/image/image-test.json --image <screenshot-path>
```

The offline self-test renders the WPF windows to PNGs and checks the theme picker, foreground contrast, selection retention, preview crop, compact layouts and saved setting format. It uses fixture ratings and leaves the desktop, clipboard and saved preferences untouched. Use `--live` for actual public Elo lookups.

## Automatic deck detection in 3.1.12

When a log records a deck immediately before battle loading, the app uses a US_ or RU_ prefix as a hint for your faction. The selector shows **From deck**. Hover to see the deck name. Deck names are editable, so check the suggestion. Default decks, missing entries and unknown prefixes stay blank. The opponent is never inferred from your choice. Manual changes, including clearing the field, survive refreshes of that match. Turn this feature off under **Settings → Automatic updates**.

## Faction estimates in 3.1.11

Select USA or RUS on each team card. Leave mixed or unknown teams blank. The selectors reset on a new match. For opposing factions, the center card uses [BattleGroup faction rates](https://battlegroup.website/cgi-bin/api.py/meta/elo-winrate) from the bracket containing the midpoint of both team averages. Hover over the center label to inspect the rates and Elo adjustment. The displayed Elo gap remains unchanged.

The model adds half the difference between the factions’ base-10 log odds multiplied by 400 to the Elo advantage. This heuristic uses aggregate faction rates, which may reflect differences in player selection and opponents. It has not been calibrated against match outcomes. Mirror matches and missing faction data use Elo alone.

## Estimated win chance in 3.1.9

The center Elo gap card shows both Elo-only estimates (enemy on the left, your team on the right) when both teams have five comparable ratings and the dashboard can display an Elo gap. For a team with average Elo advantage D the estimate is `100 / (1 + 10^(-D/400))` percent. This assumes two outcomes without draws. It has not been calibrated against Broken Arrow results. Map statistics, historical player win rates and queue scores are separate.

## Current-match queue estimates in 3.1.6

Turn on **Settings → Automatic updates → Estimate who queued together this match** to check both rosters during a game-log lookup. Upgrading to 3.3.8 resets this permission because both teams’ IDs are now included. This is off by default. **Played together** also runs the check on demand. Results are reused for the same match and roster. Chain-link icons between neighboring avatars identify possible groups. A trio has two links, and a group of four has three. Group members appear next to each other on the dashboard. Review retains the original game-log order.

The app uses earlier game IDs only. Each member must have played on the same side in the same most recent available game within 90 minutes before this roster, with at least three shared games in total. For each member a two-state Markov model counts how often a shared game is followed by another shared game. The score is 100 times the lowest member estimate, using (repeat transitions + 1) / (opportunities + 2). A group needs a score of 60 or more, two repeat transitions per player and direct links between all members. These are heuristic thresholds. The score cannot establish party membership. Incomplete history can hide likely groups.

## Played together in 3.1.5

Load **Game log** and choose **Played together**. The app checks up to 30 public BATrace reports per player from both teams using the original game IDs. It excludes the current match, later games, incomplete 5v5 rosters and conflicting reports. Each match counts once. Shared lineups list the exact subset of three or more current players on one side. Pair totals include larger lineups. Hover over a row for the player IDs and same-side match IDs. Missing history limits coverage. A shared side cannot verify a party.

## Interface language in 3.1.8

Choose **Settings → Interface language** to switch immediately between English, Deutsch, Español, Français, Русский, 日本語, 한국어, 繁體中文 and 简体中文. Windows (Auto) follows the Windows display language and uses English for unsupported languages. Windows regional settings control number and date formatting. **Text recognition** controls OCR separately. Provider messages, some details and release notes remain in English.

## Profile matching in 3.1.2

Local nearest-neighbor ranking gives common OCR substitutions a smaller penalty. A clear, close match with recorded history and matching level can appear as an AI suggestion. Verify the name before relying on its stats. Suggestions do not count toward team Elo.

## Adaptive icon in 3.1.2

Run `python scripts/generate_icons.py` to rebuild the artwork or add `--check` to verify it. Disable **Match icon to theme** in Settings to keep the universal icon.

Press **Ctrl+T** to see the 12 themed icons. The app header, running windows and screenshot previews follow the selected scheme. Windows gets a multi-resolution ICO with 15 sizes from 16 to 256 pixels. The executable uses Cyber as its embedded fallback.

The existing **Broken Arrow Match Intel** desktop shortcut updates when it points to this installation and uses the standard companion icon. Renamed shortcuts, custom icons and other installations stay untouched. Windows may cache a separate icon for a pinned shortcut. The individual ICO files and a [size comparison](../assets/companion-v4/all-schemes.png) are in `assets/companion-v4`.

The vector drawing is defined in `src/desktop/CompanionIcon.cs` with colors from `src/desktop/ColorScheme.cs`. The offline WPF self-test exports fresh icons and a comparison sheet next to its report under `icons/`. It checks the size list, transparent corners and three separate chart bars without modifying the desktop shortcut.

## Automatic sources and concurrent lookup

Automatic startup and watchers accept only timestamps within five minutes of now. The event time on the roster is checked every scan, even when the log file is still being updated. Steam screenshots are checked against both the capture time in the filename (when present) and the file modification time. Missing timestamps or timestamps more than five minutes in the future are also skipped. Automatic image requests recheck age before OCR; queued work retains whether it was automatic. Exactly five minutes is allowed. Already displayed results are not removed just because time passes.

Manual **Match image**, **Latest Steam**, **Refresh**, and explicitly approved clipboard captures can still load older sources. The clipboard already present when the application starts is not automatically previewed; **Ctrl+V** or **Clipboard** still opens it. This avoids treating an undated old clipboard bitmap as a new capture.

Up to three player lookups run concurrently, with one tracker session/header set per worker. Existing retry, timeout, history and rate-limit handling remain in use. Results stream into **Match** as each player completes, while source ordering and selection are retained. An individual failure does not discard other players. The average shows current confirmed IDs available so far, with coverage out of five. Exports are saved once the complete lookup finishes.

## Custom YAML themes

Start from a light, dark or high-contrast theme in **Settings**. Choose **Customize theme** to edit a copy. The editor keeps the original theme active outside the sample dashboard. Select a role, then use the spectrum, hue strip, RGB sliders or six-digit hex box. **Reset color** restores the starting color or returns a newly overridden role to its generated value. **Save and apply** creates a new YAML file and updates both pickers immediately. Cancel discards the draft.

The four seed colors generate the remaining palette. Optional hex fields override individual roles.

| Area | Optional keys |
| --- | --- |
| Text | `Ink`, `Muted`, `OnAccent` |
| Teams and status | `Alpha`, `Bravo`, `Positive`, `Danger` |
| Surfaces | `Sidebar`, `Field`, `Header`, `Stripe`, `SelectedFill`, `Hover`, `ControlFill` |
| Borders and controls | `Edge`, `ControlStroke`, `Track` |
| Icons | `IconPlate`, `IconRim`, `IconWing`, `IconBars` |

Open **Settings → Open YAML folder** or browse to `%LOCALAPPDATA%\BrokenArrowElo\Themes`. Save one UTF-8 file per theme with a `.yaml` or `.yml` extension. Copy the Moonrise example and choose a unique name. Restart the app, then use Ctrl+T.

```yaml
name: Moonrise
caption: Midnight gold
mode: dark
base: "#101225"
panel: "#1C2138"
accent: "#FFDA87"
secondary: "#92DAFF"
```

Use light or dark mode. The example fields except caption are required. Optional `highContrast: true` uses stronger borders and light text for dark palettes. Names can have up to 24 characters and captions up to 36. Quote each six-digit hex color. Files over 16 KiB, duplicate names, unknown keys and color combinations below 4.5 to 1 for checked text pairs are skipped. Settings lists errors by filename. The app generates icons in the icons subfolder.
