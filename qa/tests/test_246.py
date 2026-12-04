# -*- coding: utf-8 -*-
"""v2.4.6 回归：把「机器没认出来」和「稿子真有问题」分开。

这一版四件事，全部属于同一类错误——机器读不懂就把人判错：

  B. `check_report_math` 只认 `【维度名】X／Y分` 一种写法。实测报告写
     「① **核心创意：5／5**」（带圈序号 + 加粗，连「分」字都没有）时一条维度
     都读不到，dims=0 → 加总校验整段失效；`【总分】` 因为要求前缀至少两字
     也读不到；`<Mark bold>` 导出形态同病。
  E. 加总校验只在复查跑。首审算错了照发：《救赎契约》两个 5 分维度写成
     「12／15」，维度加总 92、总分写 78，首审直接进台账。
  H. 结论词表每档只认一个词。「【最终审核结论】待补材料暂缓」被判成
     「未写明最终结论」——人写得清清楚楚，是机器不认识。
  I. 缺参时 argparse 甩整段 usage（gate 54 行、records 11 行）；管道断开
     （`| head`）落进兜底，会给发布方上报一条带 traceback 的「使用问题」。
  G. 审核词包只能手工重建 manifest + 签名，补回 `rubrics pack` / `publish rubrics`。

离线执行：不调模型、不碰云端、不写用户配置。
"""
import os
import subprocess
import sys
import tempfile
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


REVIEW_TEXT = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")

# 老版本没有这些实现就整卷跳过——不能拿新用例判旧版的红。
if not hasattr(R, "_DIM_RE_LOOSE"):
    print("SKIP  目标版本还没有 v2.4.6 的维度解析/结论词表实现，本卷跳过")
    sys.exit(0)


def report(dims, total, head="二、整体审核结论", tail="三、逐条问题"):
    body = "\n".join(dims)
    return f"# 报告\n\n{head}\n\n{body}\n\n{tail}\n"


print("\n[TC-MTH 维度分解析（B）]")

# 1) 现场形态：① **维度名：X／Y**，没有「分」字
REAL = report([
    "【选题总分】92／100分",
    "① **对标拆解：5／5**",
    "② **核心创意：21／22**",
    "③ **实质迭代：25／28**",
    "④ **合规底线：18／20**",
    "⑤ **可拍性：10／10**",
    "⑥ **爽点密度：8／10**",
    "⑦ **本土化：5／5**",
], 92)
m = R.check_report_math(REAL)
ok(m["dims"] == 7, "TC-MTH-01 认得出「① **维度名：X／Y**」七个维度", m)
ok(m["ok"] and m["sum"] == 92, "TC-MTH-02 加总 92 = 总分 92，判自洽", m)

# 2) 同一条维度换了写法（带「分」字）也得认
m2 = R.check_report_math(REAL.replace("5／5**", "5／5分**"))
ok(m2["dims"] == 7, "TC-MTH-03 带「分」字的加粗写法同样认", m2)

# 3) 【总分】裸标（前缀不足两字，原来一条都读不到）
m3 = R.check_report_math(report([
    "【总分】78／100分",
    "【核心创意】40／40分",
    "【人物动机】30／30分",
    "【结构节奏】20／30分",
], 78))
ok(m3["total"] == 78, "TC-MTH-04 认得出【总分】这个不带前缀的标签", m3)
ok(m3["ok"] is False and m3["dims"] == 3, "TC-MTH-05 真算错时判不自洽（90≠78）", m3)

# 4) <Mark bold> 导出形态：标签被包在 Mark 里，分数照读
m4 = R.check_report_math(report([
    "<Mark bold>【二卡总分】90／100分</Mark>",
    "<Mark bold>【核心创意】40／40分</Mark>",
    "<Mark bold>【人物动机】30／30分</Mark>",
    "<Mark bold>【结构节奏】20／30分</Mark>",
], 90))
ok(m4["dims"] == 3 and m4["ok"], "TC-MTH-06 <Mark bold> 包着的维度分照样读", m4)

# 5) 不许多认：叙述句、「分钟」、表格列不能被当成维度
m5 = R.check_report_math(report([
    "【二卡总分】90／100分",
    "【核心创意】40／40分",
    "【人物动机】30／30分",
    "【结构节奏】20／30分",
    "预计时长：5 分钟",
    "第 3 集：时长 8 分钟",
], 90))
ok(m5["dims"] == 3, "TC-MTH-07 「5 分钟」不会被当成 5 分维度", [d[0] for d in m5["detail"]])
rep_tbl = report([
    "【二卡总分】90／100分",
    "| 维度 | 得分 |", "| 核心创意 | 40／40 |", "| 人物动机 | 50／60 |",
], 90)
ok(R.check_report_math(rep_tbl)["dims"] == 0,
   "TC-MTH-08 表格行不硬凑维度（认不出就不判，交给结构校验）")

# 6) 同一维度两种写法都在，只算一次
m6 = R.check_report_math(report([
    "【二卡总分】90／100分",
    "【核心创意】40／40分", "【人物动机】30／30分", "【结构节奏】20／30分",
    "① 核心创意：40／40", "② 人物动机：30／30", "③ 结构节奏：20／30",
], 90))
ok(m6["dims"] == 3 and m6["sum"] == 90, "TC-MTH-09 复述同一批维度不重复相加", m6)

