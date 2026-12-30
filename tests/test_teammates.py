import unittest
from teammates import compare


def report(key, end=10):
    roster = {str(i): dict(Id=i, **({"TeamId": 1} if i > 5 else {})) for i in range(1, 11)}
    return dict(matchId=key, data=dict(EndTime=end, Data=roster))


class TeammatesTest(unittest.TestCase):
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
