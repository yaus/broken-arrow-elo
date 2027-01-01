from dataclasses import asdict
from dataclasses import replace
from datetime import datetime
import base64
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

import broken_arrow_elo as core
from engine_bridge import Engine
from roster_watch import latest_roster
from tests.test_roster_watch import roster_text


class BridgeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.engine = Engine(self.folder / 'results')
        roster, _ = latest_roster(roster_text(), self.folder / 'Gamelog_1.log')
        self.data = roster.data()
        self.context = self.engine.context(self.data)

    def test_without_ocr_pack(self):
        with patch.object(core, "tesseract_binary", side_effect=core.ToolError("missing")):
            self.assertEqual(self.engine.handle(dict(op="hello"))["languages"], {})
            self.assertIn("roster", self.engine.handle(dict(op="scan", screenshots=False)))

    def test_session_full_stack_with_empty_remote_and_cancellation(self):
        text = ""
        for fid, minute, points in [(1, 5, 1000), (2, 15, 800)]:
            text += roster_text(fight=fid)
            text += f"Log: [NET_ROOM] | Action=Entered | RoomType=GameRoom | FightId={fid}\n"
            text += f"[2026-10-29 18:{minute:02d}:00.123]\nLog: [NET_ROOM] | Cause=MatchEnded | FightId={fid}\nLog: TOTAL POINTS: {points}\n"
        text += roster_text(fight=3, own_team="Bravo").replace("18:04:", "18:20:")
        file = self.folder / "game.log"
        file.write_text(text)
        ctx = self.engine.context(latest_roster(text, file)[0].data())
        local = ctx["session_history"]["own"]
        self.assertEqual((local["total"], local["skipped"]), (1, 1))
        self.assertEqual(local["links"], [dict(ids=ctx["own_player_ids"], count=1, score=None)])
        with patch.object(core.Lookup, "batrace_request") as api:
            with self.assertRaisesRegex(core.ToolError, "disabled"):
                self.engine.handle(dict(op="teammates", token=ctx["token"], third_party=True))
            api.assert_not_called()
        for changed in [text.replace("18:20:", "21:20:"),text.replace("ID: 4,", "ID: 44,", 2)]:
            file.write_text(changed)
            ctx = self.engine.context(latest_roster(changed, file)[0].data())
            self.assertFalse(ctx["session_history"]["own"]["links"])

    def test_default_does_not_query_community_or_cached_profiles(self):
        with patch('engine_bridge.query_players') as community, patch('engine_bridge.identities') as ids,              patch('engine_bridge.match_report.fetch_report', return_value={}):
            ids.get.return_value = None
            result = self.engine.handle(dict(op='lookup', both=True, token=self.context['token']))
            self.assertEqual(len(result['own']['results']), 5)
            self.assertTrue(all(r['status'] == 'limited' for r in result['results']))
            self.engine.handle(dict(op='own_lookup', third_party='true', token=self.context['token']))
            with self.assertRaises(core.ToolError):
                self.engine.handle(dict(op='teammates', token=self.context['token']))
            community.assert_not_called()
            ids.recent.assert_not_called()

    def test_restricted_client_only_accepts_game_https(self):
        with patch.object(self.engine.report_http.opener, 'open') as network:
            for url in ['https://barmory.net', 'https://api.brokenarrowgame.tech.example.com',
                        'http://api.brokenarrowgame.tech', 'https://battlegroup.website']:
                with self.assertRaises(core.ToolError):
                    self.engine.report_http.get(url)
            network.assert_not_called()

    def test_game_only_preserves_verified_stats(self):
        with patch('engine_bridge.identities') as ids, patch.object(self.engine.report_http, 'get') as network:
            ids.get.return_value = '76561198000000001'
            name = self.data['names'][0]
            network.return_value = dict(name=name, statisticByLobbyType=dict(Rating=dict(
                fightsCount=12, winsCount=7, losesCount=4, leavesCount=1)))
            result = self.engine.handle(dict(op='lookup', token=self.context['token'],
                enabled=[True, False, False, False, False]))
            network.assert_called_once_with('https://api.brokenarrowgame.tech/statistic/personal/76561198000000001')
            self.assertEqual(result['results'][0]['ranked_leaves'], 1)

    def test_combined_exact_lookup_isolates_teams_and_exports(self):
        events = []
        def fake(names, *args, exact_players, on_results, **kwargs):
            rows = [core.Result(p['name'], player_id=str(p['id']), elo=2000, status='current_elo') for p in exact_players]
            on_results(rows[:2], 2, 10)
            return rows
        with patch('engine_bridge.query_players', side_effect=fake):
            result = self.engine.handle(dict(op='lookup', third_party=True, both=True, token=self.context['token']), events.append)
        self.assertEqual([e['team'] for e in events], ['enemy', 'own'])
        for source, key in [(result, 'row_players'), (result['own'], 'own_players')]:
            self.assertEqual([r['player_id'] for r in source['results']], [str(p['id']) for p in self.data[key]])
            self.assertTrue(Path(source['json_path']).exists())

    def test_combined_lookup_rejects_overlapping_ids(self):
        self.data['own_players'][0]['id'] = self.data['row_players'][0]['id']
        with self.assertRaises(core.ToolError):
            self.engine.handle(dict(op='lookup', third_party=True, both=True, token=self.context['token']))

    def test_preview_is_saved_and_replaced_in_roster_order(self):
        events = []
        def fake(names, *args, exact_players, on_results, **kwargs):
            rows = [core.Result(p['name'], player_id=str(p['id']), elo=2100, status='current_elo') for p in exact_players]
            on_results(rows[:1], 1, 10)
            return rows
        with patch('engine_bridge.identities') as cache, patch('engine_bridge.query_players', side_effect=fake):
            cache.get.return_value = '76500000000000009'
            cache.recent.return_value = dict(elo=1950, provider='BattleGroup', retrieved_at=core.utc_now())
            result = self.engine.handle(dict(op='lookup', third_party=True, both=True, token=self.context['token']), events.append)
        self.assertEqual([e['completed'] for e in events], [0, 0, 1])
        self.assertEqual([r['elo'] for r in events[-1]['results']], [2100,1950,1950,1950,1950])
        self.assertTrue(all(r['status']=='saved_elo' for r in events[0]['results']))
        self.assertTrue(all(r['elo']==2100 for r in result['results']))

    def tearDown(self):
        self.temp.cleanup()

    def test_own_team_uses_five_exact_ids_including_self_and_saves_separately(self):
        players = self.data['own_players']
        self.assertEqual(len(players), 5)
        self.assertIn(self.data['own_id'], [p['id'] for p in players])
        self.assertTrue(all(p['team'] == self.data['own_team'] for p in players))
        rows = [core.Result(p['name'], player_id=str(p['id']), elo=2000, status='current_elo') for p in players]
        with patch('engine_bridge.query_players', return_value=rows) as query:
            result = self.engine.handle({'op': 'own_lookup', 'third_party': True, 'token': self.context['token']})
        self.assertEqual(query.call_args.kwargs['exact_players'], players)
        self.assertEqual(Path(result['json_path']).parent.name, 'own-team')
        saved = json.loads(Path(result['json_path']).read_text(encoding='utf-8'))
        self.assertEqual(saved['source']['team'], 'own')

    def test_own_team_rejects_missing_or_ambiguous_identity_without_api_calls(self):
        self.data['own_players'] = []
        with patch('engine_bridge.query_players') as query:
            with self.assertRaisesRegex(core.ToolError, 'five players'):
                self.engine.handle({'op': 'own_lookup', 'third_party': True, 'token': self.context['token']})
            query.assert_not_called()

    def test_lookup_preserves_row_ids_and_drops_id_when_name_is_edited(self):
        names = self.data['names'][:]
        names[0] = '★Edited👩\u200d🚀'
        rows = [core.Result(name, player_id=str(i), elo=2000, status='current_elo') for i, name in enumerate(names)]
        with patch('engine_bridge.query_players', return_value=rows) as query:
            result = self.engine.handle({'op': 'lookup', 'third_party': True, 'token': self.context['token'], 'names': names})
        self.assertIsNone(query.call_args.args[6][0])
        self.assertEqual(query.call_args.args[6][1]['id'], 101)
        self.assertEqual(result['results'][0]['queried_name'], names[0])
        saved = json.loads(Path(result['json_path']).read_text(encoding='utf-8'))
        self.assertIsNone(saved['screenshot'])
        self.assertEqual(saved['source']['type'], 'game_log')

    def test_duplicate_unicode_names_still_lookup_different_ids(self):
        self.data['names'][0] = self.data['names'][1] = '|||👑'
        self.data['row_players'][0]['name'] = self.data['row_players'][1]['name'] = '|||👑'
        with patch('engine_bridge.query_players', return_value=[]) as query:
            self.engine.handle({'op': 'lookup', 'third_party': True, 'token': self.context['token']})
        self.assertEqual(query.call_args.args[6][0]['id'], 100)
        self.assertEqual(query.call_args.args[6][1]['id'], 101)

    def test_single_edited_player_lookup_does_not_query_other_players(self):
        names = self.data['names'][:]
        names[2] = 'Corrected★玩家'
        with patch('engine_bridge.query_players', return_value=[]) as query:
            self.engine.handle({'op': 'lookup', 'third_party': True, 'token': self.context['token'], 'names': names,
                'enabled': [False, False, True, False, False]})
        self.assertEqual(query.call_args.args[0], ['Corrected★玩家'])
        self.assertEqual(query.call_args.args[6], [None])

    def test_invalid_levels_and_expired_context_do_not_send_api_requests(self):
        with patch('engine_bridge.query_players') as query:
            with self.assertRaisesRegex(core.ToolError, '1 to 100'):
                self.engine.handle({'op': 'lookup', 'third_party': True, 'token': self.context['token'], 'levels': [101, None, None, None, None]})
            with self.assertRaisesRegex(core.ToolError, 'expired'):
                self.engine.handle({'op': 'lookup', 'third_party': True, 'token': 'missing'})
            query.assert_not_called()

    def test_empty_name_is_reported_and_disabled_player_is_skipped(self):
        with patch('engine_bridge.query_players', return_value=[]) as query:
            result = self.engine.handle({'op': 'lookup', 'third_party': True, 'token': self.context['token'],
                'names': ['', 'Two', 'Three', 'Four', 'Five'], 'enabled': [True, False, True, True, True]})
        self.assertEqual(query.call_args.args[0], ['Three', 'Four', 'Five'])
        self.assertEqual(result['results'][0]['status'], 'name_unreadable')

    def test_card_previews_are_json_safe_and_keep_original_crop(self):
        data = {**self.data, 'crops': [Image.new('RGB', (320, 60), 'teal')]}
        description = self.engine.context(data)
        json.dumps(description, ensure_ascii=False)
        with Image.open(io.BytesIO(base64.b64decode(description['cards'][0]))) as card:
            self.assertEqual(card.size, (320, 60))

    def test_unchanged_scan_reuses_context_instead_of_expiring_current_roster(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'Gamelog_1.log')
        self.engine.watcher.notice = ''
        with patch.object(self.engine.watcher, 'poll', return_value=roster), \
                patch.object(core, 'steam_roots', return_value=[]), \
                patch.object(core, 'latest_screenshot', side_effect=core.ToolError('none')):
            a = self.engine.handle({'op': 'scan'})
            for _ in range(30):
                b = self.engine.handle({'op': 'scan'})
                self.assertEqual(a['roster']['token'], b['roster']['token'])
        self.assertEqual(len(self.engine.contexts), 2)

    def test_disabled_screenshot_watcher_skips_steam_images(self):
        with patch.object(core, 'steam_roots', return_value=[]), patch.object(core, 'latest_screenshot') as latest:
            result = self.engine.handle({'op': 'scan', 'logs': False, 'screenshots': False, 'automatic': True})
            self.assertIsNone(result['screenshot'])
            latest.assert_not_called()

    def test_paused_log_scan_does_not_read_game_logs(self):
        with patch.object(self.engine.watcher, 'poll') as poll, \
                patch.object(core, 'steam_roots', return_value=[]), \
                patch.object(core, 'latest_screenshot', side_effect=core.ToolError('none')):
            result = self.engine.handle({'op': 'scan', 'logs': False})
            self.assertIsNone(result['roster'])
            poll.assert_not_called()

    def test_recent_match_end_remains_available_when_roster_is_older_than_five_minutes(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'Gamelog_1.log')
        roster = replace(roster, match_state='likely_cancelled', match_state_reason='Early end', match_state_timestamp='2026-10-29 18:10:00.000')
        with patch.object(self.engine.watcher, 'poll', return_value=roster), \
             patch.object(core, 'steam_roots', return_value=[]), \
             patch.object(core, 'latest_screenshot', side_effect=core.ToolError('none')), \
             patch('freshness.time.time', return_value=datetime(2026, 10, 29, 18, 10).timestamp()):
            result = self.engine.handle({'op': 'scan', 'automatic': True})
        self.assertIsNone(result['roster'])
        self.assertEqual(result['match_status']['state'], 'likely_cancelled')
        self.assertEqual(result['match_status']['fight_id'], roster.fight_id)

    def test_automatic_scan_checks_event_timestamp_even_if_log_is_actively_updated(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'Gamelog_1.log')
        now = datetime(2026, 10, 29, 18, 10).timestamp()
        self.engine.watcher.notice = ''
        with patch.object(self.engine.watcher, 'poll', return_value=roster), \
                patch.object(core, 'steam_roots', return_value=[]), \
                patch.object(core, 'latest_screenshot', side_effect=core.ToolError('none')), \
                patch('freshness.time.time', return_value=now):
            automatic = self.engine.handle({'op': 'scan', 'automatic': True})
            self.assertIsNone(automatic['roster'])
            self.assertEqual(len(self.engine.contexts), 1)
            manual = self.engine.handle({'op': 'scan', 'automatic': False})
            self.assertIsNotNone(manual['roster'])
            fresh = replace(roster, timestamp='2026-10-29 18:09:00.000')
            self.engine.watcher.poll.return_value = fresh
            recent = self.engine.handle({'op': 'scan', 'automatic': True})
            self.assertIsNotNone(recent['roster'])
            from freshness import event_timestamp
            self.assertEqual(recent['roster']['captured_at_unix'], event_timestamp(fresh.timestamp))

    def test_automatic_image_is_rejected_before_ocr_but_manual_image_can_load(self):
        path = self.folder / '20261028120000_1.png'
        path.touch()
        with patch('engine_bridge.resolve_image', return_value=self.data) as ocr:
            with self.assertRaisesRegex(core.ToolError, '5-minute'):
                self.engine.handle({'op': 'image', 'path': str(path), 'automatic': True})
            ocr.assert_not_called()
            result = self.engine.handle({'op': 'image', 'path': str(path), 'automatic': False})
            self.assertEqual(len(result['names']), 5)
            ocr.assert_called_once()

    def test_automatic_scan_omits_old_screenshot_before_loading(self):
        path = self.folder / '20261028120000_1.png'
        path.touch()
        with patch.object(self.engine.watcher, 'poll', return_value=None), \
                patch.object(core, 'steam_roots', return_value=[]), \
                patch.object(core, 'latest_screenshot', return_value=path):
            self.assertIsNone(self.engine.handle({'op': 'scan', 'automatic': True})['screenshot'])
            self.assertIsNotNone(self.engine.handle({'op': 'scan', 'automatic': False})['screenshot'])


if __name__ == '__main__':
    unittest.main()
