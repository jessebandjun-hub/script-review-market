# -*- coding: utf-8 -*-
"""v2.1.19 回归：复查不再被「索要系统信息」卡住 + 资料库上报临时错误自动重试。

覆盖 TC-RCK-01..10、TC-SPC-01..04。全程离线。
"""
import os
import sys
import json
import types
import tempfile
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


FLOW = {"name": "国外选题", "rubric": "overseas-topic.md",
        "rubric_ver": "2026-11-02", "pass_score": 90}

BASE_HEADER = """# 国外选题报告

- 剧本文件：流放后，我成为万兽之主-选题-v3.md
- 审核时间：2026-11-05 14:26:01
- 基稿：无
- 审核词：overseas-topic.md v2026-11-01
"""

BASE_BODY = BASE_HEADER + """
## 二、整体结论

【选题总分】88

【评分等级】B
""" + ("正文内容。" * 300)

print("== 1. TC-RCK-01 从基线报告头读出剧本/时间/审核词版本 ==")
meta = R.prev_report_meta(BASE_BODY)
ok(meta.get("script") == "流放后，我成为万兽之主-选题-v3.md",
   "读到上次登记的剧本文件名", meta.get("script"))
ok(meta.get("ts", "").startswith("2026-11-05"), "读到上次审核时间", meta.get("ts"))
ok(meta.get("rubric_ver") == "2026-11-01", "读到上次审核词版本", meta.get("rubric_ver"))

print("== 2. TC-RCK-02 头部缺失时不抛，返回空值 ==")
meta2 = R.prev_report_meta("随便一段没有头部的报告正文")
ok(meta2.get("script") in (None, ""), "剧本名为空", meta2.get("script"))
ok(meta2.get("rubric_ver") in (None, ""), "版本为空", meta2.get("rubric_ver"))

print("== 3. TC-RCK-03 复查送审信息补齐三项系统核验 ==")
prev = {"path": Path("/tmp/流放后-20261105142601-topic.md"), "text": BASE_BODY,
        "score": 84.0, "ts": "2026-11-05 14:26:01"}
lines = R.recheck_system_lines(prev, FLOW, script_name="流放后，我成为万兽之主-选题-v4.md",
                               attempt=2, cap=2, today="2026-11-05")
_blob = "\n".join(lines)
ok("上次审核词版本" in _blob, "含上次审核词版本", _blob[:200])
ok("2026-11-01" in _blob, "写入解析出的旧版本号")
ok("关卡账本" in _blob, "含关卡账本核验结论")
ok("第 2 次" in _blob, "写清今日第几次", _blob[:300])
ok("同一剧本" in _blob or "已核验" in _blob, "写明剧本身份已核验")

print("== 4. TC-RCK-04 旧版本缺失 → 明说按当前版本执行，不许再索要 ==")
prev_nover = dict(prev, text="## 二、整体结论\n\n【选题总分】84\n" + "正文。" * 200)
lines2 = R.recheck_system_lines(prev_nover, FLOW, script_name="x.md", attempt=1, cap=2,
                                today="2026-11-05")
_blob2 = "\n".join(lines2)
ok("未登记" in _blob2, "写明旧版本未登记", _blob2[:300])
ok("不得" in _blob2 or "无需" in _blob2, "明确要求不得因此停审")

print("== 5. TC-RCK-05 拒评式输出能被识别 ==")
refusals = [
    "当前状态：待关卡记录及稿件身份核验，暂不启动本轮复查。",
    "现有材料不足以确认最新稿与上轮的对应关系，故不启动本轮复查。",
    "请提供关卡账本、审核词版本后再启动复查。",
]
for i, t in enumerate(refusals):
    sig = R.refusal_signal(t)
    ok(sig, f"识别拒评 #{i + 1}", t[:40])

print("== 6. TC-RCK-06 正常带分报告不误判 ==")
ok(R.refusal_signal(BASE_BODY) is None, "88 分正常报告不判拒评",
   R.refusal_signal(BASE_BODY))