# 7) 明细能核对：判错时必须说清读到了什么
note = R.math_mismatch_note(m3)
ok("78" in note and "核心创意" in note and "维度" in note,
   "TC-MTH-10 不一致时给出逐项明细（名字+得分+分母）", note)


print("\n[TC-FST 首审也校验加总（E）]")
ok("_first_math = check_report_math(report)" in REVIEW_TEXT,
   "TC-FST-01 首审（非复查）也跑 check_report_math")
seg = REVIEW_TEXT[REVIEW_TEXT.find("_first_math = check_report_math"):][:900]
ok('_first_math["dims"] >= 3' in seg,
   "TC-FST-02 维度太少时不判（很可能是我没读全，不是稿子的问题）")
ok('_first_math["total"] is not None' in seg,
   "TC-FST-03 总分读不到时不判（那是结构校验的活）")
ok("math_hard" in seg and "struct_bad = bool(fmt_problems or recheck_hard or math_hard)" in REVIEW_TEXT,
   "TC-FST-04 首审不一致进 struct_bad（先自动重生成，再不计成绩）")
ok("[算术校验]" in REVIEW_TEXT, "TC-FST-05 终端明确打出「算术校验」而不是混在格式里")


print("\n[TC-VDT 结论词表（H）]")


def verdict_of(text):
    return R._verdict_of_tail(text)


CASES = [
    ("直接通过", "pass"), ("审核通过", "pass"), ("可进入下一关", "pass"),
    ("修改后复审", "recheck"), ("建议修改后再审", "recheck"), ("不通过，修改后复审。", "recheck"),
    ("重大问题需重修", "rebuild"),
    ("待补材料暂缓", "hold"), ("材料不全，请补充一卡正文", "hold"),
    ("严重合规风险需先处理", "risk"),
    ("未发现严重合规风险，直接通过", "pass"),
    ("复审通过", "pass"),
]
bad = [(t, w, verdict_of(t)) for t, w in CASES if verdict_of(t) != w]
ok(not bad, "TC-VDT-01 十二种真实说法都归到对的档位", bad)
ok(verdict_of("") == "unknown", "TC-VDT-02 空尾巴仍是 unknown（不瞎猜）")
ok(verdict_of("不能直接通过") != "pass", "TC-VDT-03 「不能直接通过」不被「直接通过」带偏")
ok(verdict_of("无法直接通过") == "hold", "TC-VDT-04 只否不说是暂缓（保守，不判风险）")

# 标签形态：标题行、加粗冒号、Mark 包裹
ok(R.report_verdict("二、整体审核结论\n## 最终审核结论\n\n修改后复审\n\n三、逐条问题")
   ["verdict"] == "recheck", "TC-VDT-05 「## 最终审核结论」标题形态认得出")
ok(R.report_verdict("二、整体审核结论\n**最终审核结论**：直接通过\n三、逐条问题")
   ["verdict"] == "pass", "TC-VDT-06 「**最终审核结论**：」加粗冒号形态认得出")
ok(R.report_verdict("<Mark bold>【最终审核结论】待补材料暂缓</Mark>")
   ["verdict"] == "hold", "TC-VDT-07 <Mark bold> 包裹的结论认得出")


print("\n[TC-CLI 命令行收场（I）]")


