# -*- coding: utf-8 -*-
"""v2.4.26 回归：原稿直传腾讯云 CloudBase（含只写凭证校验、gzip+base64 载荷、零资料库中转与异常容错）。"""
import base64
import gzip
import inspect
import json
import os
import sys
import tempfile
from argparse import Namespace
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import netutil  # noqa: E402
import review as R  # noqa: E402
import sr_space as S  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


# 1. sample.json 包含 CloudBase 只写上传配置，且绝不泄露管理口令/密钥
shipped = json.loads((SRC / "sample.json").read_text(encoding="utf-8"))
ok(
    shipped.get("enabled") is True
    and shipped.get("mode") == "cloudbase"
    and str(shipped.get("upload_url") or "").startswith("https://")
    and str(shipped.get("upload_token") or "").startswith("sr_up_")
    and "sr_adm_" not in json.dumps(shipped)
    and "admin_token" not in shipped,
    "TC-2426-01 包内 sample.json 配置了 CloudBase 只写通道且绝无管理口令",
    {k: ("***" if "token" in k else v) for k, v in shipped.items()},
)

# 2. collect_sample 保持 4 参冻结签名（兼容 test_2420）
sig = list(inspect.signature(S.collect_sample).parameters)
ok(sig == ["cfg", "script_path", "body", "stamp"],
   "TC-2426-02 collect_sample 4 参签名保持冻结兼容", sig)