# 报告里正常引用「无法核实」这类词，不算拒评
ok(R.refusal_signal("【选题总分】90\n本次材料缺口：无。若某项无法核实，按审核词写「无法核实」。" * 5
                    ) is None, "含「无法核实」但出了分，不判拒评")

print("== 7. TC-RCK-07 拒评理由并入结构不合格（会计入重生成）==")
_reason = R.refusal_signal("当前状态：待关卡记录及稿件身份核验，暂不启动本轮复查。")
ok(bool(_reason), "拒评返回非空原因", _reason)
ok(hasattr(R, "retry_user_note"), "存在重试追加说明函数")
_note = R.retry_user_note(_reason)
ok("上一次" in _note or "上一轮" in _note, "说明上一轮为什么没出报告", _note[:120])
ok("已在本" in _note or "均已在" in _note, "声明所需信息已全部给出", _note[:200])

print("== 8. TC-SPC-01 临时错误自动重试后成功 ==")
_orig_run = R.subprocess.run
_orig_cands = R.space_api_candidates
_orig_kind = R.space_api_kind
_orig_token = R.library_token
_orig_sleep = R.time.sleep
R.space_api_candidates = lambda cfg=None, deep=True: ["/tmp/fake_space_api.py"]
R.space_api_kind = lambda p: "token"
R.library_token = lambda: "tk"
R.time.sleep = lambda s: None

calls = []


def make_run(payloads):
    def fake_run(args, **kw):
        calls.append(args)
        out = payloads[min(len(calls) - 1, len(payloads) - 1)]
        return types.SimpleNamespace(stdout=json.dumps(out, ensure_ascii=False), stderr="")
    return fake_run


tmphome = Path(tempfile.mkdtemp(prefix="sr-2119-"))
R.subprocess.run = make_run([
    {"error": "space.database.batch-add-records：code=TEMPORARY_ERROR; msg=upstream request failed"},
    {"error": "space.database.batch-add-records：code=TEMPORARY_ERROR; msg=upstream request failed"},
    {"data": {"results": [{"success": True}]}},
])
calls.clear()
out = R.space_call("space.database.batch-add-records", {"x": 1})
ok(len(calls) == 3, f"临时错误重试到成功（调用 {len(calls)} 次）", len(calls))
ok((out.get("results") or [{}])[0].get("success") is True, "拿到正确数据", out)

print("== 9. TC-SPC-02 不可重试错误立刻失败，不浪费三次 ==")
R.subprocess.run = make_run([{"error": "space.database.batch-add-records：code=12607; msg=permission denied"}])
calls.clear()
try:
    R.space_call("space.database.batch-add-records", {"x": 1})
    ok(False, "应当抛 SpaceError")
except R.SpaceError as e:
    ok(len(calls) == 1, f"权限错误只调 1 次（实际 {len(calls)}）", len(calls))
    ok("12607" in str(e), "错误原文保留", str(e)[:80])

print("== 10. TC-SPC-03 三次都临时失败 → 抛错并把原因带出来 ==")
R.subprocess.run = make_run([{"error": "TEMPORARY_ERROR upstream request failed"}])
calls.clear()
try:
    R.space_call("space.database.batch-add-records", {"x": 1})
    ok(False, "应当抛 SpaceError")
except R.SpaceError as e:
    ok(len(calls) == 3, f"重试用尽（实际 {len(calls)} 次）", len(calls))
    ok("TEMPORARY_ERROR" in str(e), "保留上游原因", str(e)[:80])

print("== 11. TC-SPC-04 网络超时同样可重试 ==")
R.subprocess.run = make_run([{"error": "upstream request failed: timeout"}])
calls.clear()
try:
    R.space_call("space.database.batch-add-records", {"x": 1})
    ok(False, "应当抛 SpaceError")
except R.SpaceError:
    ok(len(calls) == 3, f"超时也重试（实际 {len(calls)} 次）", len(calls))

R.subprocess.run = _orig_run
R.space_api_candidates = _orig_cands
R.space_api_kind = _orig_kind
R.library_token = _orig_token
R.time.sleep = _orig_sleep

print()
print(f"test_2119: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
