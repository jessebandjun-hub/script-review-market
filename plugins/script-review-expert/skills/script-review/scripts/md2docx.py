#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""md2docx —— 把审核报告 .md 直接转成 .docx（不经 HTML、不经编辑器引擎）。

为什么要这个工具（v2.4.1）：
  2026-11-16 有人拿到的 Word 版只剩标题和开头 5 行表头，正文整段没有。
  事后实测：把同一份 2,910 字报告喂给常规的 HTML→Word 转换链，转出来 2,696 字、
  完整到末尾——转换链本身不丢字。丢在**前一步**：那份 HTML 生成时就只写到表头
  就停了，转换器忠实地转了一份半截 HTML，所以连丢段检查都检不出来。
  结论：凡"先让模型重写一份 HTML、再转 Word"的路径，都多了一个会丢内容的环节。

  本工具去掉这个环节：直接读 .md，逐段写成 docx 段落，一个字都不经过模型重写。

用法：
  python3 review.py md2docx --file 报告.md                 # 输出同名 .docx
  python3 review.py md2docx --file 报告.md -o 出.docx
  python3 review.py md2docx --file 报告.md --check-only    # 只核字数不生成

退出码：
  0 成功（字数核对通过）
  2 生成后字数对不上（丢内容，不要外发）
  3 环境缺 python-docx
