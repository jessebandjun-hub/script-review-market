# -*- coding: utf-8 -*-
"""v2.4.7 回归：报告上传失败不再无声无息。

起因（2026-11-19 现场）：有人说「7:40 那个报告没发过来」。查下来报告没丢，
是 09:17 才补传上去的——同一台机器从 11-18 15:04 起积压了 5 份，全部卡在本地。
把 11-17 到 11-19 三天 90 份报告按「标题里的审核时间 vs 节点创建时间」逐份比对：
19 份延迟超过 5 分钟（21%），12 份超过 1 小时，最长 28 小时（刘兴《名单》）。
集中在三个账号。三个机制一起把它变成「没人知道」：

  1. 上传走腾讯云 COS 且硬写直连（proxy=""）。那几台机器的 API 域名通、COS 不通，
     于是「记录进表了、报告没上去」；重试又只有 3 次、间隔 2/4 秒，不到 10 秒窗口。
  2. 上传失败不进群消息——`⚠ 记录未落账` 只覆盖「写表失败」，写表成功时群里
     照样带分数发出去，翻资料库才发现少一份。
  3. 补传只在「这台机器下次跑审核」时才触发。当天不再审就永远躺着。

这一版对应四处：直连失败回退系统代理 + 重试窗口放宽到约 25 秒；失败进群消息；
任何命令启动时顺手补传（限速 10 分钟）；发布方另有每小时巡检（不发版）。

覆盖 TC-UPR-01..07、TC-RPT-01..05、TC-PBL-01..10。全程离线，不碰云端。
"""
import os
import sys
import tempfile
import urllib.error
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))

import review as R  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


SRC_TEXT = "\n".join(
    p.read_text(encoding="utf-8")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)

if not hasattr(R, "_cos_put") or not hasattr(R, "maybe_flush_backlog"):
    print("(目标版本没有 v2.4.7 的上传加固，整卷跳过)")
    print("=== v2.4.7 离线回归：0 通过 / 0 失败（SKIP）===")
    sys.exit(0)

print("== TC-UPR 直连失败回退代理 ==")


class Resp:
    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


_orig_open, _orig_resolve = R.netutil.open_url, R.netutil.resolve
calls = []


def use_proxy(p):
    R.netutil.resolve = lambda: (p, "test")


def fake_open(fn):
    R.netutil.open_url = fn


# 01 直连成功：只发一次，不走代理
calls.clear()
use_proxy("")


def _ok_first(req, timeout=30, proxy=None):
    calls.append(proxy)
    return Resp(200)


fake_open(_ok_first)
R._cos_put("http://cos/x", b"data")
ok(calls == [""], "TC-UPR-01 直连成功只发一次且不带代理", calls)

# 02 直连失败、系统有代理：第二跳改用代理并成功
calls.clear()
use_proxy("http://127.0.0.1:7890")


def _proxy_second(req, timeout=30, proxy=None):
    calls.append(proxy)
    if proxy == "":
        raise urllib.error.URLError("connection refused")
    return Resp(200)


fake_open(_proxy_second)
R._cos_put("http://cos/x", b"data")
ok(calls == ["", "http://127.0.0.1:7890"],
   "TC-UPR-02 直连失败后回退系统代理", calls)

# 03 系统没代理：只试直连，不要凭空多一跳
calls.clear()
use_proxy("")
fake_open(lambda req, timeout=30, proxy=None: calls.append(proxy) or Resp(500))
try:
    R._cos_put("http://cos/x", b"data")
    ok(False, "TC-UPR-03 无代理时 500 应抛错", "没抛")
except R.SpaceError as e:
    ok(e.code == "cos_put" and calls == [""],
       "TC-UPR-03 无代理时只试直连一次", (e.code, calls))

# 04 两跳都失败：抛 SpaceError，错误码 cos_put
calls.clear()
use_proxy("http://p:1")
fake_open(lambda req, timeout=30, proxy=None: calls.append(proxy) or
          (_ for _ in ()).throw(urllib.error.URLError("net down")))
