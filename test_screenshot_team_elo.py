from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from PIL import Image
import broken_arrow_elo as core
from screenshot_team_elo import extract_own_elos


class ScreenshotTeamTests(unittest.TestCase):
    def read(self, readings, label='Elo', layout=core.TEAM_CARDS):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'screen.png'
            Image.new('RGB', (1024, 576)).save(path)
            with patch.object(core, 'detect_layout', return_value=layout), \
                 patch.object(core, 'run_ocr', return_value=label), \
                 patch.object(core, 'read_tsv', side_effect=readings):
                return extract_own_elos(path, Path('tesseract.exe'))

    def test_agreeing_numbers_and_partial_missing_values(self):
        values = ['1931', '1931', '1887', '1887', '1811', '1817', '', '', '2116', '2116']
        rows = [SimpleNamespace(text=v, confidence=96) for v in values]
        self.assertEqual(self.read(rows), [1931, 1887, None, None, 2116])

    def test_missing_elo_label_never_reads_levels_or_other_numbers(self):
        self.assertEqual(self.read([], label=''), [None] * 5)

    def test_low_confidence_is_not_used(self):
        rows = [SimpleNamespace(text='2000', confidence=40)] * 10
        self.assertEqual(self.read(rows), [None] * 5)

    def test_unsupported_view_does_not_guess_coordinates(self):
        self.assertEqual(self.read([], layout=core.SCOREBOARD), [None] * 5)
