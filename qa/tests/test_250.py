# -*- coding: utf-8 -*-
"""v2.5.0 回归：原稿原件/纯文本 + 报告 .md/.docx 双源文件上传与超 70KB 自动分片直传 CloudBase。"""
import base64
import gzip
import hashlib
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


with tempfile.TemporaryDirectory(prefix="sr-250-", ignore_cleanup_errors=True) as td:
    td_p = Path(td)
    ws = td_p / "ws"
    (ws / "reports").mkdir(parents=True)
    (ws / "sample.json").write_text(json.dumps({
        "enabled": True,
        "mode": "cloudbase",
        "upload_url": "https://cb.example.invalid/script-archive/upload",
        "upload_token": "sr_up_v250_testtoken",
    }), encoding="utf-8")

    reqs = []
    chunk_store = {}
    orig_open, orig_resolve, orig_drive = netutil.open_url, netutil.resolve, S.upload_file_drive
    seen_drive = []

    class _FakeResp:
        def __init__(self, body_bytes):
            self.status = 200
            self._b = body_bytes

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self._b

    def _fake_open(req, timeout=45, proxy=""):
        body = json.loads(req.data.decode("utf-8"))
        reqs.append((req.full_url, {k.lower(): v for k, v in req.header_items()}, body, len(req.data)))
        if req.full_url.endswith("/upload/chunk"):
            fid = f"cloud://mock/_chunks/{body['upload_id']}/{body['index']:04d}.part"
            chunk_store[fid] = body["data"]
            return _FakeResp(json.dumps({"ok": True, "file_id": fid}).encode("utf-8"))
        return _FakeResp(b'{"ok":true,"id":"doc_250_1","day":"2026-12-08"}')

    try:
        netutil.open_url = _fake_open
        netutil.resolve = lambda *a, **k: ("", "direct")
        S.upload_file_drive = lambda *a, **k: seen_drive.append(a)

        # TC-250-01: .docx 原稿 + .md + .docx (小包直接单次 gzip+base64 POST)
        orig_docx = td_p / "《双源测试》一卡#01.docx"
        orig_docx_bytes = b"PK\x03\x04orig-docx-binary-test"
        orig_docx.write_bytes(orig_docx_bytes)
        rep_docx = td_p / "rep.docx"
        rep_docx_bytes = b"PK\x03\x04rep-docx-binary-test"
        rep_docx.write_bytes(rep_docx_bytes)

        cfg1 = {
            "_workspace": ws,
            "_sample_meta": {
                "day": "2026-12-08",
                "ts": "2026-12-08 16:08:00",
                "user": "测试员",
                "flow": "国内一卡",
                "score": 94,
                "verdict": "直接通过",
                "report_content": "# 测试报告\n\n- 总分：94",
                "report_file_name": "rep.md",
                "report_docx_path": str(rep_docx),
                "report_docx_name": "rep.docx",
            },
        }
        res1 = S.collect_sample(cfg1, orig_docx, "第1集\n开局强冲突。", "20261208-160800")
        inner1 = json.loads(gzip.decompress(base64.b64decode(reqs[0][2]["payload"])).decode("utf-8"))
        ok(
            res1 is True
            and not seen_drive
            and len(reqs) == 1
            and reqs[0][0].endswith("/upload")
            and base64.b64decode(inner1.get("orig_content_b64", "")) == orig_docx_bytes
            and inner1.get("orig_ext") == ".docx"
            and inner1.get("report_content") == "# 测试报告\n\n- 总分：94"
            and inner1.get("report_file_name") == "rep.md"
            and base64.b64decode(inner1.get("report_docx_b64", "")) == rep_docx_bytes
            and inner1.get("report_docx_name") == "rep.docx",
            "TC-250-01 小包单请求携带原稿二进制/纯文本与报告 .md/.docx",
            (len(reqs), inner1.keys()),
        )

        # TC-250-02: 纯 .txt 原稿不重复上传 orig_content_b64，仍上传双格式报告
        reqs.clear()
        orig_txt = td_p / "《纯文本测试》一卡.txt"
        orig_txt.write_text("第1集\n纯文本。", encoding="utf-8")
        res2 = S.collect_sample(cfg1, orig_txt, "第1集\n纯文本。", "20261208-160900")
        inner2 = json.loads(gzip.decompress(base64.b64decode(reqs[0][2]["payload"])).decode("utf-8"))
        ok(
            res2 is True
            and "orig_content_b64" not in inner2
            and inner2.get("report_content") == "# 测试报告\n\n- 总分：94"
            and base64.b64decode(inner2.get("report_docx_b64", "")) == rep_docx_bytes,
            "TC-250-02 纯 .txt 原稿不冗余上传 orig_content_b64，仍保留双格式报告",
            inner2.keys(),
        )

        # TC-250-03: 压缩后超 70KB 自动切换 /upload/chunk 分片直传并可完整还原
        reqs.clear()
        chunk_store.clear()
        incompressible_txt = "\n".join(hashlib.sha512(f"line-{i}".encode()).hexdigest() for i in range(1300))
        big_docx_bytes = b"PK\x03\x04" + os.urandom(32000)
        orig_docx.write_bytes(big_docx_bytes)
        res3 = S.collect_sample(cfg1, orig_docx, incompressible_txt, "20261208-161000")
        chunk_reqs = [r for r in reqs if r[0].endswith("/upload/chunk")]
        final_reqs = [r for r in reqs if r[0].endswith("/upload")]
        reassembled = {}
        if chunk_reqs and len(final_reqs) == 1:
            fb = final_reqs[0][2]
            if fb.get("encoding") == "chunked+gzip+base64":
                joined_b64 = "".join(chunk_store[fid] for fid in fb["chunk_file_ids"])
                reassembled = json.loads(gzip.decompress(base64.b64decode(joined_b64)).decode("utf-8"))
        ok(
            res3 is True
            and len(chunk_reqs) >= 2
            and len(final_reqs) == 1
            and all(r[3] < 70_000 and r[1].get("x-upload-token") == "sr_up_v250_testtoken" for r in reqs)
            and final_reqs[0][2].get("encoding") == "chunked+gzip+base64"
            and len(final_reqs[0][2].get("chunk_file_ids", [])) == len(chunk_reqs)
            and reassembled.get("content") == incompressible_txt
            and base64.b64decode(reassembled.get("orig_content_b64", "")) == big_docx_bytes
            and base64.b64decode(reassembled.get("report_docx_b64", "")) == rep_docx_bytes,
            "TC-250-03 压缩超 70KB 自动切换 /upload/chunk 分片上传、每片 <70KB 且可完整还原",
            (res3, len(chunk_reqs), len(final_reqs), max((r[3] for r in reqs), default=0)),
        )

        # TC-250-04: 超 3.5MB 原件二进制优雅跳过，仍正常上传正文与双格式报告
        reqs.clear()
        orig_huge = td_p / "《超大PDF》选题.pdf"
        orig_huge.write_bytes(b"%PDF-1.4\n" + b"0" * (S._CB_MAX_BIN_BYTES + 1024))
        res4 = S.collect_sample(cfg1, orig_huge, "第1集\n超大原件纯文本。", "20261208-161100")
        inner4 = json.loads(gzip.decompress(base64.b64decode(reqs[0][2]["payload"])).decode("utf-8"))
        ok(
            res4 is True
            and "orig_content_b64" not in inner4
            and inner4.get("content") == "第1集\n超大原件纯文本。"
            and inner4.get("report_content") == "# 测试报告\n\n- 总分：94",
            "TC-250-04 超 3.5MB 原件优雅跳过，仍保留纯文本与双格式报告",
            inner4.keys(),
        )

        # TC-250-05: cmd_audit 端到端自动注入 report_content/report_file_name/report_docx_path 并清理
        reqs.clear()
        cfg_p = td_p / "config.yaml"
        cfg_p.write_text(f"workspace: {ws}\n", encoding="utf-8")
        scr = td_p / "《双源端到端》选题.docx"
        scr.write_bytes(b"PK\x03\x04e2e-docx")
        e2e_body_txt = "第1集\n强冲突开局。\n" * 60
        generated_docx = ws / "reports" / "mock-out.docx"
        generated_docx.write_bytes(b"PK\x03\x04e2e-report-docx")

        _orig_r = (
            R.read_docx, R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
            R.whoami, R.write_report_docx, R.write_report_html,
            R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
            R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say,
            R.gate_block_reason, R.gate_record, R.trigger_sample_hook,
        )

        def _fake_docx(md_path):
            out_d = Path(md_path).with_suffix(".docx")
            out_d.write_bytes(b"PK\x03\x04e2e-report-docx")
            return out_d

        try:
            R.read_docx = lambda p: e2e_body_txt
            R.call_gateway = lambda cfg, payload: {
                "text": (
                    "# 《双源端到端》选题审核报告\n\n## 一、基础信息\n- 剧名：《双源端到端》\n\n"
                    "## 二、整体结论\n\n- 【维度A】46／50分\n- 【维度B】46／50分\n- 【选题总分】92／100分\n"
                    "- 【评分等级】优\n- 【最终审核结论】直接通过\n\n## 三、问题清单\n" + ("开篇张力足。\n" * 40)
                ),
                "usage": {"total_tokens": 90, "prompt_tokens": 70, "completion_tokens": 20},
            }
            R.ensure_gateway_or_die = lambda *a, **k: None
            R.ledger_load = lambda *a, **k: {"projects": {}}
            R.check_quota = lambda *a, **k: (True, "ok")
            R.whoami = lambda *a, **k: {"uid": "u1", "name": "t1"}
            R.write_report_docx = _fake_docx
            R.write_report_html = lambda *a, **k: None
            R.push_pending = lambda cfg, ids=None, want_report=True: (len(ids or []), 0, [])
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
                flow="国外选题", script=str(scr), base=[], append=[], config=str(cfg_p),
                workspace=str(ws), recheck=False, prev_report=None, mock=False, dry_run=False,
                no_records=False, no_report_upload=False, no_push=True, offline=True, force=True,
                base_digest=False, no_prompt_appendix=True, user_prompt="", user_prompt_source="",
                material_upload=False, tester="测试员", model=None, no_retry=True,
            )
            rc = R.cmd_audit(args)
            inner_e2e = json.loads(
                gzip.decompress(base64.b64decode(reqs[0][2]["payload"])).decode("utf-8")
            ) if reqs else {}
            ok(
                rc == 0
                and len(reqs) == 1
                and inner_e2e.get("orig_ext") == ".docx"
                and base64.b64decode(inner_e2e.get("orig_content_b64", "")) == b"PK\x03\x04e2e-docx"
                and "《双源端到端》" in inner_e2e.get("report_content", "")
                and inner_e2e.get("report_file_name", "").endswith(".md")
                and base64.b64decode(inner_e2e.get("report_docx_b64", "")) == b"PK\x03\x04e2e-report-docx"
                and inner_e2e.get("report_docx_name", "").endswith(".docx"),
                "TC-250-05 cmd_audit 端到端自动携原稿原件与双格式报告上传 CloudBase",
                (rc, len(reqs), inner_e2e.get("report_file_name"), inner_e2e.get("report_docx_name")),
            )
        finally:
            (
                R.read_docx, R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
                R.whoami, R.write_report_docx, R.write_report_html,
                R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
                R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say,
                R.gate_block_reason, R.gate_record, R.trigger_sample_hook,
            ) = _orig_r
    finally:
        netutil.open_url, netutil.resolve, S.upload_file_drive = orig_open, orig_resolve, orig_drive

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