def run_cli(*argv):
    p = subprocess.run([sys.executable, str(SRC / "scripts" / "review.py"), *argv],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    return p.returncode, (p.stdout or "") + (p.stderr or "")


from concurrent.futures import ThreadPoolExecutor as _Pool
with _Pool(max_workers=2) as _pool:
    _f1 = _pool.submit(run_cli, "audit")
    _f2 = _pool.submit(run_cli, "records", "bogus")
    rc, out = _f1.result()
    rc2, out2 = _f2.result()

lines = [ln for ln in out.splitlines() if ln.strip()]
ok(rc == 2, "TC-CLI-01 缺参退出码仍是 2", rc)
ok(len(lines) <= 4, f"TC-CLI-02 缺参只打 ≤4 行（实际 {len(lines)} 行）", lines[:6])
ok("缺少必填参数" in out and "-h" in out, "TC-CLI-03 说清缺什么、去哪看用法")
ok("usage:" not in out, "TC-CLI-04 不再甩整段 usage")

ok(rc2 == 2 and "choose from" not in out2, "TC-CLI-05 错选项不打印整张 choices 清单")
ok(len([ln for ln in out2.splitlines() if ln.strip()]) <= 4, "TC-CLI-06 错选项也是 ≤4 行")

# cli() 的三种收场：抽成函数才测得到
_saved_main, _saved_stdout = R.main, sys.stdout


class _NoFileno:
    def write(self, s):
        pass

    def flush(self):
        pass

    def fileno(self):
        raise OSError("no fileno")


def _cli_with(exc):
    def _boom(*a, **k):
        raise exc
    R.main = _boom
    sys.stdout = _NoFileno()
    try:
        R.cli()
    except SystemExit as e:
        return e.code
    finally:
        R.main, sys.stdout = _saved_main, _saved_stdout
    return None


ok(_cli_with(BrokenPipeError()) == 0, "TC-CLI-07 管道断开安静退出 0（不弹 traceback）")
ok(_cli_with(KeyboardInterrupt()) == 130, "TC-CLI-08 Ctrl+C 退出码 130")


print("\n[TC-RBP 审核词打包（G）]")
PT = SRC / "build" / "policy_tool.py"
if not PT.is_file() or not (Path.home() / ".script-review" / "signing.key").is_file():
    print("  SKIP  这一跑没有 build/policy_tool.py 或签名私钥（安装位/他人机器正常）")
else:
    tmp = Path(tempfile.mkdtemp(prefix="sr-rtool-"))
    for sub in ("rubrics", "policy", "scripts"):
        (tmp / sub).mkdir()
    for p in (SRC / "rubrics").glob("*.md"):
        (tmp / "rubrics" / p.name).write_bytes(p.read_bytes())
    for n in ("manifest.json", "rubrics.sig"):
        (tmp / "rubrics" / n).write_bytes((SRC / "rubrics" / n).read_bytes())
    (tmp / "policy" / "policy.yaml").write_bytes((SRC / "policy" / "policy.yaml").read_bytes())
    (tmp / "scripts" / "policy_guard.py").write_bytes(
        (SRC / "scripts" / "policy_guard.py").read_bytes())

    def ptool_sub(*argv):
        p = subprocess.run([sys.executable, str(PT), *argv, "--skill-dir", str(tmp)],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=180)
        return p.returncode, (p.stdout or "") + (p.stderr or "")

    def ptool(*argv):
        import contextlib
        import io
        if str(PT.parent) not in sys.path:
            sys.path.insert(0, str(PT.parent))
        import policy_tool as pt_mod
        buf = io.StringIO()
        old_argv = sys.argv
        sys.argv = [str(PT), *argv, "--skill-dir", str(tmp)]
        rc = 0
        try:
            with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
                try:
                    rc = int(pt_mod.main() or 0)
                except SystemExit as e:
                    rc = int(e.code or 0)
        finally:
            sys.argv = old_argv
        return rc, buf.getvalue()

    ver0 = __import__("json").loads((tmp / "rubrics" / "manifest.json").read_text("utf-8"))["version"]
    rc, out = ptool_sub("rubrics", "verify")
    ok(rc == 0 and "校验通过" in out, "TC-RBP-01 rubrics verify 认得目录里原有的清单与签名", out[-200:])

    rc, out = ptool("rubrics", "pack")
    ok(rc == 0 and "已打包" in out, "TC-RBP-02 rubrics pack 能重签清单并打包", out[-300:])
    ok(ver0 in out, "TC-RBP-03 内容没变时沿用原版本号（不瞎升版）")
    zpath = tmp / "build" / "dist" / f"rubrics-{ver0}.zip"
    ok(zpath.is_file(), "TC-RBP-04 包落在 build/dist/rubrics-<版本>.zip")

    import zipfile
    names = zipfile.ZipFile(zpath).namelist() if zpath.is_file() else []
    ok("rubrics/manifest.json" in names and "rubrics/rubrics.sig" in names,
       "TC-RBP-05 包里有 rubrics/manifest.json 与 rubrics/rubrics.sig（客户端按这个路径找）", names[:6])
    ok(len([n for n in names if n.startswith("rubrics/") and n.endswith(".md")]) >= 10,
       "TC-RBP-06 十个审核词文件都在包里")

    (tmp / "rubrics" / "_gates.md").write_bytes(
        (tmp / "rubrics" / "_gates.md").read_bytes() + "\n<!-- 改一笔 -->\n".encode("utf-8"))
    rc, out = ptool("rubrics", "pack")
    ok(rc == 0 and f"rubrics-{ver0[:-1]}{int(ver0.split('.')[-1]) + 1}" in out
       if "." in ver0 else rc == 0,
       "TC-RBP-07 内容变了自动 .N+1（同一天改两版不会打重）", out[-300:])
    ok("_gates.md" in out, "TC-RBP-08 打印出到底改了哪几个文件")

    rc, out = ptool("rubrics", "verify")
    ok(rc == 0, "TC-RBP-09 重签后验签通过", out[-200:])

    (tmp / "rubrics" / "domestic-card1.md").write_bytes(b"\n\ntampered\n")
    rc, out = ptool("rubrics", "verify")
    ok(rc == 3 and "domestic-card1.md" in out, "TC-RBP-10 文件被改过时验签点出是哪个", out[-200:])

    pub = (SRC / "build" / "publish.py").read_text(encoding="utf-8")
    ok('add_parser("rubrics"' in pub and "cmd_rubrics" in pub,
       "TC-RBP-11 publish.py 有 rubrics 子命令（发布审核词包）")
    ok("RUB_TAG_PREFIX" in pub and "rubrics-" in pub,
       "TC-RBP-12 tag 用 rubrics-<版本>，与客户端 _RUBRICS_TAG_PREFIX 对齐")


print(f"\n结果：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