"""

from __future__ import annotations

import argparse
import html
import re
import sys
from pathlib import Path

try:
    from docx import Document
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.oxml.ns import qn
    from docx.shared import Cm, Pt, RGBColor
except Exception:                                   # pragma: no cover
    Document = None


CJK_FONT = "宋体"
HEAD_FONT = "黑体"
BODY_PT = 10.5          # 五号
LINE_SPACING = 1.5
MIN_RATIO = 0.95        # 生成字数 / 源正文字数，低于这个判丢内容


def plain_len(text: str) -> int:
    """正文字数：去掉所有空白后的字符数（与报告里的字数口径一致）。"""
    return len(re.sub(r"\s+", "", text))


def visible_text(md_text: str) -> str:
    """只留「本该出现在纸面上的字」。

    核对分母必须是这个，不能直接数原文——原文里还有 `#`、`|`、`- `、表格对齐行
    `| --- |` 这些排版符号。短样本里符号占比高，会把正常转换算成丢内容
    （实测：含表格的短样本按含标记的字数算只有 86.6%，按可见文字算是 100%）。
    """
    out = []
    for raw in md_text.splitlines():
        s = raw.strip()
        if not s:
            continue
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            continue
        if re.fullmatch(r"\|[\s:|-]+\|?", s):        # 表格对齐行
            continue
        s = re.sub(r"^#{1,6}\s+", "", s)
        s = re.sub(r"^>\s*", "", s)
        s = re.sub(r"^[-*+]\s+", "", s)
        s = re.sub(r"^\d+[.)]\s+", "", s)
        if s.startswith("|"):
            s = s.strip("|").replace("|", " ")
        out.append(strip_md(s))
    return "\n".join(out)


def strip_md(text: str) -> str:
    """去掉 markdown 标记，保留可读文本（用于字数核对与普通段落）。"""
    t = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", text)
    t = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", t)
    t = re.sub(r"[*_`]{1,3}([^*_`]+)[*_`]{1,3}", r"\1", t)
    t = re.sub(r"<br\s*/?>", " ", t, flags=re.I)
    t = re.sub(r"</?[A-Za-z][^>]*>", "", t)
    # 模型偶尔把 > / & 写成 HTML 实体（从网页或编辑器转手时常见）。若原样带进
    # Word，正文里会出现字面量 &gt;，下游「以 > 开头的引用」特征串就匹配不上。
    # 放在最后解码：visible_text（核对分母）与 convert（写入）都过 strip_md，
    # 两边同步，不影响字数比例。
    t = html.unescape(t)
    return t.strip()


def _split_inline(text: str):
    """把一段文本拆成 [(片段, 是否加粗)]，只处理 **粗体**。"""
    out = []
    for i, seg in enumerate(re.split(r"(\*\*[^*]+\*\*)", text)):
        if not seg:
            continue
        if seg.startswith("**") and seg.endswith("**") and len(seg) > 4:
            out.append((seg[2:-2], True))
        else:
            out.append((seg, False))
    return out or [("", False)]


def _set_font(run, name: str, size_pt: float):
    run.font.name = name
    run.font.size = Pt(size_pt)
    rpr = run._element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = rpr.makeelement(qn("w:rFonts"), {})
        rpr.append(rfonts)
    rfonts.set(qn("w:eastAsia"), name)
    rfonts.set(qn("w:ascii"), name)
    rfonts.set(qn("w:hAnsi"), name)


class Md2Docx:
    def __init__(self):
        self.doc = Document()
        sec = self.doc.sections[0]
        sec.page_width, sec.page_height = Cm(21.0), Cm(29.7)
        for attr in ("left_margin", "right_margin"):
            setattr(sec, attr, Cm(2.4))
        sec.top_margin = sec.bottom_margin = Cm(2.2)
        normal = self.doc.styles["Normal"]
        normal.font.name = CJK_FONT
        normal.font.size = Pt(BODY_PT)
        normal.element.rPr.rFonts.set(qn("w:eastAsia"), CJK_FONT)
        self.text_buf = []          # 所有写进文档的可见文字，用于字数核对

    # ---------- 写入基元 ----------
    def _para(self, text: str, *, bold=False, size=BODY_PT, font=CJK_FONT,
              indent=0.0, space_after=4, space_before=0, align=None):
        p = self.doc.add_paragraph()
        pf = p.paragraph_format
        pf.line_spacing = LINE_SPACING
        pf.space_after = Pt(space_after)
        pf.space_before = Pt(space_before)
        if indent:
            pf.left_indent = Cm(indent)
        if align is not None:
            p.alignment = align
        for seg, seg_bold in _split_inline(text):
            if not seg:
                continue
            r = p.add_run(seg)
            _set_font(r, font, size)
            r.bold = bold or seg_bold
            self.text_buf.append(seg)
        if not p.runs:
            r = p.add_run("")
            _set_font(r, font, size)
        return p

    def _heading(self, text: str, level: int):
        sizes = {1: 16, 2: 13.5, 3: 12, 4: 11}
        p = self._para(text, bold=True, size=sizes.get(level, 11), font=HEAD_FONT,
                       space_before=10 if level <= 2 else 8, space_after=6)
        try:
            p.style = self.doc.styles[f"Heading {min(level, 4)}"]
        except KeyError:
            pass
        return p

    def _hr(self):
        p = self.doc.add_paragraph()
        pf = p.paragraph_format
        pf.space_before = Pt(6)
        pf.space_after = Pt(6)
        pPr = p._p.get_or_add_pPr()
        pbdr = pPr.makeelement(qn("w:pBdr"), {})
        bottom = pbdr.makeelement(qn("w:bottom"), {})
        bottom.set(qn("w:val"), "single")
        bottom.set(qn("w:sz"), "6")
        bottom.set(qn("w:color"), "BFBFBF")
        pbdr.append(bottom)
        pPr.append(pbdr)

    def _table(self, rows):
        cols = max(len(r) for r in rows)
        t = self.doc.add_table(rows=0, cols=cols)
        try:
            t.style = "Table Grid"
        except KeyError:
            pass
        for i, row in enumerate(rows):
            cells = t.add_row().cells
            for j in range(cols):
                cell = cells[j]
                cell.text = ""
                p = cell.paragraphs[0]
                p.paragraph_format.space_after = Pt(2)
                txt = strip_md(row[j]) if j < len(row) else ""
                for seg, seg_bold in _split_inline(txt):
                    if not seg:
                        continue
                    r = p.add_run(seg)
                    _set_font(r, CJK_FONT, BODY_PT - 0.5)
                    r.bold = bool(i == 0 or seg_bold)
                    self.text_buf.append(seg)

    # ---------- 主解析 ----------
    def convert(self, md_text: str) -> int:
        lines = md_text.splitlines()
        i = 0
        while i < len(lines):
            raw = lines[i].rstrip()
            s = raw.strip()
            if not s:
                i += 1
                continue

            # 表格
            if s.startswith("|") and s.count("|") >= 2:
                rows, j = [], i
                while j < len(lines):
                    cur = lines[j].strip()
                    if not (cur.startswith("|") and cur.count("|") >= 2):
                        break
                    if re.fullmatch(r"\|[\s:|-]+\|?", cur):
                        j += 1
                        continue
                    cells = [c.strip() for c in cur.strip("|").split("|")]
                    rows.append(cells)
                    j += 1
                if rows:
                    self._table(rows)
                i = j
                continue

            # 分隔线
            if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
                self._hr()
                i += 1
                continue

            # 标题
            m = re.match(r"^(#{1,6})\s+(.*)$", s)
            if m:
                self._heading(strip_md(m.group(2)), len(m.group(1)))
                i += 1
                continue

            # 引用
            if s.startswith(">"):
                body = s.lstrip(">").strip()
                if body:
                    self._para(strip_md(body), indent=0.6, size=BODY_PT - 0.5)
                i += 1
                continue

            # 无序列表
            m = re.match(r"^[-*+]\s+(.*)$", s)
            if m:
                self._para("· " + strip_md(m.group(1)), indent=0.5)
                i += 1
                continue

            # 有序列表
            m = re.match(r"^(\d+)[.)]\s+(.*)$", s)
            if m:
                self._para(f"{m.group(1)}. " + strip_md(m.group(2)), indent=0.5)
                i += 1
                continue

            self._para(strip_md(s))
            i += 1
        return len(self.text_buf)

    def save(self, path: Path):
        self.doc.save(str(path))


def md_to_docx(md_path: Path, out_path: Path) -> dict:
    md_text = md_path.read_text(encoding="utf-8", errors="replace")
    src_len = plain_len(visible_text(md_text))
    conv = Md2Docx()
    conv.convert(md_text)
    docx_len = plain_len("".join(conv.text_buf))
    conv.save(out_path)
    ratio = (docx_len / src_len) if src_len else 0.0
    return {
        "src_chars": src_len,
        "docx_chars": docx_len,
        "ratio": round(ratio, 4),
        "ok": ratio >= MIN_RATIO,
        "path": str(out_path),
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="把审核报告 .md 直接转成 .docx")
    ap.add_argument("--file", required=True, help="源报告 .md")
    ap.add_argument("-o", "--output", default="", help="输出 .docx（默认同名）")
    ap.add_argument("--check-only", action="store_true", help="只核字数，不生成文件")
    a = ap.parse_args(argv)

    if Document is None:
        print("[md2docx] 缺少 python-docx：请先执行 pip install python-docx", file=sys.stderr)
        return 3

    src = Path(a.file).expanduser()
    if not src.is_file():
        print(f"[md2docx] 找不到文件：{src}", file=sys.stderr)
        return 2

    out = Path(a.output).expanduser() if a.output else src.with_suffix(".docx")
    if a.check_only:
        md_text = src.read_text(encoding="utf-8", errors="replace")
        conv = Md2Docx()
        conv.convert(md_text)
        n_src = plain_len(visible_text(md_text))
        n_doc = plain_len("".join(conv.text_buf))
        ratio = n_doc / n_src if n_src else 0
        print(f"源报告 {n_src} 字 / 可写入 {n_doc} 字 = {ratio*100:.1f}%"
              f"{'（通过）' if ratio >= MIN_RATIO else '（不足，别外发）'}")
        return 0 if ratio >= MIN_RATIO else 2

    try:
        r = md_to_docx(src, out)
    except Exception as e:                                   # pragma: no cover
        print(f"[md2docx] 生成失败：{type(e).__name__}: {e}", file=sys.stderr)
        return 2

    print(f"[md2docx] 已生成 {r['path']}")
    print(f"[md2docx] 字数核对：源报告 {r['src_chars']} 字 / Word {r['docx_chars']} 字 "
          f"= {r['ratio']*100:.1f}%")
    if not r["ok"]:
        print("[md2docx] 低于 95%，判为内容不全，**不要外发**；改用同名 .html", file=sys.stderr)
        return 2
    print("[md2docx] 通过")
    return 0


if __name__ == "__main__":
    sys.exit(main())
