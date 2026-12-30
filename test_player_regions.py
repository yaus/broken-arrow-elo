from PIL import Image, ImageDraw
import unittest
from unittest.mock import patch
import broken_arrow_elo as core
from player_regions import locate, bounds, name_column_bounds


class PlayerRegionsTests(unittest.TestCase):
    def test_tight_wide_crop_preserves_left_side(self):
        image = Image.new('RGB', (1800, 750))
        enemy = tuple((1500, 40+i*163, 1520, 56+i*163) for i in range(5))
        with patch('player_regions.locate', return_value=(image, enemy, None)):
            self.assertEqual(bounds(image)['width'], 1800)

    def test_prefer_both_columns_when_first_scale_misses_allies(self):
        enemy = tuple((1500, 100+i*150, 1520, 116+i*150) for i in range(5))
        own = tuple((300, 100+i*150, 320, 116+i*150) for i in range(5))
        with patch('player_regions.components', return_value=[]), patch('player_regions.columns', side_effect=[[enemy], [], [enemy], [own]]):
            self.assertEqual(locate(Image.new('RGB', (2100, 1000)))[2], own)

    def test_name_column_excludes_portrait_and_flag(self):
        image = Image.new('RGB', (1050, 1000), '#18202A')
        draw = ImageDraw.Draw(image)
        rows = []
        for i in range(5):
            top = 100 + i * 170
            rows.append((800, top, 820, top + 16))
            draw.rectangle((670, top - 35, 735, top + 20), outline='white', width=2)
            draw.rectangle((750, top - 26, 840, top - 12), fill='white')
            draw.rectangle((960, top - 36, 1010, top - 27), fill='white')
            draw.rectangle((960, top - 26, 1010, top - 17), fill='#0030DF')
            draw.rectangle((960, top - 16, 1010, top - 7), fill='#E02020')
        left, right = name_column_bounds(image, rows, 1, 1)
        self.assertTrue(740 <= left <= 750)
        self.assertTrue(950 <= right < 960)
    def test_detection_retries_another_scale_after_crop_merges_a_label(self):
        enemy = tuple((1500, 100 + i * 150, 1520, 116 + i * 150) for i in range(5))
        own = tuple((300, 100 + i * 150, 320, 116 + i * 150) for i in range(5))
        with patch('player_regions.components', return_value=[]), \
             patch('player_regions.columns', side_effect=[[], [], [enemy], [own]]):
            small, found, friendly = locate(Image.new('RGB', (2000, 1000)))
        self.assertEqual(small.width, 1920)
        self.assertEqual(found, enemy)
        self.assertEqual(friendly, own)
    def fixture(self):
        image = Image.new('RGB', (1000, 1000), '#172638')
        draw = ImageDraw.Draw(image)
        for i in range(5):
            y = 100 + i * 170
            draw.rectangle((760, y, 775, y + 11), fill=(230, 190, 20))
            draw.rectangle((180, y, 199, y + 11), fill=(20, 180, 70))
        return image

    def test_detects_columns_in_square_wide_and_tall_images(self):
        for size in [(1000, 1000), (1400, 1000), (1000, 1400)]:
            with self.subTest(size=size):
                _, enemies, own = locate(self.fixture().resize(size))
                self.assertEqual(len(enemies), 5)
                self.assertEqual(len(own), 5)
                self.assertGreater(enemies[0][0], own[0][0])

    def test_cropped_enemy_panel_needs_no_friendly_column(self):
        _, enemy, own = locate(self.fixture().crop((680, 30, 1000, 950)))
        self.assertEqual(len(enemy), 5)
        self.assertIsNone(own)

    def test_level_label_touching_a_rank_icon_keeps_the_row(self):
        image = self.fixture()
        ImageDraw.Draw(image).rectangle((740, 270, 775, 281), fill=(230, 190, 20))
        _, enemy, own = locate(image)
        self.assertEqual(len(enemy), 5)
        self.assertEqual(len(own), 5)

    def test_trim_bounds_keep_both_columns_and_can_be_processed_again(self):
        image = self.fixture()
        area = bounds(image)
        self.assertLess(area['width'] * area['height'], image.width * image.height)
        crop = image.crop((area['x'], area['y'], area['x'] + area['width'], area['y'] + area['height']))
        _, enemy, own = locate(crop)
        self.assertEqual(len(enemy), 5)
        self.assertEqual(len(own), 5)

    def test_incomplete_or_unrelated_images_do_not_invent_a_roster(self):
        for image in [Image.new('RGB', (1000, 1000)), self.fixture().crop((0, 0, 1000, 650))]:
            with self.assertRaises(core.ToolError):
                locate(image)
