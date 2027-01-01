"""Local JSON-lines worker for the C# desktop UI. No sockets or game hooks."""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import asdict
import base64
import io
import json
import logging
import os
from pathlib import Path
import sys
import threading
import queue
import search_control
import match_report
import teammates
from network_policy import NetworkPolicy
import sqlite3
from local_history import History
from uuid import uuid4

import broken_arrow_elo as core
from multilingual_ocr import language_choices
from roster_watch import LogRosterWatcher
from player_identity import identities
from freshness import event_timestamp, is_recent, screenshot_is_recent, screenshot_timestamp, STALE_NOTICE
from windows_app import query_players, resolve_image, save_source_results


class Engine:
    def __init__(self, output: Path):
        self.output = output
        self.history = History(output.parent / "history.sqlite3")
        self.contexts = OrderedDict()
        self.report_http = core.HttpClient(game_only=True)
        self.watcher = LogRosterWatcher()
        self.roster_key = None
        self.roster_token = None

    def context(self, data):
        token = uuid4().hex
        if data.get("source_kind") == "log":
            data["session_history"] = teammates.session_history(data)
        self.contexts[token] = data
        while len(self.contexts) > 24:
            self.contexts.popitem(last=False)
        return self.describe(token)

    def describe(self, token):
        data = self.contexts[token]
        cards = []
        for crop in data.get('crops', []):
            stream = io.BytesIO()
            crop.save(stream, format='PNG')
            cards.append(base64.b64encode(stream.getvalue()).decode('ascii'))
        return {'token': token, 'path': str(data['path']), 'kind': data.get('source_kind', 'image'),
                'names': data['names'], 'levels': data.get('levels', [None] * 5),
                'analysis_preview': data.get('analysis_preview', ''),
                'cards': cards, 'fight_id': data.get('fight_id', ''),
                'timestamp': data.get('timestamp', ''), 'local_account': str(data.get('own_id','')), 'own_team': data.get('own_team', ''),
                'map_name': data.get('map_name', ''),
                'battle_deck': data.get('battle_deck', ''), 'deck_faction': data.get('deck_faction', ''),
                'own_screenshot_elos': data.get('own_screenshot_elos', []),
                'own_player_ids': [str(p['id']) for p in data.get('own_players', [])],
                'own_names': [p['name'] for p in data.get('own_players', [])],
                'session_history': data.get('session_history'),
                'row_player_ids': [str(p['id']) for p in data.get('row_players', [])],
                'unreadable_player_ids': data.get('unreadable_player_ids', []),
                'match_state': data.get('match_state', ''), 'match_state_reason': data.get('match_state_reason', ''),
                'captured_at_unix': event_timestamp(data['timestamp']) if data.get('source_kind') == 'log' else screenshot_timestamp(data['path']),
                'confirmed': len(data.get('row_players', data.get('players', {}))),
                'enhanced_folder': str(self.output / 'enhanced' / data['path'].stem)}

    def save_own(self, rows, data, players):
        paths = core.save_results(rows, None, self.output / 'own-team', source={'type': 'game_log',
            'team': 'own', 'fight_id': data['fight_id'], 'path': str(data['path']),
            'map_name': data.get('map_name', ''),
            'timestamp': data['timestamp'], 'local_player_id': data['own_id'],
            'local_team': data['own_team'], 'player_ids': [p['id'] for p in players]})
        return {'results': [asdict(row) for row in rows], 'json_path': str(paths[0]), 'csv_path': str(paths[1])}

    def game_players(self, names, players, log, progress, levels=None, aliases=None, exact_players=None,
                     *, on_results, **kwargs):
        # Only log-confirmed IDs can use a previously verified Steam identity.
        lookup = core.Lookup(self.report_http)
        lookup.identities = identities
        rows = []
        for i, name in enumerate(names):
            search_control.checkpoint()
            player = exact_players[i] if exact_players else None
            pid = str(player['id']) if player else ''
            sid = identities.get(pid) if pid else ''
            row = core.Result(name, matched_name=name if pid else '', player_id=pid, steam_id=sid or '',
                status='limited', match_type='local roster ID' if pid else '',
                screenshot_level=levels[i] if levels else None,
                note='Third-party APIs off. Live Elo and name search are unavailable.')
            if kwargs.get('offline'):
                row.note = 'Offline mode. Local roster only.'
                saved = identities.recent(pid, sid) if sid else None
                if saved:
                    row.elo, row.retrieved_at = saved['elo'], saved['retrieved_at']
                    row.status, row.provider = 'saved_elo', saved['provider']
                    row.note = 'Offline mode. Saved within 24 hours.'
            elif sid:
                lookup.personal_stats(row)
                if row.ranked_total is not None or row.ranked_games is not None:
                    row.provider = 'Broken Arrow ranked statistics'
            rows.append(row)
            on_results(rows, len(rows), len(names))
        return rows

    def handle(self, request, progress=lambda _text: None):
        op = request.get('op')
        offline = request.get('offline') is True
        policy = core.HttpClient.policy
        if policy is not None:
            policy.offline = offline
        if op == 'clear_profiles':
            identities.clear()
            if policy is not None:
                policy.cache.clear()
            return {}
        if op == 'clear_history':
            self.history.clear()
            return {}
        if offline and op in ('metadata', 'teammates'):
            raise core.ToolError('Offline mode')
        if op == 'metadata':
            endpoint = request.get('endpoint')
            if request.get('third_party') is not True or endpoint not in ('map-sides', 'elo-winrate'):
                raise core.ToolError('Metadata unavailable')
            return core.HttpClient().get('https://battlegroup.website/cgi-bin/api.py/meta/' + endpoint)
        if op == 'history_import':
            return self.history.import_logs(core.game_log_dirs(core.steam_roots()), progress)
        if op in ('history_read', 'history_note'):
            result = self.history.read(request)
            if op == 'history_read':
                result['steam'] = {pid: sid for pid in {r['player'] for r in result['rows']}
                                   if (sid := identities.get(pid))}
            return result
        allowed = not offline and request.get('third_party') is True
        def query(*args, **kwargs):
            if allowed:
                return query_players(*args, **kwargs)
            return self.game_players(*args, offline=offline, **kwargs)
        if op == 'hello':
            return {'version': '2.0', 'languages': language_choices(core.tesseract_binary())}
        if op == 'regions':
            from PIL import Image
            from player_regions import bounds
            with Image.open(io.BytesIO(base64.b64decode(request['image_base64']))) as original:
                if original.width * original.height > 40_000_000:
                    raise core.ToolError('Image exceeds the 40 megapixel limit.')
                picture = original.convert('RGB')
            try:
                return {'selection': bounds(picture)}
            except core.ToolError:
                return {'selection': None}
        if op == 'scan':
            roots = core.steam_roots()
            roster = self.watcher.poll(core.game_log_dirs(roots)) if request.get('logs', True) else None
            automatic = bool(request.get('automatic', False))
            match_status = {'fight_id': roster.fight_id, 'state': roster.match_state,
                'reason': roster.match_state_reason, 'timestamp_unix': event_timestamp(roster.match_state_timestamp)} if roster else None
            if roster and roster.key == self.roster_key and self.roster_token in self.contexts:
                self.contexts[self.roster_token]['match_state'] = roster.match_state
            stale = False
            if automatic and roster and not is_recent(event_timestamp(roster.timestamp)):
                roster = None
                stale = True
            if request.get('record_history') is True and (roster or (match_status and
                    self.roster_token in self.contexts and match_status['fight_id'] == self.contexts[self.roster_token]['fight_id'])):
                try:
                    self.history.record(roster.data() if roster else self.contexts[self.roster_token])
                except (OSError, sqlite3.Error):
                    logging.exception('Could not update local history')
            context = None
            if roster:
                if roster.key != self.roster_key or self.roster_token not in self.contexts:
                    context = self.context(roster.data())
                    self.roster_key, self.roster_token = roster.key, context['token']
                else:
                    prior = self.contexts[self.roster_token].get('session_history')
                    self.contexts[self.roster_token] = dict(roster.data(), session_history=prior)
                    context = self.describe(self.roster_token)
            shot = None
            if request.get('screenshots', True):
                try:
                    path = core.latest_screenshot(roots)
                    stat = path.stat()
                    if automatic and not screenshot_is_recent(path):
                        stale = True
                    else:
                        shot = {'path': str(path), 'signature': f'{path}:{stat.st_mtime_ns}'}
                except (core.ToolError, OSError):
                    pass
            return {'roster': context, 'roster_key': repr(self.roster_key) if roster else '',
                    'notice': STALE_NOTICE if stale and not context else self.watcher.notice, 'screenshot': shot,
                    'match_status': match_status}
        if op == 'image':
            path = Path(request['path'])
            if not path.is_file():
                raise core.ToolError('Selected image no longer exists.')
            if request.get('automatic', False) and not screenshot_is_recent(path):
                raise core.ToolError(STALE_NOTICE)
            progress('Enhancing image and reading player names…')
            if request.get('lobby'):
                from lobby_reader import read_lobby
                return self.context(read_lobby(path, self.output, request.get('language','auto')))
            return self.context(resolve_image(path, self.output, request.get('language', 'auto')))
        if op == 'teammates':
            if not allowed:
                raise core.ToolError('Played-together history requires third-party APIs.')
            data = self.contexts.get(request['token'], {})
            return teammates.with_local_fallback(teammates.check(data), data.get('session_history'))
        if op == 'own_lookup':
            data = self.contexts.get(request['token'])
            if data is None:
                raise core.ToolError('This source has expired. Load the latest game log again.')
            players = data.get('own_players', [])
            if len(players) != 5 or len({str(p['id']) for p in players}) != 5:
                raise core.ToolError('Use the game log to identify all five players on your team.')
            rows = query([p['name'] for p in players], {}, data['log'], progress,
                map_name=data.get('map_name', ''), history_before=event_timestamp(data.get('timestamp', '')),
                exclude_fight=data.get('fight_id', ''),
                exact_players=players,
                on_results=lambda rows, done, total: progress({'team': 'own',
                    'results': [asdict(row) for row in rows], 'completed': done, 'total': total}))
            return self.save_own(rows, data, players)
        if op == 'lookup':
            token = request['token']
            if token not in self.contexts:
                raise core.ToolError('This source has expired. Load the image or latest match again.')
            self.contexts.move_to_end(token)
            data = self.contexts[token]
            names = request.get('names', data['names'])
            levels = request.get('levels', data.get('levels', [None] * 5))
            enabled = request.get('enabled', [True] * 5)
            if len(names) != 5 or len(levels) != 5 or len(enabled) != 5:
                raise core.ToolError('A source must contain exactly five player slots.')
            if any(not isinstance(n, str) for n in names):
                raise core.ToolError('Player names must be text.')
            parsed = [core.parse_level(str(v)) if v is not None and str(v).strip() else None for v in levels]
            if any(v is not None and str(v).strip() and p is None for v, p in zip(levels, parsed)):
                raise core.ToolError('Levels must be whole numbers from 1 to 100 or blank.')
            indices = [i for i in range(5) if enabled[i] and names[i].strip()]
            lobby = data.get('source_kind') == 'lobby'
            if lobby and not indices:
                raise core.ToolError('Enter at least one lobby name.')
            aliases = data.get('alternatives', [[] for _ in names])
            exact = [data['row_players'][i] if data.get('source_kind') == 'log' and names[i] == data['names'][i] else None
                     for i in indices]
            own = data.get('own_players', [])
            if request.get('both') and len(exact) == 5 and all(exact) and len(own) == 5:
                ordered = [p for pair in zip(exact, own) for p in pair]
                ids = [str(p.get('id') or '') for p in ordered]
                if (len(set(ids)) != 10 or '' in ids or str(data['own_id']) not in ids[1::2]
                        or any(p.get('team') != data['own_team'] for p in own)
                        or any(p.get('team') == data['own_team'] for p in exact)):
                    raise core.ToolError('Conflicting team IDs. Reload the game log.')
                preview = {}
                for pid, player in zip(ids, ordered):
                    search_control.checkpoint()
                    sid = identities.get(pid)
                    saved = identities.recent(pid, sid) if allowed and sid else None
                    if saved:
                        preview[pid] = core.Result(player['name'], matched_name=player['name'],
                            player_id=pid, steam_id=sid, match_type='local roster ID',
                            match_confidence=100, status='saved_elo', **saved,
                            note='Saved profile from the last 24 hours. Not refreshed yet.')
                report = {}
                counts = {'enemy': -1, 'own': -1}
                def publish(rows, done, total):
                    completed = {r.player_id: match_report.attach(r, report) for r in rows}
                    available = {**preview, **completed}
                    for side, offset in [('enemy', 0), ('own', 1)]:
                        team_ids = ids[offset::2]
                        count = sum(pid in completed for pid in team_ids)
                        if counts[side] == count:
                            continue
                        counts[side] = count
                        subset = [asdict(available[pid]) for pid in team_ids if pid in available]
                        if subset:
                            progress(dict(team=side, results=subset, completed=count, total=5))
                publish([], 0, 10)
                if not offline and data.get('match_state') == 'ended':
                    progress('Checking completed match report…')
                    report = match_report.fetch_report(data, ordered, self.report_http)
                    if report:
                        preview.update(report)
                        counts = dict(enemy=-1, own=-1)
                        publish([], 0, 10)
                rows = query([p['name'] for p in ordered], {}, data['log'], progress,
                    levels=[v for level in parsed for v in (level, None)], exact_players=ordered, on_results=publish)
                search_control.checkpoint()
                if [r.player_id for r in rows] != ids:
                    raise core.ToolError('Roster changed during lookup. Reload the game log.')
                rows = [match_report.attach(row, report) for row in rows]
                if request.get('record_history') is True:
                    try:
                        self.history.record(data, report)
                        previous = self.history.previous(data)
                        for row in rows:
                            row.previous_games, row.watched = previous.get(row.player_id, (0, False))
                    except (OSError, sqlite3.Error):
                        logging.exception('Could not update encounter counts')
                paths = save_source_results(rows[::2], data, self.output)
                return dict(results=[asdict(r) for r in rows[::2]], own=self.save_own(rows[1::2], data, own),
                            json_path=str(paths[0]), csv_path=str(paths[1]))
            rows = query([names[i] for i in indices], data['players'], data['log'], progress,
                [parsed[i] for i in indices], [aliases[i] if names[i] == data['names'][i] else [] for i in indices], exact, lobby=lobby,
                map_name=data.get('map_name', ''), history_before=event_timestamp(data.get('timestamp', '')),
                exclude_fight=data.get('fight_id', ''),
                on_results=lambda rows, done, total: progress({'results': [asdict(row) for row in rows],
                    'completed': done, 'total': total}))
            rows.extend(core.Result('', status='name_unreadable', note='This player name could not be read. Edit the name or use the game log.')
                        for i in range(5) if not lobby and enabled[i] and not names[i].strip())
            paths = save_source_results(rows, data, self.output)
            return {'results': [asdict(row) for row in rows], 'json_path': str(paths[0]), 'csv_path': str(paths[1])}
        raise core.ToolError('Unknown local engine operation.')


