import unittest
from unittest.mock import Mock
from broken_arrow_elo import Lookup, Result


class ProfileTests(unittest.TestCase):
    def lookup(self, names, level=36, history="12 ranked games", note="", query="P1lot猫"):
        service = Lookup.__new__(Lookup)
        service.search = Mock(return_value=([{"id": str(i)} for i in range(len(names))], note))
        service.candidate = lambda p: Result(query, names[int(p["id"])], p["id"],
            tracker_level=36, history_evidence=history, status="current_elo")
        return service.lookup(query, level)

    def test_nearest(self):
        top = self.lookup(["PilotX", "Pilot猫"])[0]
        self.assertEqual(top.matched_name, "Pilot猫")
        self.assertTrue(top.ai_suggested)
        self.assertIsNone(top.match_confidence)

    def test_abstain(self):
        for args in [dict(level=None), dict(level=34), dict(history=""), dict(note="Candidate limit")]:
            self.assertFalse(self.lookup(["Pilot猫"], **args)[0].ai_suggested)
        for names in [["Pilot猫", "Pllot猫"], ["Pilot猫", "Pilot猫"], ["P1lot★"]]:
            self.assertFalse(any(r.ai_suggested for r in self.lookup(names)))

    def test_exact(self):
        top = self.lookup(["Pilot猫", "P1lot猫"])[0]
        self.assertEqual(top.match_confidence, 99)
        self.assertFalse(top.ai_suggested)

    def test_retry(self):
        service = Lookup.__new__(Lookup)
        service.search = Mock(side_effect=[([], ""), ([{"id":"2"}], "")])
        service.candidate = lambda p: Result("", "PILOT", "2", tracker_level=36,
            history_evidence="12 ranked games", status="current_elo")
        self.assertTrue(service.lookup("P|LOT", 36)[0].ai_suggested)
        service.search.assert_called_with("PILOT")
