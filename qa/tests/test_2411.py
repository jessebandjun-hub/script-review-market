# -*- coding: utf-8 -*-
"""v2.4.11 回归：报告落盘自动出 Word（.md / .html / .docx 三件套）。

背景：2026-11-25 Yuan 反馈「有时候不能生成 docx，有时候弄半天」。截图里 AI
自己那段诊断（&gt; 没解码、<blockquote> 回填、source_blocks 门禁）走的是
「模型重写 HTML → 编辑器引擎转 docx」路径，跟本包 md2docx 无关；但本包原来
只在用户点名要 Word 时才转，没点名就只有 .md/.html——同一份报告「有时有 Word
有时没有」的随机性就来自这里。本版让 audit 落盘时自动生成同名 .docx，去掉
这个随机性；并在 strip_md 里解码 HTML 实体，防正文里的 &gt; 原样进 Word。

全程离线，不碰云端、不花钱、不推群。
"""
import importlib.util
import os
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


def load_md2docx():
    p = SRC / "scripts" / "md2docx.py"
    spec = importlib.util.spec_from_file_location("_t_md2docx_2411", p)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


REVIEW_TEXT = "\n".join(
    p.read_text(encoding="utf-8")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)
SKILL_TEXT = (SRC / "SKILL.md").read_text(encoding="utf-8")

print("== TC-DOCX-A 自动出 Word 入口 ==")
ok(hasattr(R, "write_report_docx"), "TC-DOCX-A1 review.py 暴露 write_report_docx()")
ok(REVIEW_TEXT.count("write_report_docx(") >= 3,
   "TC-DOCX-A2 audit 主流程与 run 遗留流程都调用（含定义共 ≥3 处）",
   f"实际 {REVIEW_TEXT.count('write_report_docx(')} 处")

print("== TC-DOCX-B 生成与内容完整 ==")
MD = """# 审核报告

## 最终结论

直接通过。综合得分 96。

## 问题清单

- 第一处问题，建议修改。
- 第二处问题，仅提示。

> 原文引用一句话，用来核对引用块是否保留。
"""
try:
    from docx import Document as _Doc
    HAS_DOCX = True
except Exception:
    _Doc = None
    HAS_DOCX = False

ok(HAS_DOCX, "TC-DOCX-B0 本机有 python-docx（否则以下生成用例跳过）")

if HAS_DOCX:
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        md = tmp / "样例报告.md"
        md.write_text(MD, encoding="utf-8")
        out = R.write_report_docx(md)
        ok(out is not None, "TC-DOCX-B1 write_report_docx 返回路径", repr(out))
        ok(out is not None and out.is_file() and out.suffix == ".docx",
           "TC-DOCX-B2 生成同名 .docx", repr(out))

        if out and out.is_file():
            doc = _Doc(str(out))
            paras = [p.text for p in doc.paragraphs]
            body = "\n".join(paras)
            ok("直接通过" in body, "TC-DOCX-B3 结论段写进 Word")
            ok("综合得分 96" in body, "TC-DOCX-B4 得分段写进 Word")
            ok(any("第一处问题" in x for x in paras), "TC-DOCX-B5 列表段写进 Word")
            ok(any("原文引用一句话" in x for x in paras), "TC-DOCX-B6 引用段写进 Word")

        # HTML 实体解码：正文里的 &gt; 不该原样出现在 Word 里
        ent = tmp / "实体.md"
        ent.write_text("# 报告\n\n&gt; 这里的引用标记应当被解码成大于号。\n\n普通 &amp; 连接。\n",
                       encoding="utf-8")
        out2 = R.write_report_docx(ent)
        if out2 and out2.is_file():
            t2 = "\n".join(p.text for p in _Doc(str(out2)).paragraphs)
            ok("&gt;" not in t2, "TC-DOCX-B7 &gt; 不再原样进 Word", repr(t2[:120]))
            ok(">" in t2, "TC-DOCX-B8 解码成 >", repr(t2[:120]))
            ok("&amp;" not in t2 and "&" in t2, "TC-DOCX-B9 &amp; 解码成 &", repr(t2[:120]))
        else:
            ok(False, "TC-DOCX-B7 实体样本生成失败")

print("== TC-DOCX-C 字数核对与失败兜底 ==")
M = load_md2docx()
ok(hasattr(M, "html"), "TC-DOCX-C1 md2docx 已引入 html 模块用于实体解码")
with tempfile.TemporaryDirectory() as td:
    md = Path(td) / "核对.md"
    md.write_text(MD, encoding="utf-8")
    out = Path(td) / "核对.docx"
    r = M.md_to_docx(md, out)
    ok(r["ok"] is True, "TC-DOCX-C2 正常报告字数核对通过", str(r))

ok("try:" in REVIEW_TEXT and "except Exception" in REVIEW_TEXT,
   "TC-DOCX-C3 生成函数有异常兜底（不打断审核主流程）")
ok(R.write_report_docx(SRC / "不存在.md") is None,
   "TC-DOCX-C4 源不存在时返回 None 不抛")

print("== TC-DOCX-D SKILL.md 口径 ==")
ok("write_report_docx" in SKILL_TEXT or "自动" in SKILL_TEXT and "docx" in SKILL_TEXT,
   "TC-DOCX-D1 SKILL.md 写明报告自动出 docx")
ok("用 docx 技能把" not in SKILL_TEXT,
   "TC-DOCX-D2 已去掉「用 docx 技能转」的错误指引")
ok("三件套" in SKILL_TEXT or ("三份" in SKILL_TEXT and "docx" in SKILL_TEXT),
   "TC-DOCX-D3 外发章节说明 md/html/docx 三件套")

print(f"\n结果：PASS={PASS} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
