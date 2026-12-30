import json
from pathlib import Path
import tempfile
import unittest
from player_identity import IdentityCache


class IdentityTests(unittest.TestCase):
    def test_bootstrap_only_verified_provider_pairs_and_persist(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'results').mkdir()
            (root / 'results/old.json').write_text(json.dumps({'results': [
                {'player_id': '1', 'steam_id': '76500000000000009', 'provider': 'BArmory', 'status': 'current_elo'},
                {'player_id': '2', 'steam_id': '76500000000000008', 'provider': 'BATrace', 'status': 'historical_fallback'},
                {'player_id': '3', 'steam_id': 'bad', 'provider': 'BArmory', 'status': 'current_elo'}]}), encoding='utf-8')
            (root / 'results/own-team').mkdir()
            (root / 'results/own-team/new.json').write_text(json.dumps({'results': [
                {'player_id': '5', 'steam_id': '76500000000000006', 'provider': 'BattleGroup', 'status': 'current_elo'}]}))
            cache = IdentityCache(root)
            self.assertEqual(cache.get('5'), '76500000000000006')
            self.assertEqual(cache.get('1'), '76500000000000009')
            self.assertEqual(cache.get('2'), '')
            self.assertEqual(cache.get('3'), '')
            cache.put('4', '76500000000000007')
            self.assertEqual(IdentityCache(root).get('4'), '76500000000000007')

    def test_malformed_cache_does_not_break_lookup(self):
        with tempfile.TemporaryDirectory() as temp:
            (Path(temp) / 'player-identities.json').write_text('bad json')
            cache = IdentityCache(temp)
            self.assertEqual(cache.get('1'), '')
            cache.put('invalid', 'secret')
            self.assertEqual(cache.get('invalid'), '')
