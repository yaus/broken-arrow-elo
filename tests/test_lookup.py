from __future__ import annotations

import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import urllib.error

from PIL import Image

import broken_arrow_elo as app


STEAM = '76500000000000009'
PLAYER = {'id': 900001, 'name': 'Same Name', 'steam_id': STEAM}


class FakeHttp:
    def __init__(self, routes):
        self.routes = routes
        self.calls = []

    def get(self, url, headers=None, data=None):
        self.calls.append(url)
        if 'battlegroup.website' in url:
            value = self.routes.get('battlegroup.website', {'found': False})
            if isinstance(value, Exception):
                raise value
            return value
        for route, value in self.routes.items():
            if route in url:
                if isinstance(value, Exception):
                    raise value
                return value
        raise AssertionError('Unexpected network request: ' + url)


def provider(players=None, profile=None, stats=None, matches=None):
    return app.Lookup(FakeHttp({
        '/search?': {'players': [PLAYER] if players is None else players, 'count': len(players) if players is not None else 1},
        '/pulse': {'token': 'public-test-token'},
        '/steam': profile if profile is not None else {'id': 900001, 'steamId': STEAM, 'name': 'Same Name', 'rt': 2100.5, 'rtgms': 15},
        '/stats': stats if stats is not None else {'updateDate': '2026-10-28', 'statisticByLobbyType': {'Rating': {'fightsCount': 15}}},
        '/matches?': matches if matches is not None else {'matches': []},
    }))


