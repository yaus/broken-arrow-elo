"""Read complete enemy rosters from ordinary game log files."""
from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path
import re


STAMP = re.compile(r'^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)\]$')
PLAYER = re.compile(r'^ID: (\d+), Name: (.*), Team: (\w+)$')
PERSONA = re.compile(r'^Log: GetPersonaName\s+(.+?)\s*$')
FIGHT = re.compile(r'^Log: FID:(\d+)\b')


@dataclass(frozen=True)
class Roster:
    path: Path
    timestamp: str
    fight_id: str
    own_id: int
    own_name: str
    own_team: str
    enemies: tuple[dict, ...]
    allies: tuple[dict, ...] = ()
    match_state: str = ''
    match_state_reason: str = ''
    match_state_timestamp: str = ''
    map_name: str = ''
    battle_deck: str = ''

    @property
    def deck_faction(self):
        deck = self.battle_deck.upper()
        if deck.endswith('_DEFAULT_DECK') or not deck[3:].strip():
            return ''
        return {'US_': 'USA', 'RU_': 'RUS'}.get(deck[:3], '')

    @property
    def key(self):
        return (str(self.path), self.fight_id or self.timestamp, self.own_id,
                tuple(sorted((p['id'], p['team']) for p in (*self.enemies, *self.allies))))

    def data(self):
        names = [p['name'] for p in self.enemies]
        return {'path': self.path, 'source_kind': 'log', 'timestamp': self.timestamp,
                'fight_id': self.fight_id, 'own_id': self.own_id, 'own_team': self.own_team,
                'names': names, 'raw': names[:], 'levels': [None] * 5,
                'alternatives': [[] for _ in names], 'players': {},
                'row_players': list(self.enemies), 'own_players': list(self.allies),
                'unreadable_player_ids': [str(p['id']) for p in (*self.enemies, *self.allies) if not p['name'].strip()],
                'match_state': self.match_state, 'match_state_reason': self.match_state_reason,
                'match_state_timestamp': self.match_state_timestamp,
                'map_name': self.map_name, 'deck_faction': self.deck_faction, 'battle_deck': self.battle_deck,
                'log': str(self.path), 'crops': []}


def match_outcome(lines, fight_id):
    """Scope lifecycle events to this fight; matchmaking cancellation is unrelated."""
    stamp = current_fight = entered = ended = ''
    points = None
    for line in lines:
        match = STAMP.fullmatch(line)
        if match:
            stamp = match[1]
        match = FIGHT.match(line)
        if match:
            current_fight = match[1]
        if '[NET_ROOM]' in line:
            fields = dict(part.split('=', 1) for part in line.split(' | ')[1:] if '=' in part)
            if fields.get('FightId') == fight_id:
                if fields.get('RoomType') == 'GameRoom' and fields.get('Action') == 'Entered':
                    entered = entered or stamp
                if fields.get('Cause') == 'MatchEnded':
                    ended = ended or stamp
        if current_fight == fight_id and ended and line.startswith('Log: TOTAL POINTS: '):
            try:
                points = float(line.split('Log: TOTAL POINTS: ', 1)[1])
            except ValueError:
                pass
    if not ended:
        return '', '', ''
    try:
        seconds = (datetime.fromisoformat(ended) - datetime.fromisoformat(entered)).total_seconds()
    except ValueError:
        seconds = None
    if seconds is not None and 0 <= seconds <= 180 and points == 1000:
        return ('likely_cancelled', f'Match ended after {round(seconds)} seconds with points still at 1000. '
                'Likely cancellation; the log does not provide an explicit cancellation reason.', ended)
    return 'ended', 'The game log reports that the match ended.', ended


def match_player_name(line):
    match = re.fullmatch(r'Log: FID:\d+ v[\d.]+ - (.+?) \(\d{4}-\d\d-\d\d \d\d:\d\d\)\s*', line)
    return match[1].strip() if match else ''


def local_candidates(players, persona, game_name):
    if not persona:
        return []
    names = {persona, game_name} - {''}
    return [p for p in players if p['name'] in names]


