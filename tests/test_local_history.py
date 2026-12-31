import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import broken_arrow_elo as core
from engine_bridge import Engine
from local_history import History
from roster_watch import latest_roster
from tests.test_roster_watch import roster_text


class HistoryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        self.db = History(self.folder / 'history.sqlite3')
        self.path = self.folder / 'Gamelog_1.log'

    def data(self, fight=10, **kwargs):
        row, _ = latest_roster(roster_text(fight, **kwargs), self.path)
        return dict(row.data(), match_state='ended')

    def read(self, owner='99'):
        return self.db.read(dict(op='history_read', owner=owner))

    def test_rescan_and_rename(self):
        data = self.data()
        data['row_players'][0]['name'] = '雪★'
        self.assertTrue(self.db.record(data))
        self.assertFalse(self.db.record(data))
        later = dict(self.data(11), timestamp='2026-11-01 12:00:00')
        self.db.record(later)
        self.assertEqual(self.db.previous(later)['100'], (1, False))
        self.assertEqual([r['name'] for r in self.read()['rows'] if r['player']=='100'], ['Enemy0','雪★'])
        self.assertEqual(self.db.previous(data)['100'], (0, False))

    def test_verified_ratings_survive_an_older_scan(self):
        data = self.data()
        rating = core.Result('Enemy0',player_id='100',match_report_id='10',match_elo_before=1700,match_elo_after=1710)
        self.db.record(data, {'100':rating,'101':rating})
        self.db.record(dict(data,match_state=''))
        rows = {r['player']:r for r in self.read()['rows']}
        self.assertEqual(rows['100']['after'],1710)
        self.assertIsNone(rows['101']['after'])
        self.assertEqual(rows['100']['state'],'ended')

    def test_accounts_and_notes_isolated(self):
        self.db.record(self.data())
        self.db.record(self.data(12,own_id=77))
        self.db.read(dict(op='history_note',owner='99',player='100',note="test ' ⚑",starred=True))
        self.assertEqual(self.read()['notes'][0]['note'],"test ' ⚑")
        self.assertEqual(self.read('77')['notes'],[])
        self.assertEqual(len(self.read()['accounts']),2)
        self.assertEqual(self.db.previous(self.data())['100'],(0,True))

    def test_ignore_ocr_invalid_duplicate_and_cancelled(self):
        self.assertFalse(self.db.record(dict(self.data(),source_kind='image')))
        self.assertFalse(self.db.record(dict(self.data(),fight_id='')))
        data = self.data()
        data['row_players'][0]['id'] = 1
        self.assertFalse(self.db.record(data))
        self.db.record(dict(self.data(),match_state='likely_cancelled'))
        self.db.record(dict(self.data(11),match_state=''))
        later = dict(self.data(12), timestamp='2026-11-03 12:00:00')
        self.db.record(later)
        self.assertEqual(self.db.previous(later)['100'],(0,False))

    def test_archive_multiple_fights_and_repeat(self):
        self.path.write_text(roster_text(1) + roster_text(2,own_team='Bravo'))
        self.assertEqual(self.db.import_logs([self.folder],lambda _:None)['added'],2)
        self.assertEqual(self.db.import_logs([self.folder],lambda _:None)['added'],0)
        self.assertEqual(len(self.read()['rows']),20)

    def test_scan_opt_out_and_steam_mapping(self):
        engine = Engine(self.folder/'results')
        self.path.write_text(roster_text())
        with patch('engine_bridge.core.game_log_dirs',return_value=[self.folder]), patch('engine_bridge.core.steam_roots',return_value=[]):
            engine.handle(dict(op='scan',record_history=False))
            self.assertFalse(self.db.path.exists())
            engine.handle(dict(op='scan',record_history=True))
        with patch('engine_bridge.identities.get',side_effect=lambda pid:'76561198000000001' if pid=='100' else ''):
            result=engine.handle(dict(op='history_read'))
        self.assertEqual(result['steam'],{'100':'76561198000000001'})
        self.assertEqual(len(result['rows']),10)
