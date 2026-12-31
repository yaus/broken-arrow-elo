import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
import broken_arrow_elo as core
from teammates import compare, check
from freshness import event_timestamp


def report(key, end=10):
    roster = {str(i): dict(Id=i, **({"TeamId": 1} if i > 5 else {})) for i in range(1, 11)}
    return dict(matchId=key, data=dict(EndTime=end, Data=roster))


class TeammatesTest(unittest.TestCase):
    def test_both_teams_independent_and_partial(self):
        roster = dict(source_kind="log", timestamp="2026-10-29 18:10:00.000", fight_id="99",
                      own_team="Alpha", own_id=6,
                      row_players=[dict(id=i, team="Bravo") for i in range(1, 6)],
                      own_players=[dict(id=i, team="Alpha") for i in range(6, 11)])
        before = event_timestamp(roster["timestamp"])
        def fetch(path):
            pid = parse_qs(urlsplit(path).query)["stbid"][0]
            if pid == "10":
                raise core.ToolError("unavailable")
            return {"matches": [report(i, before - 6000 + 1000*i) for i in range(1,6)] + [report(99, before - 1)]}
        with patch.object(core.Lookup, "batrace_request", side_effect=fetch) as api:
            result = check(roster)
            self.assertEqual(api.call_count, 10)
            self.assertEqual(result["failed"], [])
            self.assertEqual(result["own"]["failed"], ["10"])
            for side, ids in [(result, set("12345")), (result["own"], {"6","7","8","9","10"})]:
                self.assertEqual(set(side["coverage"]), ids)
                self.assertEqual(side["total"], 5)
                self.assertTrue(side["links"])
                for group in side["links"]:
                    self.assertTrue(set(group["ids"]) <= ids)
                    self.assertNotIn("10", group["ids"])
            roster["own_players"][0]["id"] = 1
            with self.assertRaises(core.ToolError):
                check(roster)
            self.assertEqual(api.call_count, 10)

    def test_prior_only(self):
        row = report(1)
        data = compare({"1": [row, row, report(2), report(3, 20)], "2": [row], "3": [], "6": []}, 2, 20)
        self.assertEqual(data["total"], 1)
        self.assertEqual(data["groups"][0]["ids"], ("1", "2", "3"))
        self.assertEqual(data["pairs"][0]["games"], ["1"])
        self.assertEqual(sum(p["opposed"] for p in data["pairs"]), 3)

    def test_invalid(self):
        a, b, c = report(1), report(2), report(3)
        a["data"]["Data"].pop("10")
        b["data"]["Data"]["1"]["Id"] = 44
        c["data"]["Data"]["6"]["TeamId"] = 0
        self.assertEqual(compare({"1":[a,b,c]}, 4, 20)["total"], 0)

    def test_conflicts(self):
        other = report(1)
        other["data"]["Data"]["1"]["TeamId"] = 1
        other["data"]["Data"]["6"]["TeamId"] = 0
        self.assertEqual(compare({"1":[report(1)],"2":[other]}, 2, 20)["total"], 0)

    def test_linked_trio_and_no_transitive_merge(self):
        rows = [report(i, i) for i in range(1, 6)]
        data = compare({k:rows for k in ("1","2","3","6")}, 99, 20)
        self.assertEqual(data["links"], [dict(ids=["1","2","3"],count=5,score=83)])
        self.assertFalse(compare({"1":rows,"2":[]}, 99, 20)["links"])
        self.assertFalse(compare({"1":rows[:2],"2":rows[:2]}, 99, 20)["links"])
        for row in rows[:2]:
            row["data"]["Data"]["3"]["TeamId"] = 1
            row["data"]["Data"]["6"]["TeamId"] = 0
        for row in rows[3:]:
            row["data"]["Data"]["1"]["TeamId"] = 1
            row["data"]["Data"]["6"]["TeamId"] = 0
        result = compare({k:rows for k in ("1","2","3")}, 99, 20)
        self.assertTrue(all(len(g["ids"]) == 2 for g in result["links"]))

    def test_intermittent_does_not_link(self):
        rows = [report(i, i) for i in range(1, 10)]
        for row in rows[1::2]:
            row["data"]["Data"]["1"]["TeamId"] = 1
            row["data"]["Data"]["6"]["TeamId"] = 0
        self.assertEqual(compare({"1":rows,"2":rows}, 99, 20)["links"], [])

    def test_current_session_required(self):
        rows = [report(i, i) for i in range(1, 8)]
        self.assertFalse(compare({"1":rows, "2":rows}, 99, 5500)["links"])
        apart = report(10, 10)
        apart["data"]["Data"]["1"]["TeamId"] = 1
        apart["data"]["Data"]["6"]["TeamId"] = 0
        self.assertFalse(compare({"1":rows+[apart], "2":rows+[apart]}, 99, 20)["links"])
        self.assertTrue(compare({"1":rows+[apart], "2":rows+[apart]}, 10, 10)["links"])
