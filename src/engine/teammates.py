"""Count prior same-side appearances in public 5v5 reports by game ID."""
from concurrent.futures import ThreadPoolExecutor
from itertools import combinations
import math
import broken_arrow_elo as core
from freshness import event_timestamp
import search_control


def infer_links(histories, pairs, reports, coverage, conflicts, before, fight_id):
    """Two states per player: teamed with the other ID or apart.

    Infer a possible shared queue at the selected roster timestamp. Incomplete
    reports break the sequence. The estimate is not a party probability.
    """
    sequences = {}
    for pid, matches in histories.items():
        timeline = {}
        for row in matches[:30]:
            if not isinstance(row, dict) or not isinstance(row.get('data'), dict):
                continue
            end = row['data'].get('EndTime')
            if type(end) in (int, float) and 0 < end < before:
                key = str(row.get('matchId', ''))
                if key != str(fight_id):
                    timeline[key] = end
        sequences[pid] = [k if k in coverage[pid] and k not in conflicts else None
                          for k in sorted(timeline, key=timeline.get)]

    def persistence(members, same):
        # Laplace-smoothed two-state Markov transition T -> T. Use the
        # lowest member estimate, avoiding double-counting shared games.
        # Only draw a current-session link when everyone last played the
        # same match on one side shortly before the selected roster.
        latest = {sequences[p][-1] if sequences[p] else None for p in members}
        if len(latest) != 1 or not latest.issubset(same):
            return 0
        if before - reports[next(iter(latest))][0] > 90 * 60:
            return 0
        scores = []
        for pid in members:
            seq = sequences[pid]
            following = [y in same for x, y in zip(seq, seq[1:])
                         if x in same and y and reports[x][0] < reports[y][0]]
            if sum(following) < 2:
                return 0
            scores.append((sum(following) + 1) / (len(following) + 2))
        return min(scores)

    edges = {}
    for pair in pairs:
        same = set(pair['games'])
        if len(same) >= 3 and persistence(pair['ids'], same) >= .6:
            edges[frozenset(pair['ids'])] = same

    # A chain A-B-C alone cannot establish a trio. Require direct links
    # for every pair and at least three matches shared by the entire group.
    candidates = []
    for size in range(len(histories), 1, -1):
        for members in combinations(sorted(histories), size):
            links = [edges.get(frozenset(pair), set()) for pair in combinations(members, 2)]
            joint = set.intersection(*links)
            if len(joint) >= 3:
                probability = persistence(members, joint)
                if probability >= .6:
                    candidates.append(dict(ids=list(members), count=len(joint), score=round(100 * probability)))
    chosen, used = [], set()
    for group in sorted(candidates, key=lambda g: (-len(g['ids']), -g['count'])):
        if not used.intersection(group['ids']):
            chosen.append(group)
            used.update(group['ids'])
    return chosen


def compare(histories, fight_id, before):
    reports, conflicts, coverage = {}, set(), {}
    for pid, matches in histories.items():
        valid = set()
        for match in matches[:30]:
            if not isinstance(match, dict):
                continue
            key = str(match.get('matchId', ''))
            data = match.get('data')
            if not key.isdecimal() or key == str(fight_id) or not isinstance(data, dict):
                continue
            end, roster = data.get('EndTime'), data.get('Data')
            if type(end) not in (int, float) or not 0 < end < before:
                continue
            if not isinstance(roster, dict) or len(roster) != 10 or pid not in roster:
                continue
            # Protobuf omits zero-valued Alpha. Require two complete sides.
            teams = {k: p.get('TeamId', 0) for k, p in roster.items()
                     if k.isdecimal() and isinstance(p, dict) and str(p.get('Id')) == k}
            if (len(teams) != 10 or any(type(t) is not int or t not in (0, 1) for t in teams.values())
                    or sum(teams.values()) != 5):
                continue
            if reports.setdefault(key, (end, teams)) != (end, teams):
                conflicts.add(key)
            valid.add(key)
        coverage[pid] = valid
    keys = sorted(reports.keys() - conflicts, key=lambda k: reports[k][0], reverse=True)
    pairs, groups = [], {}
    for key in keys:
        teams = reports[key][1]
        for side in (0, 1):
            group = tuple(pid for pid in histories if teams.get(pid) == side)
            if len(group) >= 3:
                groups.setdefault(group, []).append(key)
    for a, b in combinations(histories, 2):
        together, opposed = [], []
        for key in keys:
            teams = reports[key][1]
            if a in teams and b in teams:
                (together if teams[a] == teams[b] else opposed).append(key)
        if together or opposed:
            pairs.append(dict(ids=[a, b], games=together, opposed=len(opposed)))
    links = infer_links(histories, pairs, reports, coverage, conflicts, before, fight_id)
    return dict(links=links, pairs=sorted(pairs, key=lambda p: -len(p['games'])),
                groups=[dict(ids=k, games=v) for k, v in sorted(groups.items(), key=lambda p: -len(p[0]))],
                coverage={pid: len(ids - conflicts) for pid, ids in coverage.items()}, total=len(keys))


