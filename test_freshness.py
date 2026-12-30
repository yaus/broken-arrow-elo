from datetime import datetime
import os
from pathlib import Path
import tempfile
import unittest

from freshness import event_timestamp, is_recent, screenshot_is_recent


class FreshnessTests(unittest.TestCase):
    def test_exactly_five_minutes_is_allowed_but_older_is_not(self):
        now = 1_800_000_000.0
        self.assertTrue(is_recent(now, now))
        self.assertTrue(is_recent(now - 300, now))
        self.assertFalse(is_recent(now - 300.001, now))
        self.assertFalse(is_recent(now - 3600, now))

    def test_missing_invalid_and_badly_future_dated_timestamps_are_not_automatic(self):
        now = 1_800_000_000.0
        self.assertFalse(is_recent(None, now))
        self.assertIsNone(event_timestamp('not a timestamp'))
        self.assertFalse(is_recent(now + 301, now))
        self.assertTrue(is_recent(now + 1, now))

    def test_game_log_local_time_is_converted_to_an_instant(self):
        stamp = datetime(2026, 10, 30, 13, 30, 12, 500000)
        self.assertEqual(event_timestamp('2026-10-30 13:30:12.500'), stamp.timestamp())
        self.assertEqual(event_timestamp('2026-10-30T17:30:12.500+00:00'), 1793381412.5)

    def test_copying_old_screenshot_does_not_make_its_capture_time_fresh(self):
        now = datetime(2026, 10, 30, 13, 30).timestamp()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / '20261030130000_1.jpg'
            path.touch()
            os.utime(path, (now, now))
            self.assertFalse(screenshot_is_recent(path, now))

    def test_screenshot_fallback_uses_file_time_and_unknown_file_is_rejected(self):
        now = datetime(2026, 10, 30, 13, 30).timestamp()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'image.png'
            self.assertFalse(screenshot_is_recent(path, now))
            path.touch()
            os.utime(path, (now - 299, now - 299))
            self.assertTrue(screenshot_is_recent(path, now))
            os.utime(path, (now - 301, now - 301))
            self.assertFalse(screenshot_is_recent(path, now))

    def test_source_freshness_expires_without_a_file_change(self):
        stamp = datetime(2026, 10, 30, 13, 30).timestamp()
        self.assertTrue(is_recent(stamp, stamp + 299))
        self.assertFalse(is_recent(stamp, stamp + 301))
