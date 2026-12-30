from pathlib import Path
from datetime import datetime
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from PIL import Image

import broken_arrow_elo as core
import windows_app as desktop
import clipboard_capture as clipboard
from roster_watch import latest_roster
from tests.test_roster_watch import roster_text


class DesktopTests(unittest.TestCase):
    def setUp(self):
        # Flow fixtures use fixed historical timestamps. Freshness boundaries
        # are tested independently, while these tests keep their source fresh.
        for name in ('is_recent', 'screenshot_is_recent'):
            patcher = patch.object(desktop, name, return_value=True)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.temp = tempfile.TemporaryDirectory()
        self.folder = Path(self.temp.name)
        self.root = tk.Tk()
        self.root.withdraw()
        self.ui = desktop.DesktopApp(self.root, self.folder, startup=False)
        self.shot = self.folder / '20261027215435_1.jpg'
        self.shot.touch()
        self.names = ['One', 'Two', 'Three', 'Four', 'Five']
        self.data = {'path': self.shot, 'names': self.names, 'raw': self.names,
                     'players': {}, 'log': '', 'crops': [Image.new('RGB', (400, 80)) for _ in range(5)]}
        self.rows = [core.Result(n, matched_name=n, elo=2000, status='current_elo') for n in self.names]

    def tearDown(self):
        self.ui.close()
        self.temp.cleanup()

    def finish(self):
        deadline = time.monotonic() + 5
        while self.ui.busy and time.monotonic() < deadline:
            self.root.update()
            time.sleep(0.01)
        self.assertFalse(self.ui.busy)

    def test_automatic_defaults_require_no_click(self):
        self.assertTrue(self.ui.watch.get())
        self.assertTrue(self.ui.auto.get())
        self.assertTrue(self.ui.clipboard_watch.get())
        self.assertEqual(self.ui.ocr_language, 'auto')
        self.assertTrue(self.ui.log_watch.get())

    def test_old_sources_do_not_autoload_but_manual_latest_still_works(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'match.log')
        with patch.object(desktop, 'is_recent', return_value=False), \
                patch.object(desktop, 'screenshot_is_recent', return_value=False), \
                patch.object(core, 'latest_screenshot', return_value=self.shot), \
                patch.object(self.ui, 'process_log_roster') as process, \
                patch.object(self.ui, 'load_image') as load:
            self.ui.accept_log_roster(roster)
            process.assert_not_called()
            self.ui.load_latest()
            self.ui.watch_tick()
            load.assert_not_called()
            self.ui.load_latest(manual=True)
            load.assert_called_once_with(self.shot, True)

    def test_startup_clipboard_baseline_does_not_preview_existing_image(self):
        capture = clipboard.ClipboardCapture(Image.new('RGB', (960, 540)), 'c' * 64, datetime.now())
        with patch.object(self.ui, 'accept_clipboard') as accept:
            self.ui.events.put(('clipboard_baseline', (capture, True)))
            self.ui.poll()
            self.assertTrue(self.ui.clipboard_initialized)
            self.assertEqual(self.ui.last_clipboard_digest, capture.digest)
            accept.assert_not_called()

    def test_queued_log_roster_is_checked_again_before_processing(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'match.log')
        with patch.object(desktop, 'is_recent', return_value=False), patch.object(desktop, 'query_players') as query:
            self.ui.process_log_roster(roster)
            query.assert_not_called()
            self.assertIsNone(self.ui.current)

    def test_log_roster_runs_exact_id_lookup_without_ocr_or_screenshot(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'match.log')
        with patch.object(desktop, 'resolve_image') as ocr, \
                patch.object(desktop, 'query_players', return_value=self.rows) as query:
            self.ui.accept_log_roster(roster)
            self.finish()
            ocr.assert_not_called()
            self.assertEqual([p['id'] for p in query.call_args.kwargs['exact_players']], list(range(100, 105)))
            self.assertEqual(self.ui.current['source_kind'], 'log')
            self.assertEqual(len(self.ui.tree.get_children()), 5)
            import json
            saved = json.loads(next(self.ui.output_dir.glob('*.json')).read_text(encoding='utf-8'))
            self.assertIsNone(saved['screenshot'])
            self.assertEqual(saved['source']['local_player_id'], 99)
            self.ui.accept_log_roster(roster)
            query.assert_called_once()

    def test_newest_log_roster_waits_until_busy_work_finishes(self):
        first, _ = latest_roster(roster_text(), self.folder / 'match.log')
        second, _ = latest_roster(roster_text(fight=11), self.folder / 'match.log')
        self.ui.busy = True
        self.ui.accept_log_roster(first)
        self.ui.accept_log_roster(second)
        self.assertEqual(self.ui.pending_log_roster.fight_id, '11')
        with patch.object(self.ui, 'process_log_roster') as process:
            self.ui.events.put(('ready', None))
            self.ui.poll()
            process.assert_called_once_with(second)

    def test_log_lookup_retains_duplicate_names_by_id(self):
        lookup = unittest.mock.Mock()
        lookup.lookup_id.return_value = []
        with patch.object(core, 'Lookup', return_value=lookup):
            desktop.query_players(['Same', 'Same'], {}, 'match.log', lambda _: None,
                                  exact_players=[{'id': 100}, {'id': 101}])
            self.assertEqual(lookup.lookup_id.call_args_list,
                             [unittest.mock.call('Same', '100', 'match.log', None),
                              unittest.mock.call('Same', '101', 'match.log', None)])
            lookup.lookup.assert_not_called()

    def test_log_manual_name_edit_drops_old_identity(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'match.log')
        self.ui.display_image(roster.data())
        self.ui.name_values[0].set('Edited')
        with patch.object(desktop, 'query_players', return_value=self.rows) as query:
            self.ui.lookup_reviewed()
            self.finish()
            self.assertIsNone(query.call_args.kwargs['exact_players'][0])
            self.assertEqual(query.call_args.kwargs['exact_players'][1]['id'], 101)

    def test_startup_prefers_logs_and_marks_old_screenshot_seen(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'match.log')
        with patch.object(self.ui, 'accept_log_roster') as accept, patch.object(self.ui, 'load_image') as load:
            self.ui.events.put(('startup_sources', (roster, self.shot, '')))
            self.ui.poll()
            accept.assert_called_once_with(roster)
            load.assert_not_called()
            self.assertEqual(self.ui.last_seen[0], str(self.shot))

    def test_paused_log_watcher_ignores_already_queued_event(self):
        roster, _ = latest_roster(roster_text(), self.folder / 'match.log')
        self.ui.log_watch.set(False)
        with patch.object(self.ui, 'accept_log_roster') as accept:
            self.ui.events.put(('log_roster', (roster, '')))
            self.ui.poll()
            accept.assert_not_called()

    def test_average_counts_unique_current_confirmed_ids(self):
        rows = [core.Result('One', player_id='1', elo=2000, status='current_elo', match_type='local roster ID'),
                core.Result('Two', player_id='2', elo=2200, status='current_elo', match_type='local roster ID'),
                core.Result('Old', player_id='3', elo=3000, status='historical_fallback', match_type='local roster ID')]
        self.ui.display_results(rows, (self.folder / 'result.json', self.folder / 'result.csv'))
        self.assertIn('2100.00 (2/5', self.ui.average.get())

    def test_latest_screenshot_runs_to_results_without_review_click(self):
        with patch.object(core, 'latest_screenshot', return_value=self.shot), \
                patch.object(desktop, 'resolve_image', return_value=self.data), \
                patch.object(desktop, 'query_players', return_value=self.rows) as query:
            self.ui.load_latest()
            self.finish()
            self.assertEqual(len(self.ui.tree.get_children()), 5)
            self.assertEqual(self.ui.tabs.select(), str(self.ui.result_tab))
            query.assert_called_once()
            self.assertTrue(list(self.ui.output_dir.glob('*.json')))

    def test_automatic_lookup_can_be_paused(self):
        self.ui.auto.set(False)
        with patch.object(desktop, 'resolve_image', return_value=self.data), \
                patch.object(desktop, 'query_players') as query:
            self.ui.load_image(self.shot, automatic=True)
            self.finish()
            query.assert_not_called()
            self.assertEqual(self.ui.name_values[0].get(), 'One')

    def test_manual_browse_does_not_query_unreviewed_names(self):
        with patch.object(desktop, 'resolve_image', return_value=self.data), \
                patch.object(desktop, 'query_players') as query:
            self.ui.load_image(self.shot, automatic=False)
            self.finish()
            query.assert_not_called()

    def test_watcher_waits_for_stable_file_then_processes(self):
        with patch.object(core, 'latest_screenshot', return_value=self.shot), \
                patch.object(self.ui, 'load_image') as load:
            self.ui.watch_tick()
            load.assert_not_called()
            self.ui.watch_tick()
            load.assert_called_once_with(self.shot, automatic=True)

    def test_error_is_visible_and_controls_reenabled(self):
        with patch.object(desktop, 'resolve_image', side_effect=core.ToolError('Unsupported screenshot')), \
                self.assertLogs(level='ERROR'):
            self.ui.load_image(self.shot)
            self.finish()
            self.assertIn('Unsupported screenshot', self.ui.status.get())
            self.assertEqual(str(self.ui.latest_button['state']), 'normal')

    def test_edited_name_uses_nickname_search_instead_of_old_id(self):
        lookup = unittest.mock.Mock()
        lookup.lookup.return_value = self.rows[:1]
        with patch.object(core, 'Lookup', return_value=lookup):
            desktop.query_players(['Edited'], {'one': {'id': 1}}, '', lambda _: None)
            lookup.lookup.assert_called_once_with('Edited', None)
            lookup.lookup_id.assert_not_called()

    def test_clipboard_capture_waits_for_preview_approval_before_saving(self):
        capture = clipboard.ClipboardCapture(Image.new('RGB', (960, 540)), 'a' * 64, datetime(2026, 10, 27, 21, 54, 35))
        with patch.object(self.ui, 'load_image') as load:
            self.ui.accept_clipboard(capture)
            load.assert_not_called()
            self.assertFalse((self.folder / 'captures').exists())
            self.assertIs(self.ui.preview_capture, capture)
            self.ui.approve_clipboard_preview()
            path = load.call_args.args[0]
            self.assertTrue(path.is_file())
            self.assertIn('20261027215435_clipboard_', path.name)
            self.assertEqual(load.call_args.kwargs, {'automatic': True})

    def test_duplicate_clipboard_image_not_processed_twice(self):
        capture = clipboard.ClipboardCapture(Image.new('RGB', (960, 540)), 'b' * 64, datetime.now())
        with patch.object(self.ui, 'process_clipboard') as process:
            self.ui.accept_clipboard(capture)
            self.ui.accept_clipboard(capture)
            process.assert_not_called()
            self.ui.approve_clipboard_preview()
            process.assert_called_once_with(capture)

    def test_busy_lookup_keeps_latest_clipboard_capture(self):
        first = clipboard.ClipboardCapture(Image.new('RGB', (960, 540)), 'c' * 64, datetime.now())
        second = clipboard.ClipboardCapture(Image.new('RGB', (960, 540)), 'd' * 64, datetime.now())
        self.ui.busy = True
        with patch.object(self.ui, 'process_clipboard') as process:
            self.ui.accept_clipboard(first)
            self.ui.approve_clipboard_preview()
            self.ui.accept_clipboard(second)
            self.ui.approve_clipboard_preview()
            process.assert_not_called()
            self.assertIs(self.ui.pending_clipboard, second)
            self.ui.events.put(('ready', None))
            self.ui.poll()
            process.assert_called_once_with(second)

    def test_discard_preview_does_not_save_or_process_image(self):
        capture = clipboard.ClipboardCapture(Image.new('RGB', (960, 540)), 'e' * 64, datetime.now())
        with patch.object(self.ui, 'process_clipboard') as process:
            self.ui.accept_clipboard(capture)
            self.ui.discard_clipboard_preview()
            self.assertIsNone(self.ui.preview_capture)
            self.assertIsNone(self.ui.pending_clipboard)
            self.assertFalse((self.folder / 'captures').exists())
            process.assert_not_called()

    def test_new_clipboard_updates_preview_but_cannot_replace_approved_queue(self):
        first = clipboard.ClipboardCapture(Image.new('RGB', (960, 540), 'red'), 'f' * 64, datetime.now())
        second = clipboard.ClipboardCapture(Image.new('RGB', (960, 540), 'blue'), '0' * 64, datetime.now())
        self.ui.busy = True
        self.ui.accept_clipboard(first)
        self.ui.approve_clipboard_preview()
        self.ui.accept_clipboard(second)
        self.assertIs(self.ui.pending_clipboard, first)
        self.assertIs(self.ui.preview_capture, second)
        self.ui.discard_clipboard_preview()
        self.assertIs(self.ui.pending_clipboard, first)

    def test_manual_preview_can_reopen_a_previously_discarded_image(self):
        capture = clipboard.ClipboardCapture(Image.new('RGB', (960, 540)), '1' * 64, datetime.now())
        self.ui.accept_clipboard(capture)
        self.ui.discard_clipboard_preview()
        self.ui.accept_clipboard(capture, force=True)
        self.assertIs(self.ui.preview_capture, capture)

    def test_use_clipboard_button_forces_preview_even_for_seen_image(self):
        capture = clipboard.ClipboardCapture(Image.new('RGB', (800, 600)), '3' * 64, datetime.now())
        self.ui.last_clipboard_digest = capture.digest
        self.ui.clipboard_watch.set(False)
        with patch.object(desktop, 'read_clipboard_image', return_value=capture), \
                patch.object(self.ui, 'process_clipboard') as process:
            self.ui.clipboard_button.invoke()
            deadline = time.monotonic() + 3
            while self.ui.clipboard_reading and time.monotonic() < deadline:
                self.root.update()
                time.sleep(.01)
            self.assertIs(self.ui.preview_capture, capture)
            process.assert_not_called()

    def test_preview_selection_uses_original_image_coordinates_when_scaled(self):
        from types import SimpleNamespace
        capture = clipboard.ClipboardCapture(Image.new('RGB', (1200, 800)), '4' * 64, datetime.now())
        self.ui.accept_clipboard(capture)
        self.ui.preview_transform = (.5, 10, 20)
        self.ui.begin_preview_selection(SimpleNamespace(x=60, y=70))
        self.ui.end_preview_selection(SimpleNamespace(x=540, y=340))
        self.assertEqual(self.ui.preview_selection, (100, 100, 1060, 640))
        with patch.object(self.ui, 'process_clipboard') as process:
            self.ui.approve_clipboard_preview()
            cropped = process.call_args.args[0]
            self.assertEqual(cropped.image.size, (960, 540))
            self.assertNotEqual(cropped.digest, capture.digest)
            self.assertEqual(cropped.captured_at, capture.captured_at)

    def test_approved_clipboard_runs_even_when_automatic_watching_is_paused(self):
        capture = clipboard.ClipboardCapture(Image.new('RGB', (960, 540)), '2' * 64, datetime.now())
        self.ui.clipboard_watch.set(False)
        self.ui.busy = True
        self.ui.accept_clipboard(capture, force=True)
        self.ui.approve_clipboard_preview()
        with patch.object(self.ui, 'process_clipboard') as process:
            self.ui.events.put(('ready', None))
            self.ui.poll()
            process.assert_called_once_with(capture)

    def test_clipboard_does_not_reset_steam_screenshot_watermark(self):
        self.ui.last_seen = ('steam.jpg', 123)
        with patch.object(desktop, 'resolve_image', return_value=self.data):
            self.ui.load_image(self.shot)
            self.finish()
        self.assertEqual(self.ui.last_seen, ('steam.jpg', 123))

    def test_changing_ocr_language_retries_current_image(self):
        self.ui.current = self.data
        self.ui.ocr_choices['Russian [rus]'] = 'rus'
        self.ui.ocr_display.set('Russian [rus]')
        with patch.object(self.ui, 'load_image') as load:
            self.ui.change_language()
            self.assertEqual(self.ui.ocr_language, 'rus')
            load.assert_called_once_with(self.shot, automatic=True)

    def test_same_name_cards_with_different_levels_are_checked_separately(self):
        lookup = unittest.mock.Mock()
        lookup.lookup.return_value = []
        with patch.object(core, 'Lookup', return_value=lookup):
            desktop.query_players(['Same', 'Same'], {}, '', lambda _: None, [20, 40])
            self.assertEqual(lookup.lookup.call_args_list,
                             [unittest.mock.call('Same', 20), unittest.mock.call('Same', 40)])

    def test_screenshot_levels_are_shown_in_editable_fields(self):
        self.data['levels'] = [94, 40, 100, 57, None]
        self.ui.display_image(self.data)
        self.assertEqual([value.get() for value in self.ui.level_values], ['94', '40', '100', '57', ''])

    def test_delayed_roster_updates_names_and_triggers_automatic_lookup(self):
        self.ui.display_image(self.data)
        self.ui.roster_checked_at = time.monotonic() - 11
        players = {core.normalized(name): {'id': i, 'name': name} for i, name in enumerate(self.names)}
        with patch.object(core, 'correlate_roster', return_value=(self.names, players, 'match.log')), \
                patch.object(self.ui, 'lookup_reviewed') as lookup:
            self.ui.retry_roster()
            deadline = time.monotonic() + 5
            while self.ui.roster_reading and time.monotonic() < deadline:
                self.root.update()
                time.sleep(0.01)
            self.assertEqual(len(self.ui.current['players']), 5)
            lookup.assert_called_once()

    def test_delayed_roster_for_old_screenshot_does_not_replace_new_one(self):
        new_path = self.folder / 'new.png'
        self.ui.current = {**self.data, 'path': new_path}
        self.ui.events.put(('roster', self.data))
        self.ui.poll()
        self.assertEqual(self.ui.current['path'], new_path)