def session_history(data):
    """Compare completed matches from the same log without treating them as provider histories."""
    from pathlib import Path
    from roster_watch import latest_roster, match_outcome
    if data.get('source_kind') != 'log' or not data.get('own_players'):
        return None
    path = Path(data['path'])
    try:
        if path.stat().st_size > 20_000_000:
            return None
        text = path.read_text(encoding='utf-8', errors='replace')
        archive = {}
        latest_roster(text, path, archive=archive)
    except (OSError, ValueError):
        return None
    fight = str(data.get('fight_id', ''))
    before = event_timestamp(data.get('timestamp', ''))
    if not before or fight not in archive:
        return None
    lines = text.splitlines()
    completed = []
    skipped = 0
    for fid, roster in reversed(list(archive.items())[:list(archive).index(fight)][-30:]):
        search_control.checkpoint()
        if str(roster.own_id) != str(data['own_id']):
            break
        state, _, ended = match_outcome(lines, fid)
        end = event_timestamp(ended) if ended else None
        if not end or end >= before:
            continue
        if state == 'likely_cancelled':
            skipped += 1
            continue
        if state == 'ended':
            completed.append((end, fid, roster))
    if not completed:
        return None
    completed.sort(reverse=True)

    def side(players):
        ids = [str(p['id']) for p in players]
        wanted = set(ids)
        histories = {pid: [] for pid in ids}
        streak = 0
        for index, (end, fid, roster) in enumerate(completed):
            teams = [{str(p['id']) for p in group} for group in (roster.allies, roster.enemies)]
            if index == streak and wanted in teams and (index or before-end <= 5400):
                streak += 1
            seats = {pid: dict(Id=pid, TeamId=team) for team, members in enumerate(teams) for pid in members}
            for pid in wanted.intersection(seats):
                histories[pid].append(dict(matchId=fid, data=dict(EndTime=end, Data=seats)))
        result = compare(histories, fight, before)
        # A local log only covers the owner's games. Do not score other players' queue persistence.
        result.update(local=True, failed=[], skipped=skipped, links=[])
        if streak and len(wanted) == 5:
            result['links'] = [dict(ids=ids, count=streak, score=None)]
        return result

    result = side(data['row_players'])
    result['own'] = side(data['own_players'])
    return result


def with_local_fallback(report, local):
    if not local:
        return report

    def choose(remote, prior):
        if remote['total'] or not prior['total']:
            return remote
        return dict(prior, remote_empty=True, remote_failed=len(remote['failed']))

    result = choose(report, local)
    if 'own' in report:
        result['own'] = choose(report['own'], local['own'])
    return result


def check(data):
    ids = [str(p['id']) for p in data.get('row_players', [])]
    before = event_timestamp(data.get('timestamp'))
    if (data.get('source_kind') != 'log' or len(ids) != 5 or len(set(ids)) != 5
            or not all(pid.isdecimal() and int(pid) > 0 for pid in ids)
            or not before or not math.isfinite(before) or not str(data.get('fight_id', '')).isdecimal()):
        raise core.ToolError('Load a complete game log first.')
    allies = data.get('own_players', [])
    own = [str(p['id']) for p in allies]
    if own and (len(own) != 5 or len(set(ids + own)) != 10
                or not all(pid.isdecimal() and int(pid) > 0 for pid in own)
                or str(data.get('own_id')) not in own
                or any(p.get('team') != data.get('own_team') for p in allies)
                or any(p.get('team') == data.get('own_team') for p in data['row_players'])):
        raise core.ToolError('Conflicting team IDs. Reload the game log.')
    control = search_control.current()
    def fetch(pid):
        with search_control.bind(control):
            search_control.checkpoint()
            try:
                reply = core.Lookup().batrace_request('/api/players/matches?stbid=' + pid + '&limit=30')
            except core.ToolError:
                return None
            if isinstance(reply, dict) and isinstance(reply.get('matches'), list):
                return reply['matches']
            return None
    with ThreadPoolExecutor(max_workers=3) as pool:
        players = [pid for pair in zip(ids, own) for pid in pair] if own else ids
        records = dict(zip(players, pool.map(fetch, players)))
    search_control.checkpoint()

    def side(roster):
        result = compare({pid: records[pid] or [] for pid in roster}, data['fight_id'], before)
        result['failed'] = [pid for pid in roster if records[pid] is None]
        return result

    result = side(ids)
    if own:
        result['own'] = side(own)
    return result
