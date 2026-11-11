# -*- coding: utf-8 -*-
"""v2.1.24 回归：堵住「绕过正式流程 + 换模型 + 自己插记录行」。

背景：11-09 云端记录表出现一行 agent版本=`script-review-local+model:gpt-6.1-sol`、
模型=gpt-6.1-sol、费用空、规则包少 .md 的 96 分「通过」，关卡账本里却没有
对应条目。签名包没被改，是有人照着共享表的字段结构自己写了一行。这一版不改
架构，做四件事：命令行 --model 上锁、对外文本出口脱敏、记录行有效性校验、
成绩口径写进代码与文档。本版明确不解决「精修伪造」——那是中心签发的事。

覆盖 TC-MDL-01..08 / TC-EXT-01..12 / TC-VFY-01..10 / TC-SCO-01..05。
全程离线：资料库、网关、企微一律桩掉。
"""
import json
import os
import sys
import tempfile
import types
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


def safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception as e:  # noqa: BLE001
        return {"__err__": f"{type(e).__name__}: {e}"}


def call(name, *a, **kw):
    """先红阶段新函数还不存在，不能让取属性把整个脚本打断。"""
    fn = getattr(R, name, None)
    if fn is None:
        return {"__err__": f"missing {name}"}
    return safe(fn, *a, **kw)


tmp = Path(tempfile.mkdtemp(prefix="sr-2124-"))
ws = tmp / "ws"
(ws / "records").mkdir(parents=True, exist_ok=True)
CFG = {"_workspace": ws, "wecom": {}}

_ORIG_PUBLISHER = getattr(R, "is_publisher", None)
_ORIG_HOOK = getattr(R, "wecom_hook", None)
_ORIG_WPOST = getattr(R, "_wecom_post", None)
_ORIG_ISSUE = getattr(R, "report_issue", None)
_ORIG_SPACE = getattr(R, "space_call", None)

R.agent_version = lambda: "2.1.24"
R.plugin_version = lambda: "2.1.24"
R.current_user = lambda: "tester"
R.report_issue = lambda *a, **kw: None
R.wecom_hook = lambda cfg=None: ("http://fake-hook", "test")
sent = []
R._wecom_post = lambda hook, payload: (sent.append(dict(payload)), {"errcode": 0})[1]
PUB = {"v": False}
R.is_publisher = lambda cfg=None: PUB["v"]

FLOW = {"name": "国外选题", "id": "overseas-topic",
        "rubric": "overseas-topic.md", "rubric_ver": "2026-11-04"}


def A(**kw):
    base = {"model": "", "mock": False, "dry_run": False}
    base.update(kw)
    return types.SimpleNamespace(**base)


print("== 1. TC-MDL-01..08 命令行换模型上锁 ==")
ok(getattr(R, "OFFICIAL_MODEL", "") == "gpt-6.1-terra",
   "统一型号常量写死在受签代码里", getattr(R, "OFFICIAL_MODEL", ""))
r = call("resolve_model",A(), "gpt-6.1-terra", CFG)
ok(isinstance(r, tuple) and len(r) == 2 and not r[1],
   "不覆盖时返回默认型号且无报错", r)
ok(isinstance(r, tuple) and r[0] == "gpt-6.1-terra", "不覆盖时型号不变", r)
PUB["v"] = False
r = call("resolve_model",A(model="gpt-6.1-sol"), "gpt-6.1-terra", CFG)
ok(isinstance(r, tuple) and bool(r[1]), "非发布方 --model 被拒并给出原因", r)
ok(isinstance(r, tuple) and r[0] == "gpt-6.1-terra", "被拒时不会偷偷换尺子", r)
PUB["v"] = True
r = call("resolve_model",A(model="gpt-6.1-sol"), "gpt-6.1-terra", CFG)
ok(isinstance(r, tuple) and not r[1] and r[0] == "gpt-6.1-sol",
   "发布方排障仍可覆盖", r)
ok(call("model_override_allowed",A(mock=True), CFG) is True,
   "演练模式放行", call("model_override_allowed",A(mock=True), CFG))
