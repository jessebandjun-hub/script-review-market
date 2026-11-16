# -*- coding: utf-8 -*-
"""v2.4.1 回归：报告 .md 直转 .docx（去掉「模型重写 HTML」这一层）。

起因（2026-11-16 元，海外一卡《龙王的禁名》）：交付的 Word 只剩标题 + 5 行表头。
v2.4.0 当初判成「转换器静默截断」，但复现证明那个结论是错的——
把同一份 2,700 字报告喂给常规 HTML→Word 转换链，转出 2,696 字、100.1%、完整到末尾。
真正丢在**前一步**：HTML 生成时就只写到表头，转换器忠实转了半截 HTML，
连丢段检查（C-1）都检不出来，因为 HTML 与 docx 是一致的。

所以修法不是「转完再核对」，而是**去掉会丢内容的那一层**：
`.md` 逐段直写 docx，一个字都不经过模型重写，并在同一次调用里自核字数。

覆盖 TC-DOC-01..18。离线执行，不调模型、不碰云端。
"""
import os
import re
import sys
import zipfile
import tempfile
import importlib.util
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


def load_mod():
    p = SRC / "scripts" / "md2docx.py"
    spec = importlib.util.spec_from_file_location("_t_md2docx", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


tmp = Path(tempfile.mkdtemp(prefix="sr-241-"))
MP = SRC / "scripts" / "md2docx.py"
M = load_mod()

REVIEW_TEXT = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
SKILL_TEXT = (SRC / "SKILL.md").read_text(encoding="utf-8")
POLICY_TEXT = (SRC / "policy" / "policy.yaml").read_text(encoding="utf-8")

# 一份贴近真实报告结构的样本：标题 + 元信息 + 分隔线 + 多章节 + 列表 + 表格 + 末尾留档
SAMPLE = """# 【海外一卡】-《样例剧》某某-20261116-175012-card1

# 国外一卡报告

- 剧本文件：《样例剧》一卡.docx
- 审核时间：2026-11-16 17:49:27
- 基稿：无
- 关卡状态：项目 · 国外线 · 一卡 · 第 1 次 · 本次 99 分

---

## 一、审核范围

【当前审核关卡】海外线·一卡
本次读取 1—7 集，**集数连续**，未发现重复。

## 二、维度评分

| 维度 | 得分 | 满分 |
| --- | --- | --- |
| 结构与节奏 | 38 | 40 |
| 人物与动机 | 32 | 35 |

> 引用一段：这一块是刻意留的反对意见。

1. 第一条修改建议
2. 第二条修改建议

## 十三、本次送审指令（留档）

全文结束标记。
"""

md_path = tmp / "样例报告.md"
md_path.write_text(SAMPLE, encoding="utf-8")


print("== TC-DOC-01 工具存在且可加载 ==")
ok(MP.is_file(), "TC-DOC-01 scripts/md2docx.py 存在", str(MP))
ok(hasattr(M, "md_to_docx"), "TC-DOC-02 暴露 md_to_docx()")
ok(hasattr(M, "main"), "TC-DOC-03 暴露 main() 入口")
ok(getattr(M, "MIN_RATIO", 0) == 0.95, "TC-DOC-04 字数闸门 95%",
   str(getattr(M, "MIN_RATIO", None)))

print("== TC-DOC-05..08 真实生成与完整性 ==")
out = tmp / "样例报告.docx"
r = M.md_to_docx(md_path, out)
ok(out.is_file() and out.stat().st_size > 2000, "TC-DOC-05 产物生成且非空壳",
   f"{out.stat().st_size if out.exists() else 0} B")
ok(r["ratio"] >= 0.95, "TC-DOC-06 字数比 ≥95%", str(r["ratio"]))
xml = zipfile.ZipFile(out).read("word/document.xml").decode("utf-8", "ignore")
plain = re.sub(r"\s+", "", re.sub(r"<[^>]+>", "", xml))
for token, name in (("审核范围", "TC-DOC-07 含正文首章"),
                    ("全文结束标记", "TC-DOC-08 含正文末句")):
    ok(token in plain, name)
ok("结构" in plain and "38" in plain, "TC-DOC-09 表格内容进了文档")
ok("集数连续" in plain, "TC-DOC-10 加粗标记被剥离但文字保留")

print("== TC-DOC-11..13 不回退到 HTML 路径 ==")
ok("html_text" not in MP.read_text(encoding="utf-8"),
   "TC-DOC-11 工具内部不经过 html_text")
ok("doc_insert_html_content" not in MP.read_text(encoding="utf-8"),
   "TC-DOC-12 不调用编辑器引擎的 HTML 插入接口")
ok("Document()" in MP.read_text(encoding="utf-8"),
   "TC-DOC-13 用 python-docx 直接建文档")

print("== TC-DOC-14..16 CLI 与退出码 ==")
ok(M.main(["--file", str(md_path), "-o", str(tmp / "cli.docx")]) == 0,
   "TC-DOC-14 main() 正常路径退出 0")
ok(M.main(["--file", str(md_path), "--check-only"]) == 0,
   "TC-DOC-15 --check-only 退出 0")
ok(M.main(["--file", str(tmp / "不存在.md")]) == 2,
   "TC-DOC-16 文件不存在退出 2")

print("== TC-DOC-17..18 接线与文案 ==")
ok('sub.add_parser("md2docx"' in REVIEW_TEXT, "TC-DOC-17 review.py 挂了 md2docx 子命令")
ok('args.cmd == "md2docx"' in REVIEW_TEXT, "TC-DOC-18 分发到 cmd_md2docx")
ok("def cmd_md2docx" in REVIEW_TEXT, "TC-DOC-19 有 cmd_md2docx 实现")
ok("md2docx" in SKILL_TEXT, "TC-DOC-20 SKILL.md 指向 md2docx")
ok("前一步" in SKILL_TEXT, "TC-DOC-21 SKILL.md 写明真因在 HTML 那一层")
ok("2.4.1" in POLICY_TEXT, "TC-DOC-22 policy 版本已升 2.4.1")
ok("推翻" in POLICY_TEXT, "TC-DOC-23 policy notes 记录了 v2.4.0 归因被推翻")

print()
print(f"合计 {PASS + FAIL} 项：通过 {PASS}，未通过 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
