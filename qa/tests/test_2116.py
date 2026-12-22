# -*- coding: utf-8 -*-
"""v2.1.16 回归：复查清单逐条对账 / 坏报告不留在缓存 / 结构不合格自动重生成 / 推送来源。

覆盖 TC-LST-01..10（核对行与正文逐条条目标签交叉核对）、TC-CAC-01..08（客户端
删缓存 + 网关 /cache/drop 路由）、TC-RTY-01..06（首次不合格自动重生成一次）、
TC-WEC-01..03（推送结果暴露 webhook 来源与 93000 处置）。

全程离线：网关调用、资料库、推送、额度一律桩掉；只在临时目录读写。
"""
import os
import sys
import io
import json
import argparse
import importlib.util
import threading
import tempfile
import contextlib
import urllib.error
from http.server import ThreadingHTTPServer
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


tmp = Path(tempfile.mkdtemp(prefix="sr-2116-"))
(tmp / "reports").mkdir(parents=True)
(tmp / "logs").mkdir(parents=True)

# ---------------------------------------------------------------- 1. 清单对账
print("== 1. 复查清单：核对行 vs 正文逐条条目标签 ==")


def mk_recheck(n, labels, total_line=None, extra_items=(), tail=""):
    """造一份复查报告正文：n 条「复查①…」各带本次结论，末尾核对行 + 固定分数块。"""
    cn = R._CN_NUM
    body = ["## 二、整体审核结论", "【三卡总分】94／100分",
            "【维度甲】50／55分", "【维度乙】44／45分", "", "【复查对照】"]
    for i in range(n):
        body.append(f"**复查{cn[i]}：第 {i + 1} 处问题**")
        body.append("上次问题：略。")
        body.append(f"本次结论：{labels[i]}。")
        body.append("本次证据：略。")
    for j, lb in enumerate(extra_items):
        body.append(f"**补充核验{cn[j]}：交付核验**")
        body.append("上次问题：略。")
        body.append(f"本次结论：{lb}。")
    if total_line:
        body.append(total_line)
    body.append(tail)
    return "\n".join(body)


COUNTS_2230 = ["已修复"] * 22 + ["部分修复"] * 3

# TC-LST-01 赵小花现场：25 条逐条 22/3/0，汇总写 19/3/3
r1 = mk_recheck(25, COUNTS_2230,
                "复查清单25条｜已修复19｜部分修复3｜未修改3｜无法核实0｜上次问题25条")
v1 = R.recheck_verify(r1, r1)
# v2.1.21 起标签分类差异只提示、不否决成绩（2026-11-06 两份复查被误杀）。
# 差异仍要写进报告供人工核对，断言从 hard 改成 problems。
ok(any("核对行与正文逐条条目统计不一致" in p for p in v1["problems"])
   and not any("核对行与正文逐条条目统计不一致" in p for p in v1["hard"]),
   "TC-LST-01 汇总 19/3/3 与逐条 22/3/0 不一致 → 只提示、不判不合格", v1["problems"])
ok(any("已修复 汇总写 19 条" in p for p in v1["problems"]),
   "TC-LST-02 差异点仍指名到字段", v1["problems"])

# TC-LST-03 逐条与汇总一致 → 不判
r3 = mk_recheck(25, COUNTS_2230,
                "复查清单25条｜已修复22｜部分修复3｜未修改0｜无法核实0｜上次问题25条")
v3 = R.recheck_verify(r3, r3)
ok(not any("逐条" in p for p in v3["hard"]),
   "TC-LST-03 逐条与汇总一致时不报", v3["hard"])

# TC-LST-04 补充核验并入清单也算对（口径二）
r4 = mk_recheck(16, ["已修复"] * 9 + ["部分修复"] * 6 + ["未修改"],
                "复查清单18条｜已修复9｜部分修复6｜未修改1｜无法核实2｜上次问题18条",
                extra_items=["无法核实", "无法核实"])
v4 = R.recheck_verify(r4, r4)
ok(not any("逐条" in p for p in v4["hard"]),
   "TC-LST-04 补充核验计入清单的口径同样通过", v4["hard"])

# TC-LST-05 两处核对行数值不同 → 自相矛盾
r5 = mk_recheck(6, ["已修复"] * 6,
                "复查清单6条｜已修复5｜部分修复1｜未修改0｜无法核实0｜上次问题6条")
