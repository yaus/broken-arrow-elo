"""Local game-ID history. No network, chat, screenshots or raw logs stored."""
from contextlib import closing
import sqlite3
import re
from freshness import event_timestamp
from roster_watch import latest_roster, match_outcome
import search_control

SCHEMA = """
CREATE TABLE IF NOT EXISTS games(
 owner TEXT, fight TEXT, stamp REAL NOT NULL, map TEXT, state TEXT, side TEXT,
 PRIMARY KEY(owner,fight));
CREATE TABLE IF NOT EXISTS seats(
 owner TEXT, fight TEXT, player TEXT, name TEXT, team TEXT, before REAL, after REAL,
 PRIMARY KEY(owner,fight,player));
CREATE INDEX IF NOT EXISTS player_games ON seats(owner,player);
CREATE TABLE IF NOT EXISTS notes(
 owner TEXT, player TEXT, note TEXT, starred INTEGER, PRIMARY KEY(owner,player));
"""


class History:
    def __init__(self, path):
        self.path = path
        self.last = None

    def clear(self):
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA secure_delete=ON")
            for table in ("seats", "games", "notes"):
                db.execute("DELETE FROM " + table)
        self.last = None

    def connect(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(self.path, timeout=2)
        db.row_factory = sqlite3.Row
        db.executescript(SCHEMA)
        return db

    def record(self, data, report=None, db=None):
        owner, fight = str(data.get('own_id')), str(data.get('fight_id'))
        stamp = event_timestamp(data.get('timestamp', ''))
        if data.get('source_kind') != 'log' or stamp is None or not re.fullmatch('[1-9][0-9]*', fight):
            return False
        rows = data['own_players'] + data['row_players']
        team = data['own_team']
        ids = {str(r['id']): r['team'] for r in rows}
        if (len(ids) != 10 or len(rows) != 10 or ids.get(owner) != team or
                not all(re.fullmatch('[1-9][0-9]*', k) for k in ids) or
                sorted(ids.values()) != ['Alpha'] * 5 + ['Bravo'] * 5):
            return False
        state = data.get('match_state') or 'observed'
        key = (owner, fight, stamp, state, data.get('map_name'), tuple((r['id'], r['name'], r['team']) for r in rows))
        if db is None:
            if not report and self.last == key:
                return False
            with closing(self.connect()) as conn, conn:
                added = self.record(data, report, conn)
            self.last = key
            return added
        old = dict(db.execute('SELECT player,team FROM seats WHERE owner=? AND fight=?', (owner, fight)))
        if old and ids != old:
            return False
        db.execute("""INSERT INTO games VALUES(?,?,?,?,?,?)
            ON CONFLICT(owner,fight) DO UPDATE SET
            state=CASE WHEN excluded.state='observed' THEN games.state ELSE excluded.state END,
            map=coalesce(nullif(excluded.map,''),games.map), stamp=min(games.stamp,excluded.stamp)""",
            (owner, fight, stamp, data.get('map_name', ''), state, team))
        for row in rows:
            pid = str(row['id'])
            rating = (report or {}).get(pid)
            verified = state == 'ended' and rating and rating.player_id == pid and rating.match_report_id == fight
            db.execute("""INSERT INTO seats VALUES(?,?,?,?,?,?,?)
                ON CONFLICT(owner,fight,player) DO UPDATE SET
                name=coalesce(nullif(excluded.name,''),seats.name),
                before=coalesce(excluded.before,seats.before), after=coalesce(excluded.after,seats.after)""",
                (owner, fight, pid, row['name'], row['team'],
                 rating.match_elo_before if verified else None, rating.match_elo_after if verified else None))
        return not old

    def import_logs(self, folders, progress):
        paths = [p for folder in folders for p in folder.glob('Gamelog*.log')]
        added = skipped = 0
        for i, path in enumerate(paths):
            search_control.checkpoint()
            if i % 25 == 0:
                progress(f'Importing local logs  {i}/{len(paths)}')
            try:
                if path.stat().st_size > 20_000_000:
                    skipped += 1
                    continue
                text = path.read_text(encoding='utf-8', errors='replace')
            except OSError:
                skipped += 1
                continue
            archive = {}
            try:
                latest_roster(text, path, archive=archive)
            except ValueError:
                skipped += 1
                continue
            if not archive:
                skipped += 1
                continue
            lines = text.splitlines()
            with closing(self.connect()) as db, db:
                for fight, roster in archive.items():
                    data = roster.data()
                    data['match_state'] = match_outcome(lines, fight)[0]
                    added += self.record(data, db=db)
        return dict(added=added, skipped=skipped, files=len(paths))

    def read(self, request):
        with closing(self.connect()) as db, db:
            accounts = [dict(r) for r in db.execute("""SELECT owner,name FROM (
                SELECT owner,name,row_number() OVER (PARTITION BY owner ORDER BY stamp DESC) AS n,
                stamp FROM games JOIN seats USING(owner,fight) WHERE player=owner)
                WHERE n=1 ORDER BY stamp DESC""")]
            owner = str(request.get('owner') or (accounts[0]['owner'] if accounts else ''))
            pid = str(request.get('player', ''))
            if request['op'] == 'history_note':
                if not db.execute('SELECT 1 FROM seats WHERE owner=? AND player=?', (owner,pid)).fetchone():
                    raise ValueError('Player is not in this account history.')
                note = request['note']
                if not isinstance(note, str) or len(note) > 2000:
                    raise ValueError('Use at most 2,000 characters.')
                db.execute('INSERT OR REPLACE INTO notes VALUES(?,?,?,?)',
                           (owner,pid,note,int(request.get('starred') is True)))
                return dict(saved=True)
            rows = [dict(r) for r in db.execute("""SELECT fight,stamp,map,state,side,player,name,team,before,after
                FROM games JOIN seats USING(owner,fight) WHERE owner=? ORDER BY stamp DESC,fight DESC""", (owner,))]
            notes = [dict(r) for r in db.execute('SELECT player,note,starred FROM notes WHERE owner=?',(owner,))]
            return dict(owner=owner, accounts=accounts, rows=rows, notes=notes)

    def previous(self, data):
        with closing(self.connect()) as db:
            return {r['player']: (r['times'], bool(r['starred'])) for r in db.execute("""
                SELECT player,count(CASE WHEN fight<>? AND stamp<? AND state='ended' THEN 1 END) AS times,
                max(starred) AS starred FROM games JOIN seats USING(owner,fight)
                LEFT JOIN notes USING(owner,player) WHERE owner=? GROUP BY player""",
                (str(data['fight_id']),event_timestamp(data['timestamp']),str(data['own_id'])))}