try:
    R._cos_put("http://cos/x", b"data")
    ok(False, "TC-UPR-04 两跳都挂应抛错", "没抛")
except R.SpaceError as e:
    ok(e.code == "cos_put" and len(calls) == 2, "TC-UPR-04 两跳都失败时报 cos_put", (e.code, calls))

R.netutil.open_url, R.netutil.resolve = _orig_open, _orig_resolve

# 05 重试窗口：4 次、间隔 2/6/15
import inspect  # noqa: E402

_tries = inspect.signature(R.upload_report).parameters["tries"].default
ok(_tries == 4 and R._UPLOAD_RETRY_GAPS == (2, 6, 15),
   "TC-UPR-05 默认重试 4 次、间隔 2/6/15（约 25 秒窗口）", (_tries, R._UPLOAD_RETRY_GAPS))
ok("180" not in SRC_TEXT[SRC_TEXT.find("def _cos_put"):SRC_TEXT.find("def upload_report")],
   "TC-UPR-06 COS PUT 超时不再沿用 180 秒（卡死时少等人）")

# 07 upload_report 走 _cos_put，不再自己直连
_up_src = SRC_TEXT[SRC_TEXT.find("def upload_report"):]
_up_src = _up_src[: _up_src.find("\ndef ", 10)]
ok("_cos_put(up, data)" in _up_src and "proxy=\"\"" not in _up_src,
   "TC-UPR-07 upload_report 统一走 _cos_put")

print("== TC-RPT 报告没上传要进群消息 ==")

FLOW = {"name": "国外选题", "rubric": "topic.md", "rubric_ver": "2026-11-12.7"}
_orig_pass, _orig_no, _orig_ver = R.flows_mod.pass_score, R.flow_no, R.agent_version
R.flows_mod.pass_score = lambda f: 90
R.flow_no = lambda k: 0
R.agent_version = lambda: "2.4.7"


def build(**kw):
    return R.wecom_summary(FLOW, "《测试》.docx", 92, "通过", None, [],
                           tester="张三", stats={"mode": "live", "chars": 8000},
                           key="topic_oversea", **kw)


msg = build(report_note="11-19 07:42 COS 上传失败：connection reset")
ok("报告未上传" in msg, "TC-RPT-01 群消息写出「报告未上传」")
ok("records push" in msg and "已进资料库" in msg,
   "TC-RPT-02 说清成绩已进表 + 怎么立刻补")

msg2 = build()
ok("报告未上传" not in msg2, "TC-RPT-03 报告正常时不出现该行（不回归）")

msg3 = build(db_note="记录没写进资料库", report_note="09:17 COS 超时")
ok("记录未落账" in msg3 and "报告未上传" in msg3,
   "TC-RPT-04 两种缺法同时出现时各写一条")

ok("_latest.get(\"report_err\") and not _latest.get(\"report_url\")" in SRC_TEXT,
   "TC-RPT-05 audit 收尾从本地记录取上传失败原因")
ok("report_note=report_note" in SRC_TEXT, "TC-RPT-06 调用点确实把原因传进群消息")

R.flows_mod.pass_score, R.flow_no, R.agent_version = _orig_pass, _orig_no, _orig_ver

print("== TC-PBL 任何命令启动都顺手补传 ==")

WS = Path(tempfile.mkdtemp(prefix="sr-247-"))
CFG = {"_workspace": WS}
_orig_settings, _orig_backlog, _orig_push = (R.record_settings, R._backlog_records,
                                            R.push_backlog)
STATE = {"push": 0, "cands": [{"id": "r1", "ts": "2026-11-19 07:42:00", "file": "x.md"}],
         "raise": False, "preflight": None}


def _settings(c):
    return {"space_id": "SP", "database_id": "DB", "fields": {}}


def _backlog(c):
    return list(STATE["cands"])