r5 += "\n更正：复查清单6条｜已修复6｜部分修复0｜未修改0｜无法核实0｜上次问题6条"
v5 = R.recheck_verify(r5, r5)
ok(any("互相矛盾" in p for p in v5["hard"]), "TC-LST-05 两处核对行不同 → hard", v5["hard"])
ok(R.parse_recheck_line(r5)["fixed"] == 6, "TC-LST-06 取最后一处核对行为准",
   R.parse_recheck_line(r5))

# TC-LST-07 条目太少不判（数据不足）
r7 = mk_recheck(2, ["已修复", "已修复"],
                "复查清单2条｜已修复2｜部分修复0｜未修改0｜无法核实0｜上次问题2条")
ok(R.count_item_labels(r7) is None, "TC-LST-07 条目少于 3 条不做判定")

# TC-LST-08 标签认不全不判
r8 = mk_recheck(6, ["", "", "", "", "", ""],
                "复查清单6条｜已修复6｜部分修复0｜未修改0｜无法核实0｜上次问题6条",
                tail="（未写本次结论）")
ok(R.count_item_labels(r8) is None, "TC-LST-08 标签认不全不做判定")

# TC-LST-09 概述行「复查①—㉕ 共 25 条」不算条目（需行首）
r9 = mk_recheck(5, ["已修复"] * 5,
                "复查清单5条｜已修复5｜部分修复0｜未修改0｜无法核实0｜上次问题5条")
r9 = r9.replace("【复查对照】", "【复查对照】\n本次逐项核对复查①—⑤ 共 5 条：")
ok(R.count_item_labels(r9)["n"] == 5, "TC-LST-09 概述行不被算成条目",
   R.count_item_labels(r9))

# TC-LST-10 最后一条不把核对行吞进来（「部分修复 0」不算标签）
r10 = mk_recheck(3, ["已修复"] * 3,
                 "复查清单3条｜已修复3｜部分修复0｜未修改0｜无法核实0｜上次问题3条")
c10 = R.count_item_labels(r10)
ok(c10 and c10["fixed"] == 3 and c10["partial"] == 0,
   "TC-LST-10 核对行不污染最后一条的标签", c10)

# ---------------------------------------------------------------- 2. 客户端删缓存
print("== 2. drop_gateway_cache ==")


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def mk_cfg(url):
    return {"gateway": {"url": url, "timeout": 5, "retries": 1}}


CALLS = []


def fake_open(body_map):
    def _o(req, timeout=None):
        CALLS.append(req.full_url)
        r = body_map.get(req.full_url)
        if r is None:
            raise urllib.error.URLError("connection refused")
        return FakeResp(json.dumps(r).encode("utf-8"))
    return _o


_orig_open = R._open
R._open = fake_open({"http://gw.test/cache/drop": {"dropped": True}})
ok(R.drop_gateway_cache(mk_cfg("http://gw.test"), "abc", "坏报告") is True,
   "TC-CAC-01 网关返回 dropped → True")
ok(any(u.endswith("/cache/drop") for u in CALLS), "TC-CAC-02 打到 /cache/drop", CALLS)
R._open = fake_open({})
ok(R.drop_gateway_cache(mk_cfg("http://gw.test"), "abc") is False,
   "TC-CAC-03 旧网关（连不上）返回 False 且不抛")
ok(R.drop_gateway_cache(mk_cfg("http://gw.test"), "") is False,
   "TC-CAC-04 空 key 直接 False")
R._open = _orig_open

