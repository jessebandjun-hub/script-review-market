"""Offline regression for release discovery and the pre-audit gate."""
import argparse
import json
import os
import sys
import tempfile
import time
import unittest
import urllib.error
from pathlib import Path
from unittest.mock import Mock, patch

ROOT = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT / "scripts"))
import review as R


class UpdateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cache = Path(tmp.name) / "update-check.json"
        self.lookup = Mock(return_value="v2.5.7")
        self.issue = Mock()
        self.install = Mock(return_value=1)
        self.space = Mock(return_value={"nodes": []})
        self.args = argparse.Namespace()
        for p in (patch.dict(os.environ, {"MARKET_TOKEN": "stub"}, clear=True),
                  patch.multiple(R, UPDATE_CACHE=self.cache, _remote_latest_code=self.lookup,
                                 _wait_update_idle=lambda: True, agent_version=lambda: "2.5.4",
                                 load_config=Mock(return_value={}), record_settings=lambda cfg: {"space_id": "s"},
                                 report_issue=self.issue, space_call=self.space, say=Mock(),
                                 _auto_update=self.install)):
            p.start()
            self.addCleanup(p.stop)

    def cached(self, age=0):
        self.cache.write_text(json.dumps(dict(ts=time.time()-age, state="current",
                                              tag="v2.5.7")), encoding="utf-8")

    def test_shared_cache_recomputes_comparison(self):
        self.cached()
        self.assertEqual(R.check_latest_code(), ("newer", "v2.5.7"))
        with patch.object(R, "agent_version", return_value="2.5.7"):
            self.assertEqual(R.check_latest_code(), ("current", "v2.5.7"))

    def test_expired_known_release_survives_network_failure(self):
        self.cached(900)
        self.lookup.side_effect = TimeoutError("private-string")
        with self.assertRaises(SystemExit):
            R.version_gate(self.args)
        self.assertNotIn("private-string", str(self.issue.call_args_list))
        self.assertIn("网络", str(self.issue.call_args_list))

    def test_missing_config_no_false_latest(self):
        os.environ.clear()
        self.assertEqual(R.version_gate(self.args), "ok")
        self.assertIn("配置", str(self.issue.call_args_list))
        self.space.assert_called()
        os.environ["MARKET_TOKEN"] = "restored"
        self.assertEqual(R.check_latest_code()[0], "newer")

    def test_http_error_is_redacted(self):
        self.lookup.side_effect = urllib.error.HTTPError("private-url", 401, "secret", {}, None)
        self.assertEqual(R.version_gate(self.args), "ok")
        self.assertIn("授权", str(self.issue.call_args_list))
        self.assertNotIn("private-url", str(self.issue.call_args_list))

    def test_known_release_cannot_be_skipped(self):
        self.cached(600)
        for option in ("offline", "allow_outdated"):
            with self.subTest(option=option), self.assertRaises(SystemExit):
                R.version_gate(argparse.Namespace(**{option: True}))
        self.lookup.assert_not_called()

    def test_install_failure(self):
        with self.assertRaises(SystemExit):
            R.version_gate(self.args)
        self.assertIn("安装", str(self.issue.call_args_list))

    def test_no_records(self):
        self.lookup.side_effect = TimeoutError()
        self.assertEqual(R.version_gate(argparse.Namespace(no_records=True)), "ok")
        self.issue.assert_not_called()

    def test_unknown_after_restart(self):
        os.environ["SR_AUTO_UPDATED"] = "1"
        os.environ["SR_UPDATE_TARGET"] = "v2.5.7"
        self.lookup.side_effect = TimeoutError()
        with self.assertRaises(SystemExit):
            R.version_gate(self.args)

    def test_skip_draft_prerelease_malformed_and_no_zip(self):
        rows = [{"tag_name":"v2.5.7","assets":[{"name":"script-review-v2.5.7.zip"}]}]
        rows += [dict(rows[0], tag_name=tag, **kw) for tag,kw in [
            ("v2.5.8",dict(draft=True)),("v2.5.9",dict(prerelease=True)),
            ("v10-broken",{}),("v2.6.0",dict(assets=[]))]]
        self.assertEqual(R._installable_release(rows)["tag_name"], "v2.5.7")

    def test_signed_notice_and_failed_primary(self):
        os.environ.clear()
        seed = bytes(range(32))
        ed = R.policy_guard.ed25519
        signature = ed.sign(seed, R._release_notice_message("v2.5.7")).hex()
        self.space.side_effect = [
            {"nodes": [{"title": "剧本审核正式版 v2.5.7", "id": "a"},
                       {"title": "剧本审核正式版 v2.6.0", "id": "b"}]},
            {"content": "SRVERSION" + signature}, {"content": "SRVERSION" + signature}]
        with patch.object(R.policy_guard, "PUBKEY_HEX", ed.public_key(seed).hex()):
            self.assertEqual(R.check_latest_code(), ("newer", "v2.5.7"))
        self.assertEqual(self.space.call_count, 3)

    def test_notice_new_document_api(self):
        seed = bytes(range(32))
        ed = R.policy_guard.ed25519
        signature = ed.sign(seed, R._release_notice_message("v2.5.11")).hex()
        self.space.side_effect = [
            {"nodes": [{"title": "剧本审核正式版 v2.5.11", "id": "a"}]},
            R.SpaceError("api_error", "unknown api: space.workspace.get-doc-review"),
            {"markdown": "SRVERSION" + signature},
        ]
        cfg = {"space": {}}
        with patch.object(R, "record_settings", return_value={"space_id": "s"}), \
                patch.object(R.policy_guard, "PUBKEY_HEX", ed.public_key(seed).hex()):
            self.assertEqual(R._space_release(cfg), "v2.5.11")
        self.assertEqual(self.space.call_args.args[0], "doc.read-document")
        self.assertEqual(self.space.call_args.args[1], {"node_id": "a"})

    def test_read_only_issue_output(self):
        self.lookup.side_effect = TimeoutError("private-url")
        with patch.object(sys, "argv", ["review.py", "audit", "--script", "private-script"]):
            R.version_gate(self.args)
        self.assertEqual(self.issue.call_args.kwargs["output"], self.issue.call_args.args[2])
        self.assertNotIn("private-script", str(self.issue.call_args_list))

    def test_versions_per_account(self):
        tools = Path(__file__).resolve().parents[1]
        if not (tools / "ops_patrol.py").is_file():
            self.skipTest("市场仓库不包含发布方巡检工具")
        sys.path.insert(0, str(tools))
        import ops_patrol
        rows = [(day, day, {"账号UID": user, "agent版本": version}) for day,user,version in [
            ("01","a","2.5.4"), ("01","b","2.5.4"), ("02","b","2.5.4"), ("02","a","2.5.7")]]
        counts, behind = ops_patrol.version_summary(rows, "v2.5.7")
        self.assertEqual(dict(counts), {"2.5.7":1,"2.5.4":1})
        self.assertEqual([entry[-1] for entry in behind], [2])


if __name__ == "__main__":
    unittest.main()
