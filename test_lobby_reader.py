import unittest
from unittest.mock import patch
from PIL import Image,ImageDraw
import broken_arrow_elo as core
from lobby_reader import name_boxes
from windows_app import query_players

class LobbyTests(unittest.TestCase):
    def test_detection(self):
        for count in (0,1,3,5,6):
            img=Image.new('RGB',(270,300),'#132135')
            for i in range(count):
                ImageDraw.Draw(img).text((5,8+i*45),'Player '+str(i),font_size=20,fill='white')
            if count in (0,6):
                with self.assertRaises(core.ToolError):list(name_boxes(img))
            else:self.assertEqual(len(list(name_boxes(img))),count)

    def test_lobby_exact_without_level_loads_stats(self):
        row=core.Result('Me',player_id='99',match_type='exact',status='current_elo')
        with patch.object(core.Lookup,'lookup',return_value=[row]),patch.object(core.Lookup,'personal_stats',return_value=True) as stats:
            result=query_players(['Me'],{},'',lambda _:None,lobby=True)
            stats.assert_called_once_with(row)
            self.assertEqual(result,[row])
    def test_ambiguous(self):
        with patch.object(core.Lookup,'lookup',return_value=[core.Result('Me',match_type='exact',player_id=str(i)) for i in (1,2)]):
            result=query_players(['Me'],{},'',lambda _:None,lobby=True)
            self.assertEqual(result[0].status,'ambiguous')
