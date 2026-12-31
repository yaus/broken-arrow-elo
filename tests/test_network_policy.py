from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import broken_arrow_elo as core
from engine_bridge import Engine
from network_policy import NetworkPolicy
from player_identity import IdentityCache
from roster_watch import latest_roster
from tests.test_roster_watch import roster_text


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = Path(self.tmp.name)
        self.engine = Engine(self.folder / "results")
        self.policy = NetworkPolicy()
        for obj in (patch.object(core.HttpClient, "policy", self.policy),
                    patch("engine_bridge.identities", IdentityCache(self.folder))):
            obj.start()
            self.addCleanup(obj.stop)
        self.url = "https://battlegroup.website/cgi-bin/api.py/players/search?steam_id=123"

    def test_offline(self):
        data = latest_roster(roster_text(), self.folder / "game.log")[0].data()
        data["match_state"] = "ended"
        context = self.engine.context(data)
        with patch.object(core.HttpClient, "fetch") as network, patch("engine_bridge.match_report.fetch_report") as report:
            self.engine.handle(dict(op="lookup", offline=True, third_party=True, both=True, token=context["token"]))
            for op in ("teammates", "metadata"):
                with self.assertRaises(core.ToolError):
                    self.engine.handle(dict(op=op, offline=True, third_party=True))
            with self.assertRaises(core.ToolError):
                core.HttpClient().get(self.url)
            network.assert_not_called()
            report.assert_not_called()

    def test_cache_expiry_isolation_and_counters(self):
        with patch("network_policy.time.monotonic", return_value=1) as now, patch.object(core.HttpClient, "fetch", return_value={"a": [1]}) as fetch:
            core.HttpClient().get(self.url)["a"].append(2)
            now.return_value = 900
            self.assertEqual(core.HttpClient().get(self.url), {"a": [1]})
            now.return_value = 901
            core.HttpClient().get(self.url)
            self.assertEqual(fetch.call_count, 2)
            self.assertEqual(self.policy.counters["BattleGroup"], dict(requests=2, hits=1, failures=0))
            self.engine.handle(dict(op="clear_profiles"))
            self.assertFalse(self.policy.cache)

    def test_shared_pacing_and_failures(self):
        with patch("network_policy.time.monotonic", side_effect=[1, 1.2, 2]), patch("search_control.sleep") as wait:
            self.policy.wait("BATrace", core.ToolError)
            self.policy.wait("BATrace", core.ToolError)
            self.assertAlmostEqual(wait.call_args.args[0], .8)
        with patch.object(core.HttpClient, "fetch", side_effect=core.ToolError("403")):
            with self.assertRaises(core.ToolError):
                core.HttpClient().get(self.url)
        self.assertEqual(self.policy.counters["BattleGroup"]["failures"], 1)
        self.assertFalse(self.policy.cache)
        self.policy.cooldown(self.url, 60)
        with self.assertRaisesRegex(core.ToolError, "rate-limited"):
            core.HttpClient().get(self.url)

    def test_clear_preserves_exports_and_stops_reimport(self):
        data = latest_roster(roster_text(), self.folder / "game.log")[0].data()
        self.engine.history.record(data)
        self.engine.handle(dict(op="history_note", owner="99", player="100", starred=True, note="example"))
        self.engine.handle(dict(op="clear_history"))
        result = self.engine.handle(dict(op="history_read"))
        self.assertFalse(result["rows"])
        self.assertFalse(result["notes"])
        self.engine.history.record(data)
        self.assertEqual(len(self.engine.handle(dict(op="history_read"))["rows"]), 10)
        export = self.folder / "results" / "old.json"
        export.parent.mkdir(exist_ok=True)
        export.write_text('[{"provider":"BattleGroup","player_id":"2","steam_id":"76500000000000009","status":"current_elo"}]')
        self.assertTrue(IdentityCache(self.folder).get("2"))
        self.engine.handle(dict(op="clear_profiles"))
        self.assertTrue(export.exists())
        self.assertFalse(IdentityCache(self.folder).get("2"))
