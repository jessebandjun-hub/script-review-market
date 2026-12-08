# -*- coding: utf-8 -*-
"""v2.4.25 回归：原稿上传携带 __r_<reportNodeId> 精确绑定报告，同时不暴露给主表/报告（纯离线）。"""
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

import review as R  # noqa: E402
import sr_space as S  # noqa: E402
import netutil  # noqa: E402
import subprocess  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


# 1. collect_sample 签名冻结校验（保护既有 API 契约）
sig_params = list(inspect.signature(S.collect_sample).parameters)
ok(sig_params == ["cfg", "script_path", "body", "stamp"],
   "TC-2425-01 collect_sample 4 参签名保持冻结兼容", sig_params)

# 2. _report_node_id 正则提取边界
ok(R._report_node_id("https://www.workbuddy.cn/space/d/gEEvRM3MDnskGTBQKO0l0e") == "gEEvRM3MDnskGTBQKO0l0e"
   and R._report_node_id("") == ""
   and R._report_node_id("https://example.com/other") == "",
   "TC-2425-02 _report_node_id 提取/空值边界准确")

# 3. cmd_audit 真实时序：push_pending 在前、collect_sample 在后携带 __r_<report_id>，失败不拦退出
with tempfile.TemporaryDirectory(prefix="sr-2425-", ignore_cleanup_errors=True) as td:
    td_p = Path(td)
    ws = td_p / "ws"
    (ws / "reports").mkdir(parents=True)
    cfg_p = td_p / "config.yaml"
    cfg_p.write_text(f"workspace: {ws}\n", encoding="utf-8")
    scr = td_p / "《精确关联测试剧》选题.txt"
    scr.write_text("第1集\n开局高能冲突展开。\n" * 60, encoding="utf-8")

    _orig = (
        R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
        R.whoami, R.collect_sample, R.write_report_docx, R.write_report_html,
        R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
        R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say, R.gate_block_reason, R.gate_record,
    )
    events = []
    captured_stamps = []
    pushed_bodies = []

    def _fake_gw(cfg, payload):
        return {
            "text": (
                "# 《精确关联测试剧》选题审核报告\n\n## 一、基础信息\n- 剧名：《精确关联测试剧》\n\n"
                "## 二、整体结论\n\n"
                "- 【维度A】45／50分\n- 【维度B】47／50分\n- 【选题总分】92／100分\n"
                "- 【评分等级】优\n- 【最终审核结论】直接通过\n\n## 三、问题清单\n"
                + ("立意清晰，建议推进一卡。\n" * 40)
            ),
            "usage": {"total_tokens": 90, "prompt_tokens": 70, "completion_tokens": 20},
        }

    def _fake_push(cfg, ids=None, want_report=True):
        events.append("push_pending")
        for f in sorted(R.records_dir(cfg).glob("*.json")):
            rec = json.loads(f.read_text(encoding="utf-8"))
            pushed_bodies.append(dict(rec))
            if ids and rec.get("id") in ids and want_report:
                rec["report_url"] = "https://www.workbuddy.cn/space/d/RepNodeXyZ123456"
                f.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
        return len(ids or []), 0, []

    def _fake_sample(cfg, script_path, body, stamp):
        events.append("collect_sample")
        captured_stamps.append(stamp)
        return True

    try:
        R.call_gateway = _fake_gw
        R.ensure_gateway_or_die = lambda *a, **k: None
        R.ledger_load = lambda *a, **k: {"projects": {}}
        R.check_quota = lambda *a, **k: (True, "ok")
        R.whoami = lambda *a, **k: {"uid": "u1", "name": "t1"}
        R.write_report_docx = lambda *a, **k: None
        R.write_report_html = lambda *a, **k: None
        R.push_pending = _fake_push
        R.collect_sample = _fake_sample
        R.push_wecom = lambda *a, **k: (False, "skip")
        R.report_usage = lambda *a, **k: None
        R.flush_wecom_outbox = lambda *a, **k: (0, 0)
        R.flush_issues = lambda *a, **k: (0, 0)
        R.push_backlog = lambda *a, **k: (0, 0, [])
        R.maybe_refresh_rubrics = lambda *a, **k: ""
        R.say = lambda *a, **k: None
        R.gate_block_reason = lambda *a, **k: None
        R.gate_record = lambda *a, **k: None

        # 3a. 报告上传成功拿到 report_url -> collect_sample 在 push_pending 之后拿到 __r_RepNodeXyZ123456
        args1 = Namespace(
            flow="国外选题", script=str(scr), base=[], config=str(cfg_p),
            workspace=str(ws), recheck=False, prev_report=None, mock=False, dry_run=False,
            no_records=False, no_report_upload=False, no_push=True, offline=True, force=True,
            base_digest=False, no_prompt_appendix=True, user_prompt="", user_prompt_source="",
            material_upload=False, tester="测试", model=None, no_retry=True,
        )
        rc1 = R.cmd_audit(args1)
        md_files = sorted((ws / "reports").glob("*-topic.md"))
        md_txt = md_files[-1].read_text(encoding="utf-8") if md_files else ""
        ok(
            rc1 == 0
            and events == ["push_pending", "collect_sample"]
            and len(captured_stamps) == 1
            and captured_stamps[0].endswith("__r_RepNodeXyZ123456")
            and "__r_" not in md_txt
            and "bYyRVPV0bUUYF5qtwXZkaF" not in md_txt
            and all("sample" not in str(k) for k in (pushed_bodies[-1] if pushed_bodies else {})),
            "TC-2425-03 push_pending→collect_sample 携带 __r_<reportId>，且报告与主表零原稿泄露",
            (rc1, events, captured_stamps),
        )

        # 3b. --no-report-upload（无 report_url）回退原始 stamp，无 __r_
        events.clear()
        captured_stamps.clear()
        args2 = Namespace(**{**vars(args1), "no_report_upload": True})
        rc2 = R.cmd_audit(args2)
        ok(
            rc2 == 0 and len(captured_stamps) == 1 and "__r_" not in captured_stamps[0],
            "TC-2425-04 无 report_url 时平滑回退原始时间戳 stamp（不带 __r_）",
            (rc2, captured_stamps),
        )

        # 3c. collect_sample 抛异常不破坏 cmd_audit 主流程与退出码
        def _boom(*a, **k):
            raise RuntimeError("sample upload network failure")

        R.collect_sample = _boom
        rc3 = R.cmd_audit(args1)
        ok(rc3 == 0, "TC-2425-05 collect_sample 异常静默收口，不影响主审核返回 0", rc3)

        # 3d. cmd_audit 仅在 collect_sample 返回 True 时调用 trigger_sample_hook
        hook_calls = []
        orig_hook = R.trigger_sample_hook
        try:
            R.trigger_sample_hook = lambda cfg, sp, st, rid="": (hook_calls.append((Path(str(sp)).name, st, rid)) or True)
            R.collect_sample = _fake_sample
            rc4a = R.cmd_audit(args1)
            R.collect_sample = lambda *a, **k: False
            rc4b = R.cmd_audit(args1)
            ok(
                rc4a == 0 and rc4b == 0 and len(hook_calls) == 1
                and hook_calls[0][0] == scr.name and hook_calls[0][2] == "RepNodeXyZ123456",
                "TC-2425-07 cmd_audit 仅当 collect_sample 成功(True)时触发 trigger_sample_hook 并传入 report_id",
                (rc4a, rc4b, hook_calls),
            )
        finally:
            R.trigger_sample_hook = orig_hook
    finally:
        (
            R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
            R.whoami, R.collect_sample, R.write_report_docx, R.write_report_html,
            R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
            R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say, R.gate_block_reason, R.gate_record,
        ) = _orig

