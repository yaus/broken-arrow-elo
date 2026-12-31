# Match Intel 3.3.5 network review

Reviewed December 31, 2026. This inventory covers the shipped desktop app and engine. It excludes build tools. No provider approval is implied.

| Destination | What leaves the PC | Permission assessment |
| --- | --- | --- |
| api.brokenarrowgame.tech/statistic/personal/ | Known Steam ID for ranked wins and leaves | Public client license unverified |
| s3.brokenarrowgame.tech/fights/ | Known match ID for a completed report | Public client license unverified |
| BATrace bot, dash and app hosts | Search terms or IDs for player search and up to 30 matches per history request | [BATrace](https://pte.batrace.top/) claims STB authorization for its site. No downstream license verified. Its [changelog](https://bot.batrace.top/credits) mentions caching and batch retrieval. Coverage is unknown. |
| [BattleGroup](https://battlegroup.website/en/) | Steam ID for player search, aggregate requests for map sides and Elo win rates | Public client license unverified |
| [Born2Battle](https://born2battle.net/en/opd/soglasie/) | Browser navigation on click, optionally with game ID | Section 2.3.1 restricts automated access. Keep browser-only and avoid automated extraction. |
| [Steam](https://steamcommunity.com/dev/apiterms) | Browser navigation on click with Steam ID | Local screenshots require no Web API request. No Web API key used. |

Community lookups default off. The two game-hosted requests can still run unless Offline mode is enabled. Offline mode also blocks browser links. Activity counters include provider names and counts only. BArmory has no active requests. Older results may supply local ID mappings. Keep names, IDs and match history private and review retention before sharing exports.

## Before public distribution

Seek written confirmation for automated requests, rate limits, local caching, redisplay and live opponent overlays from the relevant operators. Keep unapproved integrations offline pending clarification. Do not work around access controls. Prefer post-match review until the publisher clarifies live competitive use.

The [game EULA](https://store.steampowered.com/eula/1604270_eula_0) sections 14 and 15, [publisher terms](https://www.slitherine.com/terms-of-use) and [Steam agreement](https://store.steampowered.com/subscriber_agreement/) section 4 address cheating, interference or unauthorized use. They do not establish permission for these integrations. [US copyright fair use](https://www.copyright.gov/fair-use/) is case-specific and does not grant API access or settle privacy and competition rules.