class ClipboardTests(unittest.TestCase):
    def test_clipboard_text_and_file_lists_ignored(self):
        for content in (None, ['private.txt'], 'text'):
            with patch.object(clipboard.ImageGrab, 'grabclipboard', return_value=content):
                self.assertIsNone(clipboard.read_clipboard_image())

    def test_same_image_is_deduplicated_by_pixels(self):
        image = Image.new('RGB', (960, 540), 'white')
        with patch.object(clipboard.ImageGrab, 'grabclipboard', return_value=image):
            capture = clipboard.read_clipboard_image()
            self.assertIsNotNone(capture)
            self.assertIsNone(clipboard.read_clipboard_image(capture.digest))

    def test_tiny_clipboard_images_are_ignored(self):
        with patch.object(clipboard.ImageGrab, 'grabclipboard', return_value=Image.new('RGB', (32, 32))):
            self.assertIsNone(clipboard.read_clipboard_image())

    def test_smaller_and_non_widescreen_images_can_be_previewed(self):
        for size in [(100, 100), (640, 360), (800, 600), (2560, 1080)]:
            with self.subTest(size=size), patch.object(clipboard.ImageGrab, 'grabclipboard', return_value=Image.new('RGB', size)):
                self.assertEqual(clipboard.read_clipboard_image().image.size, size)

    def test_transient_clipboard_lock_can_be_retried(self):
        image = Image.new('RGB', (960, 540), 'white')
        with patch.object(clipboard.ImageGrab, 'grabclipboard', side_effect=[OSError('clipboard busy'), image]):
            with self.assertRaises(OSError):
                clipboard.read_clipboard_image()
            self.assertIsNotNone(clipboard.read_clipboard_image())


if __name__ == '__main__':
    unittest.main()
