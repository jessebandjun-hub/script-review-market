"""Local scheduling and accounting. All databases live in temporary directories."""
import os
import io
import subprocess
from contextlib import redirect_stdout, redirect_stderr
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from concurrent.futures import ThreadPoolExecutor
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch

ROOT = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT / "scripts"))
import sr_tasks as T
import review as R
sys.path.insert(0, str(ROOT / "gateway"))
import server as G


class Tasks(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        db = patch.object(T, "DB", Path(temp.name) / "tasks.db")
        db.start()
        self.addCleanup(db.stop)

    def test_first_in_first_out(self):
        a = T.enqueue("a")
        b = T.enqueue("b")
        with self.assertRaises(T.Blocked):
            T.enqueue("a")
        self.assertEqual(T.position(b), 1)
        self.assertEqual(T.position(a), 0)
        T.finish(a, "done")
        self.assertEqual(T.position(b), 0)

    def test_tasks_views_and_default(self):
        self.assertEqual(R._daily_limit({}), 100)
        self.assertEqual(R._daily_limit({"gateway": {"daily_budget_cny": 0}}), 0)
        T.enqueue("demo")
        job = T.reserve("demo", "sample", "test:gpt-5.5", 100)
        T.settle(job, "ok", dict(prompt_tokens=10000, cached_tokens=2500, completion_tokens=90), 4)
        for admin in (False, True):
            out = io.StringIO()
            with patch.object(R, "is_publisher", return_value=admin), redirect_stdout(out):
                R._show_tasks()
            self.assertIn("任务 #1", out.getvalue())
            if admin:
                self.assertIn("¥100.00", out.getvalue())
                self.assertIn("25.0%", out.getvalue())
            else:
                self.assertNotRegex(out.getvalue(), r"¥|费用|额度|预算|用量|Token|缓存命中|80%")

    def test_hidden_budget_and_error(self):
        out = io.StringIO()
        with patch.object(R, "is_publisher", return_value=False), patch.object(
                R, "gateway_caps", return_value={"local_tasks"}), redirect_stdout(out), redirect_stderr(out):
            with patch.object(R, "_local_fees", side_effect=[80, 100]):
                self.assertFalse(R._local_budget({}))
                self.assertTrue(R._local_budget({}))
            with self.assertRaises(SystemExit):
                R.die("已达本机今日预算，未找到有效缓存，本次未转发。")
            R.cmd_menu(Namespace(show=None, json=True))
        self.assertIn("联系管理员", out.getvalue())
        self.assertNotRegex(out.getvalue(), r"¥|费用|额度|预算|用量|Token|缓存命中|80%|price")

    def test_group_message(self):
        _, flow = R.flows_mod.resolve("card1")
        for cached in (True, False):
            msg = R.wecom_summary(flow, "demo", 92, "通过", None, [],
                                  stats=dict(tokens=5000, cost=1.6, chars=300, cached=cached))
            self.assertNotRegex(msg, r"¥|费用|额度|预算|tokens|缓存命中")
            self.assertIn("300 字", msg)

    def test_public_counts_without_costs(self):
        out = io.StringIO()
        cfg = {"_workspace": T.DB.parent}
        state = dict(unlimited=True, used=1, mode="script", daily_scripts=2,
                     daily_scripts_eff=2, scripts_today=["demo"])
        with patch.multiple(R, is_publisher=lambda: False, load_config=lambda *a: cfg,
                            load_quota=lambda c: {"limits": {"daily":20, "monthly":200}},
                            usage_counts=lambda c: dict(day=2, month=5, day_tokens=777, month_tokens=999),
                            quota_identity=lambda c: "demo", quota_state=lambda *a: state,
                            grants_raw=lambda: [], gate_cap=lambda: 2), redirect_stdout(out):
            R.cmd_quota(Namespace(action="show", config=None, workspace=None))
        for part in ("2 个新剧本", "今日已用 1", "每关每天 2 次", "2/20", "5/200"):
            self.assertIn(part, out.getvalue())
        self.assertNotRegex(out.getvalue(), r"(?i)¥|费用|预算|token|777|999")

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_access_denied_preserves_queue(self):
        with patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1, "", "Access denied")):
            self.assertTrue(R._pid_alive(os.getppid()))

    def test_gateway_missing_ledger(self):
        with patch.object(R, "gateway_caps", return_value=["sse"]), patch.object(R, "_open") as send:
            with self.assertRaises(SystemExit):
                R.call_gateway({"gateway": {"url": "http://localhost"}},
                               {"mode": "prompt", "require_local_tasks": True})
            send.assert_not_called()

    def test_upgrade_restarts_old_gateway(self):
        import json
        caps = ["temperature", "cache_drop", "provider_switch", "sse"]
        old = (True, json.dumps({"api_key": True, "caps": caps}))
        new = (True, json.dumps({"api_key": True, "caps": caps + ["local_tasks"]}))
        with patch.object(R, "health", side_effect=[old, new]), \
                patch.object(R, "stop_gateway", return_value=(1, "stopped")) as stop, \
                patch.object(R.time, "sleep"):
            self.assertTrue(R.ensure_gateway({"gateway": {}})[0])
            stop.assert_called_once()

    def test_failed_restart_does_not_report_ready(self):
        import json
        old = (True, json.dumps({"api_key": True, "caps": ["temperature", "cache_drop", "provider_switch"]}))
        with patch.object(R, "health", return_value=old), \
                patch.object(R, "stop_gateway", return_value=(0, "stop failed")), \
                patch.object(R.time, "sleep"):
            ok, msg = R.ensure_gateway({"gateway": {}})
            self.assertFalse(ok)

    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_stop_gateway_fallback(self):
        with patch.object(R, "gateway_pids", return_value=[12345]), \
                patch.object(R, "_pid_cmdline", return_value="python C:/test/gateway/server.py"), \
                patch.object(R, "pid_alive", side_effect=[True, False, False]), \
                patch.object(subprocess, "run", return_value=subprocess.CompletedProcess([], 1)), \
                patch.object(R.os, "kill") as terminate, patch.object(R, "_drop_pidfile"):
            self.assertEqual(R.stop_gateway()[0], 1)
            terminate.assert_called_once()

    def local_gateway(self, upstream):
        for obj in (patch.object(G, "CACHE_DB", T.DB.parent / "cache.db"),
                    patch.dict(G.SETTINGS, _token="", cache_ttl_days=7),
                    patch.object(G, "_UNCERTAIN", {}), patch.object(G, "audit"),
                    patch.object(G, "usage_add"), patch.object(G, "usage_snapshot", return_value={}),
                    patch.object(G, "over_budget", return_value=(False, "")),
                    patch.object(G, "_report_has_score_section", return_value=True)):
            obj.start()
            self.addCleanup(obj.stop)
        stub = patch.object(G, "call_openai", side_effect=upstream)
        mock = stub.start()
        self.addCleanup(stub.stop)
        server = ThreadingHTTPServer(("127.0.0.1", 0), G.Handler)
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join)
        self.addCleanup(server.shutdown)
        cfg = {"gateway": {"url": f"http://127.0.0.1:{server.server_port}", "daily_budget_cny": 0.01}}
        def submit(rid, user="material"):
            return R.call_gateway(cfg, dict(mode="prompt", request_id=rid, system="rules",
                                           model="gpt-5.5", user=user, cache_only=R._local_budget(cfg)))
        return submit, mock

    def test_gateway_cache_after_limit(self):
        def upstream(payload, on_progress):
            on_progress(1, 12.5)
            on_progress(42, 39.0)
            return "report", dict(prompt_tokens=10000, cached_tokens=100, completion_tokens=500)
        submit, mock = self.local_gateway(upstream)
        self.assertFalse(submit("first")["cached"])
        self.assertTrue(submit("second")["cached"])
        with self.assertRaisesRegex(RuntimeError, "本机今日预算"):
            submit("third", "new material")
        self.assertEqual(mock.call_count, 1)
        rows = T.summary()["calls"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["first"], 12.5)

    def test_gateway_timeout_survives_restart(self):
        submit, mock = self.local_gateway(G.UpstreamTimeout("first_token", "timeout"))
        with self.assertRaisesRegex(RuntimeError, "timeout"):
            submit("first")
        G._UNCERTAIN.clear()
        with self.assertRaisesRegex(RuntimeError, "尚未确认"):
            submit("second")
        self.assertEqual(mock.call_count, 1)
        self.assertEqual(T.summary()["calls"][0]["state"], "unknown")

    def test_concurrent_reservations(self):
        def submit(i):
            try:
                return T.reserve("one-key", str(i), "p", 1860)
            except T.Blocked:
                return None
        with ThreadPoolExecutor(max_workers=8) as pool:
            self.assertEqual(sum(bool(x) for x in pool.map(submit, range(12))), 1)

    def test_real_entry_without_network(self):
        script = T.DB.parent / "script.txt"
        script.write_text("sample", encoding="utf-8")
        args = Namespace(script=script, flow="card1", append=[], base=[], recheck=False,
                         prev_report=None, mock=False, dry_run=False)
        key = R._queue_fingerprint(args)
        args.flow = "card2"
        self.assertNotEqual(key, R._queue_fingerprint(args))
        with patch.object(R, "cmd_audit", return_value=0) as audit, patch.object(R, "space_call", side_effect=OSError()):
            self.assertEqual(R._scheduled_audit(args), 0)
            audit.assert_called_once()
            self.assertEqual(R._show_tasks(), 0)
        self.assertEqual(T.summary()["queue"][0]["state"], "done")

    def test_admin_totals(self):
        tools = Path(__file__).resolve().parents[1]
        if not (tools / "ops_patrol.py").is_file():
            self.skipTest("发布机专用工具")
        sys.path.insert(0, str(tools))
        import ops_patrol
        msg = ops_patrol.usage_summary([{"费用":"0.32", "输入token":"200", "缓存token":"50"},
                                        {"费用":"0.10", "输入token":"300", "缓存token":"200"}, {}])
        for part in ("0.42", "50.0%", "缺失 1"):
            self.assertIn(part, msg)

    def test_recover_dead_owner(self):
        T.enqueue("a")
        T.recover(lambda pid: False)
        self.assertEqual(T.position(T.enqueue("a")), 0)

    def test_pending_survives_reopen(self):
        job = T.reserve("same", "one", "p", 600)
        with self.assertRaises(T.Blocked):
            T.reserve("same", "two", "p", 600)
        T.settle(job, "unknown", {}, None)
        with self.assertRaises(T.Blocked):
            T.reserve("same", "three", "p", 600)
        with patch.object(T.time, "time", return_value=T.time.time()+601):
            T.reserve("same", "four", "p", 600)

    def test_usage_and_cooldown(self):
        for i in range(2):
            job = T.reserve(str(i), str(i), "p", 600)
            T.settle(job, "unknown", {}, None)
        self.assertGreater(T.cooldown("p"), 0)
        self.assertEqual(T.cooldown("other"), 0)
        with patch.object(T.time, "time", return_value=T.time.time()+301):
            self.assertEqual(T.cooldown("p"), 0)

    def test_slow_responses(self):
        for i in range(3):
            job = T.reserve("same", str(i), "p", 600)
            T.settle(job, "ok", dict(prompt_tokens=200, cached_tokens=80,
                                     completion_tokens=100), 350)
        self.assertGreater(T.wait_limit("p", 600), 600)
        self.assertEqual(T.wait_limit("other", 600), 600)
        self.assertEqual(T.summary()["cached"], 240)
        self.assertEqual(T.summary()["output"], 300)


if __name__ == "__main__":
    unittest.main()