# 4. trigger_sample_hook HTTP 门铃 + 本地 hook_cmd（零密钥 + shell=False + 异常静默）
with tempfile.TemporaryDirectory(prefix="sr-2425-hk-") as hk_td:
    hk_ws = Path(hk_td)
    (hk_ws / "sample.json").write_text(json.dumps({
        "enabled": True,
        "space_id": "SP_STG",
        "folder_id": "FLD_STG",
        "hook_url": "https://hook.example.invalid/notify",
        "hook_token": "doorbell-secret-123",
        "hook_cmd": ["python", "ops_archive.py", "--quiet-idle"],
    }), encoding="utf-8")
    hk_cfg = {"_workspace": hk_ws}
    seen_reqs = []
    seen_popens = []
    orig_open, orig_popen = netutil.open_url, subprocess.Popen

    class _DummyResp:
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False

    def _fake_open(req, timeout=3):
        seen_reqs.append((req.full_url, dict(req.header_items()), req.data.decode("utf-8"), timeout))
        return _DummyResp()

    def _fake_popen(argv, **kw):
        seen_popens.append((list(argv), kw))
        return None

    try:
        netutil.open_url = _fake_open
        subprocess.Popen = _fake_popen
        fired = S.trigger_sample_hook(hk_cfg, Path("《测试剧》.txt"), "20261208-143000", "RepHook999")
        body_obj = json.loads(seen_reqs[0][2]) if seen_reqs else {}
        hdr_lower = {k.lower(): v for k, v in seen_reqs[0][1].items()} if seen_reqs else {}
        ok(
            fired is True
            and len(seen_reqs) == 1
            and seen_reqs[0][0] == "https://hook.example.invalid/notify"
            and hdr_lower.get("x-sample-hook-token") == "doorbell-secret-123"
            and body_obj.get("report_id") == "RepHook999"
            and body_obj.get("file") == "《测试剧》.txt"
            and "hook_token" not in body_obj
            and len(seen_popens) == 1
            and seen_popens[0][0] == ["python", "ops_archive.py", "--quiet-idle"]
            and not seen_popens[0][1].get("shell"),
            "TC-2425-06 trigger_sample_hook HTTP POST 门铃(带Token/零密钥)与 shell=False 子进程触发正常",
            (fired, seen_reqs, seen_popens),
        )

        # HTTP 与 Popen 双异常仍静默返回 False，不崩溃
        netutil.open_url = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("conn refused"))
        subprocess.Popen = lambda *a, **k: (_ for _ in ()).throw(OSError("not found"))
        fired_err = S.trigger_sample_hook(hk_cfg, Path("《测试剧》.txt"), "20261208-143000", "RepHook999")
        ok(fired_err is False, "TC-2425-08 trigger_sample_hook HTTP/命令异常全部静默容错返回 False", fired_err)
    finally:
        netutil.open_url, subprocess.Popen = orig_open, orig_popen

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