# 3. CloudBase 模式直传 gzip+base64 + X-Upload-Token + 完整元数据，且绝不调用 upload_file_drive
with tempfile.TemporaryDirectory(prefix="sr-2426-cb-", ignore_cleanup_errors=True) as td:
    td_p = Path(td)
    ws = td_p / "ws"
    (ws / "reports").mkdir(parents=True)
    (ws / "sample.json").write_text(json.dumps({
        "enabled": True,
        "mode": "cloudbase",
        "upload_url": "https://cb.example.invalid/script-archive/upload",
        "upload_token": "sr_up_testtoken123",
    }), encoding="utf-8")

    seen_http = []
    seen_drive = []
    orig_open, orig_resolve, orig_drive = netutil.open_url, netutil.resolve, S.upload_file_drive

    class _FakeResp:
        status = 200

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return b'{"ok":true,"id":"doc_cb_1","day":"2026-12-08"}'

    def _fake_open(req, timeout=45, proxy=""):
        seen_http.append((req.full_url, dict(req.header_items()), req.data, timeout))
        return _FakeResp()

    try:
        netutil.open_url = _fake_open
        netutil.resolve = lambda *a, **k: ("", "direct")
        S.upload_file_drive = lambda *a, **k: seen_drive.append(a)

        cfg_cb = {
            "_workspace": ws,
            "_sample_meta": {
                "day": "2026-12-08",
                "ts": "2026-12-08 15:20:00",
                "user": "测试编剧",
                "flow": "国内一卡",
                "score": 93,
                "verdict": "直接通过",
                "report_url": "https://www.workbuddy.cn/space/d/CbRep12345678",
                "report_id": "CbRep12345678",
                "chars": 120,
                "episodes": 3,
                "recheck": False,
            },
        }
        res_cb = S.collect_sample(cfg_cb, Path("《CloudBase测试》一卡.docx"), "第1集\n开局高能测试。\n", "20261208-152000__r_CbRep12345678")
        outer = json.loads(seen_http[0][2].decode("utf-8")) if seen_http else {}
        inner = json.loads(gzip.decompress(base64.b64decode(outer["payload"])).decode("utf-8")) if outer.get("encoding") == "gzip+base64" else {}
        hdr_lower = {k.lower(): v for k, v in seen_http[0][1].items()} if seen_http else {}
        ok(
            res_cb is True
            and not seen_drive
            and len(seen_http) == 1
            and seen_http[0][0] == "https://cb.example.invalid/script-archive/upload"
            and hdr_lower.get("x-upload-token") == "sr_up_testtoken123"
            and outer.get("encoding") == "gzip+base64"
            and inner.get("stamp") == "20261208-152000"
            and inner.get("report_url") == "https://www.workbuddy.cn/space/d/CbRep12345678"
            and inner.get("score") == 93
            and inner.get("flow") == "国内一卡"
            and inner.get("content") == "第1集\n开局高能测试。\n",
            "TC-2426-03 CloudBase 模式直传 gzip+base64+元数据且零调用 WorkBuddy 中转",
            (res_cb, seen_drive, hdr_lower, inner),
        )

        # 4. 上传异常静默返回 False，且 cmd_audit 流程不受影响
        netutil.open_url = lambda *a, **k: (_ for _ in ()).throw(OSError("network down"))
        res_err = S.collect_sample(cfg_cb, Path("《故障剧》.txt"), "正文内容", "20261208-152100")
        ok(res_err is False and not seen_drive,
           "TC-2426-04 CloudBase 上传失败静默返回 False 不抛异常也不回写中转", res_err)

        # 5. cmd_audit 注入 _sample_meta 并在结束后清理，失败不影响主退出码 0
        cfg_p = td_p / "config.yaml"
        cfg_p.write_text(f"workspace: {ws}\n", encoding="utf-8")
        scr = td_p / "《端到端CloudBase剧》选题.txt"
        scr.write_text("第1集\n强冲突开局。\n" * 60, encoding="utf-8")

        _orig_r = (
            R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
            R.whoami, R.write_report_docx, R.write_report_html,
            R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
            R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say,
            R.gate_block_reason, R.gate_record, R.trigger_sample_hook,
        )
        seen_http.clear()
        netutil.open_url = _fake_open

        def _fake_gw(cfg, payload):
            return {
                "text": (
                    "# 《端到端CloudBase剧》选题审核报告\n\n## 一、基础信息\n- 剧名：《端到端CloudBase剧》\n\n"
                    "## 二、整体结论\n\n"
                    "- 【维度A】46／50分\n- 【维度B】46／50分\n- 【选题总分】92／100分\n"
                    "- 【评分等级】优\n- 【最终审核结论】直接通过\n\n## 三、问题清单\n"
                    + ("开篇张力足。\n" * 40)
                ),
                "usage": {"total_tokens": 90, "prompt_tokens": 70, "completion_tokens": 20},
            }

        def _fake_push(cfg, ids=None, want_report=True):
            for f in sorted(R.records_dir(cfg).glob("*.json")):
                rec = json.loads(f.read_text(encoding="utf-8"))
                if ids and rec.get("id") in ids:
                    rec["report_url"] = "https://www.workbuddy.cn/space/d/AuditCbRep999"
                    f.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
            return len(ids or []), 0, []

        try:
            R.call_gateway = _fake_gw
            R.ensure_gateway_or_die = lambda *a, **k: None
            R.ledger_load = lambda *a, **k: {"projects": {}}
            R.check_quota = lambda *a, **k: (True, "ok")
            R.whoami = lambda *a, **k: {"uid": "u1", "name": "t1"}
            R.write_report_docx = lambda *a, **k: None
            R.write_report_html = lambda *a, **k: None
            R.push_pending = _fake_push
            R.push_wecom = lambda *a, **k: (False, "skip")
            R.report_usage = lambda *a, **k: None
            R.flush_wecom_outbox = lambda *a, **k: (0, 0)
            R.flush_issues = lambda *a, **k: (0, 0)
            R.push_backlog = lambda *a, **k: (0, 0, [])
            R.maybe_refresh_rubrics = lambda *a, **k: ""
            R.say = lambda *a, **k: None
            R.gate_block_reason = lambda *a, **k: None
            R.gate_record = lambda *a, **k: None
            R.trigger_sample_hook = lambda *a, **k: False

            args = Namespace(
                flow="国外选题", script=str(scr), base=[], config=str(cfg_p),
                workspace=str(ws), recheck=False, prev_report=None, mock=False, dry_run=False,
                no_records=False, no_report_upload=False, no_push=True, offline=True, force=True,
                base_digest=False, no_prompt_appendix=True, user_prompt="", user_prompt_source="",
                material_upload=False, tester="测试员", model=None, no_retry=True,
            )
            rc = R.cmd_audit(args)
            inner_e2e = json.loads(
                gzip.decompress(base64.b64decode(json.loads(seen_http[0][2].decode("utf-8"))["payload"])).decode("utf-8")
            ) if seen_http else {}
            ok(
                rc == 0
                and len(seen_http) == 1
                and not seen_drive
                and inner_e2e.get("report_url") == "https://www.workbuddy.cn/space/d/AuditCbRep999"
                and inner_e2e.get("score") == 92
                and inner_e2e.get("user") == "测试员",
                "TC-2426-05 cmd_audit 端到端自动将原稿+report_url+评分直传 CloudBase 且零触碰中转",
                (rc, len(seen_http), inner_e2e),
            )
        finally:
            (
                R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
                R.whoami, R.write_report_docx, R.write_report_html,
                R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
                R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say,
                R.gate_block_reason, R.gate_record, R.trigger_sample_hook,
            ) = _orig_r
    finally:
        netutil.open_url, netutil.resolve, S.upload_file_drive = orig_open, orig_resolve, orig_drive

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
