from pathlib import Path
import unittest
from unittest.mock import patch
from PIL import Image, ImageDraw

import broken_arrow_elo as core
from game_card_ocr import read_card_name, soft_name_variant, read_visible_elo


class GameCardOcrTests(unittest.TestCase):
    def test_dim_text_recovery_and_blank_rejection(self):
        from PIL import ImageOps
        crop = Image.new('RGB', (180, 30), '#202020')
        self.assertIsNone(ImageOps.invert(core.enhance_card_text(crop)).getbbox())
        ImageDraw.Draw(crop).text((8, 4), 'Player 99', fill='#666666')
        self.assertIsNotNone(ImageOps.invert(core.enhance_card_text(crop)).getbbox())

    def setUp(self):
        self.crop = Image.new('RGB', (210, 28), '#24323F')
        ImageDraw.Draw(self.crop).text((4, 5), 'Frytek', fill='#DAE4DE')

    def test_independent_line_agreement_beats_one_high_confidence_misreading(self):
        with patch.object(core, 'read_name_candidates', return_value=[core.Reading('Frytex', 83, 'eng'), core.Reading('Frytek', 77, 'eng')]), \
             patch.object(core, 'read_tsv', side_effect=[core.Reading('Frytek', 72, 'eng'), core.Reading('Frytek', 77, 'eng')]):
            rows = read_card_name(Path('tesseract.exe'), self.crop)
        self.assertEqual(rows[0].text, 'Frytek')
        self.assertIn('Frytex', [r.text for r in rows])

    def test_weak_wrong_script_can_recover_with_cjk_model(self):
        initial = [core.Reading('аг TG', 53, 'rus+eng')]
        alternatives = [core.Reading('аг TG', 40, 'rus+eng')] * 2 + [core.Reading('传奇吉他手后藤独', 90, 'chi_sim+eng')] * 2 + [core.Reading('noise', 20, 'eng')] * 2
        with patch.object(core, 'read_name_candidates', return_value=initial), patch.object(core, 'read_tsv', side_effect=alternatives):
            rows = read_card_name(Path('tesseract.exe'), self.crop)
        self.assertEqual(rows[0].text, '传奇吉他手后藤独')

    def test_decorative_unicode_names_are_preserved(self):
        name = '★𝔸ce・玩家👑'
        reading = core.Reading(name, 95, 'chi_sim+eng')
        with patch.object(core, 'read_name_candidates', return_value=[reading]), patch.object(core, 'read_tsv', return_value=reading):
            rows = read_card_name(Path('tesseract.exe'), self.crop)
        self.assertEqual(rows[0].text, name)

    def test_soft_enhancement_preserves_gray_edges_with_white_padding(self):
        variant = soft_name_variant(self.crop)
        self.assertEqual(variant.mode, 'L')
        self.assertEqual(variant.getpixel((0, 0)), 255)
        self.assertGreater(len(set(variant.get_flattened_data())), 2)

    def test_blank_names_remain_blank(self):
        with patch.object(core, 'read_name_candidates', return_value=[]), patch.object(core, 'read_tsv') as read:
            self.assertEqual(read_card_name(Path('tesseract.exe'), self.crop), [])
            read.assert_not_called()

    def test_elo_requires_independent_agreement_after_a_disagreement(self):
        readings = [core.Reading('2481', 90, 'eng'), core.Reading('2451', 95, 'eng'), core.Reading('2451', 96, 'eng')]
        with patch.object(core, 'read_tsv', side_effect=readings):
            self.assertEqual(read_visible_elo(Path('tesseract.exe'), self.crop), 2451)

    def test_unresolved_elo_disagreement_is_not_guessed(self):
        readings = [core.Reading('2481', 90, 'eng'), core.Reading('2451', 95, 'eng'), core.Reading('2491', 96, 'eng')]
        with patch.object(core, 'read_tsv', side_effect=readings):
            self.assertIsNone(read_visible_elo(Path('tesseract.exe'), self.crop))
