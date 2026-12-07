# -*- coding: utf-8 -*-
"""v2.4.22 回归：云端容器 .codebuddy 组件探测 + upload_report drive/cosKey 双模式兼容。"""
import inspect
import os
import sys
import tempfile
import urllib.error
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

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


class _Resp:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


print("== 1. 云端容器 .codebuddy 组件探测 ==")
with tempfile.TemporaryDirectory(prefix="sr-2422-") as td:
    fake_home = Path(td)
    p1 = fake_home / ".codebuddy" / "plugins" / "cache" / "workbuddy-builtin" / "skill-library" / "1.0" / "space_api.py"
    p2 = fake_home / ".codebuddy" / "local_plugins" / "script-review-market" / "skills" / "library" / "space_api.py"
    p3 = fake_home / ".codebuddy" / "local_plugins" / "nested" / "a" / "b" / "space_api.py"
    for p in (p1, p2, p3):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("# mock", encoding="utf-8")

    orig_home = Path.home
    Path.home = classmethod(lambda cls: fake_home)
    try:
        known = {x.resolve() for x in S._known_space_api_paths() if x.exists()}
        ok(p1.resolve() in known and p2.resolve() in known,
           "TC-2422-01 _known_space_api_paths 命中 ~/.codebuddy/{plugins,local_plugins}", len(known))
        deep = {x.resolve() for x in S._deep_find_space_api()}
        ok(p3.resolve() in deep,
           "TC-2422-02 _deep_find_space_api 递归命中 ~/.codebuddy/local_plugins 深层目录", len(deep))
    finally:
        Path.home = orig_home

print("\n== 2. upload_report 双模式兼容 (drive + cosKey) ==")
_orig_sc = S.space_call
_orig_open = S.netutil.open_url
_orig_resolve = S.netutil.resolve
_orig_chars = S.report_body_chars

with tempfile.TemporaryDirectory(prefix="sr-up-2422-") as td:
    rep = Path(td) / "demo.md"
    rep.write_text("# 审核报告\n\n" + "正文内容。" * 80, encoding="utf-8")

    # 2.1 drive 模式（无 cosKey，仅 uploadUrl + headers + confirmKey + taskId）
    put_log, imp_log = [], []

    def _sc_drive(api_name, body, timeout=90, cfg=None, tries=3):
        if api_name == "space.importer.get-upload-credential":
            return {
                "uploadType": "drive",
                "uploadUrl": "https://drive.local/put",
                "headers": {"X-Sig": "abc123", "Authorization": "Bearer sig"},
                "confirmKey": "ck-001",
                "taskId": "task-999",
            }
        if api_name == "space.importer.import-local-file":
            imp_log.append(body)
            return {"url": "https://workbuddy.cn/node/drive1"}
        return {}

    def _open_drive(req, timeout=30, proxy=None):
        put_log.append((req.full_url, dict(req.header_items()), proxy))
        return _Resp(200)

    try:
        S.space_call = _sc_drive
        S.netutil.open_url = _open_drive
        S.netutil.resolve = lambda: ("", "direct")
        S.report_body_chars = lambda *a, **k: 800
        url = S.upload_report("sp1", rep, title="驱动测试", cfg={}, parent_id="fd1", tries=1)
        ok(url == "https://workbuddy.cn/node/drive1"
           and len(put_log) == 1
           and put_log[0][1].get("X-sig") == "abc123"
           and imp_log and imp_log[0].get("confirmKey") == "ck-001"
           and imp_log[0].get("taskId") == "task-999"
           and S._UPLOAD_DIAG.get("report_route") == "直连",
           "TC-2422-03 upload_report 兼容 uploadType=drive（headers 透传 + confirmKey/taskId 登记）",
           (url, put_log, imp_log, S._UPLOAD_DIAG))

        # 2.2 drive 直连失败回退系统代理
        put_log.clear()
        S.netutil.resolve = lambda: ("http://127.0.0.1:7890", "sys")

        def _open_fallback(req, timeout=30, proxy=None):
            put_log.append(proxy)
            if proxy == "":
                raise urllib.error.URLError("direct blocked")
            return _Resp(200)

        S.netutil.open_url = _open_fallback
        url2 = S.upload_report("sp1", rep, title="代理测试", cfg={}, parent_id="fd1", tries=1)
        ok(url2 == "https://workbuddy.cn/node/drive1"
           and put_log == ["", "http://127.0.0.1:7890"]
           and S._UPLOAD_DIAG.get("report_route") == "代理",
           "TC-2422-04 drive 模式直连失败自动回退系统代理", (put_log, S._UPLOAD_DIAG))

        # 2.3 老 cosKey 模式仍走 _cos_put
        imp_log.clear()
        put_log.clear()
        S.netutil.resolve = lambda: ("", "direct")
        S.netutil.open_url = lambda req, timeout=30, proxy=None: put_log.append(proxy) or _Resp(200)

        def _sc_cos(api_name, body, timeout=90, cfg=None, tries=3):
            if api_name == "space.importer.get-upload-credential":
                return {"uploadUrl": "https://cos.local/put", "cosKey": "cos-001"}
            if api_name == "space.importer.import-local-file":
                imp_log.append(body)
                return {"url": "https://workbuddy.cn/node/cos1"}
            return {}

        S.space_call = _sc_cos
        url3 = S.upload_report("sp1", rep, title="COS测试", cfg={}, parent_id="fd1", tries=1)
        ok(url3 == "https://workbuddy.cn/node/cos1" and imp_log[0].get("cosKey") == "cos-001",
           "TC-2422-05 cosKey 老模式保持完全兼容", (url3, imp_log))

        # 2.4 既无 cosKey 又无 confirmKey -> 明确抛 no_credential
        S.space_call = lambda *a, **k: {"uploadUrl": "https://x.local/put"}
        try:
            S.upload_report("sp1", rep, cfg={}, parent_id="fd1", tries=1)
            ok(False, "TC-2422-06 缺 cosKey/confirmKey 应抛 SpaceError")
        except S.SpaceError as e:
            ok(e.code == "no_credential", "TC-2422-06 缺 cosKey/confirmKey 抛出 no_credential", e.code)
    finally:
        S.space_call = _orig_sc
        S.netutil.open_url = _orig_open
        S.netutil.resolve = _orig_resolve
        S.report_body_chars = _orig_chars

print("\n== 3. 云端容器诊断提示与函数签名兼容 ==")
_orig_rst, _orig_cands, _orig_cc = S.record_settings, S.space_api_candidates, S._is_cloud_container
try:
    S.record_settings = lambda cfg=None: {"space_id": "sp1", "database_id": "db1"}
    S.space_api_candidates = lambda cfg=None, deep=True: []
    S._is_cloud_container = lambda: True
    ready, why, fix = S.space_preflight({})
    ok((not ready) and why.startswith("本机没找到资料库上报组件 space_api.py")
       and "容器" in fix and ".html" in fix,
       "TC-2422-07 云端容器找不到组件时保留错误前缀并给出容器+.html补救提示", (why, fix))
finally:
    S.record_settings, S.space_api_candidates, S._is_cloud_container = _orig_rst, _orig_cands, _orig_cc

ok(list(inspect.signature(R._cos_put).parameters) == ["url", "data", "timeout"]
   and list(inspect.signature(R._known_space_api_paths).parameters) == []
   and list(inspect.signature(R._deep_find_space_api).parameters) == ["max_depth", "budget"],
   "TC-2422-08 原有函数签名与参数名 100% 保持不变")

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