class LookupTests(unittest.TestCase):
    def test_slow_profile_does_not_extend_history_timeout(self):
        for host, seconds in [('battlegroup.website',25), ('bot.batrace.top',8), ('barmory.net',20)]:
            with patch('urllib.request.urlopen') as opening:
                response = opening.return_value.__enter__.return_value
                response.read.return_value = b'{}'
                response.headers = {}
                app.HttpClient(delay=0).get('https://' + host + '/')
                self.assertEqual(opening.call_args.kwargs['timeout'], seconds)

    def test_missing_profile_id_uses_exact_identity_search(self):
        lookup = provider()
        lookup.http.routes['/900001/stb'] = {'id': 900001}
        lookup.http.routes['battlegroup.website'] = {'found': True, 'steam_id': STEAM,
            'user': {**PLAYER, 'steamId': STEAM, 'rating': 2001, 'ratedGames': 20}}
        self.assertEqual(lookup.lookup_id('Name', '900001')[0].elo, 2001)

    def test_outage_after_restart_uses_only_recent_matching_profile(self):
        from player_identity import IdentityCache
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp) / 'results' / 'own-team'
            folder.mkdir(parents=True)
            row = dict(player_id='900001', steam_id=STEAM, elo=2050.5, provider='BattleGroup',
                       status='current_elo', retrieved_at=app.utc_now(), ranked_leaves=3)
            path = folder / 'old.json'
            path.write_text(json.dumps({'results': [row]}))
            lookup = provider()
            lookup.identities = IdentityCache(temp)
            lookup.http.routes['/pulse'] = app.ToolError('offline')
            lookup.http.routes['/matches?'] = app.ToolError('offline')
            result, = lookup.lookup_id('Player', '900001')
            self.assertEqual((result.status, result.elo, result.retrieved_at, result.ranked_leaves),
                             ('saved_elo', 2050.5, row['retrieved_at'], None))
            self.assertIsNone(lookup.identities.recent('900001', '76500000000000008'))
            for stamp in ('2000-01-01T00:00:00Z', '2099-01-01T00:00:00Z', 'bad'):
                row['retrieved_at'] = stamp
                path.write_text(json.dumps({'results': [row]}))
                self.assertIsNone(IdentityCache(temp).recent('900001', STEAM))

    def test_previous_timeout_does_not_skip_next_roster_profile(self):
        lookup = provider()
        lookup.battlegroup_connection_error = 'previous timeout'
        lookup.http.routes['/900001/stb'] = {'id': 900001, 'steamId': STEAM}
        lookup.http.routes['battlegroup.website'] = {'found': True, 'steam_id': STEAM,
            'user': {**PLAYER, 'steamId': STEAM, 'rating': 2099, 'ratedGames': 55}}
        row, = lookup.lookup_id('Same Name', '900001')
        self.assertEqual((row.provider, row.elo), ('BattleGroup', 2099))

    def test_batrace_timeout_switches_to_working_host_for_following_requests(self):
        http = FakeHttp({'bot.batrace.top': app.ProviderConnectionError('timed out'),
                         'dash.batrace.top': {'players': [], 'count': 0}})
        lookup = app.Lookup(http)
        lookup.search('Some player')
        lookup.search('Another player')
        self.assertEqual([app.urllib.parse.urlsplit(url).hostname for url in http.calls],
                         ['bot.batrace.top', 'dash.batrace.top', 'dash.batrace.top'])

    def test_screenshot_cannot_confirm_local_team_as_enemy(self):
        from tests.test_roster_watch import roster_text
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            (folder / 'match.log').write_text(roster_text(own_team='Bravo'), encoding='utf-8')
            screenshot = folder / '20261029180400_1.jpg'
            allies = ['Me', 'Ally1', 'Ally2', 'Ally3', 'Ally4']
            enemies = [f'Enemy{i}' for i in range(5)]
            self.assertEqual(app.correlate_roster(allies, screenshot, [folder])[1], {})
            self.assertEqual(len(app.correlate_roster(enemies, screenshot, [folder])[1]), 5)

    def test_unknown_roster_id_resolves_through_exact_search_when_barmory_is_blocked(self):
        from player_identity import IdentityCache
        with tempfile.TemporaryDirectory() as temp:
            lookup = provider()
            lookup.identities = IdentityCache(temp)
            lookup.http.routes['/pulse'] = app.ToolError('BArmory HTTP 403')
            lookup.http.routes['battlegroup.website'] = {'found': True, 'steam_id': STEAM,
                'user': {'id': 900001, 'steamId': STEAM, 'name': 'Renamed Player', 'rating': 2300,
                         'level': 70, 'ratedGames': 500}}
            row = lookup.lookup_id('Old Name', '900001')[0]
            self.assertEqual((row.provider, row.elo, row.match_type), ('BattleGroup', 2300, 'local roster ID'))
            self.assertEqual(lookup.identities.get('900001'), STEAM)
            self.assertTrue(any('q=900001' in url for url in lookup.http.calls))

    def test_same_name_different_game_id_cannot_supply_roster_steam_identity(self):
        lookup = provider(players=[{**PLAYER, 'id': 999}], matches={'matches': [
            {'matchId': 5, 'data': {'EndTime': 2000, 'Data': {'900001': {'NewRating': 1600}}}}]})
        lookup.http.routes['/pulse'] = app.ToolError('BArmory HTTP 403')
        row = lookup.lookup_id('Same Name', '900001')[0]
        self.assertEqual((row.status, row.elo), ('historical_fallback', 1600))
        self.assertFalse(any('battlegroup.website' in url for url in lookup.http.calls))

    def test_fallback_skips_newer_custom_unrated_and_future_matches(self):
        def match(fid, end, old, new, ranked=None):
            data = {'EndTime': end, 'Data': {'900001': {'OldRating': old, 'NewRating': new}}}
            if ranked is not None:
                data['IsRanked'] = ranked
            return {'matchId': fid, 'data': data}
        matches = [match(1, 1000, 1500, 1510), match(2, 2000, 0, 0),
                   match(3, 3000, 1500, 1700, False), match(4, app.time.time() + 86400, 3000, 4000)]
        lookup = provider(profile=app.ToolError('offline'), matches={'matches': matches})
        row = lookup.candidate(PLAYER)
        self.assertEqual(row.elo, 1510)
        self.assertEqual(row.history_evidence, 'Recorded match 1')
        self.assertTrue(any('limit=30' in url for url in lookup.http.calls))

    def test_custom_history_without_ranked_rating_is_not_zero_elo(self):
        row = provider(profile=app.ToolError('offline'), matches={'matches': [
            {'matchId': 5, 'data': {'EndTime': 2000, 'Data': {'900001': {'OldRating': 0, 'NewRating': 0}}}}]}).candidate(PLAYER)
        self.assertEqual(row.status, 'rating_unavailable')
        self.assertIsNone(row.elo)

    def test_30_day_winrate_is_barmory_only_and_denial_does_not_use_batrace(self):
        lookup = provider()
        lookup.http.routes['/pulse'] = app.ToolError('BArmory denied access (HTTP 403 for /pulse).')
        row = app.Result('Player', player_id='900001', map_wins=20, map_losses=10)
        lookup.ranked_winrate(row)
        self.assertEqual((row.winrate_source, row.winrate_days), ('BArmory', 30))
        self.assertIsNone(row.winrate_wins)
        self.assertIsNone(row.winrate_losses)
        self.assertIn('HTTP 403', row.winrate_note)
        self.assertTrue(all('barmory.net' in url for url in lookup.http.calls))

    def test_lifetime_counters_are_not_relabelled_as_30_day_winrate(self):
        lookup = provider(stats={'statisticByLobbyType': {'Rating': {'fightsCount': 200, 'winsCount': 100, 'losesCount': 100}}})
        row = app.Result('Player', player_id='900001')
        lookup.ranked_winrate(row)
        self.assertIsNone(row.winrate_wins)
        self.assertIn('lifetime', row.winrate_note)
        self.assertIn('date-bounded', row.winrate_note)

    def test_alternative_api_validates_both_ids_and_requires_ranked_history(self):
        payload = {'found': True, 'steam_id': STEAM, 'user': {'id': 900001, 'steamId': STEAM,
                   'name': 'Same Name', 'rating': 2222.5, 'level': 100, 'ratedGames': 50}}
        lookup = provider()
        lookup.http.routes['battlegroup.website'] = payload
        row = lookup.candidate(PLAYER)
        self.assertEqual((row.elo, row.provider, row.tracker_level), (2222.5, 'BattleGroup', 100))
        self.assertIsNone(row.ranked_leaves)
        self.assertFalse(any('/pulse' in url for url in lookup.http.calls))
        for field, value in [('id', 999), ('steamId', '76561190000000000'), ('ratedGames', 0), ('rating', None)]:
            with self.subTest(field=field):
                lookup = provider()
                lookup.http.routes['battlegroup.website'] = {**payload, 'user': {**payload['user'], field: value}}
                self.assertEqual(lookup.candidate(PLAYER).provider, 'BArmory')

    def test_cached_game_id_uses_alternative_without_barmory_or_name_search(self):
        from player_identity import IdentityCache
        with tempfile.TemporaryDirectory() as temp:
            lookup = provider()
            lookup.identities = IdentityCache(temp)
            lookup.identities.put('900001', STEAM)
            lookup.http.routes['battlegroup.website'] = {'found': True, 'steam_id': STEAM,
                'user': {'id': 900001, 'steamId': STEAM, 'name': 'Renamed', 'rating': 2222.5, 'level': 63, 'ratedGames': 50}}
            row = lookup.lookup_id('Old Name', '900001')[0]
            self.assertEqual((row.provider, row.match_type, row.matched_name), ('BattleGroup', 'local roster ID', 'Renamed'))
            self.assertEqual(len(lookup.http.calls), 1)

    def test_barmory_access_denied_is_explained_without_retry(self):
        error = urllib.error.HTTPError('https://barmory.net/pulse', 403, 'Forbidden', {}, None)
        try:
            with patch.object(app.urllib.request, 'urlopen', side_effect=error) as open_request:
                with self.assertRaisesRegex(app.ToolError, 'BArmory denied access.*HTTP 403'):
                    app.HttpClient(delay=0).get('https://barmory.net/pulse', data={})
                self.assertEqual(open_request.call_count, 1)
        finally:
            error.close()

    def test_access_denied_preserves_verified_historical_rating_without_deserter_counts(self):
        matches = {'matches': [{'matchId': 1, 'data': {'EndTime': 2000, 'Data': {'900001': {'NewRating': 1500}}}}]}
        lookup = provider(matches=matches)
        lookup.http.routes['/pulse'] = app.ToolError('BArmory denied access (HTTP 403 for /pulse).')
        row = lookup.lookup_id('Same Name', '900001')[0]
        self.assertEqual((row.status, row.elo, row.match_type), ('historical_fallback', 1500, 'local roster ID'))
        self.assertIn('HTTP 403', row.note)
        self.assertIsNone(row.ranked_games)
        self.assertIsNone(row.ranked_leaves)

    def test_ranked_deserter_counts_use_rating_lobby_and_survive_cache(self):
        lookup = provider(stats={'statisticByLobbyType': {
            'Rating': {'fightsCount': 666, 'leavesCount': 5},
            'Custom': {'fightsCount': 100, 'leavesCount': 40}}})
        for row in [lookup.candidate(PLAYER), lookup.candidate(PLAYER)]:
            self.assertEqual((row.ranked_games, row.ranked_leaves), (666, 5))

    def test_missing_or_invalid_deserter_counts_remain_unknown(self):
        for values in [{}, {'fightsCount': 20}, {'fightsCount': 0, 'leavesCount': 0},
                       {'fightsCount': 5, 'leavesCount': 6}, {'fightsCount': 5, 'leavesCount': -1},
                       {'fightsCount': 5, 'leavesCount': 1.5}, {'fightsCount': 5, 'leavesCount': False}]:
            with self.subTest(values=values):
                row = provider(stats={'statisticByLobbyType': {'Rating': values}}).candidate(PLAYER)
                self.assertIsNone(row.ranked_games)
                self.assertIsNone(row.ranked_leaves)
        row = provider(stats={'statisticByLobbyType': {'Rating': {'fightsCount': 5, 'leavesCount': 0}}}).candidate(PLAYER)
        self.assertEqual(row.ranked_leaves, 0)

    def test_provider_version_upgrade_retries_public_session_once(self):
        lookup = app.Lookup()
        with patch.object(lookup.http, 'get', side_effect=[app.ProviderUpgradeRequired('HTTP 426'), {'token': 'test-token'}]) as get, \
             patch.object(app, 'refresh_barmory_version', return_value='1.2.1-5') as refresh:
            lookup.start_barmory()
        self.assertEqual(get.call_count, 2)
        refresh.assert_called_once()
        self.assertEqual(lookup.barmory_headers['X-Barmory-Version'], '1.2.1-5')

    def test_version_discovery_reads_official_client_metadata(self):
        documents = ['<script src="/assets/index-test.js"></script>',
                     'import{a}from"./Server-test.js";',
                     'var header=`X-Barmory-Version`,version=`1.2.1-5`;']
        with patch.object(app, 'BARMORY_CLIENT_VERSION', '1.2.1-4'), \
             patch.object(app, '_public_barmory_text', side_effect=documents) as fetch:
            self.assertEqual(app.refresh_barmory_version('1.2.1-4'), '1.2.1-5')
        self.assertEqual(fetch.call_count, 3)
        self.assertTrue(all(call.args[0].startswith('https://www.barmory.net/') for call in fetch.call_args_list))

    def test_rejected_upgrade_does_not_retry_forever(self):
        lookup = app.Lookup()
        with patch.object(lookup.http, 'get', side_effect=app.ProviderUpgradeRequired('HTTP 426')) as get, \
             patch.object(app, 'refresh_barmory_version', return_value='1.2.1-5'):
            for _ in range(2):
                with self.assertRaises(app.ToolError):
                    lookup.start_barmory()
        self.assertEqual(get.call_count, 2)

    def test_exact_id_fallback_preserves_the_provider_failure_reason(self):
        matches = {'matches': [{'matchId': 1, 'data': {'EndTime': 2000, 'Data': {'900001': {'NewRating': 1500}}}}]}
        lookup = provider(matches=matches)
        lookup.http.routes['/pulse'] = app.ToolError('BArmory client update required (HTTP 426).')
        row = lookup.lookup_id('Same Name', '900001')[0]
        self.assertEqual(row.status, 'historical_fallback')
        self.assertIn('HTTP 426', row.note)
        self.assertNotIn('has no usable SteamID64', row.note)

    def test_decorative_unicode_is_not_flattened_to_plain_letters_for_identity(self):
        for decorated, plain in [('Ⓐce', 'Ace'), ('Ａce', 'Ace'), ('𝔸ce', 'Ace'), ('①', '1')]:
            with self.subTest(name=decorated):
                self.assertNotEqual(app.normalized(decorated), app.normalized(plain))
        self.assertEqual(app.normalized('Café'), app.normalized('Cafe\u0301'))

    def test_unicode_symbol_names_survive_api_search_and_exports(self):
        from urllib.parse import parse_qs, urlsplit
        names = ['★彡玩家彡★', '👩\u200d🚀', '|||', '⚔️𝔸ce♛', 'Игрок・玩家・لاعب']
        for name in names:
            with self.subTest(name=name):
                http = FakeHttp({'/search?': {'players': [], 'count': 0}})
                app.Lookup(http).lookup(name)
                self.assertEqual(parse_qs(urlsplit(http.calls[0]).query)['q'], [name])
                self.assertEqual(app.name_forms(name), [name])
                with tempfile.TemporaryDirectory() as folder:
                    paths = app.save_results([app.Result(name, matched_name=name)], None, Path(folder))
                    saved = json.loads(paths[0].read_text(encoding='utf-8'))
                    self.assertEqual(saved['results'][0]['queried_name'], name)
                    with paths[1].open(encoding='utf-8-sig', newline='') as handle:
                        self.assertEqual(next(csv.DictReader(handle))['matched_name'], name)

    def test_ambiguous_names_keep_all_candidates_with_history(self):
        other = {**PLAYER, 'id': 44, 'steam_id': None, 'name': 'Same Name extra'}
        matches = {'matches': [{'matchId': '9', 'data': {'EndTime': 1793152180, 'Data': {'44': {'Name': 'Same Name extra', 'NewRating': 1400}}}}]}
        lookup = provider(players=[PLAYER, other], matches=matches)
        rows = lookup.lookup('Same Name')
        self.assertEqual(len(rows), 2)
        self.assertEqual([r.match_type for r in rows], ['exact', 'approximate'])
        self.assertEqual([r.elo for r in rows], [2100.5, 1400])
        self.assertEqual(rows[1].status, 'historical_fallback')

    def test_no_history_excluded_even_if_profile_has_rating(self):
        lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'rt': 1234, 'rtgms': 0},
                          stats={'statisticByLobbyType': {}})
        row = lookup.lookup('Same Name')[0]
        self.assertEqual(row.status, 'no_recorded_history')
        self.assertIsNone(row.elo)
        self.assertEqual(row.player_id, '')

    def test_provider_failure_is_not_no_history(self):
        row = provider(profile=app.ToolError('blocked')).lookup('Same Name')[0]
        self.assertEqual(row.status, 'lookup_failed')
        self.assertIn('blocked', row.note)

    def test_search_failure_is_not_no_matches(self):
        lookup = app.Lookup(FakeHttp({'/search?': app.ToolError('offline')}))
        self.assertEqual(lookup.lookup('Name')[0].status, 'lookup_failed')

    def test_empty_search(self):
        self.assertEqual(provider(players=[]).lookup('Name')[0].status, 'no_matches')

    def test_zero_rating_valid_with_history(self):
        lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name', 'rt': 0, 'rtgms': 1})
        self.assertEqual(lookup.lookup('Same Name')[0].elo, 0)

    def test_missing_rating_with_confirmed_history(self):
        lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name', 'rtgms': 1})
        self.assertEqual(lookup.lookup('Same Name')[0].status, 'rating_unavailable')

    def test_ranked_count_proves_history_if_statistics_unavailable(self):
        row = provider(stats=app.ToolError('stats offline')).lookup('Same Name')[0]
        self.assertEqual(row.status, 'current_elo')
        self.assertEqual(row.data_timestamp, '')

    def test_custom_matches_qualify(self):
        lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'rt': 1200, 'rtgms': 0},
                          stats={'statisticByLobbyType': {'Custom': {'fightsCount': 4}}})
        self.assertEqual(lookup.lookup('Same Name')[0].history_evidence, '4 recorded games')

    def test_mismatched_history_player_not_accepted(self):
        row = provider(profile=app.ToolError('blocked'), matches={'matches': [
            {'matchId': 5, 'data': {'Data': {'999': {'NewRating': 2000}}}}]}).lookup('Name')[0]
        self.assertEqual(row.status, 'lookup_failed')
        self.assertIsNone(row.elo)

    def test_historical_rating_uses_newest_match_and_has_timestamp(self):
        matches = {'matches': [
            {'matchId': 1, 'data': {'EndTime': 1000, 'Data': {'900001': {'NewRating': 1400}}}},
            {'matchId': 2, 'data': {'EndTime': 2000, 'Data': {'900001': {'NewRating': 1500}}}},
        ]}
        row = provider(profile=app.ToolError('blocked'), matches=matches).lookup('Name')[0]
        self.assertEqual(row.status, 'historical_fallback')
        self.assertEqual(row.elo, 1500)
        self.assertIn('1970-', row.data_timestamp)

    def test_search_limit_not_silently_hidden(self):
        players = [{**PLAYER, 'id': i} for i in range(20)]
        lookup = provider(players=players)
        _players, note = lookup.search('Name')
        self.assertIn('20-candidate limit', note)

    def test_unicode_export_and_separate_candidate_rows(self):
        with tempfile.TemporaryDirectory() as temp:
            rows = [app.Result('汐沫', matched_name='=HYPERLINK("bad")', elo=1000),
                    app.Result('汐沫', matched_name='汐沫', elo=2000)]
            json_path, csv_path = app.save_results(rows, Path('image.png'), Path(temp))
            data = json.loads(json_path.read_text(encoding='utf-8'))
            self.assertEqual(data['results'][0]['queried_name'], '汐沫')
            self.assertEqual(len(data['results']), 2)
            with csv_path.open(encoding='utf-8-sig', newline='') as handle:
                exported = list(csv.DictReader(handle))
            self.assertTrue(exported[0]['matched_name'].startswith("'="))
            self.assertEqual(exported[1]['matched_name'], '汐沫')

    def test_latest_screenshot_across_accounts_excludes_thumbnails(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            first = root / 'userdata/1/760/remote/1604270/screenshots/a.jpg'
            second = root / 'userdata/2/760/remote/1604270/screenshots/b.png'
            thumbnail = first.parent / 'thumbnails/later.jpg'
            for path in [first, second, thumbnail]:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.touch()
            import os
            for index, path in enumerate([first, second, thumbnail]):
                os.utime(path, (1000 + index, 1000 + index))
            self.assertEqual(app.latest_screenshot([root]), second)

    def test_no_screenshots_actionable_error(self):
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaisesRegex(app.ToolError, 'F12'):
                app.latest_screenshot([Path(temp)])

    def test_crop_scales_with_resolution(self):
        for size in [(2048, 1152), (3840, 2160), (1920, 1080)]:
            crop = app.scaled_crop(Image.new('RGB', size), (1536, 288, 1792, 576))
            self.assertEqual(crop.size, (round(256 * size[0] / 2048), round(288 * size[1] / 1152)))

    def test_long_rate_limit_does_not_block_or_retry_early(self):
        failure = urllib.error.HTTPError('https://example.test/test', 429, 'rate limited', {'Retry-After': '120'}, None)
        with patch('urllib.request.urlopen', side_effect=failure) as opener:
            client = app.HttpClient(delay=0)
            with self.assertRaisesRegex(app.ToolError, 'rate limit'):
                client.get('https://example.test/test')
            with self.assertRaisesRegex(app.ToolError, 'rate-limited'):
                client.get('https://example.test/other')
            self.assertEqual(opener.call_count, 1)

    def test_missing_ocr_language_is_actionable(self):
        with patch('subprocess.run') as run:
            run.return_value.stdout = 'List of languages:\neng\n'
            with self.assertRaisesRegex(app.ToolError, 'chi_sim'):
                app.extract_names(Path('not-read.jpg'), Path('tesseract.exe'))

    def test_wrong_layout_is_rejected_before_player_ocr(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'wrong.png'
            Image.new('RGB', (1920, 1080)).save(path)
            with patch('subprocess.run') as run, patch.object(app, 'run_ocr', return_value='MAIN MENU') as ocr:
                run.return_value.stdout = 'eng\nchi_sim\n'
                with self.assertRaisesRegex(app.ToolError, 'map-vote'):
                    app.extract_names(path, Path('tesseract.exe'))
                self.assertEqual(ocr.call_count, 5)

    def test_ultrawide_layout_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'wide.png'
            Image.new('RGB', (2560, 1080)).save(path)
            with patch('subprocess.run') as run:
                run.return_value.stdout = 'eng\nchi_sim\n'
                with self.assertRaisesRegex(app.ToolError, '16:9'):
                    app.extract_names(path, Path('tesseract.exe'))

    def test_letterboxed_game_view_is_trimmed_without_stretching(self):
        image = Image.new('RGB', (1280, 800))
        image.paste(Image.new('RGB', (1280, 720), 'white'), (0, 40))
        self.assertEqual(app.prepare_screenshot(image).size, (1280, 720))
        self.assertEqual(app.prepare_screenshot(Image.new('RGB', (1280, 800), 'white')).size, (1280, 800))

    def test_small_complete_game_view_uses_scaled_card_geometry(self):
        image = Image.new('RGB', (640, 360))
        with patch.object(app, 'mapvote_banners', return_value=True):
            self.assertEqual(app.detect_layout(image, Path('unused')), app.PLANNING_CARDS)

    def test_scoreboard_and_results_require_both_team_headers(self):
        picture = Image.new('RGB', (2048, 1152))
        for labels, expected in [(['', 'FRIENDLY FORCES', 'ENEMY FORCES'], app.SCOREBOARD),
                                 (['', '', '', 'FRIENDLY FORCES', 'ENEMY FORCES'], app.RESULTS)]:
            with self.subTest(layout=expected.name), patch.object(app, 'run_ocr', side_effect=labels):
                self.assertEqual(app.detect_layout(picture, Path('unused')), expected)
        with patch.object(app, 'run_ocr', side_effect=['', 'FRIENDLY FORCES', '', '', 'ENEMY FORCES']):
            with self.assertRaisesRegex(app.ToolError, 'No complete enemy'):
                app.detect_layout(picture, Path('unused'))

    def test_shifted_planning_cards_use_their_own_row_positions(self):
        from PIL import ImageDraw
        for size in [(2048, 1152), (3840, 2160)]:
            picture = Image.new('RGB', (2048, 1152))
            draw = ImageDraw.Draw(picture)
            draw.rectangle((174, 164, 208, 197), fill=(30, 180, 240))
            draw.rectangle((1540, 164, 1573, 197), fill=(240, 30, 30))
            picture = picture.resize(size)
            with self.subTest(size=size), patch.object(app, 'run_ocr') as ocr:
                self.assertEqual(app.detect_layout(picture, Path('unused')), app.PLANNING_CARDS)
                ocr.assert_not_called()
        # Avatars can have the same colors at the standard header position;
        # the actual shifted headers must take precedence.
        with patch.object(app, 'mapvote_banners', return_value=True):
            self.assertEqual(app.detect_layout(picture, Path('unused')), app.PLANNING_CARDS)

    def test_scoreboard_player_crops_follow_detected_layout_at_two_resolutions(self):
        for size in [(2048, 1152), (3840, 2160)]:
            with self.subTest(size=size), tempfile.TemporaryDirectory() as temp:
                path = Path(temp) / 'scores.png'
                Image.new('RGB', size).save(path)
                with patch('subprocess.run') as run, patch.object(app, 'detect_layout', return_value=app.SCOREBOARD), \
                        patch.object(app, 'read_name_candidates', return_value=[app.Reading('Player', 90, 'eng')]) as read:
                    run.return_value.stdout = 'eng\nchi_sim\n'
                    names, crops = app.extract_names(path, Path('unused'))
                    self.assertEqual(names, ['Player'] * 5)
                    self.assertEqual(len(crops), 5)
                    self.assertEqual(read.call_args.args[1].size, app.scaled_crop(Image.new('RGB', size), (1167, 210, 1355, 238)).size)

    def test_header_ocr_receives_enhanced_image(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'screen.png'
            Image.new('RGB', (1920, 1080)).save(path)
            enhanced = Image.new('L', (100, 40), 255)
            enhanced.paste(0, (20, 10, 80, 30))
            with patch('subprocess.run') as run, patch.object(app, 'enhance_for_ocr', return_value=enhanced) as enhance, \
                    patch.object(app, 'run_ocr', return_value='VOTE FOR THE MAP') as ocr, \
                    patch.object(app, 'read_name_candidates', side_effect=[[app.Reading(name, 90, 'eng')] for name in 'ABCDE']):
                run.return_value.stdout = 'eng\nchi_sim\n'
                app.extract_names(path, Path('tesseract.exe'))
                self.assertEqual(enhance.call_count, 1)
                self.assertEqual(ocr.call_count, 1)
                self.assertTrue(all(call.args[1] is enhanced for call in ocr.call_args_list))

    def test_enhancement_suppresses_colored_background(self):
        from PIL import ImageDraw
        picture = Image.new('RGB', (190, 28), (220, 20, 20))
        draw = ImageDraw.Draw(picture)
        draw.rectangle((10, 8, 35, 20), fill=(240, 240, 235))
        enhanced = app.enhance_for_ocr(picture)
        self.assertEqual(enhanced.mode, 'L')
        self.assertIsNotNone(app.ImageOps.invert(enhanced).getbbox())
        self.assertLess(enhanced.width, 950)
        blank = app.enhance_for_ocr(Image.new('RGB', (190, 28), (220, 20, 20)))
        self.assertIsNone(app.ImageOps.invert(blank).getbbox())

    def test_roster_corrects_chinese_name_and_supplies_exact_id(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            names = ['JUDHenchman', 'Ahmad11', '汐泺', 'CUSO4', 'TRIGO']
            lines = ['[2026-10-27 21:55:31.007]', 'Log: Player list: ']
            lines += [f'ID: {i+1}, Name: Ally{i}, Team: Alpha' for i in range(5)]
            lines += [f'ID: {i+100}, Name: {name}, Team: Bravo' for i, name in enumerate(names)]
            (folder / 'match.log').write_text('\n'.join(lines), encoding='utf-8')
            raw = ['JUDHenchman', 'Ahmad11', '汐泊', 'CUSO4', 'TRICO']
            corrected, players, log = app.correlate_roster(raw, folder / '20261027215435_1.jpg', [folder])
            self.assertEqual(corrected, names)
            self.assertEqual(players['汐泺']['id'], 102)
            self.assertTrue(log.endswith('match.log'))

    def test_roster_requires_time_and_name_corroboration(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            lines = ['[2026-10-27 21:55:31.007]', 'Log: Player list: ']
            lines += [f'ID: {i+1}, Name: Player{i}, Team: Alpha' for i in range(5)]
            lines += [f'ID: {i+100}, Name: Enemy{i}, Team: Bravo' for i in range(5)]
            (folder / 'match.log').write_text('\n'.join(lines), encoding='utf-8')
            raw = ['Enemy0', 'Enemy1', 'Unknown', 'Unknown2', 'Unknown3']
            self.assertEqual(app.correlate_roster(raw, folder / '20261027215435_1.jpg', [folder])[1], {})
            raw = ['Enemy0', 'Enemy1', 'Enemy2', 'Enemy3', 'Enemy4']
            self.assertEqual(app.correlate_roster(raw, folder / '20261027210000_1.jpg', [folder])[1], {})

    def test_exact_game_id_bypasses_ambiguous_nickname_search(self):
        lookup = provider()
        lookup.http.routes['/900001/stb'] = {'id': 900001, 'steamId': STEAM}
        row = lookup.lookup_id('Same Name', '900001')[0]
        self.assertEqual(row.elo, 2100.5)
        self.assertEqual(row.match_type, 'local roster ID')
        self.assertFalse(any('bot.batrace.top/api/players/search?' in url for url in lookup.http.calls))

    def test_screenshot_level_matches_zero_based_tracker_level(self):
        lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name', 'lvl': 39, 'rt': 2100, 'rtgms': 15})
        row = lookup.lookup('Same Name', 40)[0]
        self.assertEqual((row.screenshot_level, row.tracker_level, row.level_match), (40, 40, 'match'))

    def test_unique_exact_name_and_level_gets_estimated_99_confidence(self):
        row = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name', 'lvl': 39,
                                'rt': 2100, 'rtgms': 15}).lookup('Same Name', 40)[0]
        self.assertEqual(row.match_confidence, 99)
        self.assertIn('not measured accuracy', row.confidence_basis)

    def test_name_only_or_nearby_level_does_not_get_99(self):
        for level in (None, 39, 42, 50):
            lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name',
                                       'lvl': 39, 'rt': 2100, 'rtgms': 15})
            self.assertIsNone(lookup.lookup('Same Name', level)[0].match_confidence)

    def test_duplicate_exact_name_and_level_remains_ambiguous(self):
        lookup = provider(players=[PLAYER, {**PLAYER, 'id': 44}])
        candidates = [app.Result('', matched_name='Same Name', player_id=str(pid),
                     tracker_level=40, status='current_elo') for pid in (900001, 44)]
        with patch.object(lookup, 'candidate', side_effect=candidates):
            rows = lookup.lookup('Same Name', 40)
        self.assertEqual(len(rows), 2)
        self.assertTrue(all(r.match_confidence is None for r in rows))
        self.assertTrue(all('Ambiguous' in r.confidence_basis for r in rows))

    def test_unresolved_same_name_candidate_prevents_99(self):
        lookup = provider(players=[PLAYER, {**PLAYER, 'id': 44}])
        candidates = [app.Result('', matched_name='Same Name', player_id='900001', tracker_level=40, status='current_elo'),
                      app.Result('', matched_name='Same Name', player_id='44', status='lookup_failed')]
        with patch.object(lookup, 'candidate', side_effect=candidates):
            rows = lookup.lookup('Same Name', 40)
        self.assertTrue(all(r.match_confidence is None for r in rows))

    def test_truncated_search_prevents_99(self):
        lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name', 'lvl': 39,
                                  'rt': 2100, 'rtgms': 15})
        lookup.http.routes['/search?']['count'] = 25
        self.assertIsNone(lookup.lookup('Same Name', 40)[0].match_confidence)

    def test_approximate_name_is_not_upgraded_by_a_matching_level(self):
        row = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name extra',
                                'lvl': 39, 'rt': 2100, 'rtgms': 15}).lookup('Same Name', 40)[0]
        self.assertEqual(row.match_type, 'approximate')
        self.assertIsNone(row.match_confidence)

    def test_level_mismatch_does_not_override_exact_roster_id(self):
        lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name', 'lvl': 44, 'rt': 2100, 'rtgms': 15})
        lookup.http.routes['/900001/stb'] = {'id': 900001, 'steamId': STEAM}
        row = lookup.lookup_id('Same Name', '900001', screenshot_level=40)[0]
        self.assertEqual(row.level_match, 'mismatch')
        self.assertEqual(row.match_type, 'local roster ID')
        self.assertEqual(row.player_id, '900001')
        self.assertIn('remains authoritative', row.note)

    def test_same_name_exact_level_match_removes_mismatches(self):
        lookup = provider(players=[PLAYER, {**PLAYER, 'id': 44}])
        candidates = [app.Result('', matched_name='Same Name', player_id='900001', tracker_level=20, status='current_elo'),
                      app.Result('', matched_name='Same Name', player_id='44', tracker_level=40, status='current_elo')]
        with patch.object(lookup, 'candidate', side_effect=candidates):
            rows = lookup.lookup('Same Name', 40)
        self.assertEqual([row.player_id for row in rows], ['44'])
        self.assertEqual([row.level_match for row in rows], ['match'])

    def test_missing_tracker_level_is_unknown_not_mismatch(self):
        row = provider().lookup('Same Name', 40)[0]
        self.assertEqual(row.level_match, 'unknown')
        self.assertIsNone(row.tracker_level)

    def test_unreadable_screenshot_level_is_not_checked(self):
        row = provider(profile={'id': 900001, 'steamId': STEAM, 'name': 'Same Name', 'lvl': 39, 'rtgms': 15}).lookup('Same Name')[0]
        self.assertEqual(row.level_match, 'not checked')

    def test_display_level_conversion_caps_at_100(self):
        self.assertEqual(app.displayed_level(0), 1)
        self.assertEqual(app.displayed_level(99), 100)
        self.assertEqual(app.displayed_level(100), 100)
        self.assertEqual(app.displayed_level(150), 100)
        self.assertIsNone(app.displayed_level(None))
        self.assertIsNone(app.displayed_level(-1))

    def test_level_ocr_is_strict_about_digits(self):
        self.assertEqual(app.parse_level('94'), 94)
        self.assertEqual(app.parse_level('100'), 100)
        for raw in ('AO', '', 'lvl 40', '0', '101', '1000'):
            self.assertIsNone(app.parse_level(raw))

    def test_small_level_differences_are_possible_matches_in_both_directions(self):
        for tracker in (38, 39, 41, 42):
            row = app.compare_level(app.Result('Player', tracker_level=tracker), 40)
            self.assertEqual(row.level_match, 'possible match')
            self.assertIn('delayed tracker', row.note)

    def test_exact_level_match_hides_nearby_unknown_and_mismatched_levels(self):
        lookup = provider(players=[{**PLAYER, 'id': i} for i in range(4)])
        candidates = [app.Result('', matched_name='Same Name', player_id=str(i), tracker_level=level, status='current_elo')
                      for i, level in enumerate((35, None, 42, 40))]
        with patch.object(lookup, 'candidate', side_effect=candidates):
            rows = lookup.lookup('Same Name', 40)
        self.assertEqual([row.level_match for row in rows], ['match'])

    def test_without_exact_level_match_other_candidates_are_retained(self):
        lookup = provider(players=[{**PLAYER, 'id': i} for i in range(3)])
        candidates = [app.Result('', matched_name='Same Name', player_id=str(i), tracker_level=level, status='current_elo')
                      for i, level in enumerate((35, None, 42))]
        with patch.object(lookup, 'candidate', side_effect=candidates):
            rows = lookup.lookup('Same Name', 40)
        self.assertEqual([r.level_match for r in rows], ['possible match', 'unknown', 'mismatch'])

    def test_level_filter_retains_all_exact_level_candidates_across_names(self):
        lookup = provider(players=[{**PLAYER, 'id': i} for i in range(3)])
        candidates = [app.Result('', matched_name=name, player_id=str(i), tracker_level=level, status='current_elo')
                      for i, (name, level) in enumerate([('Same Name', 35), ('Same Name extra', 40), ('Same Name', 40)])]
        with patch.object(lookup, 'candidate', side_effect=candidates):
            rows = lookup.lookup('Same Name', 40)
        self.assertEqual([r.player_id for r in rows], ['2', '1'])
        self.assertTrue(all(r.level_match == 'match' for r in rows))

    def test_capped_maximum_level_matches_screenshot_100(self):
        row = app.compare_level(app.Result('Player', tracker_level=app.displayed_level(100)), 100)
        self.assertEqual(row.level_match, 'match')

    def test_truncated_name_search_uses_visible_prefix(self):
        lookup = provider(players=[{**PLAYER, 'name': 'Long Player Name'}],
                          profile={'id': 900001, 'steamId': STEAM, 'name': 'Long Player Name', 'lvl': 39, 'rtgms': 15})
        row = lookup.lookup('Long Player…', 40)[0]
        from urllib.parse import parse_qs, urlsplit
        search_url = next(url for url in lookup.http.calls if '/search?' in url)
        self.assertEqual(parse_qs(urlsplit(search_url).query)['q'], ['Long Player'])
        self.assertEqual(row.match_type, 'prefix (truncated)')
        self.assertEqual(row.matched_name, 'Long Player Name')

    def test_ocr_alternative_can_resolve_a_simplified_chinese_name(self):
        lookup = provider(profile={'id': 900001, 'steamId': STEAM, 'name': '北方高坚果', 'lvl': 71, 'rtgms': 15})
        with patch.object(lookup, 'search', side_effect=[([], ''), ([{**PLAYER, 'name': '北方高坚果'}], '')]) as search:
            row = lookup.lookup('北方高堅果', 72, ['北方高坚果'])[0]
        self.assertEqual(search.call_count, 2)
        self.assertEqual(row.match_type, 'OCR alternative')
        self.assertEqual(row.level_match, 'match')

    def test_roster_accepts_unique_truncated_name_and_ocr_alternatives(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            names = ['北方高坚果', 'Oreocookies', 'デス夜河クオン', 'Славянская пушечная личинка', 'Red_and_Yellow']
            lines = ['[2026-10-28 23:00:43.599]', 'Log: Player list: ']
            lines += [f'ID: {i+1}, Name: Ally{i}, Team: Bravo' for i in range(5)]
            lines += [f'ID: {i+100}, Name: {name}, Team: Alpha' for i, name in enumerate(names)]
            (folder / 'match.log').write_text('\n'.join(lines), encoding='utf-8')
            raw = ['北方高堅果', 'Oreocookies', 'デス 夜河 ク オン', 'Славянская пушечн...', 'Red_and_Yellow']
            alternatives = [['北方高坚果'], [], [], [], []]
            corrected, players, _log = app.correlate_roster(raw, folder / '20261028225942_1.jpg', [folder], alternatives)
            self.assertEqual(corrected, names)
            self.assertEqual(len(players), 5)

    def test_cjk_name_spacing_is_compacted_without_changing_russian_spaces(self):
        self.assertEqual(app.name_forms('デス 夜河 ク オン')[0], 'デス夜河クオン')
        self.assertIn('デス 夜河 ク オン', app.name_forms('デス 夜河 ク オン'))
        self.assertEqual(app.name_forms('Славянская пушечная'), ['Славянская пушечная'])

    def test_level_ocr_enhances_each_card_first(self):
        with tempfile.TemporaryDirectory() as temp:
            screenshot = Path(temp) / 'screen.png'
            Image.new('RGB', (1920, 1080)).save(screenshot)
            enhanced = Image.new('L', (200, 80), 255)
            with patch.object(app, 'enhance_for_ocr', return_value=enhanced) as enhance, \
                    patch.object(app, 'clean_level_strip', side_effect=lambda image: image), \
                    patch.object(app, 'detect_layout', return_value=app.TEAM_CARDS), \
                    patch.object(app, 'read_tsv', side_effect=[app.Reading(text, 90, 'eng') for text in ['94', '94', '40', '40', '100', '100', '57', '57', '35', '35']]) as read:
                self.assertEqual(app.extract_levels(screenshot, Path('tesseract.exe')), [94, 40, 100, 57, 35])
                self.assertEqual(enhance.call_count, 5)
                self.assertTrue(all(call.args[1] is enhanced for call in read.call_args_list))

    def test_level_strip_removes_isolated_label_specks(self):
        from PIL import ImageDraw
        image = Image.new('L', (200, 80), 255)
        draw = ImageDraw.Draw(image)
        draw.point((5, 20), fill=0)
        draw.rectangle((90, 15, 110, 65), fill=0)
        cleaned = app.clean_level_strip(image)
        self.assertEqual(cleaned.size, (51, 81))
        self.assertEqual(cleaned.getpixel((15, 15)), 0)


if __name__ == '__main__':
    unittest.main()
