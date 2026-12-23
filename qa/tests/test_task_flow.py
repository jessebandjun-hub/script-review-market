"""Offline workflow checks. No signing key, network or writable source tree required."""
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import task_flow as flow


class TaskTests(unittest.TestCase):
    def test_snapshot(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            script = root / "scripts/new.py"
            script.write_text("v1")
            first = flow.snapshot(root)
            script.write_text("v2")
            second = flow.snapshot(root)
            self.assertEqual(flow.changes(first, second), ["scripts/new.py"])
            self.assertEqual(flow.changes(second, {}), ["scripts/new.py"])
            self.assertIsNone(flow.select_tests(list(first), first))

    def test_selection(self):
        tests = {"build/tests/test_250.py", "build/tests/test_252.py", "build/tests/test_253.py",
                 "build/tests/test_2114.py", "build/tests/test_2414.py", "build/tests/test_2420.py"}
        result = flow.select_tests(["scripts/sr_report.py", "build/tests/test_250.py"], tests)
        self.assertIn("test_253", result)
        self.assertIn("test_250", result)
        self.assertEqual(flow.select_tests(["AGENT.md"], tests), [])
        self.assertIsNone(flow.select_tests(["scripts/flows.py"], tests))

    def test_prepare_order(self):
        pipeline = Mock(DIST_DIR=Path("dist"))
        stages = []
        with patch.object(flow, "signing_plan", return_value=(True, True)):
            flow.validate(Path("."), pipeline, Mock(), ["test_252"], 2, True,
                          lambda name, *args: stages.append(name))
        self.assertEqual(stages, ["rubrics pack", "sign", "verify", "full regression",
                                  "pack", "zip regression"])

    def test_stop_before_pack(self):
        pipeline = Mock()
        pipeline._run_tests.side_effect = SystemExit(1)
        with patch.object(flow, "signing_plan", return_value=(False, False)):
            with self.assertRaises(SystemExit):
                flow.validate(Path("."), pipeline, Mock(), None, 2, True,
                              lambda name, func, *args: func(*args))
        pipeline._run.assert_not_called()

    def test_resume(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "build").mkdir()
            (root / "build/release_pipeline.py").touch()
            with patch.object(flow, "__file__", str(root / "build/task_flow.py")):
                for args in (["start", "example"], ["note", "next"], ["status"]):
                    with patch.object(sys, "argv", ["task", *args]):
                        flow.main()
                state = next((root / "build/.sr-task").glob("*.json"))
                self.assertEqual(flow.json.loads(state.read_text(encoding="utf-8"))["notes"], ["next"])


if __name__ == "__main__":
    unittest.main()
