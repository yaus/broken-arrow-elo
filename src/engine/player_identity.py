"""Reuse verified game-ID/SteamID pairs; never identify players by name alone."""
import json
import math
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import threading


class IdentityCache:
    def __init__(self, folder):
        self.folder = Path(folder)
        self.lock = threading.RLock()
        self.loaded = False
        self.pairs = {}
        self.profiles = {}

    @staticmethod
    def valid(player_id, steam_id):
        return str(player_id).isdigit() and bool(re.fullmatch(r'765\d{14}', str(steam_id)))

    def _load(self):
        if self.loaded:
            return
        self.loaded = True
        try:
            saved = json.loads((self.folder / 'player-identities.json').read_text(encoding='utf-8'))
            if isinstance(saved, dict):
                self.pairs.update({pid: sid for pid, sid in saved.items() if self.valid(pid, sid)})
        except (OSError, ValueError):
            pass
        if (self.folder / 'skip-legacy-import').exists():
            return
        # Older exports contain already-validated provider identities. A wrong
        # pair still cannot pass the alternate API's returned-ID validation.
        results = self.folder / 'results'
        exports = [path for folder in (results, results / 'own-team')
                   for path in sorted(folder.glob('*.json'), reverse=True)[:4000]]
        for path in sorted(exports, key=lambda p: p.name, reverse=True):
            try:
                if path.stat().st_size > 2_000_000:
                    continue
                data = json.loads(path.read_text(encoding='utf-8-sig'))
                rows = data.get('results', []) if isinstance(data, dict) else data
                if not isinstance(rows, list):
                    continue
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    pid, sid = str(row.get('player_id', '')), str(row.get('steam_id', ''))
                    if (row.get('provider') in ('BArmory', 'BattleGroup') and
                            row.get('status') in ('current_elo', 'rating_unavailable') and self.valid(pid, sid)):
                        self.pairs.setdefault(pid, sid)
                        self.remember(row)
            except (OSError, ValueError):
                continue

    def clear(self):
        with self.lock:
            self.folder.mkdir(parents=True, exist_ok=True)
            (self.folder / 'skip-legacy-import').touch()
            for name in ('player-identities.json', 'player-identities.json.tmp'):
                (self.folder / name).unlink(missing_ok=True)
            self.pairs.clear()
            self.profiles.clear()
            self.loaded = True

    def remember(self, row):
        pid, sid = str(row.get('player_id')), str(row.get('steam_id'))
        elo = row.get('elo')
        if (row.get('status') != 'current_elo' or row.get('provider') != 'BattleGroup'
                or not self.valid(pid, sid) or type(elo) not in (float, int) or not 0 <= elo < math.inf):
            return
        try:
            stamp = datetime.fromisoformat(row['retrieved_at'])
            if stamp.tzinfo is None or stamp > datetime.now(timezone.utc):
                return
        except (ValueError, TypeError, KeyError, OverflowError):
            return
        with self.lock:
            key = (pid, sid)
            if key not in self.profiles or stamp > self.profiles[key][0]:
                self.profiles[key] = (stamp, {k: row.get(k) for k in ('elo', 'retrieved_at', 'provider')})

    def recent(self, pid, sid):
        with self.lock:
            self._load()
            entry = self.profiles.get((str(pid), str(sid)))
            if entry and 0 <= (datetime.now(timezone.utc) - entry[0]).total_seconds() <= 86400:
                return entry[1].copy()

    def get(self, player_id):
        with self.lock:
            self._load()
            return self.pairs.get(str(player_id), '')

    def put(self, player_id, steam_id):
        if not self.valid(player_id, steam_id):
            return
        with self.lock:
            self._load()
            self.pairs[str(player_id)] = str(steam_id)
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                temporary = self.folder / 'player-identities.json.tmp'
                temporary.write_text(json.dumps(self.pairs), encoding='utf-8')
                temporary.replace(self.folder / 'player-identities.json')
            except OSError:
                pass


identities = IdentityCache(Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'BrokenArrowElo')
