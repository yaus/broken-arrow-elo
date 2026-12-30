"""Current-map results within the latest 30 prior ranked matches."""
import math
import re

# Names/IDs checked against BATrace /api/analysis/player mapPerformance.
MAPS = {3: 'Baltiisk', 4: 'Coast', 5: 'Airport', 6: 'River', 7: 'Dam',
        9: 'Airbase', 10: 'Frontiers', 11: 'Central Village', 12: 'Oil refinery',
        13: 'Suwalki', 14: 'Jelgava', 15: 'Narva', 16: 'Klaipeda', 17: 'Ruda',
        20: 'Parnu', 21: 'Chernyakhovsk', 22: 'Ignalina Powerplant',
        23: 'Kaliningrad', 25: 'Coal Mountain'}


def key(value):
    return re.sub(r'[^\w]', '', str(value).casefold())


def numeric(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def summarize(matches, player_id, map_name, before=None, exclude_fight=''):
    target = key(map_name)
    rows, seen = [], set()
    for match in sorted((m for m in matches if isinstance(m, dict)),
                        key=lambda m: m.get('data', {}).get('EndTime', 0) if isinstance(m.get('data'), dict) and numeric(m['data'].get('EndTime')) else 0,
                        reverse=True):
        data = match.get('data')
        fid = str(match.get('matchId', ''))
        if not fid or fid in seen or fid == str(exclude_fight) or not isinstance(data, dict):
            continue
        seen.add(fid)
        end = data.get('EndTime')
        if not numeric(end) or end <= 0 or (before is not None and end >= before):
            continue
        participants = data.get('Data')
        if not isinstance(participants, dict):
            continue
        me = participants.get(str(player_id))
        if not isinstance(me, dict) or (me.get('Id') is not None and str(me['Id']) != str(player_id)):
            continue
        old, new = me.get('OldRating'), me.get('NewRating')
        if (data.get('IsRanked') is False or not numeric(old) or not numeric(new)
                or min(old, new) < 0 or max(old, new) <= 0 or me.get('TeamId') == 100):
            continue
        explicit_name = data.get('MapName')
        name = explicit_name if isinstance(explicit_name, str) and explicit_name else MAPS.get(data.get('MapId'), '')
        # BATrace omits protobuf scalar defaults (TeamId=0, WinnerTeam=0).
        # Only accept an omitted default when the complete 5v5 roster validates it.
        teams = [p.get('TeamId', 0) for p in participants.values() if isinstance(p, dict)]
        complete = len(teams) == 10 and teams.count(0) == teams.count(1) == 5 and all(type(t) is int and t in (0, 1) for t in teams)
        team = me.get('TeamId', 0 if complete else None)
        winner = data.get('WinnerTeam', 0 if complete else None)
        won = team == winner if type(team) is int and type(winner) is int and team in (0, 1) and winner in (0, 1) else None
        rows.append((key(name) == target if name else None, won))
        if len(rows) == 30:
            break
    relevant = [won for same, won in rows if same]
    known_map = target in {key(n) for n in MAPS.values()} or bool(relevant)
    return {'map_name': map_name, 'map_wins': relevant.count(True) if known_map else None, 'map_losses': relevant.count(False) if known_map else None,
            'map_unknown': relevant.count(None), 'map_history_sample': len(rows),
            'map_history_note': 'Latest 30 ranked matches before this match; current-map results only. '
                + ('The current map is not recognized in the provider map catalog. ' if not known_map else '')
                + (f'Only {len(rows)}/30 prior ranked matches were available in the returned history. ' if len(rows) < 30 else '')
                + (f'{sum(same is None for same, _ in rows)} match(es) had an unknown map and were excluded. ' if any(same is None for same, _ in rows) else '')
                + 'Unknown outcomes are excluded from the win-rate denominator. Team totals count player appearances, not unique matches or a predicted win chance.'}
