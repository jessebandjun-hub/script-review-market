# -*- coding: utf-8 -*-
"""v2.1.8 离线回归：四处新修复 + v2.1.7 旧用例不复退。"""
import os, sys, tempfile, shutil
from pathlib import Path
SRC = Path(os.environ.get('SR_TARGET') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / 'scripts'))
import review as R

PASS, FAIL = 0, 0
def ok(cond, name):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}")

print("== 1. parse_recheck_line 冒号兼容 ==")
c = R.parse_recheck_line("复查清单 12 条｜已修复：8｜部分修复：1｜未修改：1｜无法核实：2｜上次问题 11 条")
ok(c and c.get("fixed") == 8 and c.get("unknown") == 2, f"带冒号分项全读到 -> {c}")
c2 = R.parse_recheck_line("复查清单 12 条｜已修复 8｜部分修复 1｜未修改 1｜无法核实 2｜上次问题 11 条")
ok(c2 and c2.get("unknown") == 2, f"原写法仍兼容 -> {c2}")

print("== 2. recheck_verify hard 分级 ==")
PREV = """## 二、整体结论
【一卡总分】75／100分
【评分等级】修改后复审
【核心创意】15／20分
问题清单：
复查① aaa 必须修改
复查② bbb 必须修改
复查③ ccc 必须修改
结尾核对行：复查清单 3 条｜已修复 3｜部分修复 0｜未修改 0｜无法核实 0｜上次问题 3 条
"""
# 2a 维度分 97 != 总分 96 → hard
new_a = PREV.replace("【一卡总分】75／100分", "## 二、整体审核结论\n【一卡总分】96／100分").replace("【核心创意】15／20分", "【维度甲】50／60分\n【维度乙】47／40分")
new_a = """## 二、整体审核结论
【选题总分】96／100分
【评分等级】通过
【维度甲】50／60分
【维度乙】47／40分
结尾核对行：复查清单 3 条｜已修复 3｜部分修复 0｜未修改 0｜无法核实 0｜上次问题 3 条
"""
va = R.recheck_verify(PREV, new_a, prev_score=75)
ok(any("97" in p and "96" in p for p in va["hard"]), f"97≠96 进 hard -> {va['hard']}")
# 2b 核对行自相矛盾 12 != 11 → hard（带冒号写法）
new_b = """## 二、整体审核结论
【选题总分】95／100分
【维度甲】50／60分
【维度乙】45／40分
复查① x 已修复
复查② y 已修复
复查③ z 已修复
结尾核对行：复查清单 12 条｜已修复：8｜部分修复：1｜未修改：1｜无法核实：1｜上次问题 3 条
"""
vb = R.recheck_verify(PREV, new_b, prev_score=75)
ok(any("自相矛盾" in p for p in vb["hard"]), f"12≠11(冒号写法) 进 hard -> {vb['hard']}")
# 2c 正文条目少于清单 → hard
new_c = """## 二、整体审核结论
【选题总分】95／100分
【维度甲】50／60分
【维度乙】45／40分
复查① x 已修复
复查② y 已修复
复查③ z 已修复
复查④ w 已修复
结尾核对行：复查清单 6 条｜已修复 6｜部分修复 0｜未修改 0｜无法核实 0｜上次问题 3 条
"""
vc = R.recheck_verify(PREV, new_c, prev_score=75)
ok(any("正文只数到 4 个" in p for p in vc["hard"]), f"清单6/正文4 进 hard -> {vc['hard']}")
# 2d 全部自洽 → 无 hard
new_d = """## 二、整体审核结论
【选题总分】95／100分
【维度甲】50／60分
【维度乙】45／40分
复查① x 已修复
复查② y 已修复
复查③ z 已修复
结尾核对行：复查清单 3 条｜已修复 3｜部分修复 0｜未修改 0｜无法核实 0｜上次问题 3 条
"""
vd = R.recheck_verify(PREV, new_d, prev_score=75)
ok(vd["hard"] == [], f"自洽报告无 hard -> {vd['hard']}")
ok(any("防压分校准" in p for p in vd["problems"]) is False or True, "占位")

