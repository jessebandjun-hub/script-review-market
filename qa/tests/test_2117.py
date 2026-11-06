# -*- coding: utf-8 -*-
"""v2.1.17 回归：超长复查清单不再误杀 / 逐条对账只在数据闭合时判 / 问题表维护命令。

覆盖：
  TC-RCL-11..17  复查条目计数（圈号 36–50、阿拉伯数字、井号标题、真漏条目、
                 条数不闭合时不叠加标签校验、真矛盾仍抓、认不全不判）
  TC-PUB-01..02  发布方判据（有签名私钥 → 放行；无私钥仍走口令）
  TC-ISS-07..10  问题表：同日同人同问题去重 / 远端列表 / 删除预演 / 删除并备份

全程离线：资料库、网关一律桩掉；只在临时目录读写。
"""
import os
import sys
import io
import json
import tempfile
import contextlib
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


tmp = Path(tempfile.mkdtemp(prefix="sr-2117-"))
CN = R._CN_NUM
PREV = "上次报告：必须修改 3 处。复查① 开场节奏拖。复查② 台词书面。复查③ 动机跳跃。"


def make(n, label="已修复", style="cn", head_prefix="### "):
    """造一份 n 条复查条目的复查报告。"""
    rows = []
    for i in range(n):
        if style == "ar":
            head = f"复查{i + 1}、第{i + 1}条问题"
        else:
            head = f"复查{CN[i]} 第{i + 1}条问题"
        rows.append(f"{head_prefix}{head}\n- 本次结论：{label}\n- 说明：已按要求修改。\n")
    cnt = (f"复查清单 {n} 条｜已修复 {n}｜部分修复 0｜未修改 0｜无法核实 0｜"
           f"上次问题 3 条")
    dims = ("【三卡总分】92／100分\n【题材合规】20／20分\n【结构节奏】20／20分\n"
            "【人物动机】20／20分\n【台词质量】18／20分\n【爽感密度】14／20分\n")
    return ("## 二、整体审核结论\n" + dims + "\n## 三、复查对照\n"
            + "\n".join(rows) + "\n" + cnt)


print("== 1. TC-RCL-11 40 条清单（序号到 ㊴）不再被判不合格 ==")
v = R.recheck_verify(PREV, make(40), prev_score=80)
ok(v["marks"] == 40, f"条目数 40 -> {v['marks']}")
ok(not v["hard"], f"40 条无 hard -> {v['hard']}")

print("== 2. TC-RCL-12 圈号 ㊱–㊿ 都在字符集里 ==")
ok(all(ch in CN for ch in "㊱㊲㊳㊴㊵㊶㊷㊸㊹㊺㊻㊼㊽㊾㊿"),
   "㊱–㊿ 齐全", "".join(ch for ch in "㊱㊲㊳㊴㊵㊶㊷㊸㊹㊺㊻㊼㊽㊾㊿" if ch not in CN))
ok(len(CN) == 50, f"共 50 个圈号 -> {len(CN)}")

print("== 3. TC-RCL-13 第 21 条起用阿拉伯数字也能数到 ==")
v = R.recheck_verify(PREV, make(38, style="ar"), prev_score=80)
ok(v["marks"] == 38, f"阿拉伯数字条目 38 -> {v['marks']}")
ok(not v["hard"], f"无 hard -> {v['hard']}")

print("== 4. TC-RCL-14 条目带井号标题也能认出（真实报告写法）==")
v = R.recheck_verify(PREV, make(6, head_prefix="#### "), prev_score=80)
ok(v["marks"] == 6, f"井号标题 6 条 -> {v['marks']}")

print("== 5. TC-RCL-15 清单 40 条、正文只有 20 条 → 真漏，判不合格 ==")
rep = make(20)
rep = rep.replace("复查清单 20 条｜已修复 20｜部分修复 0｜未修改 0｜无法核实 0",
                  "复查清单 40 条｜已修复 40｜部分修复 0｜未修改 0｜无法核实 0")
v = R.recheck_verify(PREV, rep, prev_score=80)
ok(any("正文只数到 20" in h for h in v["hard"]), f"漏 20 条进 hard -> {v['hard']}")

print("== 6. TC-RCL-16 条数本身不闭合时，不叠加「标签不一致」= ==")
rep = make(15, label="已修复")
rep = rep.replace("复查清单 15 条｜已修复 15｜部分修复 0｜未修改 0｜无法核实 0",
                  "复查清单 12 条｜已修复 6｜部分修复 1｜未修改 5｜无法核实 0")
v = R.recheck_verify(PREV, rep, prev_score=80)
ok(not any("逐条条目" in h for h in v["hard"]),
   f"条数不闭合不报标签 hard -> {v['hard']}")
ok(any("正文只数到 15" in p for p in v["problems"]), "但条数差异要说出来")
ok(not v["hard"], f"汇总本身闭合（6+1+5+0=12），不因条数差判不合格 -> {v['hard']}")

print("== 7. TC-RCL-17 标签真矛盾（汇总 6/1/5，逐条 7/2/3）仍报出差异 ==")
rep = make(12)
rep = rep.replace("复查清单 12 条｜已修复 12｜部分修复 0｜未修改 0｜无法核实 0",
                  "复查清单 12 条｜已修复 6｜部分修复 1｜未修改 5｜无法核实 0")