def _push(c, limit=None):
    STATE["push"] += 1
    if STATE["raise"]:
        raise RuntimeError("boom")
    return 1, 0, ["✅ x.md 92 分"]


R.record_settings, R._backlog_records, R.push_backlog = _settings, _backlog, _push


class A:
    def __init__(self, cmd="doctor", **kw):
        self.cmd = cmd
        for k, v in kw.items():
            setattr(self, k, v)


for cmd in ("audit", "run", "records", "policy", "update"):
    STATE["push"] = 0
    R.maybe_flush_backlog(CFG, A(cmd))
    ok(STATE["push"] == 0, f"TC-PBL-01 {cmd} 不抢补传", STATE["push"])

for flag in ("mock", "no_records", "dry_run"):
    STATE["push"] = 0
    R.maybe_flush_backlog(CFG, A("doctor", **{flag: True}))
    ok(STATE["push"] == 0, f"TC-PBL-02 {flag} 不补传", STATE["push"])

# 03 首次有积压 → 补一次并落 stamp
STATE["push"] = 0
R.maybe_flush_backlog(CFG, A("doctor"))
stamp = WS / ".last-backlog-push"
ok(STATE["push"] == 1 and stamp.is_file(), "TC-PBL-03 有积压时补一次并记时间", STATE["push"])

# 04 限速：紧接着再调不重复打接口
R.maybe_flush_backlog(CFG, A("doctor"))
ok(STATE["push"] == 1, "TC-PBL-04 10 分钟内再敲命令不重复补传", STATE["push"])

# 05 过了限速窗口才会再补
stamp.write_text("0", encoding="utf-8")
R.maybe_flush_backlog(CFG, A("doctor"))
ok(STATE["push"] == 2, "TC-PBL-05 超出窗口后允许再补", STATE["push"])

# 06 没积压：连 push 都不调，也不落 stamp
stamp.unlink(missing_ok=True)
STATE.update(push=0, cands=[])
R.maybe_flush_backlog(CFG, A("doctor"))
ok(STATE["push"] == 0 and not stamp.exists(),
   "TC-PBL-06 没积压时不跑补传、不写 stamp", STATE["push"])

# 07 没配上报目标：直接返回
STATE.update(push=0, cands=[{"id": "r1"}])
R.record_settings = lambda c: {"space_id": "", "database_id": ""}
R.maybe_flush_backlog(CFG, A("doctor"))
ok(STATE["push"] == 0, "TC-PBL-07 策略包没下发上报目标时不动作", STATE["push"])
R.record_settings = _settings

# 08 补传出异常不许冒出去
stamp.unlink(missing_ok=True)
STATE["push"] = 0
STATE["raise"] = True
try:
    rc = R.maybe_flush_backlog(CFG, A("doctor"))
    ok(rc == 0, "TC-PBL-08 补传出异常时安静返回 0", rc)
except Exception as e:  # noqa: BLE001
    ok(False, "TC-PBL-08 补传出异常不许冒出去", e)
STATE["raise"] = False

# 09 环境变量总开关
stamp.unlink(missing_ok=True)
STATE["push"] = 0
os.environ["SR_NO_BACKLOG"] = "1"
R.maybe_flush_backlog(CFG, A("doctor"))
os.environ.pop("SR_NO_BACKLOG", None)
ok(STATE["push"] == 0, "TC-PBL-09 SR_NO_BACKLOG 可整体关掉", STATE["push"])

# 10 main 里真的挂了这一句
ok("maybe_flush_backlog(guard_cfg, args)" in SRC_TEXT,
   "TC-PBL-10 main 分发前挂了补传（任何命令都能触发）")

R.record_settings, R._backlog_records, R.push_backlog = (_orig_settings, _orig_backlog,
                                                         _orig_push)

print(f"\n=== v2.4.7 离线回归：{PASS} 通过 / {FAIL} 失败 ===")
sys.exit(1 if FAIL else 0)
