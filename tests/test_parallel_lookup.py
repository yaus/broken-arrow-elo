import threading
import time
import unittest
from unittest.mock import patch

import broken_arrow_elo as core
from windows_app import query_players


class ParallelLookupTests(unittest.TestCase):
    def test_stop_after_ratings_skips_optional_requests(self):
        import search_control
        calls = []
        class Fake:
            def lookup_id(self, name, pid, log, level):
                return [core.Result(name, player_id=pid, elo=2000, match_type='local roster ID')]
            def ranked_winrate(self, row):
                calls.append(row)
        control = search_control.SearchControl()
        with patch.object(core, 'Lookup', Fake), search_control.bind(control):
            with self.assertRaises(search_control.SearchCancelled):
                query_players(['Name'], {}, '', lambda _: None, exact_players=[{'id': 1}],
                              on_results=lambda *_: control.cancel())
        self.assertFalse(calls)

    def test_optional_stats_failure_preserves_profile(self):
        class FakeLookup:
            def lookup_id(self, name, pid, log, level):
                return [core.Result(name, player_id=pid, elo=2100, status='current_elo', match_type='local roster ID')]
            def ranked_winrate(self, row):
                raise TimeoutError()
        with patch.object(core, 'Lookup', FakeLookup):
            row, = query_players(['One'], {}, '', lambda _: None, exact_players=[{'id': 1}])
        self.assertEqual((row.elo, row.status), (2100, 'current_elo'))
        self.assertIn('unavailable', row.deserter_note)

    def test_three_workers_load_in_parallel_with_stable_results_and_incremental_updates(self):
        lock = threading.Lock()
        barrier = threading.Barrier(3)
        state = {'active': 0, 'peak': 0, 'started': 0, 'sessions': 0}
        worker_threads = set()
        caller = threading.get_ident()
        partial = []

        class FakeLookup:
            def __init__(self):
                with lock:
                    state['sessions'] += 1

            def lookup_id(self, name, pid, log, level):
                with lock:
                    state['active'] += 1
                    state['started'] += 1
                    number = state['started']
                    state['peak'] = max(state['peak'], state['active'])
                    worker_threads.add(threading.get_ident())
                if number <= 3:
                    barrier.wait(timeout=3)
                time.sleep(.015)
                with lock:
                    state['active'] -= 1
                return [core.Result(name, player_id=pid, elo=2000, status='current_elo')]

        names = ['One', 'Two', 'Three', 'Four', 'Five']
        def update(rows, complete, total):
            self.assertEqual(threading.get_ident(), caller)
            partial.append((complete, total, len(rows)))
        with patch.object(core, 'Lookup', FakeLookup):
            rows = query_players(names, {}, 'match.log', lambda _: None,
                exact_players=[{'id': i} for i in range(5)], on_results=update)
        self.assertEqual([r.queried_name for r in rows], names)
        self.assertEqual(state['peak'], 3)
        self.assertEqual(len(worker_threads), 3)
        self.assertEqual(state['sessions'], 3)
        self.assertEqual(partial, [(i, 5, i) for i in range(1, 6)])

    def test_one_worker_failure_does_not_discard_other_players(self):
        class FakeLookup:
            def lookup_id(self, name, pid, log, level):
                if pid == '2':
                    raise RuntimeError('temporary provider failure')
                return [core.Result(name, player_id=pid, elo=2000, status='current_elo')]
        with patch.object(core, 'Lookup', FakeLookup):
            rows = query_players(['One', 'Two', 'Three'], {}, '', lambda _: None,
                                 exact_players=[{'id': 1}, {'id': 2}, {'id': 3}])
        self.assertEqual([r.status for r in rows], ['current_elo', 'lookup_failed', 'current_elo'])
        self.assertEqual(rows[1].player_id, '2')
        self.assertIn('temporary provider failure', rows[1].note)


if __name__ == '__main__':
    unittest.main()