# ---------------------------------------------------------------- 3. 网关路由
print("== 3. 网关 /cache/drop 与 cache_key ==")
try:
    spec = importlib.util.spec_from_file_location(
        "sr_gateway16", str(SRC / "gateway" / "server.py"))
    gw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw)
    ctmp = Path(tempfile.mkdtemp(prefix="sr-cache16-")) / "c.db"
    gw.CACHE_DB = str(ctmp)
    gw.SETTINGS["_token"] = ""

    srv = ThreadingHTTPServer(("127.0.0.1", 0), gw.Handler)
    port = srv.server_address[1]
    th = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{port}"
    # 等服务端真的能 accept 再发第一个请求。Windows 上 serve_forever 刚起时
    # 直接连会偶发 ConnectionAbortedError(10053)，测试就这样随机红一次——
    # 这是测试自身的竞态，不是被测代码的问题。
    import socket
    import time as _time
    for _ in range(100):
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            _time.sleep(0.03)

    def post(path, payload, token=""):
        import urllib.request
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        hdr = {"Content-Type": "application/json"}
        if token:
            hdr["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(base + path, data=data, headers=hdr, method="POST")
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for _try in range(3):
            try:
                with opener.open(req, timeout=5) as r:
                    return r.status, json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                return e.code, json.loads(e.read().decode("utf-8") or "{}")
            except OSError:
                # 连接层被中止说明请求没送达服务端，重发一次不会重复生效
                if _try == 2:
                    raise
                _time.sleep(0.1)

    gw.cache_put("k1", {"text": "坏报告", "usage": {}})
    code, body = post("/cache/drop", {"key": "k1", "reason": "结构不合格"})
    _, hit, _ = gw.cache_get("k1")
    ok(code == 200 and body.get("dropped") and not hit,
       "TC-CAC-05 /cache/drop 删掉缓存", (code, body, hit))

    code, _ = post("/cache/drop", {"key": ""})
    ok(code == 400, "TC-CAC-06 空 key → 400", code)

    gw.SETTINGS["_token"] = "secret"
    code, _ = post("/cache/drop", {"key": "k1"})
    ok(code == 401, "TC-CAC-07 开了 token 时不带鉴权 → 401", code)
    gw.SETTINGS["_token"] = ""

    src = (SRC / "gateway" / "server.py").read_text(encoding="utf-8")
    ok("cache_drop" in src and '"cache_key": key' in src,
       "TC-CAC-08 caps 与响应都带 cache_key（客户端才拿得到 key）")
    srv.shutdown()
    srv.server_close()
except Exception as e:  # noqa: BLE001
    FAIL += 1
    print(f"  FAIL  网关路由测试异常: {e!r}")

# ---------------------------------------------------------------- 4. 自动重试
print("== 4. 结构不合格自动重生成 ==")

BAD = "## 一、审核范围\n这是一份没有整体结论章节的报告。\n"
GOOD = """## 二、整体审核结论
【二卡总分】92／100分
【评分等级】A
【题材合规】20／20分
【结构节奏】20／20分
【人物动机】20／20分
【台词质量】18／20分
【爽感密度】14／20分
""" + ("正文说明。" * 260)

REPLIES = []
GEN_CALLS = []
DROP_CALLS = []


def fake_gateway(cfg, payload):
    GEN_CALLS.append(dict(payload))
    txt = REPLIES.pop(0) if REPLIES else GOOD
    return {"text": txt, "cached": False, "cache_key": "key-%d" % len(GEN_CALLS),
            "usage": {"total_tokens": 100, "prompt_tokens": 80, "completion_tokens": 20}}


def run_audit(extra_args=()):
    GEN_CALLS.clear()
    DROP_CALLS.clear()
    args = argparse.Namespace(
        flow="card2", script=str(script), base=[], mock=False, dry_run=False,
        no_push=True, push_mock=False, tester="tester", no_records=True,
        no_report_upload=True, user_prompt="", no_prompt_appendix=True,
        material_upload=False, recheck=False, prev_report=None, offline=True,
        allow_outdated=True, force=True, config=None, workspace=str(tmp),
        model=None)
    for k, v in extra_args:
        setattr(args, k, v)
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        try:
            rc = R.cmd_audit(args)
        except SystemExit as e:
            rc = e.code
    return rc, buf.getvalue()


script = tmp / "剧本B二卡.txt"
script.write_text("第一集 场景一 人物：甲、乙\n" + "台词内容。" * 400, encoding="utf-8")

_stub = {
    "load_config": lambda *a, **k: {"_workspace": tmp,
                                    "gateway": {"url": "http://127.0.0.1:9",
                                                "timeout": 5, "retries": 1},
                                    "wecom": {}, "model": "m", "records": {}},
    "flush_wecom_outbox": lambda cfg: (0, ""),
    "flush_issues": lambda cfg: (0, 0),
    "push_backlog": lambda *a, **k: (0, 0, []),
    "sample_watch_once": lambda *a, **k: 0,
    "maybe_refresh_rubrics": lambda *a, **k: "",
    "space_call": lambda *a, **k: (_ for _ in ()).throw(R.SpaceError("offline", "test offline")),
    "check_quota": lambda cfg, stem="": (True, "ok"),
    "ensure_gateway_or_die": lambda cfg: None,
    "call_gateway": fake_gateway,
    "drop_gateway_cache": lambda cfg, key, reason="": DROP_CALLS.append(key) or True,
    "account_label": lambda cfg: "tester",
    "tester_name": lambda cfg, x=None: x or "tester",
    "find_prev_report": lambda *a, **k: None,
    "gate_record": lambda *a, **k: None,
    "gate_state": lambda *a, **k: {"attempts": 0, "passed": False, "voids": 0,
                                   "entries": [], "scored": [], "today": []},
    "ledger_load": lambda: {},
    "gate_remote_rows": lambda cfg=None: [],
    "write_report_html": lambda *a, **k: None,
    "push_wecom": lambda *a, **k: (True, "webhook 来源：策略包下发"),
    "save_run": lambda cfg, d: None,
    "record_usage": lambda *a, **k: None,
    "write_record": lambda cfg, d: dict(d, id="rec-test"),
    "report_usage": lambda *a, **k: True,
    "count_episodes": lambda b: 1,
}
_orig = {k: getattr(R, k) for k in _stub}
for k, v in _stub.items():
    setattr(R, k, v)

try:
    REPLIES[:] = [BAD, GOOD]
    rc, out = run_audit()
    ok(len(GEN_CALLS) == 2, "TC-RTY-01 首次不合格 → 共调用 2 次", len(GEN_CALLS))
    ok(DROP_CALLS == ["key-1"], "TC-RTY-02 重试前删掉这次结果的缓存", DROP_CALLS)
    ok(rc == 0 and "92" in out, "TC-RTY-03 第二次合格照常出分", out[-300:])
    rep = sorted((tmp / "reports").glob("*.md"))
    ok(rep and "生成过程：首次输出未通过机器校验" in rep[-1].read_text(encoding="utf-8"),
       "TC-RTY-04 报告头写明自动重生成")
    traces = list((tmp / "failed" / "audit-retries").glob("*.json"))
    trace = json.loads(traces[0].read_text(encoding="utf-8")) if len(traces) == 1 else {}
    ok(trace.get("report") == BAD and trace.get("reason") and trace.get("flow") == "card2"
       and "user" not in trace and "system" not in trace,
       "TC-RTY-08 仅在本机诊断目录保留失败原文和原因，不保存请求")

    REPLIES[:] = [BAD, GOOD]
    rc2, out2 = run_audit([("no_retry", True)])
    ok(len(GEN_CALLS) == 1 and not DROP_CALLS,
       "TC-RTY-05 --no-retry 只调一次、不动缓存", (len(GEN_CALLS), DROP_CALLS))

    REPLIES[:] = [BAD, BAD]
    rc3, out3 = run_audit()
    ok(len(GEN_CALLS) == 2, "TC-RTY-06 两次都不合格 → 最多两次，不无限重试",
       len(GEN_CALLS))
    ok("未通过机器校验" in out3 or "不计成绩" in out3,
       "TC-RTY-07 两次都坏仍如实报不合格", out3[-200:])
finally:
    for k, v in _orig.items():
        setattr(R, k, v)

# ---------------------------------------------------------------- 5. 推送来源
print("== 5. 推送结果暴露 webhook 来源 ==")


class WecomResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_orig_post = R._wecom_post
R._wecom_post = lambda hook, payload: {"errcode": 0, "errmsg": "ok"}
okmsg = R.push_wecom({"_workspace": tmp, "wecom": {"webhook": "http://x/hook"}}, "hi")
ok(okmsg[0] and "webhook 来源" in okmsg[1], "TC-WEC-01 成功时回传来源", okmsg)

R._wecom_post = lambda hook, payload: {"errcode": 93000, "errmsg": "invalid webhook url"}
bad = R.push_wecom({"_workspace": tmp, "wecom": {"webhook": "http://x/hook"}}, "hi")
ok(not bad[0] and "93000" in bad[1] and "移出群" in bad[1],
   "TC-WEC-02 93000 给出处置办法", bad)

_orig_hook = R.wecom_hook
R.wecom_hook = lambda cfg: ("", "未配置")
none = R.push_wecom({"_workspace": tmp, "wecom": {}}, "hi")
ok(not none[0] and "未配置" in none[1], "TC-WEC-03 没配 webhook 说清来源", none)
R.wecom_hook = _orig_hook
R._wecom_post = _orig_post

print()
print(f"结果: {PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
