"""Verified post-match ratings for one complete local roster."""
from datetime import datetime, timezone
import re
import time
import broken_arrow_elo as core


def fetch_report(data, players, http):
    fight = str(data.get('fight_id', ''))
    if data.get('match_state') != 'ended' or not re.fullmatch('[1-9][0-9]*', fight):
        return {}
    url = f'https://s3.brokenarrowgame.tech/fights/fight_{fight}.json'
    try:
        payload = http.get(url)
        entries = payload['Data']
        if (not isinstance(entries, dict) or len(entries) != 10 or
                set(entries) != {str(p['id']) for p in players} or payload.get('IsRanked') is False):
            return {}
        end = payload['EndTime']
        if type(end) not in (float, int) or not 0 < end <= time.time() + 300:
            return {}
        stamp = datetime.fromtimestamp(end, timezone.utc).isoformat()
        report = {}
        for player in players:
            pid = str(player['id'])
            item = entries[pid]
            if not isinstance(item, dict) or str(item.get('Id')) != pid:
                return {}
            team = {'Alpha': 0, 'Bravo': 1}[player['team']]
            if item.get('TeamId', 0) != team:
                return {}
            old, new = core.number(item.get('OldRating')), core.number(item.get('NewRating'))
            if old is None or new is None or min(old, new) < 0 or old == new == 0:
                return {}
            report[pid] = core.Result(player['name'], matched_name=player['name'], player_id=pid,
                match_type='local roster ID', match_confidence=100, status='historical_fallback',
                provider='Broken Arrow match report', history_evidence=f'Match {fight}',
                elo=new, match_elo_before=old, match_elo_after=new, match_report_id=fight,
                data_timestamp=stamp, retrieved_at=core.utc_now(), note='Post-match rating from the completed game.')
        return report
    except (core.ToolError, KeyError, ValueError, TypeError, OverflowError, OSError):
        return {}


def attach(row, report):
    match = report.get(row.player_id)
    if match is None:
        return row
    if row.status != 'current_elo' or row.elo is None:
        from dataclasses import replace
        return replace(row, status=match.status, elo=match.elo, provider=match.provider,
                       history_evidence=match.history_evidence, retrieved_at=match.retrieved_at,
                       data_timestamp=match.data_timestamp, match_report_id=match.match_report_id,
                       match_elo_before=match.match_elo_before, match_elo_after=match.match_elo_after,
                       note=match.note + ' ' + row.note)
    row.match_elo_before = match.match_elo_before
    row.match_elo_after = match.match_elo_after
    row.match_report_id = match.match_report_id
    return row