ok(call("model_override_allowed",A(dry_run=True), CFG) is True,
   "只拼提示词不调用时也放行", call("model_override_allowed",A(dry_run=True), CFG))

src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
ok(src.count("resolve_model(") >= 3, "审核与复查两处调用点都换成统一解析",
   src.count("resolve_model("))

print("== 2. TC-EXT-01..12 对外文本出口脱敏 ==")
dirty = ("## 剧本审核 · 海外选题\n"
         "审核方式：模型独立复审（gpt-6.1-sol），非本地审\n"
         "**测试人**：伍六七\n"
         "**剧本**：某稿 gpt-6.1-sol 复审\n"
         "> 接入点 https://tuantuan-ai.app/v1\n"
         "> api_key：sk-xxxx\n"
         "**得分**：96 / 100")
s = call("scrub_external", dirty)
ok(isinstance(s, str), "scrub_external 可用", str(s)[:200])
ok(isinstance(s, str) and "审核方式" not in s and "非本地审" not in s,
   "内部信息整行删掉", str(s)[:200])
ok(isinstance(s, str) and "gpt-6.1-sol" not in s and "gpt-6.1-terra" not in s,
   "型号 token 全部剥掉", str(s)[:200])
ok(isinstance(s, str) and "tuantuan" not in s and "https://" not in s,
   "接入点/域名剥掉", str(s)[:200])
ok(isinstance(s, str) and "api_key" not in s and "sk-xxxx" not in s,
   "密钥整行删掉", str(s)[:200])
ok(isinstance(s, str) and "**测试人**：伍六七" in s and "**得分**：96 / 100" in s,
   "正常行原样保留", str(s)[:200])
ok(call("scrub_external", s) == s, "幂等：二次脱敏结果不变", str(s)[:200])
ok(isinstance(s, str) and "（  ）" not in s and "( )" not in s and "（）" not in s,
   "删词后不留空括号", str(s)[:200])
ok(call("scrub_external", "") == "" and call("scrub_external", None) == "",
   "空输入不炸", (call("scrub_external", ""), call("scrub_external", None)))

summary = R.wecom_summary(FLOW, "某稿.docx", 96, "通过", None, [],
                          tester="tester", stats={}, key="overseas-topic")
clean = call("scrub_external", summary)
for label in ("**测试人**", "**剧本**", "**流程**", "**版本**", "**审核词**", "**得分**"):
    ok(isinstance(clean, str) and label in clean,
       f"标准六行不丢：{label}", str(clean)[:200])
ok("gpt-" not in summary and "sol" not in summary.lower(),
   "模板本身不含型号", summary[:200])
sent.clear()
res = safe(R.push_wecom, CFG, dirty, False)
payload = sent[-1] if sent else {}
content = str((payload.get("markdown") or {}).get("content") or "")
ok(bool(sent) and "gpt-6.1-sol" not in content and "审核方式" not in content,
   "绕过模板直推也在发送出口被拦", content[:200])
ok("  " not in content.replace("\n", ""), "脱敏后不留成片空格", content[:200])

print("== 3. TC-VFY-01..12 记录行有效性判定 ==")
GOOD = {"agent版本": "2.1.23", "模型": "gpt-6.1-terra", "得分": 92,
        "token消耗": 26721, "输入token": 19680, "输出token": 7041,
        "缓存token": 19456, "费用": 0.7, "规则包": "overseas-topic.md",
        "规则版本": "2026-11-04", "文件指纹": "5316938337c0",
        "剧本文件": "某稿.docx", "流程": "国外选题", "模式": "正式"}
v = call("verify_record_row",dict(GOOD))
ok(isinstance(v, dict) and v.get("status") == "有效", "正常行判有效", v)
ok(isinstance(v, dict) and not v.get("problems"), "正常行无硬问题", v)
bad = dict(GOOD, **{"agent版本": "script-review-local+model:gpt-6.1-sol"})
v = call("verify_record_row",bad)
ok(v.get("status") == "无效" and any("agent版本" in p for p in v.get("problems", [])),
   "假版本判无效并指明原因", v)
