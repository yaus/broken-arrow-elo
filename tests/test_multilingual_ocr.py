from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

import broken_arrow_elo as core
import multilingual_ocr as ocr


class MultilingualTests(unittest.TestCase):
    def test_symbol_only_usernames_are_not_penalized_as_noise(self):
        models = frozenset({'eng', 'rus', 'osd', 'script/Latin'})
        with patch.object(ocr, 'available_models', return_value=models), \
                patch.object(ocr, 'detect_script', return_value=('Latin', 0)), \
                patch.object(ocr, 'read_tsv', side_effect=[ocr.Reading('|||', 95, 'script/Latin+eng'),
                                                         ocr.Reading('III', 75, 'eng+rus')]):
            readings = ocr.recognize_readings(Path('unused'), Image.new('L', (200, 80), 255), username=True)
            self.assertEqual(readings[0].text, '|||')

    def test_username_tsv_preserves_emoji_joiners_and_has_no_character_whitelist(self):
        name = '⚔️👩\u200d🚀★玩家'
        response = Mock(returncode=0, stdout=('conf\ttext\n92\t' + name + '\n').encode('utf-8'), stderr=b'')
        with patch.object(ocr, 'invoke', return_value=response) as invoke:
            reading = ocr.read_tsv(Path('unused'), Image.new('L', (200, 80)), 'eng', '7', username=True)
        self.assertEqual(reading.text, name)
        self.assertFalse(any('whitelist' in arg for arg in invoke.call_args.args[2]))

    def setUp(self):
        self.image = Image.new('L', (200, 80), 255)
        ImageDraw.Draw(self.image).rectangle((20, 20, 180, 60), fill=0)

    def test_unicode_tsv_and_weighted_confidence(self):
        tsv = 'level\tconf\ttext\n5\t80\tИгрок\n5\t100\t123\n'
        response = Mock(returncode=0, stdout=tsv.encode(), stderr=b'')
        with patch.object(ocr, 'invoke', return_value=response):
            reading = ocr.read_tsv(Path('tesseract.exe'), self.image, 'rus', '7')
        self.assertEqual(reading.text, 'Игрок 123')
        self.assertAlmostEqual(reading.confidence, 87.5)

    def test_plain_text_output_is_not_silently_treated_as_empty_ocr(self):
        response = Mock(returncode=0, stdout='Игрок\n'.encode(), stderr=b'')
        with patch.object(ocr, 'invoke', return_value=response):
            with self.assertRaisesRegex(RuntimeError, 'TSV'):
                ocr.read_tsv(Path('tesseract.exe'), self.image, 'rus', '7')

    def test_auto_detected_cyrillic_uses_cyrillic_model(self):
        with patch.object(ocr, 'available_models', return_value=frozenset({'eng', 'rus', 'osd', 'script/Cyrillic'})), \
                patch.object(ocr, 'detect_script', return_value=('Cyrillic', 8)), \
                patch.object(ocr, 'read_tsv', return_value=ocr.Reading('Игрок', 95, 'script/Cyrillic+eng')) as read:
            self.assertEqual(ocr.recognize(Path('tesseract.exe'), self.image), 'Игрок')
            self.assertEqual(read.call_args.args[2], 'script/Cyrillic+eng')

    def test_manual_language_keeps_english_for_mixed_names(self):
        with patch.object(ocr, 'available_models', return_value=frozenset({'eng', 'ara'})), \
                patch.object(ocr, 'read_tsv', return_value=ocr.Reading('لاعب ABC', 90, 'ara+eng')) as read:
            self.assertEqual(ocr.recognize(Path('tesseract.exe'), self.image, 'ara'), 'لاعب ABC')
            self.assertEqual(read.call_args.args[2], 'ara+eng')

    def test_missing_language_is_an_error(self):
        with patch.object(ocr, 'available_models', return_value=frozenset({'eng'})):
            with self.assertRaisesRegex(RuntimeError, 'not installed'):
                ocr.recognize(Path('tesseract.exe'), self.image, 'ara')

    def test_script_models_discovered_recursively(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / 'tessdata/script').mkdir(parents=True)
            (base / 'tessdata/eng.traineddata').touch()
            (base / 'tessdata/script/Greek.traineddata').touch()
            self.assertEqual(ocr.available_models(str(base / 'tesseract.exe')), frozenset({'eng', 'script/Greek'}))

    def test_low_confidence_script_falls_back_to_multilingual_models(self):
        models = frozenset({'eng', 'rus', 'chi_sim', 'osd', 'script/Latin'})
        with patch.object(ocr, 'available_models', return_value=models), \
                patch.object(ocr, 'detect_script', return_value=('Latin', 0)), \
                patch.object(ocr, 'read_tsv', side_effect=[ocr.Reading('NafOHb', 25, 'script/Latin+eng'),
                                                         ocr.Reading('ладонь', 95, 'eng+rus+chi_sim')]):
            self.assertEqual(ocr.recognize(Path('tesseract.exe'), self.image), 'ладонь')

    def test_localized_map_vote_is_accepted_by_layout(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'localized.png'
            image = Image.new('RGB', (2048, 1152), 'black')
            draw = ImageDraw.Draw(image)
            draw.rectangle((170, 245, 214, 290), fill=(45, 190, 245))
            draw.rectangle((1535, 245, 1580, 290), fill=(245, 45, 45))
            image.save(path)
            enhanced = self.image
            with patch('subprocess.run') as process, \
                    patch.object(core, 'enhance_for_ocr', return_value=enhanced), \
                    patch.object(core, 'run_ocr', return_value='ГОЛОСОВАНИЕ ЗА КАРТУ'), \
                    patch.object(core, 'read_name_candidates', side_effect=[[core.Reading(name, 90, 'eng')] for name in ['Игрок', '玩家', 'لاعب', 'שחקן', '플레이어']]):
                process.return_value.stdout = 'eng\nchi_sim\n'
                names, _crops = core.extract_names(path, Path('tesseract.exe'))
            self.assertEqual(names, ['Игрок', '玩家', 'لاعب', 'שחקן', '플레이어'])

    def test_script_affinity_supports_non_latin_letters(self):
        self.assertEqual(ocr.script_fraction('Игрок123', 'Cyrillic'), 1)
        self.assertEqual(ocr.script_fraction('玩家', 'Han'), 1)
        self.assertEqual(ocr.script_fraction('שחקן', 'Hebrew'), 1)
        self.assertEqual(ocr.script_fraction('لاعب', 'Arabic'), 1)

    def test_uncertain_rtl_script_is_retried_instead_of_accepting_symbols(self):
        models = frozenset({'eng', 'ara', 'script/Arabic', 'script/Devanagari', 'osd'})
        with patch.object(ocr, 'available_models', return_value=models), \
                patch.object(ocr, 'detect_script', return_value=('Devanagari', 0)), \
                patch.object(ocr, 'read_tsv', side_effect=[ocr.Reading('|', 95, 'script/Devanagari+eng'),
                                                         ocr.Reading('we', 49, 'eng+ara'),
                                                         ocr.Reading('لاعب', 79, 'script/Arabic+eng')]):
            self.assertEqual(ocr.recognize(Path('tesseract.exe'), self.image, psm='8'), 'لاعب')

    def test_japanese_tokens_join_only_when_the_image_has_no_word_gap(self):
        tsv = 'conf\ttext\tleft\twidth\theight\n90\tプレ\t25\t285\t145\n94\tイヤ\t357\t275\t135\n92\tー\t687\t125\t13\n'
        response = Mock(returncode=0, stdout=tsv.encode(), stderr=b'')
        with patch.object(ocr, 'invoke', return_value=response):
            self.assertEqual(ocr.read_tsv(Path('tesseract.exe'), self.image, 'jpn', '7').text, 'プレイヤー')

    def test_username_and_digit_settings_are_explicit(self):
        response = Mock(returncode=0, stdout=b'conf\ttext\n90\t34\n', stderr=b'')
        with patch.object(ocr, 'invoke', return_value=response) as invoke:
            ocr.read_tsv(Path('tesseract.exe'), self.image, 'eng', '8', digits=True)
        arguments = invoke.call_args.args[2]
        self.assertIn('load_system_dawg=0', arguments)
        self.assertIn('load_freq_dawg=0', arguments)
        self.assertIn('tessedit_char_whitelist=0123456789', arguments)

    def test_name_variants_are_enhanced_before_recognition_and_keep_alternatives(self):
        raw = Image.new('RGB', (190, 28), 'black')
        ImageDraw.Draw(raw).rectangle((10, 5, 120, 22), fill='white')
        with patch.object(core, 'recognize_readings', return_value=[ocr.Reading('北方 高堅果', 94, 'chi_tra+eng')]) as primary, \
                patch.object(core, 'read_tsv', side_effect=[ocr.Reading('北方 高坚果', 96, 'chi_sim+eng'),
                                                         ocr.Reading('北方 高堅果', 94, 'chi_tra+eng')]) as refine:
            readings = core.read_name_candidates(Path('tesseract.exe'), raw)
        self.assertEqual(readings[0].text, '北方高坚果')
        self.assertIn('北方高堅果', [reading.text for reading in readings])
        for call in [primary.call_args, *refine.call_args_list]:
            enhanced = call.args[1]
            self.assertEqual(enhanced.mode, 'L')
            self.assertEqual(enhanced.getpixel((0, 0)), 255)


if __name__ == '__main__':
    unittest.main()