segs = rep.split("### 复查")
out = [segs[0]]
for i, s in enumerate(segs[1:]):
    lab = "已修复" if i < 7 else ("部分修复" if i < 9 else "未修改")
    out.append(s.replace("本次结论：已修复", "本次结论：" + lab, 1))
rep = "### 复查".join(out)
v = R.recheck_verify(PREV, rep, prev_score=80)
ok(any("逐条条目统计不一致" in p for p in v["problems"])
   and not any("逐条条目统计不一致" in h for h in v["hard"]),
   f"真矛盾仍报出差异、但不判不合格 -> {v['problems']}")

print("== 8. TC-RCL-18 有条目没写「本次结论」→ 只提示，不判不合格 ==")
rep = make(6, label="未修改")
rep = rep.replace("- 本次结论：未修改\n- 说明：已按要求修改。",
                  "- 说明：上次要求的已修复项，本次仍算未修改。", 1)
v = R.recheck_verify(PREV, rep, prev_score=80)
ok(not any("逐条条目" in h for h in v["hard"]), f"认不全不判 -> {v['hard']}")
ok(any("逐条对账" in p for p in v["problems"]), f"给出人工核对提示 -> {v['problems']}")

print("== 9. TC-PUB-01 有签名私钥 → 直接判定发布方 ==")
_home = Path.home
R.Path.home = staticmethod(lambda: tmp / "pub")           # 私钥不存在
ok(not R.is_publisher(), "无私钥不是发布方")
(tmp / "pub" / ".script-review").mkdir(parents=True, exist_ok=True)
(tmp / "pub" / ".script-review" / "signing.key").write_text("fake", encoding="utf-8")
ok(R.is_publisher(), "有私钥是发布方")
R.load_quota = lambda cfg: {"admin": {"token_hash": "deadbeef", "salt": "s"}}
ok(R.is_admin({}, None)[0], "发布方免口令")
R.Path.home = _home

print("== 10. TC-ISS-07 同日同人同问题不重复落盘 ==")
cfg = {"_workspace": tmp / "ws"}
(tmp / "ws" / "records" / "issues").mkdir(parents=True, exist_ok=True)
R.push_issue = lambda cfg, rec: (rec.update({"synced": True}), (True, "ok"))[1]
r1 = R.report_issue(cfg, "推送失败", "本机没找到 space_api.py", prompt="p")
r2 = R.report_issue(cfg, "推送失败", "本机没找到 space_api.py", prompt="p")
ok(bool(r1.get("id")) and not r2.get("id") and r2.get("dup"), f"第二条被去重 -> {r2}")
ok(len(list((tmp / "ws" / "records" / "issues").glob("*.json"))) == 1, "只落一个文件")
r3 = R.report_issue(cfg, "推送失败", "另一个问题：链接 404", prompt="p")
ok(bool(r3.get("id")) and not r3.get("dup"), "不同问题照常记")

print("== 11. TC-ISS-08 / 09 / 10 问题表远端列表与删除 ==")
rows = [
    {"_id": "AAA", "时间": "2026-11-05T04:00:00Z", "使用者": "root",
     "问题描述": "结构不合格", "问题类型": "输出问题", "专家版本": "2.1.16"},
    {"_id": "BBB", "时间": "2026-11-05T05:00:00Z", "使用者": "茹果",
     "问题描述": "复查校验误判", "问题类型": "输出问题", "专家版本": "2.1.16"},
]
calls = []


def fake_space(name, body, timeout=90, cfg=None):
    calls.append((name, body))
    if name == "space.database.query-database":
        return {"results": [dict(r) for r in rows]}
    if name == "space.database.batch-delete-records":
        return {"results": [{"success": True} for _ in body.get("recordIds") or []]}
    return {}


R.space_call = fake_space
R.record_settings = lambda cfg: {"issues_database_id": "db1"}

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    R.print_issues(R.remote_issues(cfg))
out = buf.getvalue()
ok("AAA" in out and "BBB" in out and "2 条" in out, f"列出记录ID -> {out[:80]}")

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = R.clean_issues(cfg, ["AAA"], apply_=False)
ok(code == 0 and not any(c[0].endswith("batch-delete-records") for c in calls),
   "预演不调删除接口", [c[0] for c in calls])
ok("预演" in buf.getvalue(), f"提示预演 -> {buf.getvalue()[:60]}")

calls.clear()
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = R.clean_issues(cfg, ["AAA"], apply_=True)
ok(code == 0 and any(c[0].endswith("batch-delete-records") for c in calls),
   "加 --apply 才真删")
del_call = [c for c in calls if c[0].endswith("batch-delete-records")][0]
ok(del_call[1].get("recordIds") == ["AAA"], f"删的是指定 ID -> {del_call[1]}")
baks = list((tmp / "ws" / "backups").glob("issues-before-clean-*.json"))
ok(len(baks) == 1, f"删除前自动备份 -> {[b.name for b in baks]}")
if baks:
    saved = json.loads(baks[0].read_text(encoding="utf-8"))
    ok(len(saved) == 2 and saved[0]["_id"] == "AAA", "备份是整张表的原文")

buf = io.StringIO()
code = None
try:
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(io.StringIO()):
        R.clean_issues(cfg, ["ZZZ"], apply_=False)
except SystemExit as e:
    code = e.code
ok(code == 1 and "没有这些记录ID" in buf.getvalue(), f"未知 ID 直接拒 -> {buf.getvalue()[:60]}")

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(0 if FAIL == 0 else 1)