def latest_roster(text: str, path: Path, *, archive=None) -> tuple[Roster | None, str]:
    """Pin the local ID only from a unique Steam or match-header name in a complete roster.

    Ignore incomplete trailing lines/rosters; a new FID invalidates a prior match.
    A log can contain several matches with the local player on either team.
    """
    lines = text.splitlines()
    if text and not text.endswith(('\n', '\r')):
        lines = lines[:-1]
    game_name = ''
    persona, own_id, stamp, fight_id = '', None, '', ''
    map_name = ''
    pending_map = ''
    selected_deck = pending_deck = battle_deck = ''
    latest = None
    notice = 'Waiting for a complete 5v5 roster in the game log.'
    for index, line in enumerate(lines):
        if line.startswith('Log: Deck set to:'):
            selected_deck = line.partition('Deck set to:')[2].strip()
        if line.startswith('Log: Start loading battle...'):
            pending_deck, selected_deck = selected_deck, ''
        map_match = re.search(r'Start loading battle\.\.\. map: (.*?), scenario:', line)
        if map_match:
            pending_map = map_match[1].strip()
        match = PERSONA.fullmatch(line)
        if match:
            if persona != match[1]:
                if persona:
                    selected_deck = pending_deck = battle_deck = ''
                game_name = ''
                own_id = None
                latest = None
            persona = match[1]
        match = STAMP.fullmatch(line)
        if match:
            stamp = match[1]
        match = FIGHT.match(line)
        if match and match[1] != fight_id:
            game_name = match_player_name(line)
            fight_id = match[1]
            map_name, pending_map = pending_map, ''
            battle_deck, pending_deck, selected_deck = pending_deck, '', ''
            latest = None
            notice = 'Waiting for a complete roster for the new match.'
        if line.strip() != 'Log: Player list:':
            continue
        players = []
        for row in lines[index + 1:index + 12]:
            match = PLAYER.fullmatch(row)
            if not match:
                break
            players.append({'id': int(match[1]), 'name': match[2], 'team': match[3]})
        if len(players) != 10 or len({p['id'] for p in players}) != 10 or not stamp:
            continue
        teams = {p['team'] for p in players}
        if len(teams) != 2 or any(sum(p['team'] == t for p in players) != 5 for t in teams):
            continue
        if own_id is None:
            matches = local_candidates(players, persona, game_name)
            if len(matches) != 1:
                notice = 'Local player identity is missing or ambiguous in the log; screenshot fallback is available.'
                latest = None
                continue
            own_id = matches[0]['id']
        own = next((p for p in players if p['id'] == own_id), None)
        if own is None:
            latest = None
            notice = 'Local player ID is absent from the latest roster; waiting for your match.'
            continue
        latest = Roster(path, stamp, fight_id, own_id, own['name'], own['team'],
                        tuple(p for p in players if p['team'] != own['team']),
                        tuple(p for p in players if p['team'] == own['team']), map_name=map_name, battle_deck=battle_deck)
        if archive is not None and fight_id:
            archive[fight_id] = latest
        notice = ''
    if latest:
        state, reason, state_time = match_outcome(lines, latest.fight_id)
        latest = replace(latest, match_state=state, match_state_reason=reason, match_state_timestamp=state_time)
    return latest, notice


class LogRosterWatcher:
    """Cache unchanged logs; always prefer the latest session, never an old match."""
    def __init__(self):
        self.signature = None
        self.roster = None
        self.notice = 'Waiting for game logs.'

    def poll(self, folders: list[Path]) -> Roster | None:
        paths = [p for folder in folders if folder.is_dir() for p in folder.glob('Gamelog*.log') if p.is_file()]
        if not paths:
            self.notice = 'No game logs found; screenshot fallback is available.'
            self.roster = None
            return None
        path = max(paths, key=lambda p: (p.stat().st_mtime_ns, p.name))
        stat = path.stat()
        signature = (str(path), stat.st_mtime_ns, stat.st_size)
        if signature != self.signature:
            if stat.st_size > 20_000_000:
                self.notice = 'Latest log exceeds the 20 MB reader limit; screenshot fallback is available.'
                self.roster = None
            else:
                self.roster, self.notice = latest_roster(path.read_text(encoding='utf-8', errors='replace'), path)
            self.signature = signature
        return self.roster