def main():
    sys.stdin.reconfigure(encoding='utf-8')
    sys.stdout.reconfigure(encoding='utf-8', line_buffering=True)
    data_dir = Path(os.environ.get('LOCALAPPDATA', str(core.ROOT))) / 'BrokenArrowElo'
    data_dir.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(filename=data_dir / 'engine.log', encoding='utf-8', level=logging.INFO)
    core.HttpClient.policy = NetworkPolicy()
    engine = Engine(data_dir / 'results')
    output_lock = threading.Lock()
    def emit(reply):
        with output_lock:
            print(json.dumps(reply, ensure_ascii=False), flush=True)
    requests = queue.Queue()
    controls = set()
    controls_lock = threading.Lock()
    paused = False
    def read_requests():
        nonlocal paused
        try:
            for line in sys.stdin:
                try:
                    request = json.loads(line)
                except ValueError as exc:
                    request = {'id': None, 'parse_error': str(exc)}
                command = request.get('control')
                with controls_lock:
                    if command in ('pause', 'resume', 'stop'):
                        paused = command == 'pause'
                        for control in controls:
                            if command == 'stop': control.cancel()
                            elif command == 'pause': control.pause()
                            else: control.resume()
                        continue
                    control = search_control.SearchControl(paused=paused)
                    controls.add(control)
                    requests.put((request, control))
        finally:
            with controls_lock:
                for control in controls:
                    if control.paused: control.cancel()
            requests.put(None)
    threading.Thread(target=read_requests, daemon=True, name='engine-command-reader').start()
    while (item := requests.get()) is not None:
        request, control = item
        request_id = None
        try:
            request_id = request.get('id')
            if 'parse_error' in request:
                raise ValueError(request['parse_error'])
            def progress(message):
                control.checkpoint()
                emit({'id': request_id, 'type': 'partial', 'data': message} if isinstance(message, dict) else
                     {'id': request_id, 'type': 'progress', 'message': message})
            with search_control.bind(control):
                control.checkpoint()
                result = engine.handle(request, progress)
                control.checkpoint()
            reply = {'id': request_id, 'type': 'result', 'data': result}
        except search_control.SearchCancelled as exc:
            reply = {'id': request_id, 'type': 'cancelled', 'message': str(exc)}
        except Exception as exc:
            logging.exception('Local engine request failed')
            reply = {'id': request_id, 'type': 'error', 'message': str(exc)}
        finally:
            with controls_lock:
                controls.discard(control)
        reply["activity"] = core.HttpClient.policy.counters
        emit(reply)


if __name__ == '__main__':
    main()