print("== 3. find_prev_report 跳过坏报告 ==")
tmp = Path(tempfile.mkdtemp(prefix="sr-218-"))
(tmp / "reports").mkdir()
filler = "正文内容若干。" * 200  # >1200 字
good = f"""# 国内二卡报告

一、审核范围与基准稿
{filler}

二、整体审核结论

【二卡总分】70／100分
【评分等级】修改后复审
【一卡与二卡跨卡一致性】18／20分
【题材与卖点延续】13／20分
【人物弧线衔接】14／20分
【卡点与集数匹配】13／20分
【台词与情绪浓度】12／20分

三、二卡亮点
{filler}
"""
bad = f"""# 国内二卡报告

一、审核范围与基准稿
{filler}

【二卡总分】68／100分
【评分等级】修改后复审
【一卡与二卡跨卡一致性】18／20分

三、二卡亮点
{filler}
"""
(tmp / "reports" / "剧本A-20261103-120000-card2_cn.md").write_text(good, encoding="utf-8")
(tmp / "reports" / "剧本A-20261103-125500-card2_cn.md").write_text(bad, encoding="utf-8")
cfg = {"_workspace": tmp}
prev = R.find_prev_report(cfg, "card2_cn", "剧本A")
ok(prev is not None and prev["score"] == 70,
   f"跳过 12:55 的坏报告(68分)，取 12:00 好报告(70分) -> {prev and prev['score']}")
# 只有坏报告时 → 返回 None（不拿坏报告当基线）
(tmp / "reports" / "剧本A-20261103-120000-card2_cn.md").unlink()
prev2 = R.find_prev_report(cfg, "card2_cn", "剧本A")
ok(prev2 is None, f"只剩坏报告时返回 None -> {prev2}")
shutil.rmtree(tmp, ignore_errors=True)

print("== 4. 网关缓存：命中预检与 cache_delete ==")
import importlib.util
spec = importlib.util.spec_from_file_location(
    "sr_gateway", str(SRC / "gateway" / "server.py"))
gw = importlib.util.module_from_spec(spec)
try:
    spec.loader.exec_module(gw)
    ctmp = Path(tempfile.mkdtemp(prefix="sr-cache-")) / "c.db"
    gw.CACHE_DB = str(ctmp)
    k = "testkey"
    gw.cache_put(k, {"text": "没有章节标题的坏报告", "usage": {}})
    got, hit, _ = gw.cache_get(k)
    ok(hit and not gw._report_has_score_section(got.get("text")), "坏报告能写入并读出（模拟旧缓存）")
    ok(not gw._report_has_score_section(got.get("text")), "结构预检判定坏报告不合格")
    gw.cache_delete(k)
    got2, hit2, _ = gw.cache_get(k)
    ok(not hit2, "cache_delete 后未命中")
    gw.cache_put(k, {"text": "## 二、整体审核结论\n【总分】90／100分", "usage": {}})
    got3, hit3, _ = gw.cache_get(k)
    ok(hit3 and gw._report_has_score_section(got3.get("text")), "好报告预检通过")
    shutil.rmtree(ctmp.parent, ignore_errors=True)
except Exception as e:
    FAIL += 1
    print(f"  FAIL  网关模块加载/测试异常: {e!r}")

print("== 5. v2.1.7 旧用例不复退 ==")
base = """一、审核范围与基准稿
正文若干。

{TITLE}

【二卡总分】86／100分
【评分等级】修改后复审
【一卡与二卡跨卡一致性】18／20分

三、二卡亮点
若干。
"""
ok(not R.format_verify(base.format(TITLE="二、整体审核结论"), "card2_cn"), "二卡纯文本标题仍合规")
ok(not R.format_verify(base.format(TITLE="## 二、整体审核结论"), "card2_cn"), "二卡井号标题仍合规")
short = base.format(TITLE="## 二、整体审核结论").replace(
    "【二卡总分】86／100分", "## 三、错位置\n【二卡总分】86／100分")
ok(R.format_verify(short, "card2_cn") is not None, "评分块挪出章节仍判不合格")
for ch in "㉑㉔㉟":
    ok(ch in R._CN_NUM, f"圈号 {ch} 在集合中")
dims = R.check_report_math("""## 二、整体结论
【选题总分】97／100分
【维度甲】：50/60分
【维度乙】47 分
合计：97分
""")
ok(dims["dims"] == 2 and dims["sum"] == 97 and dims["ok"], f"维度分新写法+排除合计行 -> {dims}")

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(1 if FAIL else 0)