v = call("verify_record_row",dict(GOOD, **{"模型": "gpt-6.1-sol"}))
ok(v.get("status") == "无效" and any("模型" in p for p in v.get("problems", [])),
   "非统一型号判无效", v)
v = call("verify_record_row", dict(GOOD), has_ledger=False)
ok(v.get("status") == "有效" and any("账本" in n for n in v.get("notes", [])),
   "账本缺条目只提示，不把正常行判死", v)
v = call("verify_record_row", dict(GOOD), has_ledger=None)
ok(v.get("status") == "有效" and not v.get("problems"),
   "账本读不到（查不到 ≠ 没有）也不判死", v)
v = call("verify_record_row", dict(GOOD, **{"agent版本": "v2.1.16"}))
ok(v.get("status") == "有效", "老版本带 v 前缀不被误判成假版本", v)
v = call("verify_record_row",dict(GOOD, 费用=0))
ok(v.get("status") == "有效" and any("费用" in n for n in v.get("notes", [])),
   "费用异常只提示不误杀（缓存复用也会是 0）", v)
v = call("verify_record_row",dict(GOOD, **{"规则包": "overseas-topic"}))
ok(any("规则包" in n for n in v.get("notes", [])), "规则包少 .md 进提示", v)
v = call("verify_record_row",dict(GOOD, **{"文件指纹": "abc"}))
ok(any("指纹" in n for n in v.get("notes", [])), "指纹位数不对进提示", v)
v = call("verify_record_row",dict(GOOD, **{"agent版本": "2.1.15"}))
ok(v.get("status") == "有效", "老版本正常记录不误杀", v)
ok("verify" in src and "_records_verify" in src, "records verify 命令已接线")

print("== 4. TC-SCO-01..06 成绩口径与内部型号清单收口 ==")
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
flows_src = (SRC / "scripts" / "flows.py").read_text(encoding="utf-8")
gates = (SRC / "rubrics" / "_gates.md").read_text(encoding="utf-8")
_pol_yaml = SRC / "policy" / "policy.yaml"
if _pol_yaml.is_file():
    pol = _pol_yaml.read_text(encoding="utf-8")
else:  # 分发包里只有签名 bundle，策略源文件不打进包
    _bundle = json.loads((SRC / "policy" / "policy.bundle").read_text(encoding="utf-8"))
    pol = "version: " + str(_bundle.get("version") or "")
ok("表里有行" in skill and "gate status" in skill,
   "SKILL.md 写死表里有行 ≠ 通过、以 gate status 为准")
ok("gpt-6.1-sol" not in skill, "SKILL.md 不再列可用型号清单")
ok("gpt-6.1-sol" not in flows_src, "flows.py 注释不再列可用型号清单")
ok("更换会话、模型" in gates or "提交方式" in gates,
   "关卡规则已有「换模型/换提交方式不产生新机会」口径")
ok("表里有行 ≠ 通过" in src, "records list 输出带成绩口径提示")
ok("账本未核到" in src, "verify 把账本缺失汇总成一行，不逐行刷屏")
_v24 = next((l.split(":", 1)[1].strip() for l in pol.splitlines()
             if l.startswith("version:")), "")
_n24 = tuple(int(x) for x in _v24.split(".") if x.isdigit())
ok(len(_n24) == 3 and _n24 >= (2, 1, 24),
   "策略版本不低于 2.1.24（跨 2.2.x 仍成立）")

if _ORIG_PUBLISHER:
    R.is_publisher = _ORIG_PUBLISHER
if _ORIG_HOOK:
    R.wecom_hook = _ORIG_HOOK
if _ORIG_WPOST:
    R._wecom_post = _ORIG_WPOST
if _ORIG_ISSUE:
    R.report_issue = _ORIG_ISSUE
if _ORIG_SPACE:
    R.space_call = _ORIG_SPACE

print()
print(f"test_2124: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
