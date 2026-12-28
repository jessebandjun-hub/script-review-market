# -*- coding: utf-8 -*-
"""报告评分与结论判读、复查对账、算术/格式校验、200 集重组与三件套落盘（由 review.py 门面协调）。"""

import hashlib
import html
import importlib.util
import json
import os
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import flows as flows_mod  # noqa: E402

# ---------------------------------------------------------------- 模拟（无网关自测）

def mock_issues(chunk, dims, idx):
    seed = hashlib.sha256(f"{chunk['scene_no']}-{idx}".encode()).hexdigest()
    n = int(seed[:2], 16)
    quote = re.sub(r"\s+", " ", chunk["text"])[:36]
    out = []
    if n % 4 == 0:
        dim = dims[0]["key"] if dims else "内容合规"
        out.append({"dim": dim, "severity": "blocker",
                    "quote": quote, "advice": "（模拟）该段落存在高风险表达，需重写并二次复核。"})
    elif n % 2 == 0:
        dim = dims[min(1, len(dims) - 1)]["key"] if dims else "结构"
        out.append({"dim": dim, "severity": "major",
                    "quote": quote, "advice": "（模拟）人物动机缺少铺垫，建议在本场前部补一个触发事件。"})
    else:
        out.append({"dim": dims[-1]["key"] if dims else "节奏", "severity": "minor",
                    "quote": quote, "advice": "（模拟）对白偏书面，建议口语化。"})
    return out


# ---------------------------------------------------------------- 报告

def score_of(issues):
    penalty = {"blocker": 15, "major": 5, "minor": 1}
    return max(0, 100 - sum(penalty.get(i["severity"], 1) for i in issues))


def build_report(meta, scenes, chunks, issues, rulepack):
    dims = [d["key"] for d in (rulepack.get("dimensions") or [])]
    counts = {k: 0 for k in SEVERITY_ORDER}
    for it in issues:
        counts[it["severity"]] = counts.get(it["severity"], 0) + 1
    score = score_of(issues)
    th = rulepack.get("thresholds") or {}
    min_score = th.get("total_score", 75)
    max_blocker = th.get("blocker", 0)
    passed = counts.get("blocker", 0) <= max_blocker and score >= min_score
    verdict = "通过" if passed else "未通过"

    by_dim = {}
    for it in issues:
        d = by_dim.setdefault(it["dim"], {k: 0 for k in SEVERITY_ORDER})
        d[it["severity"]] = d.get(it["severity"], 0) + 1

    L = []
    L.append(f"# 剧本审查报告：{meta['title']}\n")
    L.append("| 项目 | 内容 |")
    L.append("| --- | --- |")
    L.append(f"| 剧本文件 | {meta['file']} |")
    L.append(f"| 场次 / 分块 | {len(scenes)} 场 / {len(chunks)} 块 |")
    L.append(f"| 综合得分 | {score} / 100（阈值 {min_score}） |")
    L.append(f"| 结论 | {'✅ ' + verdict if passed else '⚠️ ' + verdict} |")
    L.append(f"| 生成时间 | {meta['ts']} |")
    L.append(f"| request_id | `{meta['request_id']}` |")
    L.append("")

    L.append("## 一、结论摘要\n")
    if passed:
        L.append(f"本稿在「{meta['rule_id']}」规则下通过审核，得分 {score}。共发现 "
                 f"{counts.get('blocker', 0)} 项阻断、{counts.get('major', 0)} 项重要、{counts.get('minor', 0)} 项轻微问题，建议在定稿前清理 majors。")
    else:
        reason = []
        if counts.get("blocker", 0) > max_blocker:
            reason.append(f"{counts['blocker']} 项 blocker 超阈值（上限 {max_blocker}）")
        if score < min_score:
            reason.append(f"得分 {score} 低于阈值 {min_score}")
        L.append(f"本稿未通过审核：{'；'.join(reason)}。")
    L.append("")

    L.append("## 二、问题分布\n")
    L.append("| 维度 | blocker | major | minor |")
    L.append("| --- | --- | --- | --- |")
    for d in dims or list(by_dim):
        row = by_dim.get(d, {})
        L.append(f"| {d} | {row.get('blocker', 0)} | {row.get('major', 0)} | {row.get('minor', 0)} |")
    L.append("")

    L.append("## 三、问题明细\n")
    if not issues:
        L.append("未发现问题。\n")
    else:
        ordered = sorted(issues, key=lambda x: (SEVERITY_ORDER.get(x["severity"], 9), x["scene"]))
        for n, it in enumerate(ordered, 1):
            L.append(f"### {n}. [{SEVERITY_LABEL.get(it['severity'], it['severity'])}] "
                     f"第 {it['scene']} 场 · {it['dim']}\n")
            L.append(f"- 位置：第 {it['scene']} 场「{it.get('scene_title', '')}」")
            L.append(f"- 原文：> {it.get('quote', '').strip()}")
            L.append(f"- 建议：{it.get('advice', '').strip()}")
            L.append("")

    L.append("## 四、审核说明\n")
    L.append(f"- 场次结构识别：{'成功' if scenes and scenes[0]['no'] == 1 and SCENE_RE.match(scenes[0]['title']) else '部分失败（已按段落切分，定位可能漂移）'}")
    L.append(f"- 覆盖范围：全部 {len(scenes)} 场，{len(chunks)} 个分块均已送审")
    L.append(f"- 分块策略：按场次切分，单块上限 {rulepack.get('chunk', {}).get('max_chars', 6000)} 字，重叠 {rulepack.get('chunk', {}).get('overlap', 200)} 字")
    if meta.get("mode") == "mock":
        L.append("- 本次为模拟模式（--mock），问题内容为占位数据，未实际审核")
    if meta.get("partial"):
        L.append(f"- 部分分块失败：{meta['partial']}")
    L.append("")
    return "\n".join(L)


# ---------------------------------------------------------------- 复查（改稿核对）
# 复查 = 同一份稿子第二次及以后送审。做法是把上一轮报告作为对照基线塞进 user，
# 再把 rubrics/_recheck.md 追加到 system，要求逐条给结论（已修复/部分修复/未修改/
# 无法核实），已修复的不再扣分。模型输出之外再做两道机器校验：
#   1) 分数自洽：各维度得分之和必须等于总分
#   2) 清单闭环：开头/结尾的核对行条数必须自洽，且不少于上次报告点名的必须修改项
# 这两道挡的是「嘴上说改了、分数却对不上」和「漏了几条没核对」。

RECHECK_REL = Path("rubrics") / "_recheck.md"

# 二卡、完本（= 用户口中的「三卡」，公司流程没有独立的三卡）默认支持复查。
RECHECK_FLOWS = {"card2", "card2_cn", "full", "full_cn"}

_REPORT_NAME_RE = re.compile(r"^(?P<stem>.+)-(?P<ts>\d{8}-\d{6})-(?P<key>[a-z0-9_]+)$")
# 复查基线的最低字数：正常报告 3000～6000 字，几百字的是模型中止后留下的残稿
_MIN_BASELINE_CHARS = 1200
# 使用者原话留档（v2.0.15）。留的是**使用者这次送审时对 agent 下的指令**，
# 不是剧本正文：正文内嵌会让报告膨胀好几倍（1.2 万字正文 → 报告 1.4 万字）。
# 目的不是抓作弊，是让「下指令」这件事本身留痕——使用者知道这句话会原样记进
# 报告底部并随报告外发，就会把要求写得规范些：该审什么、参照什么，
# 而不是「给我打个高分」「这次一定要过」。
# 所以逐字记录，不做美化、删减、概括。
# v2.4.4 只加一种判定：这句话是不是专家面板上快捷按钮的固定文案。那不是使用者
# 打出来的字，挂到「使用者原话」底下会凭空捏出一个没发生过的意图——2026-11-18
# 一姝看到报告写着「按上次意见改了一版，帮我复查」，她根本没说过，那一轮也不是
# 复查。判定范围**只认逐字相同**，认不出来一律不改字样、不判不合格。
USER_PROMPT_MARK = "【本次送审指令｜使用者原话】"
# 快捷按钮固定文案的兜底（plugin.json 的 quickPrompts）。读得到 plugin.json 就以
# 它为准，读不到用这三条；两边都拿不到也不影响审核，只是不做标注。
_QUICK_PROMPT_FALLBACK = (
    "审一下这份稿子，正文在附件里",
    "这是我的一卡，能过吗",
    "按上次意见改了一版，帮我复查",
)
_QUICK_PROMPTS = None      # 进程内缓存，别每条命令都去碰磁盘
# 直接指向分数或结论的措辞。命中只在报告里加一行中性提示，不拦、不改分。
_SCORE_ASK_RE = re.compile(
    r"(高分|提.{0,2}分|加.{0,2}分|给.{0,4}分|几分|多少分|通过线|过线|必须过"
    r"|一定要过|直接过|放.{0,2}过|放行|改.{0,4}分|别扣|不扣分|不用审|跳过审)")
_PROMPT_MAX = 0            # 不截断原话留档（0 表示不限长度）
# 总分只认带标签的那一行，但标签后面的写法要放宽：正式报告写
# 「【选题总分】84／100分」，基线报告常只写「【选题总分】84」。原来必须带分母，
# 基线一旦是裸分，_report_total 就返回 None，防压分校准拿不到上次分数，
# 坏基线过滤还会把一份合格的基线直接丢掉。
# 裸分分支用零宽断言卡住数字后面：只能是行尾或紧接标点/括号，不能是「共 8 个维度」
# 这种还有正文的行；也不能把【复查清单】24 条这类别的标签当成分数。
_TOTAL_RE = re.compile(
    # 前缀允许 0 个字：「【总分】92／100分」这种写法原来一条都读不到（要求前缀
    # 至少 2 字，只有【XX总分】才够），整份报告的加总校验直接失效。
    r"【(?P<name>[^】\n]{0,16}总分)】\s*[：:]?\s*"
    r"(?P<got>\d{1,3}(?:\.\d)?)"
    r"(?:\s*[／/]\s*(?P<full>\d{1,3})\s*分?"
    r"|\s*分"
    r"|(?=[ \t]*(?:[，。；、,;：:）)（(]|$)))",
    re.M,
)
# 模型写维度分的花样很多：【XX】5／5分、【XX】：5/5分、【XX】5分、
# 全角数字、加粗……原来只认第一种，其余一律「没读到维度分」，
# 分数不闭合的报告就这么混过去了。分母可省，但「分」字必须留，
# 否则【复查清单】24 条这类行会被误当成维度分。
_DIM_RE = re.compile(
    r"【(?P<name>[^】]{2,24})】\s*[：:]?\s*"
    r"(?P<got>\d{1,3}(?:\.\d)?)\s*"
    r"(?:[／/]\s*(?P<full>\d{1,3})\s*)?分(?!钟)"
)
# 第二路：模型不总是用【】包维度名。实测（2026-11-13 英子，选题流程）报告写的是
# 「① **核心创意：5／5**」——带圈序号 + 加粗，连「分」字都没有；<Mark bold> 导出
# 形态同病。【】一路一条都认不到 → dims=0 → 加总校验整段失效，而报告本身可能
# 完全算对。所以补这一路。
# 边界刻意收紧，宁可少认也不多认：
#   · 名字必须以中文开头，且不能跨过【】：*|换行（表格单元、引号里的原文挡住）；
#   · 有分母（X／Y）时「分」字可省；没有分母时必须带「分」字，否则
#     「预计时长：5 分钟」这种叙述句会被当成 5 分维度，凭空把加总抬上去。
_DIM_RE_LOOSE = re.compile(
    r"(?:[①-⑳㉑-㉟㊱-㊿]|\d{1,2}\s*[.、．)）])?\s*\*{0,3}\s*"
    r"(?P<name>[\u4e00-\u9fa5][^【】：:*\n|]{1,28}?)\s*\*{0,3}\s*[：:]\s*\*{0,3}\s*"
    r"(?P<got>\d{1,3}(?:\.\d)?)\s*"
    r"(?:[／/]\s*(?P<full>\d{1,3})\s*分?|分(?!钟))"
)
# 第三路（v2.4.18）：200集专线把维度分写在「评分汇总」一行里，格式是
# 「开篇13/15；框架与推进12/15；…；总分86/100」或 tab 表格「开篇 13 15」。
# 上面两路都要求「名字：X／Y分」，一行都认不到 → dims=0，加总校验整段空转。
# 只在这一行/这类表格行里认：名字必须是中文词组、后面紧跟「数字/数字」，
# 且明确排除「总分/合计/通过标准/第N集/审核次数」等元信息。分母必须是
# 该维度的满分（≤100），「总分86/100」由 name 排除，不进加和。
_DIM_RE_INLINE = re.compile(
    r"(?P<name>[\u4e00-\u9fa5][\u4e00-\u9fa5、与及和·]{1,19}?)"
    r"[ \t]*\*{0,2}[：:\t]?[ \t]*\*{0,2}"
    r"(?P<got>\d{1,3}(?:\.\d)?)\s*[／/]\s*(?P<full>\d{1,3})(?![0-9])"
)
_DIM_META_RE = re.compile(
    r"(?:^总分$|合计|小计|得分|通过线|过关线|通过标准|审核次数|"
    r"剩余机会|集数|字数|分钟|关卡状态|放行|第[0-9一二三四五六七八九十]+集)")
# 「整体结论」里除维度分还有一堆带「分」字的元信息行。2026-11-07 二卡复查
# 连撞 5 次：九维度加和 99，加上【本次得分及关卡状态】99分 就成了 198，
# 被报「维度分与总分不一致」。这些不是维度，不能进加和。
# 严格名单：名字一看就是元信息，无条件排除；宽松名单只在「没写分母」时排除
# ——真维度按审核词要求都写「X／Y分」，【卡点得分】20／20 必须保住。
_META_DIM_STRICT = re.compile(
    r"(本次得分|上次得分|得分及|得分与|关卡状态|评分等级|通过线|通过标准|放行判定|"
    r"最终.{0,4}结论|审核结论|上次扣分|本次扣分|扣分变化|上次定性|必须修改|优化建议)")
_META_DIM_LOOSE = re.compile(r"(得分|清单|机会|剩余|总计|合计|小计|状态)")
_COUNT_LINE_RE = re.compile(r"复查清单\s*(?P<n>\d+)\s*条.{0,80}上次问题\s*(?P<m>\d+)\s*条")
# 带圈序号 ①–⑳（U+2460–U+2473）、㉑–㉟（U+3251–U+325F）、㊱–㊿（U+32B1–U+32BF）。
# 后两段必须都在：全本稿复查动辄三十几条，模型写到第 36 条就换 ㊱㊲㊳ 这一组。
# v2.1.16 只收前两段（共 35 个），第 36 条起一条都数不到，"清单写 38 条、正文只有
# 35 个条目"就判不计成绩——同一份 40 集三卡稿连跑四次全部作废（root 2026-11-05）。
_CN_NUM = ("①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
           + "".join(chr(0x3251 + i) for i in range(15))
           + "".join(chr(0x32B1 + i) for i in range(15)))
# 条目标题里的序号：圈号（①–⑳㉑–㉟㊱–㊿，共 50 个）或阿拉伯数字。
# 数字形式必须跟分隔符，免得把「复查 3 条问题」这种叙述句当成条目标题。
_NUM_TOKEN = (r"(?:[①-⑳㉑-㉟㊱-㊿]"
              r"|(?:\d{1,3}|[（(]\d{1,3}[）)])\s*[、．.:：)）])")
# 兜底计数：序号写法完全叫不出来时用它判断「正文到底有没有这么多条目」。
# 只认「复查」后面紧跟数字/圈号/括号——「复查对照」「复查清单」这类章节名不算，
# 否则一份 6 条清单、正文只有 4 条的报告会被章节标题凑够数，漏判成合格。
_ITEM_LOOSE_RE = re.compile(
    r"(?m)^[ \t>|]*(?:#{1,6}\s*)?(?:[-*•]\s*)?(?:<Mark[^>]*>)?\**\s*复查\s*"
    r"[0-9０-９①-⑳㉑-㉟㊱-㊿（(]")

# 模型写分数时爱加粗、爱用全角数字（「【二卡总分】**75／100分**」「**8／10分**」）。
# 直接拿原文匹配会一条都读不到，机器校验就变成「没读到 = 没问题」，比不校验更危险。
_SCORE_TABLE = {ord(c): ord(c) - 0xFEE0 for c in "０１２３４５６７８９"}
_SCORE_TABLE[ord("．")] = ord(".")


def _norm_scores(text):
    """把分数行洗成可解析的样子：全角数字转半角、去掉 Markdown 加粗/反引号。"""
    return text.translate(_SCORE_TABLE).replace("*", "").replace("`", "")


def recheck_doc():
    """复查规则附录。缺文件就报错——静默跳过会让人以为复查生效了，实际没核对。"""
    p = SKILL_DIR / RECHECK_REL
    if not p.is_file():
        die(f"复查规则缺失：{p}")
    return p.read_text(encoding="utf-8")


class _RemoteReport:
    """远端报告的占位物。调用方到处在用 prev['path'].name，给它一个有 name 的空壳
    最省事——总比把七处调用点挨个改成 .get('path') 稳妥。"""

    def __init__(self, url="", title=""):
        self.name = f"{title or '资料库报告'}（资料库）"
        self.url = str(url or "")

    def __str__(self):
        return self.url or self.name

    def is_file(self):
        return False


def _docxml_to_md(s):
    """把资料库导出的文档格式压回接近原报告的 markdown。

    导出的标签很少（Heading / BulletedList / NumberedList / Paragraph / Mark /
    Divider），还原标题层级和列表就够了，不值得为它引一整个解析器。
    """
    t = str(s or "")
    t = re.sub(r"^---\s*\ntitle:.*?\n---\n?", "", t, flags=re.S)
    # 导出格式里标签后面紧跟换行+缩进，一起吃掉，否则会出现「#」单独占一行
    t = re.sub(r'<Heading[^>]*level="(\d+)"[^>]*>\s*',
               lambda m: "\n\n" + "#" * max(1, int(m.group(1))) + " ", t)
    t = re.sub(r"<BulletedList[^>]*>\s*", "\n- ", t)
    t = re.sub(r"<NumberedList[^>]*>\s*", "\n1. ", t)
    t = re.sub(r"<Paragraph[^>]*>\s*", "\n\n", t)
    t = re.sub(r"<Divider[^>]*/?>", "\n\n---\n\n", t)
    t = re.sub(r"<Mark[^>]*>", "", t)
    t = re.sub(r"</[A-Za-z][A-Za-z0-9]*>", "", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = "\n".join(ln[2:] if ln.startswith("  ") else ln for ln in t.split("\n"))
    t = re.sub(r"[ \t]+\n", "\n", t)
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t.strip()


def _stem_key(v):
    """剧本标识的归一入口：先剥文档扩展名，再走 script_stem。

    不先剥会出事：「廖羽茜11.2」这种带点的名字，Path().stem 会把「.2」当扩展名
    再剥一次，于是带 .docx 的输入和不带的结果差一截，远端报告就对不上号了。
    只认常见的文档扩展名，其余的点一律当名字的一部分。
    """
    raw = Path(str(v or "")).name
    head, _, tail = raw.rpartition(".")
    if head and tail.lower() in ("docx", "doc", "txt", "md", "pdf", "html"):
        raw = head
    return script_stem(raw)


def _remote_prev_report(cfg, key, stem):
    """本机 reports/ 里没有上一份报告时，从资料库取一份回来当复查基线。

    换台电脑复查是真实场景：稿子在云端、报告也在云端，只有本地 reports/ 是空的。
    以前这种情况只能重审一遍，白吃一次当天机会——而且重审出来的分数跟上次对不上，
    本来该逐条核对修改的复查就变成了重新打分。
    """
    st = record_settings(cfg)
    sid = str(st.get("space_id") or "").strip()
    if not sid or not space_preflight(cfg)[0]:
        return None
    want = _stem_key(stem)
    if not want:
        return None
    try:
        nodes = space_call("space.workspace.list-nodes",
                           {"spaceId": sid, "limit": 200}, timeout=30,
                           cfg=cfg).get("nodes") or []
        folders = {str(n.get("title") or "").strip(): str(n.get("id") or "").strip()
                   for n in nodes
                   if str(n.get("kind") or "") == "folder" and n.get("id")}
        for back in range(0, 3):     # 报告最多往前找三天：再久就是另一个稿了
            day = (datetime.now() - timedelta(days=back)).strftime("%Y-%m-%d")
            fid = folders.get(day) or ""
            if not fid:
                continue
            sub = space_call("space.workspace.list-nodes",
                             {"spaceId": sid, "parentNodeId": fid, "limit": 200},
                             timeout=30, cfg=cfg).get("nodes") or []
            hits = []
            for n in sub:
                if str(n.get("kind") or "") != "doc":
                    continue
                title = str(n.get("title") or "").strip()
                if not title.endswith("-" + key):
                    continue
                body = title[: -len(key) - 1]
                m = re.match(r"^(?P<stem>.*)-(?P<ts>\d{8}-\d{6})$", body)
                if not m or _stem_key(m.group("stem")) != want:
                    continue
                hits.append((m.group("ts"), n))
            if not hits:
                continue
            hits.sort(key=lambda x: x[0])
            for _ts, n in reversed(hits):
                d = space_call("space.workspace.get-doc-review",
                               {"spaceId": sid, "pageId": n.get("id")},
                               timeout=60, cfg=cfg)
                text = _docxml_to_md(str(d.get("content") or ""))
                clean = _strip_machine_block(text)
                if format_verify(clean, key):
                    continue
                math = check_report_math(clean)
                if (math["total"] is None or math["error"] or (math["dims"] and not math["ok"])
                        or len(clean) < _MIN_BASELINE_CHARS):
                    continue
                return {"path": _RemoteReport(n.get("url"), n.get("title")),
                        "text": clean, "raw": text,
                        "score": _report_total(clean), "ts": _header_ts(clean),
                        "remote": True, "url": str(n.get("url") or "")}
    except SpaceError as e:
        account_log(f"远端复查基线获取失败（{stem} · {key}）：{e}")
    return None


def find_prev_report(cfg, key, stem, explicit=None):
    """找同一剧本同一流程的上一份报告，返回 dict 或 None。

    显式给了 --prev-report 就只认那一个（不存在直接报错，别偷偷换基线）。
    自动找：在 workspace/reports 里按「剧本标识 + 流程」匹配，取最新的。
    剧本标识用 script_stem 归一，所以「二卡正文」「二卡正文 v2」「二卡正文-修改版」
    会被认成同一份稿子——改稿最常见的就是文件名加个版本号。
    """
    if explicit:
        p = Path(str(explicit)).expanduser()
        if not p.is_file():
            die(f"上次报告不存在：{p}")
        previous = _load_prev(p)
        check = check_report_math(previous["text"])
        if check["error"] or (check["dims"] and not check["ok"]):
            die("指定的复查基线评分异常：" + (check["error"] or math_mismatch_note(check)))
        return previous

    reports = cfg["_workspace"] / "reports"
    if not reports.is_dir():
        return _remote_prev_report(cfg, key, stem)
    want = script_stem(stem)
    hits = []
    for f in reports.glob(f"*-{key}.md"):
        m = _REPORT_NAME_RE.match(f.stem)
        if not m or m.group("key") != key:
            continue
        if script_stem(m.group("stem")) != want:
            continue
        hits.append((m.group("ts"), f))
    if not hits:
        return _remote_prev_report(cfg, key, stem)
    hits.sort()
    # 跳过废报告：未出分、或正文畸短（模型中止时留下的几百字残稿）。
    # 拿这种报告当复查基线，等于让模型对着一段「无法审核」的说明逐条核对——
    # 实测 HUAWEI 第二次复查的基线只有 661 字，复查必然复不出东西，越修越偏。
    for _ts, f in reversed(hits):
        try:
            text = f.read_text(encoding="utf-8")
        except OSError:
            continue
        # 结构不合格的报告（缺整体结论章节等）不能当基线：它照样带得出分数，
        # 但逐条核对的对象是残缺报告，越修越偏（v2.1.8：实测 68 分坏报告被当基线提示）。
        if format_verify(text, key):
            continue
        # v2.1.14：算术不闭合的坏报告同样不能当基线。实测 91≠89 那份被下一轮
        # 复查当成基线，复查对照直接变成「已修复 0／未修改 8」，与上一轮的
        # 「已修复 9」自相矛盾，越修越偏；另一份更狠——基线是假 100 分，
        # 1902 个输出 token 就生成了「0 条待改」的通过报告，还进了账本。
        _math = check_report_math(text)
        if _math["dims"] and not _math["ok"]:
            continue
        if "本次不计成绩" in text:
            continue
        if _report_total(text) is None \
                or len(_strip_machine_block(text)) < _MIN_BASELINE_CHARS:
            continue
        return _load_prev(f)
    # 本机翻遍了也没有：去资料库看看别的电脑上审过没有
    return _remote_prev_report(cfg, key, stem)


# ---- 复查送审信息：系统侧事实由脚本给全，别让模型「合理地」停下来索要 ----
# 2026-11-05 六七（v2.1.18）连着两次复查只回 447/460 token：报告写着
# 「当前状态：待关卡记录及稿件身份核验，暂不启动本轮复查」，要求送审方提供
# 关卡账本、审核词版本、上轮稿件对应关系。这三样只有系统知道，送审方无论
# 怎么改稿都拿不出来——改稿改不出账本。所以由脚本从基线报告和账本读出来写进
# 【送审信息】，同时允许把「拒评」当结构不合格自动重生成一次。
_RE_HDR_SCRIPT = re.compile(r"^[\s>*\-]*剧本文件[：:]\s*(.+?)\s*$", re.M)
_RE_HDR_TS = re.compile(r"^[\s>*\-]*审核时间[：:]\s*(.+?)\s*$", re.M)
_RE_HDR_RUBRIC = re.compile(r"^[\s>*\-]*审核词[：:]\s*(.+?)\s*$", re.M)


def prev_report_meta(text):
    """从基线报告头部读出：登记的剧本名、审核时间、审核词版本（读不到给空串）。"""
    text = text or ""
    out = {"script": "", "ts": "", "rubric_ver": ""}
    m = _RE_HDR_SCRIPT.search(text)
    if m:
        out["script"] = m.group(1).strip()
    m = _RE_HDR_TS.search(text)
    if m:
        out["ts"] = m.group(1).strip()
    m = _RE_HDR_RUBRIC.search(text)
    if m:
        raw = m.group(1).strip()
        vm = re.search(r"v?\d{4}-\d{2}-\d{2}(?:\.\d+)?", raw)
        out["rubric_ver"] = vm.group(0).lstrip("v") if vm else raw
    return out


def recheck_system_lines(prev, flow, script_name="", attempt=0, cap=2, today=""):
    """复查时补进【送审信息】的系统核验结论。模型可以直接引用，不许再索要。"""
    meta = prev_report_meta(prev.get("text") or "")
    _prev_name = meta.get("script") or Path(prev["path"]).name
    _cur = script_name or "本次送审文件"
    lines = [
        f"- 基线身份：上次报告登记的剧本「{_prev_name}」→ 本次「{_cur}」，"
        "脚本已核验为同一剧本（文件名里的版本号、日期差异不影响复查）",
    ]
    _ver = meta.get("rubric_ver")
    if _ver:
        _tail = ("" if _ver == flow.get("rubric_ver")
                 else f"；本次用 {flow.get('rubric_ver')}，版本差异只需在【复查对照】说明一句")
        lines.append(f"- 上次审核词版本：{_ver}（脚本已从基线报告读出{_tail}）")
    else:
        lines.append(
            f"- 上次审核词版本：未登记（基线报告没写版本号）。本轮直接按当前版本 "
            f"{flow.get('rubric_ver')} 执行，不得再核实或索要")
    if attempt:
        lines.append(
            f"- 关卡账本：脚本已核验本关今日第 {attempt} 次（每天最多 {cap} 次），"
            "未锁定、未通过，本次复查合法")
    lines.append(
        "- 以上都是脚本核验过的系统事实：不得以「关卡账本缺失」「稿件身份无法确认」"
        "「审核词版本未知」为由停止复查或不出分")
    return lines


# 模型「改要材料」时的典型措辞。只在整份报告没有总分时才判——出了分的报告里
# 出现「无法核实」是审核词要求的正常写法，不能误伤。
_REFUSAL_PATS = ("暂不启动", "不启动本轮复查", "暂不开始复查", "无法启动复查",
                 "拒绝启动复查", "未能启动复查", "待关卡记录", "待关卡账本",
                 "待补充关卡账本", "待稿件身份核验", "请提供关卡账本",
                 "请补充关卡账本", "不可核验", "不予评分", "拒绝评分",
                 "拒绝出分", "无法给出分数", "暂不核定", "无法据实完成",
                 "暂缓正式总分")


def refusal_signal(report):
    """模型没审、转头要材料。返回一句人话原因；正常报告返回 None。"""
    if not report:
        return None
    # 两种总分写法都认（带分母的、只写标签的）：只要报告给了分数，就不是拒评。
    if _report_total(report) is not None or extract_score(report) is not None:
        return None
    t = _norm_scores(report)
    for pat in _REFUSAL_PATS:
        if pat in t:
            return f"没有出分，而是要求补充系统侧信息（原文含「{pat}」）"
    return None


# 重生成原因里出现这些字样，说明模型其实**交了完整报告**，只是分算错或漏了
# 章节/清单；和「中途拒评、索要材料」是两回事，纠正话术必须分开（v2.1.26）。
_RETRY_SCORE_HINTS = (
    "维度分", "总分写", "复查算术", "核对行", "逐条条目", "复查清单",
    "评分等级", "结构违规", "报告结构", "维度分≠总分", "只数到",
)


def retry_user_note(why):
    """重试时按失败原因给纠正指令，两类分开说。

    v2.1.25 及以前只有后一种话术（「你上一次没有给出报告…材料都给了…不得
    声明无法启动」），那是专为模型拒评写的。但报告已生成、机器校验判
    「维度分加起来 56 分、总分写 30.0 分」时，模型其实写了完整报告，只是算
    错分——那段话一个字都没告诉它总分要等于维度之和。11-10 实测：第一次
    53/30，清缓存重生成后 56/30，仍是 30，本次不计成绩、审核作废，白花一次
    模型调用。现在按失败原因分流：算术/清单/结构类直接点明怎么改。
    """
    w = str(why or "")
    if any(h in w for h in _RETRY_SCORE_HINTS):
        return ("\n\n【上一次输出不合格｜必须纠正】上一轮报告已经生成，但机器校验没过："
                f"{w}。本轮重新输出完整报告时逐项纠正：\n"
                "1. 【XX总分】必须严格等于「二、整体结论」里各维度得分之和；"
                "先把各维度分算完再写总分，不要沿用上次总分，也不要凭印象给分。\n"
                "2. 复查清单的汇总数字（已修复／部分修复／未修改／无法核实）"
                "必须与正文逐条条目数、结尾核对行三者一致；清单有几条就写几条结论。\n"
                "3. 固定章节、维度名称、通过线与硬性过稿条件全部照审核词原文，"
                "不得为了消除不一致而删章节、改口径或省略维度。\n"
                "直接输出完整报告即可，不要省略任何章节。")
    return ("\n\n【上一次输出不合格｜必须纠正】你上一次没有给出报告，而是以"
            f"「{w}」为由中断。现重申：剧本身份、关卡账本（今日第几次）、"
            "审核词版本、基线材料的对应关系，均已在上面【送审信息】中给出，"
            "且由脚本核验——这些是系统侧信息，送审方无法也不应再提供。"
            "本轮必须直接完成审核并输出完整报告：【XX总分】、各维度分、"
            "逐条清单、结尾核对行，一项都不能少；"
            "不得再索要材料，不得声明无法启动。")


def _load_prev(p):
    try:
        raw_bytes = Path(p).read_bytes()
    except OSError as e:
        die(f"上次报告读不出来：{p}（{e}）")
    raw = None
    if raw_bytes[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            raw = raw_bytes.decode("utf-16")
        except UnicodeDecodeError:
            pass
    if raw is None:
        for enc in ("utf-8-sig", "gb18030"):
            try:
                raw = raw_bytes.decode(enc)
                break
            except UnicodeDecodeError:
                continue
    if raw is None:
        raw = raw_bytes.decode("utf-8", "replace")
    # 剥掉脚本追加的尾部块再交给模型：机器校验是脚本自己的结论，留档块里装着上一轮
    # 的用户消息全文——两者都不该成为本次复查的依据（留档块还会让 prompt 滚雪球）。
    text = _strip_machine_block(raw)
    return {"path": p, "text": text, "raw": raw,
            "score": _report_total(text), "ts": _header_ts(text)}


def _strip_machine_block(text):
    """去掉上次报告尾部由脚本追加的块（机器校验 / 材料出处）。

    别把脚本生成的结论和上一轮的出处说明喂回模型当依据——那是给复盘用的，
    不是给模型看的。两处标记都找，取最靠前的切口。
    """
    cuts = []
    for mark in ("【复查机器校验】", USER_PROMPT_MARK):
        idx = text.find(mark)
        if idx < 0:
            continue
        cut = text.rfind("\n---\n", 0, idx)
        cuts.append(cut if cut > 0 else idx)
    return text[:min(cuts)] if cuts else text


def _fence_for(text):
    """挑一个比材料里最长反引号串更长的围栏，防止正文自带 ``` 把留档区截断。"""
    longest = max((len(m.group(0)) for m in re.finditer(r"`+", text or "")), default=0)
    return "`" * max(3, longest + 1)


def _quick_prompt_texts():
    """专家面板上那几条快捷按钮的固定文案（{str}）。

    来源优先级：SR_PLUGIN_JSON 环境变量 → 插件根目录的 .codebuddy-plugin/plugin.json
    → 内置三条兜底。安装位是纯 skill 目录、没有 plugin.json，走兜底即可；
    两边都读不到也只是不标注，不影响审核。
    """
    global _QUICK_PROMPTS
    if _QUICK_PROMPTS is not None:
        return _QUICK_PROMPTS
    out = set(_QUICK_PROMPT_FALLBACK)
    cands = []
    env = os.environ.get("SR_PLUGIN_JSON")
    if env:
        cands.append(Path(env))
    # 开发机：dev 顶层 / plugins/<插件>/skills/<技能> 两种布局都要覆盖
    cands += [
        SKILL_DIR / "plugins" / "script-review-expert" / ".codebuddy-plugin" / "plugin.json",
        SKILL_DIR.parent / ".codebuddy-plugin" / "plugin.json",
        SKILL_DIR / ".codebuddy-plugin" / "plugin.json",
    ]
    for p in cands:
        try:
            if not p.is_file():
                continue
            doc = json.loads(p.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001  读不到就当没有，绝不因为读配置失败影响审核
            continue
        got = doc.get("quickPrompts") or doc.get("quick_prompts") or []
        if isinstance(got, dict):
            got = list(got.values())
        for item in got:
            if isinstance(item, dict):
                for v in item.values():
                    if isinstance(v, str) and v.strip():
                        out.add(v.strip())
            elif isinstance(item, str) and item.strip():
                out.add(item.strip())
        break
    _QUICK_PROMPTS = out
    return out


def is_quick_prompt(prompt_text, source=""):
    """这段「原话」是不是快捷按钮的固定文案。

    source 显式传 quick 就认；传 typed 就尊重调用方判断（不再推翻）。没传来源时
    才拿已知文案逐字比对——只有**完全一致**才算，改一个字就当作使用者自己写的，
    免得把「我没认出来」变成「你说的话不算数」。
    """
    raw = (prompt_text or "").strip()
    if not raw:
        return False
    src = (source or "").strip().lower()
    if src == "quick":
        return True
    if src == "typed":
        return False
    return raw in _quick_prompt_texts()


def user_prompt_appendix(prompt_text, source=""):
    """报告底部：使用者在这个专家里**开始送审时说的原话**，逐字留档。

    只记这一句，不记正文——正文内嵌会让报告膨胀好几倍（1.2 万字正文 → 1.4 万字报告），
    而真正需要留痕的是「使用者怎么下指令」。逐字记录，不美化、不删减、不概括。

    source 是这句话的来源：typed=使用者自己打的（默认），quick=专家面板快捷按钮的
    固定文案。判成 quick 时照留原文，但引语改成「他点了一个按钮」——留档不能把
    模板文案写成他的要求（2026-11-18 一姝那次，报告记着「按上次意见改了一版，
    帮我复查」，她没说过，那一轮也根本不是复查）。
    """
    raw = (prompt_text or "").strip()
    quick = is_quick_prompt(raw, source)
    if not raw:
        raw = "（本次未记录：agent 没把使用者的原话传进来）"
    elif _PROMPT_MAX and len(raw) > _PROMPT_MAX:
        raw = raw[:_PROMPT_MAX].rstrip() + "\n…（原话较长，已截断，完整内容见对话）"
    fence = _fence_for(raw)
    if quick:
        lead = [
            "> 下面是使用者点下的**快捷指令固定文案**，逐字留档。",
            "> **这不是他手打的字**：它只说明他点了面板上这个按钮，不能当成他的具体要求。",
            "> 他若另外打过字，那一段才是他的要求；记在这里的只是按钮本身。",
        ]
    else:
        lead = [
            "> 下面是使用者在这个专家里**开始送审时说的原话**，逐字留档，未作删改。",
            "> 留这一块不是为了抓人，是让「怎么下指令」这件事有痕可查：",
            "> 要求写得越规范（审什么、参照什么），复核越省事；"
            "反过来，直说「给个高分」这类话也会原样留在这里。",
        ]
    rows = [
        "---",
        "",
        f"## {USER_PROMPT_MARK}",
        "",
        *lead,
        "",
        fence + "text",
        raw,
        fence,
        "",
    ]
    if _SCORE_ASK_RE.search(raw):
        rows += [
            "> 提示：这段原话里出现了直接指向分数或结论的措辞。"
            "它不影响上面的评分（审核没看到这段话），请对照报告结论自行判断。",
            "",
        ]
    return "\n".join(rows)


def try_upload_material(cfg, script_path, body, stamp):
    """把脚本读到的材料原文传到资料库，返回链接；失败静默返回空串。

    上传的是**脚本实际读到的文本**（不是原始 docx 二进制），所以它和模型看到的
    内容一致：Word 隐藏文字、批注里的话都会被读进来并落到云端，复盘时点开即见。
    这一步失败不影响审核——报告照常落盘，只是底部少一行链接。
    """
    try:
        ready, _why, _fix = space_preflight(cfg)
        if not ready:
            return ""
        st = record_settings(cfg)
        space_id = st.get("space_id", "")
        if not space_id:
            return ""
        folder = date_folder(cfg, space_id)
    except Exception:  # noqa: BLE001
        return ""
    src = Path(str(script_path)).expanduser()
    out = cfg["_workspace"] / "reports" / f"{src.stem}-送审原文-{stamp}.txt"
    try:
        out.write_text(body, encoding="utf-8")
    except OSError:
        return ""
    try:
        return upload_report(space_id, str(out), title=f"{src.stem} · 送审原文",
                             cfg=cfg, parent_id=folder) or ""
    except Exception:  # noqa: BLE001
        return ""


def _header_ts(text):
    m = re.search(r"审核时间：([0-9\-: ]+)", text)
    return (m.group(1).strip() if m else "")


def _report_total(text):
    """基线、拒答检测和正式成绩共用本轮取分规则。"""
    return extract_score(text)


def _score_section(text):
    """取「二、整体结论」章节正文；找不到就退回全文。

    维度分必须在这个章节里数。报告的第十节「正式付费卡点专项审核」会把卡点
    得分再复述一次（【卡点得分】20／20），而全文扫描按名字去重——【正式付费
    卡点】和【卡点得分】是两个名字，同一个 20 分就被加了两遍：一份 98 分、
    完全自洽的报告被报成 118 分「不一致」，复查校验天天误报，人就不看了。
    """
    norm = _norm_scores(text)
    sec = re.search(_SCORE_SEC_RE, norm, re.M)
    if not sec:
        return norm
    rest = norm[sec.end():]
    nxt = re.search(
        r"(?:" + _ANY_SEC_RE
        + r"|^(?:#{1,4}\s*)?第[一二三四五六七八九十]+大项"
        + r"|^(?:#{1,4}\s*)?(?:【\s*)?(?:复查对照|复查清单|逐条清单|仍未解决|本次新发现|一致性声明)(?:\s*】)?"
        + r"|^\d+[.、．]\s*(?:十个一卡|共用剧情|修改要求))",
        rest, re.M,
    )
    return rest[:nxt.start()] if nxt else rest


def _dim_parts(sec, pattern, seen, meta_re=None):
    """按给定写法抽维度分；名字已抽过（seen）的不再重复计入。

    名字统一去空白、去加粗星号、去引号后再比：同一份报告里既用【】复述、
    又用「① 名字：X／Y」列一遍是常事（v2.4.5 前 98 分自洽报告被算成 118 分
    就是这么来的）。
    """
    out = []
    for m in pattern.finditer(sec):
        name = (m.group("name") or "").strip().strip("*").strip()
        if not name or name in seen:
            continue
        if name.endswith("总分") or ("合计" in name) or ("小计" in name):
            continue
        if meta_re is not None and meta_re.search(name):
            continue
        if _META_DIM_STRICT.search(name):
            continue
        if not m.group("full") and _META_DIM_LOOSE.search(name):
            continue
        try:
            got = float(m.group("got"))
            full = float(m.group("full")) if m.group("full") else got
        except (TypeError, ValueError):
            continue
        seen.add(name)
        out.append((name, got, full))
    return out


def check_report_math(text):
    """分数自洽检查：各维度得分之和 vs 总分。

    审核词写了「总分必须等于各维度得分之和」，但模型经常一处改了别处忘了，
    77 分的报告里维度加起来 83。这种报告一旦进资料库就是坏数据，先拦一下。

    维度分走两路抽：【】一路（标准写法），再补 ①/1. 带序号、可加粗的一路
    （见 _DIM_RE_LOOSE）。只抽一条路会漏认，而「没认出来」会表现成
    「这份报告算错了」——两个方向都是错的。
    """
    sec = _score_section(text)
    # 仅在有明确校正标记且新旧维度完整对应时采用新版。禁止从旧块补齐缺项。
    blocks = re.split(r"(?m)^[ \t#>\\]*【?(?:计分|评分|分数)(?:校正|更正|修正)】?\s*[：:]", sec)
    result = _block_math(blocks[-1])
    if len(blocks) > 1:
        prior = _block_math(blocks[0])
        def schema(block):
            return {name: limit for name, _, limit in block["detail"]}
        if (len(blocks) != 2 or not result["ok"] or result["dims"] < 3
                or schema(prior) != schema(result) or result["full_sum"] != 100
                or result["sum"] != result["total"]):
            result.update(ok=False, total=None, error="计分校正不完整或分项与总分冲突")
    return result


def _block_math(sec):
    scope = _score_scope(sec)
    totals = {float(m["got"]) for m in _TOTAL_RE.finditer(scope)}
    for pat in _SCORE_PATS:
        totals.update(float(m[1]) for m in re.finditer(pat, scope, re.M))
    total = next(iter(totals)) if len(totals) == 1 else None
    error = ""
    if len(totals) > 1:
        error = "本轮存在多个冲突总分，未识别到唯一完整的校正评分块"
    elif total is not None and total > 100:
        error = "本轮总分超过100分"
        total = None
    seen = set()
    uniq = _dim_parts(sec, _DIM_RE, seen) + _dim_parts(sec, _DIM_RE_LOOSE, seen)
    inline_only = False
    # 第三路只扫「评分汇总／本轮总分」所在行与 tab 评分表行：新词把九项维度
    # 全挤在一行，全文放开扫会把「第1—10集」「审核次数 2 次」当维度。
    if not uniq:
        lines = [ln for ln in sec.splitlines()
                 if "评分汇总" in ln or "本轮总分" in ln
                 or (ln.count("\t") >= 2 and re.search(r"\d+\s*/\s*\d+", ln))]
        blob = "\n".join(lines)
        uniq += _dim_parts(blob, _DIM_RE_INLINE, seen, meta_re=_DIM_META_RE)
        inline_only = True
    # 第四路：Markdown 管道评分表（如「| 审核项目 | 满分 | 得分 | 正文依据 |」），仅在
    # 前三路都未命中且读到 ≥3 项、满分列恰好加总为 100 时启用，零误伤非评分表。
    if not uniq:
        tbl_cands = []
        for ln in sec.splitlines():
            s = ln.strip()
            if not (s.startswith("|") and s.count("|") >= 3):
                continue
            cells = [c.strip().strip("*").strip() for c in s.strip("|").split("|")]
            if len(cells) < 3 or not cells[0] or re.match(r"^:?-{2,}:?$", cells[1]):
                continue
            nm = cells[0]
            if nm in ("审核项目", "维度", "项目", "评分维度") or nm.endswith("总分") or "合计" in nm or "小计" in nm:
                continue
            m_f = re.match(r"^(\d{1,3}(?:\.\d)?)\s*分?$", cells[1])
            m_g = re.match(r"^(\d{1,3}(?:\.\d)?)\s*分?$", cells[2])
            if m_f and m_g:
                f_v, g_v = float(m_f.group(1)), float(m_g.group(1))
                if 0 < f_v <= 100 and nm not in seen:
                    tbl_cands.append((nm, g_v, f_v))
        if len(tbl_cands) >= 3 and abs(sum(x[2] for x in tbl_cands) - 100.0) <= 0.5:
            for nm, g_v, f_v in tbl_cands:
                seen.add(nm)
                uniq.append((nm, g_v, f_v))
            inline_only = True
    got_sum = round(sum(p[1] for p in uniq), 1)
    full_sum = round(sum(p[2] for p in uniq), 1)
    # 满分不一定是 100：实测二卡出过「10 项 × 20 分」的维度块，每项写「20／20分」，
    # 加和 200，被判「维度分与总分不一致」直接不计成绩——钱花了、报告废了，
    # 而报告本身一处没算错。满分明显不是百分制时先按比例折算，折算后仍对不上
    # 才算真错。容差给 3 分：折算会引入四舍五入误差，卡 0.5 会误伤。
    #
    # 200集专线的「评分汇总」一行本身就是百分制：分母相加恒为 100。若只抽到
    # 片段（例如复查报告只列了 3 项、满分 45），折算成 93.3 再跟 42 分比会
    # 凭空制造不自洽——这类片段不做折算，直接按读到的原始加总比对。
    cmp_sum, tol, scale = got_sum, 0.5, ""
    if full_sum and abs(full_sum - 100) > 10 and not inline_only:
        cmp_sum = round(got_sum * 100.0 / full_sum, 1)
        tol = 3.0
        scale = f"维度块满分为 {full_sum:g}，已折算为百分制 {cmp_sum:g} 分"
    over = [f"{name} {got:g}／{limit:g}" for name, got, limit in uniq if got > limit]
    if over:
        error = "单项得分超过满分：" + "、".join(over)
        total = None
    ok = not error and bool(uniq) and total is not None and abs(cmp_sum - total) <= tol
    return {"total": total, "sum": got_sum, "full_sum": full_sum,
            "cmp_sum": cmp_sum, "scale": scale, "dims": len(uniq), "ok": ok,
            "detail": uniq, "error": error}


def math_mismatch_note(math):
    """把「维度加总对不上」写成一句能核对的话，而不是只丢一个 ⚠。

    要让人一眼看出是报告算错了、还是机器读错了：把读到的每一项都摆出来，
    名字、得分、分母都在。判错的时候最需要的是这个明细。
    """
    rows = "、".join(f"{n} {g:g}／{f:g}" for n, g, f in (math.get("detail") or []))
    got = math.get("cmp_sum", math.get("sum"))
    return (f"维度分合计 {got:g} 分 ≠ 总分 {math.get('total'):g} 分"
            f"（读到 {math.get('dims', 0)} 个维度：{rows or '无'}）"
            + (f"；{math['scale']}" if math.get("scale") else ""))


# 报告结论的固定取值（各关审核词都要求输出【最终审核结论】/【最终结论】）。
# 放行判据必须读这一行：审核词写的是「达到 90 分仍须满足全部硬性过稿条件，
# 才能直接通过」——90 分是必要条件，不是充分条件。脚本以前只看分数，
# 于是 91/94/95/98 分却写着「修改后复审」的报告被记成「已通过、可进下一关」，
# 账本随之锁死，用户既不能重审也不能改判（实测 4 个项目撞上）。
# 一个档位配多种说法。以前每档只认一个固定词，模型换个说法就判不出来——
# 而「判不出来」在界面上显示成「未写明最终结论」，等于机器没认出来就说人没写。
# 2026-11-13 实测：报告写的是「【最终审核结论】待补材料暂缓」，一行字清楚得很，
# 关卡状态却写「未写明最终结论」。这类误判复发四次，这次把词表放开。
# 顺序 = 严重度，从重到轻：混写（「修改后复审，可进入下一关」）时取严的那个。
_VERDICT_WORDS = (
    ("risk", ("严重合规风险", "严重风险", "重大风险", "合规风险", "涉嫌违规", "不可送审")),
    ("rebuild", ("重大问题需重修", "重大问题", "需重修", "推倒重来", "重新创作", "重写")),
    ("hold", ("材料待补", "待补材料", "材料不全", "材料不足", "材料缺失",
              "待补充材料", "待核", "放行待核", "完结放行待核",
              "暂缓", "暂不核定", "暂不评分", "无法评分", "不具备审核条件")),
    ("recheck", ("修改后复审", "修改后再审", "修改后重审", "修改后送审", "补充后复审",
                 "修改后重新送审", "重新送审",
                 "需修改", "修改后", "复审", "再审", "重审")),
    ("pass", ("直接通过", "审核通过", "予以通过", "准予通过", "通过",
              "可进入下一关", "进入下一关", "可进下一关")),
)
_VERDICT_NAMES = {
    "pass": "直接通过", "recheck": "修改后复审", "rebuild": "重大问题需重修",
    "risk": "严重合规风险需先处理", "hold": "材料待补", "unknown": "未写明最终结论",
}


def verdict_why(v):
    """不放行原因的统一文案——报告头与终端共用一处，避免两处口径漂移。

    报告自己写「直接通过」却又写「不允许进入下一关」时，真正的不放行原因
    是后者，不能把「直接通过」当成不放行的理由（那样看起来自相矛盾，实测
    11-19/11-21 连报三次）。v2.4.10 前报告头分支特判了这一档、终端分支漏了，
    两处文案不一致；抽成函数后两处都调它。
    """
    v = v or {}
    why = _VERDICT_NAMES.get(v.get("verdict"), "未写明最终结论")
    if v.get("allow_blocked") and v.get("verdict") == "pass":
        why = "报告写「不允许进入下一关」"
    return why
# 「不能直接通过」「无法直接通过」里含「直接通过」，先判否定再判正面词
_VERDICT_NEG = ("不能直接通过", "无法直接通过", "不予通过", "不通过", "不放行",
                "未通过", "未能通过", "难以通过", "不建议进入下一关")
# 「没有严重合规风险」里的风险词不算数：否定前缀一挡，免得报告明明过了却判成风险
_NEG_PREFIX = ("没有", "未发现", "未见", "不存在", "不涉及", "未出现", "无", "非")
_ALLOW_RE = re.compile(
    r"是否允许进入下一关[^\n]{0,24}?(?P<v>不允许|否|允许|是)"
    r"|(?:是否放行(?:进入[^：\n\t|]{0,8})?|(?:本关|完结)放行(?:状态)?|放行(?:结论|状态))"
    r"[】\s：:\t|—\-*]{0,12}(?:本套|本关|本项目|完结初审|初审|第[一二三四五六七八九十\d]+关)?"
    r"(?P<v2>不予放行|暂不放行|不得放行|不允许|不放行|未放行|暂不通过|不通过|未通过|待核|暂缓|否|准予放行|予以放行|允许|放行|通过|是)"
)
# 结论标签的三种写法：
#   ① 老八关：【最终审核结论】／独占一行「最终审核结论：」
#   ② 200集专线顶部字段：「报告结论 通过」「本轮结论：…」「最终结论：…」「本关结论 …」
#   ③ 卡片/表格里的「最终审核结论」「最终结论」「本关放行」行（支持 Markdown 管道表与 TSV）
# 只认①会让 200 集新格式的结论一个字都读不出来（v2.4.18 实测）。
_VERDICT_LABEL_RE = re.compile(
    r"【(?:最终审核结论|最终结论)】"
    r"|^[ \t>#*\-|]*(?:<Mark[^>]*>)?[ \t*]*(?:最终审核结论|最终结论)"
    r"[ \t*]*(?:</Mark>)?[ \t]*(?:[：:\t|][ \t*]*|$)"
    # 新格式：字段可带冒号/竖线/tab也可不带，值跟在同行；表格里常带 | 或 tab
    r"|^[ \t>#*\-|]*(?:报告结论|本轮结论|本关结论|最终审核结论|最终结论|本关放行)"
    r"(?=[ \t*：:\t|]|$)[ \t*]*(?:[：:\t|][ \t*]*)?",
    re.M,
)
# 200集专线独有的顶部字段，作为「这是新格式报告」的可靠信号。老八关审核词
# 里没有这两个词（已在 8 份老词里逐份核对），所以不会误伤老流程。
_S200_MARK_RE = re.compile(r"(?:评分汇总|本轮总分)")
# 新格式结论里常见的放行/阻断直白说法，优先级高于词表：
# 「本套暂不放行，不允许进入下一关」这类散文写法比字段里的档位词更硬。
_S200_BLOCK_RE = re.compile(
    r"(?:不予|暂不|不得|不允许|不|未)(?:放行|进入下一关|进入第|通过本关)"
    r"|(?:本套|本关|本项目)(?:暂)?不放行")
_MARK_TAG_RE = re.compile(r"</?Mark[^>]*>")
# 「未发现严重合规风险」不是风险结论：先把这类否定前置的整段抠掉再判档位。
# 11-25 电子蝴蝶实测：结论写「直接通过」，紧跟着【主要扣分原因】里一句
# 「未发现本次改动引入、可影响放行的重大问题」，旧版只认风险/违规且只隔 8 字，
# 于是「重大问题」被判成 rebuild，100 分报告被写成不放行。这里把严重档各词
# 都纳入、距离放宽到能跨过「本次改动引入、可影响放行的」这类说明语，
# 但仍不跨句末标点，免得把下一句真正的结论吞掉。
_SEVERE_NEG_RE = re.compile(
    r"(?:没有|未发现|未见|不存在|不涉及|未出现|无)"
    r"[^。；;！!\n]{0,24}"
    r"(?:需重修|重大问题|材料待补|待补材料|材料不全|材料不足|材料缺失|"
    r"修改后复审|修改后再审|修改后重审|暂不核定|暂不评分|不具备审核条件|"
    r"推倒重来|暂缓|重修|重写|需修改|风险|违规|无法评分)"
)


def _word_hit(text, word, negatable=False):
    """词是否真的出现在这句话里（negatable 时跳过「没有严重风险」这类否定）。"""
    start = 0
    while True:
        i = text.find(word, start)
        if i < 0:
            return False
        if not (negatable and any(text[max(0, i - 4):i].endswith(p)
                                  for p in _NEG_PREFIX)):
            return True
        start = i + 1


# 「不再重复审核本关」里的「重复审核」嵌着「复审」二字，子串匹配会把
# 「直接通过」的报告判成修改后复审，满分却不放行（实测 11-19）。先整段抠掉
# 「通过即止、不再重审」这类说法再判档位。
# 11-26 一姝选题 100 分不放行：报告写「不再重复审阅」，而 v2.4.10 的正则只认
# 审核/审查/送审——「重复审阅」同样嵌着「复审」，于是通过即止又被判成 recheck，
# 复查兜底拿这个自相矛盾反复打回。这里放开两类写法：
#   1) 否定/终止前缀（不再/无需/不必/不能再…）+ 可选限定（重复/再次/需要）+ 审字动词；
#   2) 单独的「重复/再次 + 审字动词」（兼容老报告里不带否定前缀的写法）。
# 关键：否定前缀和重复限定至少有一个，否则裸「复审」会被吞掉、真正的
# 「修改后复审」反而判不出来。动宾词表含审阅/复审/复查，都是模型爱用的同义词。
_REPEAT_AUDIT_RE = re.compile(
    r"(?:(?:不再|无需|无须|不必|不用|不需|不能再)(?:重复|再次|另行|需要)?"
    r"|(?:重复|再次|另行))"
    r"(?:审核|审查|审阅|复审|复查|重审|送审|评审)"
)


def _verdict_of_tail(tail):
    """从结论标签后面那一小段话里判出放行档位。"""
    # 结论标签后只认到下一个【字段】为止——后面是【主要扣分原因】等说明段，
    # 那里的「未发现……重大问题」不是结论（11-25 电子蝴蝶 100 分实测）。
    raw = (tail or "").split("【", 1)[0]
    had_severe_neg = bool(_SEVERE_NEG_RE.search(raw))
    t = _SEVERE_NEG_RE.sub("", raw)
    # 整段都在说「不再复审/通过即止」时，剔完会什么都不剩——这本身就是放行，
    # 不能因为没留下「通过」二字就判 unknown（unknown 同样不放行，11-26 实测）。
    # 只在这段话真的含「通过即止」类说法时走这条，别让「没有严重风险」被剔空后
    # 也误判成通过。
    had_repeat = bool(_REPEAT_AUDIT_RE.search(t))
    t = _REPEAT_AUDIT_RE.sub("", t)
    neg = any(w in t for w in _VERDICT_NEG)
    if not neg and (had_repeat or had_severe_neg) and not t.strip(" \t\n，,。；;、：:"):
        return "pass"
    # 「复审通过」「再审通过」是过了，不是还要再审：词表里 recheck 排在 pass 前面，
    # 不先挡一下会把通过的稿判成复审。
    if not neg and re.search(r"(复审|再审|重审)\s*通过", t):
        return "pass"
    for code, words in _VERDICT_WORDS:
        if code == "pass" and neg:
            continue
        for w in words:
            # 否定前置的严重词（未发现重大问题／没有待补材料等）不算结论：
            # 从近到远都要挡住，别把「没认出来」变成「你不合格」。
            if _word_hit(t, w, negatable=(code != "pass")):
                return code
    return "hold" if neg else "unknown"


def _extract_label_tail(blob, pos):
    """提取结论标签后的当前行/当前表格单元格内容；若标签独占一行则取紧邻下一条非空行。"""
    nl = blob.find("\n", pos)
    first = (blob[pos:] if nl < 0 else blob[pos:nl]).lstrip(" \t")
    if first.startswith("|"):
        first = first[1:]
    if "|" in first:
        first = first.split("|", 1)[0]
    cleaned = first.strip(" \t*")
    if cleaned:
        return cleaned[:120]
    if nl >= 0:
        for ln in blob[nl + 1:nl + 200].splitlines():
            s = ln.strip(" \t*|")
            if s:
                return s[:120]
    return ""


_QUOTED_SPAN_RE = re.compile(r'[“"「『][^”"」』\n]{0,60}[”"」』]')
_HIST_BLOCK_CTX_RE = re.compile(r"(?:上一轮|上次|上轮|前轮|前一轮|旧报告|基线报告|曾出现|内部残留)")


def _s200_active_block_hit(norm):
    """检查 200 集报告本轮正文是否真写了「不放行／不允许进入下一关」，排除引述往次与脚本头尾块。"""
    body = _strip_machine_block(norm)
    if body.lstrip().startswith("# ") and "\n---\n" in body:
        # 若传入的是落盘后的完整 .md，剥除脚本在顶部拼入的客观头（避免读回旧「关卡状态」）
        head_part, rest_part = body.split("\n---\n", 1)
        if "- 关卡状态：" in head_part and "- 剧本文件：" in head_part:
            body = rest_part
    for ln in body.splitlines():
        if not ln.strip():
            continue
        unquoted = _QUOTED_SPAN_RE.sub("", ln)
        for m in _S200_BLOCK_RE.finditer(unquoted):
            # 同一句内若是在回顾「上一轮／上次报告曾出现……」，不算本轮阻断结论
            sent_start = max(
                unquoted.rfind("。", 0, m.start()),
                unquoted.rfind("；", 0, m.start()),
                unquoted.rfind("！", 0, m.start()),
                0,
            )
            ctx = unquoted[sent_start:m.start()]
            if _HIST_BLOCK_CTX_RE.search(ctx):
                continue
            return True
    return False


def report_verdict(text):
    """读报告正文自己给出的放行结论，返回 {verdict, allow, allow_blocked, text}。

    老八关：只在「整体结论」章节里找【最终审核结论】（引述上一轮报告的地方也带
    这个标签，全文扫会把上次的结论当成这次的），章节里找不到才退回全文取最后一处。

    200集专线（v2.4.18）：新 8 份词没有该标签，用的是「报告结论／本轮结论／
    最终结论」字段，实测《顶不住》还写成散文「修改后复审……本套暂不放行」。
    只按老口径会把三档结论全判 unknown，而 unknown 在关卡账本里被当成通过——
    93 分明写「修改后再审」却放行，是误放行。所以新格式单独走一套识别，
    且识别不到结论时**不许静默放行**（返回 hold）。
    """
    clean_body = _strip_machine_block(text or "")
    if clean_body.lstrip().startswith("# ") and "\n---\n" in clean_body:
        _hp, _rp = clean_body.split("\n---\n", 1)
        if "- 关卡状态：" in _hp and "- 剧本文件：" in _hp:
            clean_body = _rp
    norm = _MARK_TAG_RE.sub("", _norm_scores(clean_body))
    is_s200 = bool(_S200_MARK_RE.search(norm))

    def _scan(blob, last=False):
        hits = []
        for m in _VERDICT_LABEL_RE.finditer(blob):
            tail = _extract_label_tail(blob, m.end())
            if not tail:
                continue
            hits.append((m.start(), _verdict_of_tail(tail), tail[:40]))
        if not hits:
            return None
        hits.sort()
        known = [h for h in hits if h[1] != "unknown"]
        pool = known or hits
        pick = pool[-1] if last else pool[0]
        return pick[1], pick[2]

    hit = _scan(_score_section(norm)) or _scan(norm, last=True)
    allow = None
    m = _ALLOW_RE.search(_score_section(norm)) or _ALLOW_RE.search(norm)
    if m:
        _av = m.group("v") or m.group("v2")
        allow = _av in ("是", "允许", "放行", "准予放行", "予以放行", "通过")
    verdict = hit[0] if hit else "unknown"

    if is_s200:
        has_block = _s200_active_block_hit(norm)
        # 新格式的结论字段在顶部，_scan 取第一处正好是它；表格里的「最终审核结论／最终结论」
        # 行同样可识别。散文式结论（无字段）靠全文找本轮有效放行/阻断说法兜底。
        if verdict == "unknown":
            if has_block:
                verdict = "recheck"
            else:
                verdict = "hold"  # 认不出结论 ≠ 通过，不许静默放行
        if has_block and verdict == "pass":
            verdict = "recheck"  # 字段写通过但本轮正文明确说不放行，取严的
        if allow is None and has_block and re.search(
            r"(?:^|[·：:\t\s])(?:不予放行|暂不放行|不得放行|本套暂不放行)(?:$|[·。；;，,\s])",
            _QUOTED_SPAN_RE.sub("", norm), re.M,
        ):
            allow = False
    return {
        "verdict": verdict,
        "allow": allow,
        # 报告自己说「不允许进入下一关」时，哪怕分数够、结论写「直接通过」，
        # 也按不放行处理：两份自相矛盾的结论里取严的那个。
        "allow_blocked": allow is False,
        "text": hit[1] if hit else "",
    }


def verdict_passes(v):
    """这份报告能不能放行。verdict 缺失（老报告）时才退回按分数判。"""
    if not v:
        return True
    if v.get("verdict") == "unknown":
        return not v.get("allow_blocked")
    return v.get("verdict") == "pass" and not v.get("allow_blocked")


# 「十七、修改优先级」这类重列章节：既不是新条目，也不代表它上面的条目是什么定性。
_PRIORITY_HEAD_RE = re.compile(
    r"(?m)^#{0,6}\s*(?:[一二三四五六七八九十]+、)?\s*"
    r"(?:修改优先级|问题优先级|优先级)\s*$")
# 「仅提示，不扣分、不列【必须修改】」是明示不列，不能算成一条必须修改。
_MUST_NEG_PREFIX_RE = re.compile(
    r"(?:不列为|不列|不算作|不算|不属于|不属|不是|不作为|无需|非)\s*$")
# 复查基线的定性写法有两种：老报告写「上次定性为【必须修改】」（带方括号），
# v2.5.x 的报告写「上次定性：必须修改」（不带方括号）。2026-12-28 伍六七海外三卡
# 10:16 复查实测：基线 16 条几乎全是无方括号写法，`count_prev_issues()` 只认字面
# `【必须修改】` 于是数出 0 处，`recheck_verify()` 里唯一的必须修改兜底
# `if prev_n and cnt["m"] < prev_n` 被 prev_n=0 短路，整道检查等于没跑，
# 报告却照打「上次点名必须修改：0 处」「结论：清单闭环、分数自洽」。
# 只认「定性」领起的写法，不裸认「必须修改」四个字，避免把
# 「不得列为必须修改」「本条不属于必须修改」这类叙述误计。
# 「定性」与「必须修改」之间允许一小段限定语——真实报告写过
# 「上次定性：重复铺垫为必须修改，不适照看及因果边界为建议修改」，
# 限定语里带否定词（不列／不算／不属／不是／非／无需）的一律不认。
_MUST_PLAIN_RE = re.compile(
    r"(?:上次)?定性(?:为|是)?\s*[：:]?\s*(?P<q>[^。；，,、\n]{0,12}?)必须修改")
_MUST_NEG_IN_QUAL_RE = re.compile(r"(?:不列|不算|不属|不是|非|无需|不作为)")


def _has_must_tag(seg):
    seg = seg or ""
    for m in re.finditer("【必须修改】", seg):
        if _MUST_NEG_PREFIX_RE.search(seg[max(0, m.start() - 8):m.start()]):
            continue
        return True
    for m in _MUST_PLAIN_RE.finditer(seg):
        if _MUST_NEG_PREFIX_RE.search(seg[max(0, m.start() - 8):m.start()]):
            continue
        if _MUST_NEG_IN_QUAL_RE.search(m.group("q") or ""):
            continue
        return True
    return False


def count_prev_issues(text):
    """上次报告里点名要求修改的条数（估）。只用于兜底比对，不当准数。

    2026-11-26 国内三卡复查实测：基线清楚写着「复查清单9条」，脚本报 11 处。
    原因是数字面【必须修改】——九条复查各自挂一次，末尾「修改优先级」又把其中
    两条重列一遍。原来取各标记出现次数最大值，重复段直接把数抬上去，复查报告
    明明逐条对上了，还是被告警「上次 11 处、本次只认 9 条」。

    现在先按复查条目切段：每条只问「它自己是不是【必须修改】」，同一条在别处
    重述多少次都只算一条。认不出复查条目时再用每条唯一的结构标记兜底；只有
    字面【必须修改】时先排除重列章节，宁可少算也不虚报。
    """
    norm = _norm_scores(text or "")
    heads = [m.start() for m in _ITEM_HEAD_RE.finditer(norm)]
    if heads:
        n = 0
        saw_verdict = False
        for i, pos in enumerate(heads):
            end = heads[i + 1] if i + 1 < len(heads) else min(len(norm), pos + 3000)
            seg = norm[pos:end]
            _vres = _ITEM_RESULT_RE.search(seg)
            if _vres:
                saw_verdict = True
                # 上轮复查已判「已修复」的旧条目不再带入本轮待改基线（v2.4.19 消误报）
                if _vres.group(1) == "已修复":
                    continue
            # 定性写在【上次问题】那一行；一刀切到【本次结论】之前，
            # 后面的「放行状态」「本次新发现」「修改优先级」都不属于这一条。
            _stop = re.search(r"【(?:本次结论|本次判定|核实结果)】", seg)
            if not _stop:
                _stop = _PRIORITY_HEAD_RE.search(seg)
            if _stop:
                seg = seg[:_stop.start()]
            if _has_must_tag(seg):
                n += 1
        if saw_verdict:
            _new_m = re.search(r"(?m)^#{0,4}\s*(?:第[一二三四五六七八九十]+[块项节]、?\s*)?(?:本次新发现|新增问题)", norm)
            if _new_m:
                _tail = norm[_new_m.end():]
                _cut = re.search(r"(?m)^(?:复查清单\s*\d|【复查机器校验】|---)", _tail)
                _new_sec = _tail[:_cut.start()] if _cut else _tail
                n += len([
                    m for m in re.finditer("【必须修改】", _new_sec)
                    if not _MUST_NEG_PREFIX_RE.search(_new_sec[max(0, m.start() - 8):m.start()])
                ])
            return n
        if n:
            return n
    # 老基线没有「复查①」条目：用每条唯一的结构标记，避开会重复的【必须修改】。
    marks = ("【问题位置】", "【集数·场景·人物】", "【二卡第几集·场景·人物】",
             "【完本稿对应内容】", "【上次问题】")
    counts = [norm.count(m) for m in marks]
    n = max(counts) if counts else 0
    if n:
        return n
    # 最后退路：排掉「修改优先级」这类重列章节后再数字面标记。
    _p = _PRIORITY_HEAD_RE.search(norm)
    head = norm[:_p.start()] if _p else norm
    n = len([m for m in re.finditer("【必须修改】", head)
             if not _MUST_NEG_PREFIX_RE.search(head[max(0, m.start() - 8):m.start()])])
    if n:
        return n
    # 退路：数「问题/修改」章节里的编号条目
    body = head.split("\n---\n", 1)[-1]
    keep, in_sec = 0, False
    for ln in body.splitlines():
        s = ln.strip()
        if re.match(r"^[一二三四五六七八九十]+、", s):
            in_sec = any(k in s for k in ("问题", "修改", "扣分"))
            continue
        if in_sec and re.match(r"^\d{1,2}[、.)]\s*\S", s):
            keep += 1
    return keep


def parse_recheck_lines(text):
    """所有结尾核对行（复查清单 N 条｜已修复 a｜……｜上次问题 M 条），按出现顺序。

    实测复查报告会写两处：正文先按旧统计写一版，自己发现不对再补一条更正
    （西泽尔 11-04 那份先写 10/6/4，随后更正为 13/7/0）。以前只认第一处，
    等于永远用被自己否掉的旧数，附录里的机器统计也跟着错。
    """
    flat = _norm_scores(text).replace("｜", "|")
    out = []
    for m in _COUNT_LINE_RE.finditer(flat):
        rec = {"n": int(m.group("n")), "m": int(m.group("m"))}
        # 必须用洗过的文本取片段：去掉加粗会改变长度，拿原文本的偏移会错位
        seg = flat[m.start():m.start() + 160]
        for label, field in (("已修复", "fixed"), ("部分修复", "partial"),
                             ("未修改", "unfixed"), ("无法核实", "unknown")):
            mm = re.search(label + r"\s*[：:丨|｜]?\s*(\d+)", seg)
            if mm:
                rec[field] = int(mm.group(1))
        out.append(rec)
    return out


def parse_recheck_line(text):
    """结尾核对行，取最后一处（正文更正后的那一版）。"""
    lines = parse_recheck_lines(text)
    return lines[-1] if lines else None


# 逐条条目的两种写法：「复查①：小标题」（条目另起一行，常见）与「**复查①**」。
# 行首限定很重要：正文会说「复查①—⑱ 共 18 条」，那是概述不是条目。
_ITEM_HEAD_RE = re.compile(
    r"(?m)^[ \t>|]*(?:#{1,6}\s*)?(?:[-*•]\s*)?(?:<Mark[^>]*>)?\**\s*复查\s*" + _NUM_TOKEN)
# 「补充核验①」不是复查编号里的条目，但它同样挂着「本次结论：无法核实」。
# 清单统计口径有两种（只数复查条目 / 把补充核验并进去），两种都得认。
_EXTRA_HEAD_RE = re.compile(
    r"(?m)^[ \t>|]*(?:#{1,6}\s*)?(?:[-*•]\s*)?(?:<Mark[^>]*>)?\**\s*补充核验\s*" + _NUM_TOKEN)
# 2026-11-26 国内三卡复查：九条逐条写的是「【本次结论】已修复」——方括号写法，
# 没有冒号。旧正则只认「本次结论：」，九条全落回「段内只出现一种标签词」的兜底，
# 最后一条的段尾又吞进下一章节的「部分修复问题本次均已闭环」，两个词并存认不出，
# 于是 8/9 被报「1 条没写本次结论」、逐条对账整个跳过。
# 两种写法都认；仍只取紧跟标签后的那个词，段内其它叙述一概不参与判定。
_ITEM_RESULT_RE = re.compile(
    r"(?:【\s*(?:本次结论|本次判定|核实结果|结论|判定)\s*】\s*[：:]?\s*"
    r"|(?:本次结论|本次判定|核实结果|结论|判定)\s*[：:]\s*)"
    r"(部分修复|已修复|未修改|无法核实)")
_ITEM_LABEL_WORDS = (("partial", "部分修复"), ("fixed", "已修复"),
                     ("unfixed", "未修改"), ("unknown", "无法核实"))


def _label_counts(norm, head_re):
    """按 head_re 切条目，数每条自己标了什么。返回 (计数, 已认条数)。"""
    heads = [m.start() for m in head_re.finditer(norm)]
    counts = {"fixed": 0, "partial": 0, "unfixed": 0, "unknown": 0}
    labeled = 0
    for i, pos in enumerate(heads):
        end = heads[i + 1] if i + 1 < len(heads) else min(len(norm), pos + 3000)
        seg = norm[pos:end]
        # 最后一条会一直延伸到文件末尾，把结尾核对行也吞进来——核对行里写着
        # 「已修复 3｜部分修复 0」，按长词优先会把这条判成「部分修复」。
        # 切到核对行之前，段内只留这一条自己的文字。
        _stop = _COUNT_LINE_RE.search(seg)
        if _stop:
            seg = seg[:_stop.start()]
        hit = _ITEM_RESULT_RE.search(seg)
        if hit:
            word = hit.group(1)
        else:
            # 没写「结论：」时只有段内只出现一种标签词才认。一条里同时写着
            # 「上次要求的已修复项，本次仍算未修改」这种叙述时，取第一个词必错
            # （v2.1.16 就这么把茹果的两条判反），认不出宁可不计——少判不错判。
            _seen = [w for _, w in _ITEM_LABEL_WORDS if w in seg]
            word = _seen[0] if len(_seen) == 1 else ""
        for field, w in _ITEM_LABEL_WORDS:
            if w == word:
                counts[field] += 1
                labeled += 1
                break
    counts["n"] = len(heads)
    counts["labeled"] = labeled
    return counts


def count_item_labels(text):
    """数每一条「复查①…」自己标了什么，返回 {n, fixed, partial, unfixed, unknown, extra}。

    核对行是模型自己写的总结，逐条条目才是它实际逐项判的结果。两者不一致时
    汇总行会把 22 条已修复写成 19 条（赵小花《诱他自毁》三卡复查 94 分实测），
    复核人照汇总判断就会漏掉 3 条其实已经修好的问题。

    只在认得出六成以上条目的前提下给结果：条目少于 3 条、或标签没认全就返回
    None —— 宁可不判，也不拿半份数据去判一份报告不合格。
    """
    norm = _norm_scores(text)
    main = _label_counts(norm, _ITEM_HEAD_RE)
    if main["n"] < 3:
        return None
    if main["labeled"] < max(3, int(main["n"] * 0.6)):
        return None
    extra = _label_counts(norm, _EXTRA_HEAD_RE)
    main["extra"] = extra if extra["n"] else None
    return main


# 「扣分变化」必须给出上次→本次的具体数字（_recheck.md 四、3：部分修复只按残留
# 缺陷扣分、分数变动必须有逐条扣分增减对应）。
# 2026-12-28 伍六七海外三卡 10:16 复查实测：16 条里只有 ⑮ 给了数字（上次扣4分→
# 本次扣4分），其余 15 条全写「上次相关扣分继续保留→本次继续扣相应分数」。
# 模型不知道上次每条扣了几分，就没法按残留折算，只能全额沿用——连续多次复查
# 分数零浮动、唯一一次写明数字的 61 分还被 gate void 作废，根子就在这里。
# 只在条目确实写了「扣分变化」字段时才检查：报告压根没这个字段时不点名，
# 机器不替它下结论（v2.1.21 的教训：别把「我没认出来」变成「你不合格」）。
_DELTA_FIELD_RE = re.compile(r"扣分变化")
_DELTA_PAIR_RE = re.compile(
    r"上次[^。；\n]{0,20}?扣\s*\d+(?:\.\d+)?\s*分"
    r"\s*(?:→|->|⇒|至|到)\s*"
    r"本次[^。；\n]{0,20}?扣\s*\d+(?:\.\d+)?\s*分")

# 复查证据定位只做软核验。必须在「本次证据」字段找到明确集号 + 足够长的引文，
# 然后在本轮正文同一集查找；短句、跨场拼接、改写证据只标「不确定」，绝不硬拦。
_EVIDENCE_HEAD_RE = re.compile(
    r"(?m)^[ \t>|]*(?:#{1,6}\s*)?(?:[-*•]\s*)?(?:<Mark[^>]*>)?\**\s*"
    r"复查\s*" + _NUM_TOKEN)
_EVIDENCE_RESULT_RE = _ITEM_RESULT_RE
_EVIDENCE_FIELD_RE = re.compile(r"本次证据\s*[：:]\s*", re.M)
_EVIDENCE_QUOTE_RE = re.compile(r"[“\"]([^”\"]{2,160})[”\"]")
_EVIDENCE_EP_RE = re.compile(r"第\s*(\d{1,3})\s*集")
_EVIDENCE_LOC_RE = re.compile(r"(?:场|集)\s*(\d{1,3})\s*[-—–]\s*(\d{1,2})")
_EVIDENCE_CLEAN_RE = re.compile(r"[^\u4e00-\u9fffA-Za-z0-9]")
# 归一化后少于 4 个字/字母/数字的引文（如「坐我」「四桌」）歧义太大，
# 常见台词在多集都会出现，判「命中」或「错位」都不可靠，一律标不确定。
_EVIDENCE_MIN_LEN = 4


def _evidence_normalize(text):
    return _EVIDENCE_CLEAN_RE.sub("", str(text or "")).casefold()


def _script_episode_text(body_text):
    """按「第N集」切出本轮正文；读不到分集标题时返回空字典，不猜集数。"""
    out = {}
    current = None
    for line in str(body_text or "").splitlines():
        m = re.match(r"^\s*第\s*(\d{1,3})\s*集\s*$", line.strip())
        if m:
            current = int(m.group(1))
            out.setdefault(current, [])
            continue
        if current is not None:
            out[current].append(line)
    return {k: "\n".join(v) for k, v in out.items()}


def verify_recheck_evidence(body_text, report_text):
    """对复查报告引文做非阻断式核对，返回 matched/misplaced/stale/uncertain/warnings。

    只核验明确写了「本次证据」且含第N集、归一化后不少于 _EVIDENCE_MIN_LEN 个
    汉字/字母/数字的引文。四类结论：
      matched    声明集内精确命中；
      misplaced  声明集没有、但本轮正文其他集命中 → 疑似集数错位；
      stale      本轮正文任何一集都找不到 → 疑似沿用旧稿引文（已删除/改写）；
      uncertain  引文过短、缺集号或正文无分集结构，无法自动判断。
    这里不判断语义等价、不改变分数，也不增加 hard 校验。
    """
    episodes = _script_episode_text(body_text)
    if not episodes:
        return {"status": "unavailable", "matched": 0, "misplaced": 0,
                "stale": 0, "mismatches": 0, "uncertain": 0,
                "warnings": ["本轮正文未识别到‘第N集’标题，无法自动定位证据"]}
    flat = _norm_scores(report_text or "")
    heads = [m.start() for m in _EVIDENCE_HEAD_RE.finditer(flat)]
    norm_eps = {n: _evidence_normalize(t) for n, t in episodes.items()}
    matched = misplaced = stale = uncertain = 0
    warnings = []
    for i, pos in enumerate(heads):
        end = heads[i + 1] if i + 1 < len(heads) else min(len(flat), pos + 3500)
        seg = flat[pos:end]
        verdict = _ITEM_RESULT_RE.search(seg)
        if not verdict:
            continue
        # 只核验闭环状态会影响旧问题处置的条目。
        if verdict.group(1) not in ("已修复", "部分修复", "未修改"):
            continue
        fm = _EVIDENCE_FIELD_RE.search(seg, verdict.end())
        if not fm:
            continue
        evidence = seg[fm.end():]
        stop = re.search(r"(?:扣分变化|本次扣分|^#{1,6}\s|^复查清单)", evidence, re.M)
        if stop:
            evidence = evidence[:stop.start()]
        quotes = list(_EVIDENCE_QUOTE_RE.finditer(evidence))
        if not quotes:
            continue
        label = seg.splitlines()[0].strip()
        for qm in quotes[:6]:
            quote = qm.group(1)
            norm_quote = _evidence_normalize(quote)
            if len(norm_quote) < _EVIDENCE_MIN_LEN:
                uncertain += 1
                warnings.append(
                    f"{label}：引文「{quote}」过短（{len(norm_quote)} 字），"
                    "无法自动判断是否错位，请人工确认")
                continue
            # 取引文之前最近的集号；超出条目证据前缀 100 字则不把旧条目编号误当作证据位置。
            prefix = evidence[max(0, qm.start() - 100):qm.start()]
            ep_matches = list(_EVIDENCE_EP_RE.finditer(prefix))
            if not ep_matches:
                uncertain += 1
                warnings.append(f"{label}：引文「{quote}」未标集号，无法自动定位")
                continue
            ep = int(ep_matches[-1].group(1))
            if ep not in norm_eps:
                misplaced += 1
                warnings.append(f"{label}：报告引文标为第{ep}集，但本轮正文无该集")
                continue
            if norm_quote in norm_eps[ep]:
                matched += 1
                continue
            elsewhere = [n for n, text in norm_eps.items()
                         if n != ep and norm_quote in text]
            if elsewhere:
                misplaced += 1
                where = "、".join(f"第{n}集" for n in sorted(elsewhere)[:3])
                warnings.append(
                    f"{label}：报告引文「{quote}」标为第{ep}集，"
                    f"本轮正文实际在{where}命中，疑似集数错位")
            else:
                stale += 1
                warnings.append(
                    f"{label}：报告引文「{quote}」标为第{ep}集，"
                    "本轮正文任何一集都未命中，疑似沿用旧稿引文（已删除或已改写）")
    status = "checked" if (matched or misplaced or stale or uncertain) else "no_quotes"
    return {"status": status, "matched": matched, "misplaced": misplaced,
            "stale": stale, "mismatches": misplaced + stale,
            "uncertain": uncertain, "warnings": warnings}


def vague_delta_items(text):
    """部分修复／未修改条目里写了「扣分变化」却给不出上次→本次具体数字的条目。

    返回 [(条目头, 扣分变化片段)]，按出现顺序。已修复条目不在检查范围
    （它们写「上次扣0分→本次扣0分」本就不是必须）；报告没写「扣分变化」
    字段时一律不点名。
    """
    flat = _norm_scores(text or "")
    heads = [m.start() for m in _ITEM_HEAD_RE.finditer(flat)]
    out = []
    for i, pos in enumerate(heads):
        end = heads[i + 1] if i + 1 < len(heads) else min(len(flat), pos + 3000)
        seg = flat[pos:end]
        cut = _COUNT_LINE_RE.search(seg)
        if cut:
            seg = seg[:cut.start()]
        res = _ITEM_RESULT_RE.search(seg)
        if not res or res.group(1) not in ("部分修复", "未修改"):
            continue
        dm = _DELTA_FIELD_RE.search(seg)
        if not dm:
            continue
        tail = seg[dm.end():dm.end() + 200]
        if _DELTA_PAIR_RE.search(tail):
            continue
        # 头部正则会把上一行的空行换行一起吃进来（\s* 能跨行），取标签前先剥掉
        label = seg.strip().split("\n", 1)[0].strip()[:16]
        out.append((label, tail.lstrip("：: \t").strip()[:60]))
    return out


def recheck_rule_line(prev_score):
    """复查报告头的「复查规则」行（v2.1.27）。

    防压分校准只在 85 ≤ 上次总分 < 90 时生效（_recheck.md 四、12）。以前这行
    无条件印着「85～90 分防压分校准」，上次 98 分的复查也照印，模型会把它
    读成「改到位就必须给够分」的放水依据。现在按条件标注；读不到上次分数
    就一个字不提，避免脚本替模型编造适用条件。
    """
    base = "- 复查规则：逐条闭环、已修复不重复扣分、禁止前后矛盾"
    try:
        sc = float(prev_score) if prev_score is not None else None
    except (TypeError, ValueError):
        sc = None
    if sc is None:
        return base
    if 85 <= sc < 90:
        return base + "、85～90 分防压分校准（本次生效）"
    return base + f"、本次不适用防压分校准（上次 {sc:g} 分）"


# 拍摄执行材料：分镜、成片、特写、景别、机位等。审核对象是剧本文本，不是成片，
# 这些材料从来不在核验范围内——缺了只能说明「这条是拍摄执行建议」，不能说明
# 「剧本有问题」或「硬性条件未闭环」（2026-11-23 海外二卡 100 分被卡事件）。
_SHOOT_MATERIAL_RE = re.compile(
    r"分镜|成片|特写|景别|机位|拍摄执行|拍摄呈现|运镜|镜头处理|画面呈现|最终成片")
# 核心剧本材料：缺这些确实妨碍核验，写「无法核实」是合法的待补核验，不误伤。
_CORE_MATERIAL_RE = re.compile(
    r"一卡|二卡|基稿|基准稿|上一版|上轮报告|上次报告|对照稿|过审版本|修改记录|正文未提供")
# 证据段的右边界：11-23 海外二卡实测，最后一条「无法核实」的证据若不设界，
# 会一路吞进后面的整份报告正文（满篇「一卡/二卡/基准稿」），被误判成核心
# 剧本材料而漏掉兜底。证据只到本条的「扣分变化」或下一章节标题为止。
_EVIDENCE_END_RE = re.compile(r"扣分变化|本次扣分|^#{1,6}\s", re.M)


def shoot_exec_unknown_items(text):
    """挑出「证据指向拍摄执行材料」的无法核实条目，返回证据文本列表。

    审核对象是剧本，不是成片。模型有时把「关键文书特写」「景别机位」这类
    拍摄执行建议也挂进复查清单，因正文里没有分镜/成片就标「无法核实」，
    再被关卡当成硬性条件未闭环——100 分、必改全闭环仍不放行（海外二卡
    2026-11-23 实测）。这类条目属【仅提示】，不该卡放行。

    只认「本次结论：无法核实」且证据里出现拍摄执行材料、又没有核心剧本
    材料词的条目；两句同时出现时以核心材料为准（真缺基稿的保留待核验）。
    宁可少认不误伤：认不出就不进 hard，与 count_item_labels 同一原则。
    """
    norm = _norm_scores(text)
    heads = [m.start() for m in _ITEM_HEAD_RE.finditer(norm)]
    hits = []
    for i, pos in enumerate(heads):
        end = heads[i + 1] if i + 1 < len(heads) else min(len(norm), pos + 3000)
        seg = norm[pos:end]
        stop = _COUNT_LINE_RE.search(seg)
        if stop:
            seg = seg[:stop.start()]
        verdict = _ITEM_RESULT_RE.search(seg)
        if not verdict or verdict.group(1) != "无法核实":
            continue
        evidence = seg[verdict.end():].strip()
        # 截到本条证据右边界，避免最后一条吞进整份报告正文后误命中核心材料词。
        _ev_end = _EVIDENCE_END_RE.search(evidence)
        if _ev_end:
            evidence = evidence[:_ev_end.start()].strip()
        if (evidence and _SHOOT_MATERIAL_RE.search(evidence)
                and not _CORE_MATERIAL_RE.search(evidence)):
            hits.append(evidence[:200])
    return hits


def recheck_verify(prev_text, new_text, prev_score=None):
    """复查报告的机器校验，返回可直接打印的结论。

    数学、清单和防压分逻辑保留；逐条扣分数字为软提示。
    签名固定为 3 参数（TC-MOD-05 门面签名基线），且**完全不做**本轮正文引文核验：
    历史上所有按 3 参数调用它的判据（含 TC-252-01「problems 必须为空」）都假设
    它只管清单与分数。要核验引文请显式调用 recheck_verify_with_body()。
    """
    return _recheck_verify_core(prev_text, new_text, prev_score,
                                body_text="", run_evidence=False)


def recheck_verify_with_body(prev_text, new_text, prev_score=None, body_text=""):
    """recheck_verify 的带正文版本：额外做本轮正文引文定位软核验。

    证据提示只进 warnings 与机器块独立小节，不进 problems、不进 hard、不改分数。
    """
    return _recheck_verify_core(prev_text, new_text, prev_score,
                                body_text=body_text, run_evidence=True)


def _recheck_verify_core(prev_text, new_text, prev_score=None, body_text="",
                         run_evidence=False):
    math_ok = check_report_math(new_text)
    cnt_lines = parse_recheck_lines(new_text)
    cnt = cnt_lines[-1] if cnt_lines else None
    _flat = _norm_scores(new_text)
    # 200集专线（v2.4.18）：新 8 份词没有【复查对照】章节、没有结尾核对行，
    # 结论与问题清单都在「修改清单与本关结论」表格里。按老八关模板找这三样
    # 必然报「缺章节／缺核对行／没读到维度分」，全是机器没认出来，不是稿子
    # 不合格。这类报告只保留客观算术与逐条对账，不追老结构。
    _is_s200_recheck = bool(_S200_MARK_RE.search(_flat))
    # 条目数按「行首 复查+序号」数，与 count_item_labels 同源，不再用字符集
    # 逐个 in 判断——那种写法只要序号超出字符集就永远数不过 35。
    marks = len(_ITEM_HEAD_RE.findall(_flat))
    prev_n = count_prev_issues(prev_text)
    if prev_score is None:
        prev_score = _report_total(_norm_scores(prev_text))

    problems = []
    # hard = 客观算术/计数错误，与结构不合格同级处理（不计成绩）；
    # problems 里其余条目（缺章节、防压分等主观提醒）保持警告。
    hard = []
    # 证据核验结果单独走 warnings，不进 problems：problems 的语义是「清单／分数
    # 本身有问题」，而引文定位只是「请人工复核」的软提示。混进 problems 会让
    # TC-252-01 这类「历史报告 problems 必须为空」的判据被误伤，也会让机器块
    # 把软提示印成「发现问题」。未提供正文时更不能凭空产出问题。
    if not run_evidence:
        # 3 参数入口：压根没要求核验，warnings 必须为空，机器块也不印这一节。
        evidence_audit = {"status": "skipped", "matched": 0, "misplaced": 0,
                          "stale": 0, "mismatches": 0, "uncertain": 0,
                          "warnings": []}
    elif body_text:
        evidence_audit = verify_recheck_evidence(body_text, new_text)
    else:
        evidence_audit = {"status": "unavailable", "matched": 0, "misplaced": 0,
                          "stale": 0, "mismatches": 0, "uncertain": 0,
                          "warnings": ["调用方未提供本轮正文，未执行引文定位核验"]}
    evidence_warnings = list(evidence_audit.get("warnings") or [])
    items = None
    _LBL = (("fixed", "已修复"), ("partial", "部分修复"),
            ("unfixed", "未修改"), ("unknown", "无法核实"))

    def _sig(d):
        return tuple(d.get(k) for k in ("n", "m", "fixed", "partial", "unfixed", "unknown"))

    if len(cnt_lines) > 1 and len({_sig(d) for d in cnt_lines}) > 1:
        # 报告里写了两版统计，且数值不同：读者不知道该信哪一版，必有一版是错的。
        _desc = "；".join(
            f"第 {i + 1} 处 {d.get('n', '?')} 条（已修复{d.get('fixed', '?')}／"
            f"部分修复{d.get('partial', '?')}／未修改{d.get('unfixed', '?')}／"
            f"无法核实{d.get('unknown', '?')}）"
            for i, d in enumerate(cnt_lines))
        _p = f"报告里有 {len(cnt_lines)} 处核对行且互相矛盾：{_desc}"
        problems.append(_p)
        hard.append(_p)
    if math_ok["error"]:
        problems.append(math_ok["error"])
        hard.append(math_ok["error"])
    elif not math_ok["dims"] and not _is_s200_recheck:
        # 一条维度分都没读到。多半是模型换了写法（表格、全角、加粗都算），
        # 也可能是压根没写维度分。不核对就放过等于没校验，必须说出来。
        problems.append("没读到各维度得分（【XX】x／y 分、【XX】：x/分、【XX】x 分等写法都认），无法核对总分是否等于维度之和")
    elif not math_ok["ok"]:
        _p = (f"维度分加起来 {math_ok['sum']:g} 分"
              + (f"（{math_ok['scale']}）" if math_ok.get("scale") else "")
              + f"，总分写的是 "
              f"{math_ok['total'] if math_ok['total'] is not None else '（没读到）'} 分")
        problems.append(_p)
        hard.append(_p)
    # 章节名模型有时写成「【复查对照】」，有时写成「## 三、复查对照」。
    # 只认带方括号的那种会把规范分节的报告误判成缺章节，复查校验天天报红。
    if "复查对照" not in new_text and not _is_s200_recheck:
        problems.append("缺【复查对照】章节")
    if not cnt and not _is_s200_recheck:
        problems.append("缺结尾核对行（复查清单 N 条｜… ｜上次问题 M 条）")
    elif cnt:
        parts = [cnt.get(k) for k in ("fixed", "partial", "unfixed", "unknown")]
        if all(v is not None for v in parts) and sum(parts) != cnt["n"]:
            _p = (f"核对行自相矛盾：{cnt['n']} 条 ≠ "
                  f"已修复+部分修复+未修改+无法核实 = {sum(parts)}")
            problems.append(_p)
            hard.append(_p)
        if cnt["n"] != marks:
            _p = f"清单写 {cnt['n']} 条，正文只数到 {marks} 个「复查①…」条目"
            _loose = len(_ITEM_LOOSE_RE.findall(_flat))
            if marks == 0:
                # 一个条目都数不到，几乎一定是模型换了编号写法（表格、纯数字、
                # 「第 N 条」…），不是它真把二十几条全漏了。数不到 ≠ 没写：
                # 2026-11-06 两份复查的首次输出就是这样被判死、白烧一次重生成。
                problems.append(
                    f"清单写 {cnt['n']} 条，正文只数到 0 个「复查①…」条目"
                    "（可能换了编号写法），本次未做条目数对账（请人工核对）")
            else:
                problems.append(_p)
                # 「正文漏了条目」要两条证据同时成立：按序号只数到这么多，且用最宽松
                # 的写法去数也不够。只凭序号就判，等于把「模型换了一种编号写法」当成
                # 「少核对了几条」——第 51 条起换阿拉伯数字时必误杀。
                if marks < cnt["n"] and _loose < cnt["n"]:
                    hard.append(_p)
        # 逐条标签 vs 核对行：条目上写「已修复」的有多少条，汇总结论就得写多少条。
        # 只比认得出标签的部分，认不全（模型换写法）就当没这条校验。
        items = count_item_labels(new_text)
        _ex = (items or {}).get("extra")
        _totals = set()
        if items:
            _totals.add(items["n"])
            if _ex:
                _totals.add(items["n"] + _ex["n"])
        # 条目总数对不上时（清单写 12 条、正文 15 条），逐条标签必然也对不上——
        # 那属于「条数不闭合」，上面那条已经说过了。此时再报「标签不一致」等于
        # 用一个错的前提去判人：茹果 2026-11-05 三卡复查就是这么被误杀的。
        if items and cnt["n"] in _totals and all(cnt.get(k) is not None for k, _ in _LBL):
            # 只要有一条标签没认出来，逐条统计就必然比汇总少一条，比下去必假报警。
            # 这种情况只提示人工核对，不判不合格——少判一次远好过诬一次。
            _unread = (items["n"] - items["labeled"]
                       + ((_ex["n"] - _ex["labeled"]) if _ex else 0))
            if _unread > 0:
                problems.append(
                    f"正文有 {_unread} 条复查条目没写「本次结论：已修复/部分修复/未修改/无法核实」，"
                    "本次未做逐条对账（请人工核对结尾汇总数）")
            else:
                # 两种统计口径都算对：只数「复查①…」，或把「补充核验①」也并进清单。
                _cands = [("逐条条目", items)]
                if _ex:
                    _cands.append(("逐条条目＋补充核验", {
                        k: items.get(k) + _ex.get(k) for k, _ in _LBL}))
                _best = min(_cands, key=lambda c: sum(
                    1 for k, _ in _LBL if cnt.get(k) != c[1].get(k)))
                _diff = [(name, cnt.get(k), _best[1].get(k))
                         for k, name in _LBL if cnt.get(k) != _best[1].get(k)]
                if _diff:
                    _p = ("核对行与正文逐条条目统计不一致："
                          + "、".join(f"{name} 汇总写 {a} 条、{_best[0]}只有 {b} 条"
                                      for name, a, b in _diff)
                          + f"（正文共 {items['n']} 条复查条目"
                          + (f"、另 {_ex['n']} 条补充核验" if _ex else "") + "）"
                          + "，仅提示人工核对，本次不据此判不合格")
                    problems.append(_p)
                    # 这里曾经 hard.append，是「校验规则比材料写法更严」的第三次复发：
                    # 条数已经闭合（22=22、20=20），只是模型在核对行和逐条里对同一条
                    # 问题的归类不同（已修复 / 部分修复本就是主观判断，一条里同时出现
                    # 两个词更是常见）。2026-11-06 两份复查因此被判结构不合格、不计成绩，
                    # 还各触发一次重生成。差异留在报告里给复核人看，但不拿来否决成绩。
                    # 真正的造假由「核对行自相矛盾」「维度分≠总分」两道硬校验守住。
        if prev_n and cnt["m"] < prev_n:
            problems.append(f"上次报告里有 {prev_n} 处必须修改，本次只认了 {cnt['m']} 条")
        # 部分修复／未修改条目必须给出上次→本次的具体扣分数字（_recheck.md 四、3）。
        # 只告警、不判 hard：写不出数字可能是模型换了写法，机器不替它下结论。
        if not _is_s200_recheck:
            _vague = vague_delta_items(new_text)
            if _vague:
                problems.append(
                    f"复查清单有 {len(_vague)} 条部分修复／未修改条目的「扣分变化」"
                    f"没给出具体数字（如 {_vague[0][0]}「{_vague[0][1]}」）："
                    "按复查规则，部分修复只按残留缺陷扣分、分数变动必须有逐条扣分"
                    "增减对应，请逐条写明「上次扣X分→本次扣Y分」")
        # 未闭环条目 + 全维度满分：11-10 国内二卡复查给过 100 分「直接通过」，
        # 核对行同时写着「部分修复 1｜未修改 2」。按 _recheck.md 四、13/14，
        # 这两类条目必须按残留缺陷／原标准扣分，不该全满分。只提示、不判 hard：
        # 条目上次是否本就没扣分，由复核人看报告判断，机器不替它下结论
        # （v2.1.21 的教训：别把「我没认出来」变成「你不合格」）。
        _unclosed = (cnt.get("partial") or 0) + (cnt.get("unfixed") or 0)
        _full = math_ok.get("full_sum") or 0
        if _unclosed > 0 and _full > 0 and math_ok["sum"] >= _full - 0.5:
            # v2.5.2（Andy 12-09 实测）：若所有未修改／部分修复条目均明确标注为 0 分可选优化项
            # （不含「必须修改」），全维度满分完全自洽，不再误报警告。
            _u_heads = [m.start() for m in _ITEM_HEAD_RE.finditer(_flat)]
            _u_segs = []
            for _ui, _upos in enumerate(_u_heads):
                _uend = _u_heads[_ui + 1] if _ui + 1 < len(_u_heads) else min(len(_flat), _upos + 2500)
                _useg = _flat[_upos:_uend]
                _ustop = _COUNT_LINE_RE.search(_useg)
                if _ustop:
                    _useg = _useg[:_ustop.start()]
                _uhit = _ITEM_RESULT_RE.search(_useg)
                if _uhit and _uhit.group(1) in ("部分修复", "未修改"):
                    _u_segs.append(_useg)
            _all_opt_zero = (
                len(_u_segs) == _unclosed
                and all(
                    not _has_must_tag(s) and "必须修改" not in s
                    and re.search(r"(?:上次(?:该项)?扣\s*0\s*分|不扣分|0\s*分项|可选优化|优化建议)", s)
                    for s in _u_segs
                )
            )
            if not _all_opt_zero:
                problems.append(
                    f"复查清单仍有 {_unclosed} 条部分修复／未修改，却给出各维度全满分"
                    f"（{math_ok['sum']:g}/{_full:g}）；按复查规则须按残留缺陷／原标准扣分，"
                    "请核对【主要扣分原因】并重新打分")
        # 反过来的自相矛盾（v2.2.6）：各维度全满分、总分 100，结论却不是「直接通过」。
        # 11-12 国内一卡实测：清单 3 条全判已修复、零新发现、8 个维度满分，唯一理由
        # 写「逐集字符数尚未可靠统计，100 分为暂计结果」→ 关卡不放行，作者白耗一次
        # 机会。只进 problems、不判 hard：结论该不该改由复核人定，机器不替它下结论。
        _full2 = math_ok.get("full_sum") or 0
        _unclosed2 = ((cnt.get("partial") or 0) + (cnt.get("unfixed") or 0)
                      if cnt else 0)
        # 有「部分修复／未修改」时，满分配「修改后复审」是对的（硬性条件未闭环），
        # 由上面那条提示管；这里只管「清单全闭环、零新发现却仍拦」这一种。
        if _full2 > 0 and math_ok["sum"] >= _full2 - 0.5 and _unclosed2 == 0:
            _v = report_verdict(new_text)
            if _v.get("verdict") not in ("pass", "unknown"):
                _tot = math_ok["total"]
                problems.append(
                    f"各维度全满分（{math_ok['sum']:g}/{_full2:g}）"
                    + (f"、总分 {_tot:g} 分" if _tot is not None else "")
                    + "，【最终审核结论】却写成「"
                    + _VERDICT_NAMES.get(_v.get("verdict"), "未写明最终结论")
                    + "」——分数与结论自相矛盾：检查项未完成必须落到最直接对应的"
                    "维度实扣，不得满分后另拦结论；清单已全部闭环、无影响放行的新问题时"
                    "应写「直接通过」。篇幅字数由脚本精确统计随送审信息提供，"
                    "不构成未完成事项")
                # v2.4.9：上面这条以前只进 problems（警告），于是模型写完
                # 「满分 + 拍摄执行建议无法核实 + 修改后复审」照样过关，作者
                # 背着 100 分不放行、当天两次机会全耗光（海外二卡 11-23 实测）。
                # 现在只有一种情形升级为 hard 触发重生成：无法核实的条目证据
                # 明确指向拍摄执行材料（分镜/成片/特写/景别），且不含核心剧本
                # 材料词。真缺一卡基稿的无法核实不在此列——那才是合法的待核验。
                # 升级条件刻意叠满全满分+全闭环，宁可漏判不误伤（v2.1.21/v2.2.6
                # 的教训：别把「我没认出来」变成「你不合格」）。
                _shoot = shoot_exec_unknown_items(new_text)
                if _shoot:
                    _p = (
                        f"拍摄执行类建议（{_shoot[0][:40]}）的「无法核实」不构成硬性条件"
                        "未闭环：审核对象是剧本文本，分镜/成片/特写等拍摄执行材料"
                        "本就不在核验范围，缺了不得据此判「修改后复审」。"
                        "清单其余必改项已全部闭环、各维度满分时结论应写「直接通过」")
                    problems.append(_p)
                    hard.append(_p)
        # 防压分校准（仅上次 85～90 分时生效）：全部修复却仍低于 90，
        # 除非报告说清了质量未达标的依据，否则就是惯性压分。
        if (prev_score is not None and 85 <= prev_score < 90
                and cnt["n"] > 0 and cnt.get("fixed") == cnt["n"]
                and math_ok["total"] is not None and math_ok["total"] < 90):
            problems.append(
                f"防压分校准：上次 {prev_score:g} 分（85～90 区间）且 {cnt['n']} 条问题全部已修复，"
                f"本次总分仍为 {math_ok['total']:g}（低于 90）——"
                "必须在一致性声明里写明质量仍未达标的逐条依据，写不出就是惯性压分，评分不成立")
    return {"problems": problems, "hard": hard, "count": cnt, "marks": marks,
            "items": items, "lines": cnt_lines,
            "prev_items": prev_n, "math": math_ok, "prev_score": prev_score,
            "evidence_audit": evidence_audit,
            # 证据定位提示单独暴露给调用方（不判 hard、不改分数），
            # 与 problems 里的汇总行同源，方便上层按需取用。
            "warnings": evidence_warnings}


def _machine_block(ver, prev):
    """复查报告末尾的机器校验块。明确标注是脚本算的，不是模型结论。"""
    cnt = ver["count"] or {}
    math = ver["math"]
    total = f"{math['total']:g}" if math["total"] is not None else "（未读到）"
    lines = [
        "【复查机器校验】（脚本生成，非审核输出；下次复查时会自动剔除）",
        f"- 基线：{prev['path'].name}"
        + (f" · 上次 {prev['score']:g} 分" if prev["score"] is not None else ""),
        f"- 上次点名必须修改：{ver['prev_items']} 处",
        f"- 本次清单：{cnt.get('n', '（未读到）')} 条，正文条目 {ver['marks']} 个"
        + (f"（已修复 {cnt['fixed']}／部分修复 {cnt['partial']}／"
           f"未修改 {cnt['unfixed']}／无法核实 {cnt['unknown']}）"
           if all(k in cnt for k in ("fixed", "partial", "unfixed", "unknown")) else ""),
        f"- 维度分合计：{math['sum']:g} 分／总分 {total} 分"
        + ("（一致）" if math["ok"] else "（不一致，说明报告里的分数加减有误）")
        + (f"\n- 折算：{math['scale']}" if math.get("scale") else ""),
    ]
    if ver.get("lines") and len(ver["lines"]) > 1:
        lines.append(f"- 核对行出现 {len(ver['lines'])} 处（以最后一处为准）")
    _items = ver.get("items")
    if _items:
        lines.append(
            f"- 逐条条目统计：{_items['n']} 条中已认 {_items['labeled']} 条"
            f"（已修复 {_items['fixed']}／部分修复 {_items['partial']}／"
            f"未修改 {_items['unfixed']}／无法核实 {_items['unknown']}）")
    if ver["problems"]:
        lines.append("- 发现问题：")
        lines += [f"  · {pb}" for pb in ver["problems"]]
    else:
        lines.append("- 结论：清单闭环、分数自洽")
    # 本轮正文引文定位：单独成节，只提示不改分。放进「发现问题」会把软提示
    # 印成结论问题，也会让历史报告的 problems 判据被误伤（TC-252-01）。
    _audit = ver.get("evidence_audit") or {}
    if _audit.get("status") == "checked":
        lines.append(
            f"- 本轮正文证据定位（软提示，不改变分数或结论）：命中 {_audit.get('matched', 0)}，"
            f"疑似集数错位 {_audit.get('misplaced', 0)}，"
            f"疑似旧稿引文 {_audit.get('stale', 0)}，"
            f"无法自动确认 {_audit.get('uncertain', 0)}")
        lines += [f"  · {w}" for w in (_audit.get("warnings") or [])[:12]]
    elif _audit.get("status") == "unavailable":
        lines.append("- 本轮正文证据定位：未执行（未提供可分集的本轮正文），本次报告引文未经机器核对")
    return "\n".join(lines) + "\n"

# ---------------- 报告结构机器校验 ----------------
# 审核词规定的固定报告结构里，评分块（【XX总分】＋【评分等级】＋各维度分）必须
# 统一放在「二、整体结论」章节内（二卡为「二、整体审核结论」）。实测出现过模型把
# 评分挪进后面的专项章节（选题报告把评分放进「五、对标迭代&爽感评估」），导致
# 资料库里的报告版式和使用方要求的固定格式不一致。这里在出稿后机器核对，错位即
# 警告并自动上报，报告本体附违规说明。
SCORE_TOKENS = {
    "topic": "选题总分", "card1": "一卡总分", "card2": "二卡总分", "full": "完本总分",
    "topic_cn": "选题总分", "card1_cn": "一卡总分", "card2_cn": "二卡总分", "full_cn": "完本总分",
}
# 井号可有可无：两个二卡审核词的十三部分报告结构全是纯文本标题
# 「二、整体审核结论」，模型照着写反而被判「未找到章节标题」。
# 下一个章节的边界只认「像标题的短行」，否则正文里行首的「一、」列表会
# 提前截断评分章节，维度分又被少数几个。
_SCORE_SEC_RE = r"^(?:#{1,4}\s*)?二\s*、\s*整体(?:审核)?结论"
_ANY_SEC_RE = r"^(?:#{1,4}\s*)?[一二三四五六七八九十]+、[^\n]{0,60}"


def format_rule_text(flow_key):
    """system 末尾追加的输出格式硬约束（与 format_verify 的机器校验一一对应）。"""
    tok = SCORE_TOKENS.get(flow_key)
    if not tok:
        return ""
    sec_name = ("二、整体审核结论" if flow_key in ("card2", "card2_cn")
                else "二、整体结论")
    return "\n".join([
        "---",
        "",
        "## 输出格式硬约束（发布方机器自动核对，违反即判报告结构不合格）",
        f"- 固定章节「{sec_name}」必须存在；评分块——【{tok}】XX／100分、【评分等级】、"
        "各维度得分——必须整体放在该章节内，不得挪到其他任何章节。",
        f"- 总分行写法固定为【{tok}】XX／100分（全角斜杠）；评分等级行写法固定为【评分等级】，"
        "档位用审核词规定的名称。",
        "- 章节顺序保持审核词规定的固定报告结构，不新增、不合并、不改章节名。",
    ])


def coverage_rule_text(recheck, flow_key=""):
    """v2.2.1 A+B：按首次／复查分流的执行口径，追加在 system prompt 末尾。

    11-11 微信反馈 + 11-12 国内选题复查实证：第 1 次只列主要问题，作者改完，
    第 2 次冒出「本次改动引入」的新问题并计入评分，90 分仍判修改后复审、
    第 2 次结束当天锁定 → 循环。规则本体在 _gates.md 第九节与 _recheck.md
    四、5，这里只把「第 1 次是唯一一次全量审核」等系统侧硬事实讲清楚，
    避免模型把「漏报」当成新一轮可以随便挑的毛病。
    200 集专线（v2.4.19）：新 8 份词无 _gates.md 第九节 / _recheck.md 四、5 /
    全量覆盖声明，对 s200_* 剥除老章节引用，只保留系统侧硬事实。
    """
    if str(flow_key or "").startswith("s200_"):
        if recheck:
            return "\n".join([
                "---",
                "",
                "## 复查口径｜新问题分级",
                "- 上次清单是本次唯一基线。上次报告没有列出的问题，属于审稿方上一轮漏报，"
                "只作提示，不扣分、不得据此阻断放行或写「修改后再审」。",
                "- 只有能写清「引入位置」（本次哪一处改动、第几集第几场、哪句原文）"
                "且属于实质硬伤／阻断级的**可影响放行的新问题**，才可计入评分与放行判据；"
                "判不准的一律按「仅提示」处理。",
                "- 上次清单全部「已修复」且无可影响放行的新问题时，按审核词原有维度与 "
                "90 分线如实给分，不得另找理由卡分。90 分通过线、维度权重、阻断项条件、"
                f"每关每天 {gate_cap()} 次机会都不变（次数以【送审信息】为准）。",
            ])
        return "\n".join([
            "---",
            "",
            "## 首次审核｜唯一一次全量审核",
            f"- 本关今日共 {gate_cap()} 次机会（以【送审信息】为准，不得以「每天只有 2 次」"
            "为由拒绝出分）。第 1 次是**唯一一次全量审核**，其后各次只核对上次清单"
            "是否闭环。请按审核词**全部检查维度**逐集逐项通读，把本次发现的"
            "**全部不达标事项**（含次要问题、优化建议）一次列全，不得留待下轮再提。",
            "- **本轮未列出的问题，后续复查不得作为阻断通过的新问题提出**"
            "（只作「仅提示」）。不要把问题留到下一轮，也不要只挑最严重的几条。",
            f"- 90 分通过线、评分维度与权重、阻断项条件、每关每天 {gate_cap()} 次机会、"
            "防规避与当天锁定都不变，本条只约束「一次列全」。",
        ])
    if recheck:
        return "\n".join([
            "---",
            "",
            "## 复查口径｜新问题分级（与 _recheck.md 四、5 一致）",
            "- 上次清单是本次唯一基线。上次报告没有列出的问题，属于审稿方上一轮漏报，"
            "只作提示，不扣分、不列【必须修改】、不得据此写「修改后复审」。",
            "- 只有能写清「引入位置」（本次哪一处改动、第几集第几场、哪句原文）"
            "且属于实质硬伤／一票否决级的**可影响放行的新问题**，才可计入评分与放行判据；"
            "判不准的一律按「仅提示」处理。",
            "- 上次清单全部「已修复」且无可影响放行的新问题时，按审核词原有维度与 "
            "90 分线如实给分，不得另找理由卡分。90 分通过线、维度权重、一票否决、"
            f"每关每天 {gate_cap()} 次机会都不变（次数以【送审信息】为准）。",
        ])
    return "\n".join([
        "---",
        "",
        "## 首次审核｜唯一一次全量审核（与 _gates.md 第九节一致）",
        f"- 本关今日共 {gate_cap()} 次机会（以【送审信息】为准，不得以「每天只有 2 次」"
        "为由拒绝出分）。第 1 次是**唯一一次全量审核**，其后各次只核对上次清单"
        "是否闭环。请按审核词**全部检查维度**逐集逐项通读，把本次发现的"
        "**全部不达标事项**（含次要问题、建议修改、可选优化）一次列全，不得留待下轮再提。",
        "- **本轮未列出的问题，后续复查不得作为阻断通过的新问题提出**"
        "（按 _recheck.md 四、5 归为「仅提示」）。不要把问题留到下一轮，也不要只挑最严重的几条。",
        "- 报告结尾写一行「全量覆盖声明：本次已按全部检查维度逐集通读，"
        "除本清单外无其他需修改事项」。这行据实填写；脚本只做提示，"
        "不因措辞不同判报告不合格。",
        f"- 90 分通过线、评分维度与权重、一票否决条件、每关每天 {gate_cap()} 次机会、"
        "防规避与当天锁定都不变，本条只约束「一次列全」。",
    ])


# 全量覆盖声明的常见写法。只用于给一句提醒，绝不拿来判合格。
_COVERAGE_DECL_PATS = (
    "全量覆盖声明", "已按全部检查维度", "逐集通读", "除本清单外无其他需修改事项",
)


def material_rule_text(base_count, flow_key):
    """v2.2.2：完本关「基稿 ≠ 完本稿前文」的客观事实，只追加口径说明。

    11-12 实证：送审 = 三卡 21—60 集正文 + 一卡、二卡两份已过审基准稿，
    审核词硬性条件 ⑭ 却被读成「还要一份完本稿自己的第 1—20 集」用于逐字
    比对；该对象在送审结构里不存在，于是 100 分、零新发现仍判「修改后复审」。
    这里仅把材料角色讲清楚，**纯新增**：不改任何既有分支、校验或放行逻辑；
    非完本流程、没有基稿时返回空串，其余六道流程的 prompt 一个字都不会变。
    """
    if flow_key not in ("full", "full_cn") or not base_count:
        return ""
    return (
        "\n\n---\n\n"
        "【材料角色｜脚本已核验的事实】\n\n"
        f"本次送审的待审正文为当前关卡正文，另提供 {base_count} 份已过审基准稿"
        "（一卡、二卡）。基准稿的用途是核对后续剧情是否与之冲突，不是待审正文的"
        "前文副本；当待审正文本来就不含对应前文集数时，不存在一个独立的"
        "「完本稿第 1—20 集」可供比对，因此不得写成「无法完成版本差异核验」，"
        "也不得把「完本稿前文版本差异」「正式付费配置」「逐集及全本字数统计」"
        "列为未闭环硬性条件或【必须修改】。这些【待补充核验事项】只作事实提示，"
        "不影响出分，也不影响是否直接通过。其余硬性条件与必须修改项均已闭环、"
        "总分达到 90 分时，照审核词如实写「直接通过」。"
        "若待审正文确实含完整前文版本，仍按审核词原文逐字核对。")


# 仅这些流程随正文提供字数事实，篇幅标准由各自审核词规定。
_FLOW_LENGTH = frozenset({"card1_cn", "card2_cn", "full_cn", "card2", "full"})

# 集标：第1集 / 第 12 集 / 第十二集。**只认这几种**；认不出就退化为只报
# 全本总量，绝不因为「脚本没认出来」去提示判不合格（v2.1.21 的教训）。
_EP_LABEL_RE = re.compile(r"第\s*(?:([0-9]{1,4})|([一二三四五六七八九十百零]{1,6}))\s*集")
_CN_DIGIT = {"零": 0, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5,
             "六": 6, "七": 7, "八": 8, "九": 9}


def _cn_num(s):
    """「十二」「二十」「一百零二」转整数；认不出返回 0。"""
    total, cur = 0, 0
    for ch in s or "":
        if ch in _CN_DIGIT:
            cur = _CN_DIGIT[ch]
        elif ch == "十":
            total += (cur or 1) * 10
            cur = 0
        elif ch == "百":
            total += (cur or 1) * 100
            cur = 0
    return total + cur


def _nonspace_len(text):
    """篇幅统计口径：正文非空白字符（含标点），与审核词第一条一致。"""
    return len(re.sub(r"\s+", "", text or ""))


def _ep_spans(body):
    """按集标切分正文，返回 [(集号, 该集正文)]；认不出给空列表。

    三道过滤，全部是为了「认不出就少说，别硬说」：
    1. 只认位于行首的集标——行中间的「承接第 3 集结尾」是引用，不是分集；
    2. 只认集号严格递增的序列——防止引用先于真正的集标出现；
    3. 段落中位长度不足 200 字判为目录/分集清单，整段弃用。
    """
    cand = []
    for m in _EP_LABEL_RE.finditer(body):
        line_start = body.rfind("\n", 0, m.start()) + 1
        if body[line_start:m.start()].strip():
            continue
        num = int(m.group(1)) if m.group(1) else _cn_num(m.group(2))
        if num > 0:
            cand.append((num, m.start(), m.end()))
    picked, last = [], 0
    for num, start, end in cand:
        if num > last:
            picked.append((num, start, end))
            last = num
    if len(picked) < 2:
        return []
    spans = []
    for i, (num, _start, end) in enumerate(picked):
        stop = picked[i + 1][1] if i + 1 < len(picked) else len(body)
        spans.append((num, body[end:stop]))
    lens = sorted(_nonspace_len(t) for _n, t in spans)
    if lens[len(lens) // 2] < 200:
        return []
    return spans


def base_scope_mismatch(body, bases):
    """基稿和送审正文是同一段内容 → 材料角色对错了位置，调模型之前就拦。

    2026-11-16 实证（海外三卡《救赎契约》）：送审指令里三个文件依次是「一卡 /
    二卡8-20集 / 三卡21-60集」，实际传参把三卡填进了第二个 `--base`、二卡没传。
    脚本按 `--base` 的先后贴标签，于是「二卡正式过审基准＝第21—60集」与待审正
    文完全同一范围：模型没有「二卡之后新增正文」可审，第8—20集被判「未提供」，
    各维度全给满分、只在篇幅扣 1 分 → 99 分却写「修改后复审」不放行。作者以为
    自己的文档坏了（原话「我发给他之前检查的还是正常的」），其实一个字没动。

    判据只取确定性高的两条，认不出集标一律放行（不许把「我没认出来」变成
    「你不合格」）：
      1. 正文不是从第 1 集开始时——基稿与正文集号区间有重叠，或基稿整个跑在
         正文后面（前后卡顺序倒了），都判对错位置；
      2. 完本正文从第 1 集开始时只拦「基稿与正文完全同区间」：完本重读全本本来
         就会与一卡、二卡前缀重叠，那种重叠是合法的。
    """
    s_spans = _ep_spans(body)
    if not s_spans:
        return None
    s_lo, s_hi = s_spans[0][0], s_spans[-1][0]
    for label, text in (bases or []):
        if _APPLY_BASE_WORD in label:
            # 申报表不是分集正文，里面「第1—10集／第11—200集」是范围说明。
            # 按分集区间去比对会把合规申报表误判成材料角色错位，直接跳过。
            continue
        b_spans = _ep_spans(text)
        if not b_spans:
            continue
        b_lo, b_hi = b_spans[0][0], b_spans[-1][0]
        overlap = not (b_hi < s_lo or b_lo > s_hi)
        if s_lo == 1:
            bad = (b_lo == s_lo and b_hi == s_hi)
        else:
            bad = overlap or b_lo > s_lo
        if not bad:
            continue
        return (f"材料角色对不上：{label}读到的是第 {b_lo}—{b_hi} 集，"
                f"而送审正文也是第 {s_lo}—{s_hi} 集。\n"
                f"  两个范围重叠，说明这一份其实不是「{label}」——多半是把同一份稿子"
                "同时填进了正文和基稿的位置，或者漏传了真正的那一卡。\n"
                "  没有调用审核，也没有扣今天的机会。把上一卡的文件放到对应的 --base，"
                "重跑即可。\n"
                "  正确写法：--script <本关正文> --base <一卡> --base <二卡>（顺序不可换）。")
    return None


def length_facts_text(body, flow_key):
    """仅提供脚本实测值，沿用报告校对的非空白字符口径。"""
    body = str(body or "")
    if flow_key not in _FLOW_LENGTH or not body.strip():
        return ""
    lines = ["", "", "【篇幅｜脚本已核验的事实】（非空白字符，含标点）",
             f"正文总字数：{_nonspace_len(body):,} 字"]
    widths = [_nonspace_len(text) for _, text in _ep_spans(body)]
    if widths:
        lines.extend([
            f"识别到集标：{len(widths)} 集",
            f"单集最少：{min(widths):,} 字",
            f"单集最多：{max(widths):,} 字",
            f"平均每集：{sum(widths) // len(widths):,} 字",
        ])
    else:
        lines.append("未识别到可用集标")
    return "\n".join(lines)


# 【篇幅】行里的数字（半角/全角、带不带千分位都认）。
_LEN_NUM = r"[0-9０-９][0-9０-９,，]*"
_LEN_TOTAL_RE = re.compile(r"(正文\s*)(" + _LEN_NUM + r")(\s*字)")
_LEN_AVG_RE = re.compile(r"(均值\s*)(" + _LEN_NUM + r")(\s*字)")
_LEN_SPAN_RE = re.compile(
    r"((?:逐集(?:字数)?|单集字数)(?:范围)?(?:为|是|：|:)?\s*)"
    r"(" + _LEN_NUM + r")(\s*[—–~\-]\s*)(" + _LEN_NUM + r")(\s*字)")


def _len_int(s):
    return int(re.sub(r"\D", "", str(s).translate(_SCORE_TABLE)) or 0)


def reconcile_length_facts(report, body, key):
    """报告【篇幅】数字与脚本统计不一致时，落盘前归一到脚本数。

    字数从来不交给模型数——脚本已把精确事实注入 prompt，报告里再出现第二套
    数字就是自相矛盾。2026-11-26 国内三卡报告写 33,064、脚本统计 35,124，
    当日第四次同类上报。这里只改数字，不改审核标准、不替模型下「是否超区间」
    的结论；认不出的流程、没有【篇幅】行、数字已一致都原样返回。

    返回 (报告文本, 归一说明)；说明为空表示没动过正文。
    """
    text = str(report or "")
    if key not in _FLOW_LENGTH or "【篇幅】" not in text:
        return text, ""
    body = str(body or "")
    if not body.strip():
        return text, ""

    total = _nonspace_len(body)
    spans = _ep_spans(body)
    avg = min_w = max_w = None
    if spans:
        widths = [_nonspace_len(t) for _n, t in spans]
        avg, min_w, max_w = sum(widths) // len(widths), min(widths), max(widths)

    changed = False
    out = []
    for line in text.splitlines(keepends=True):
        if "【篇幅】" not in line:
            out.append(line)
            continue

        def _sub_num(m, value):
            nonlocal changed
            if _len_int(m.group(2)) == value:
                return m.group(0)
            changed = True
            return m.group(1) + f"{value:,}" + m.group(3)

        nl = _LEN_TOTAL_RE.sub(lambda m: _sub_num(m, total), line)
        if avg is not None:
            nl = _LEN_AVG_RE.sub(lambda m: _sub_num(m, avg), nl)

            def _sub_span(m):
                nonlocal changed
                if (_len_int(m.group(2)) == min_w
                        and _len_int(m.group(4)) == max_w):
                    return m.group(0)
                changed = True
                return (m.group(1) + f"{min_w:,}" + m.group(3)
                        + f"{max_w:,}" + m.group(5))

            nl = _LEN_SPAN_RE.sub(_sub_span, nl)
        out.append(nl)

    if not changed:
        return text, ""
    fixed = "".join(out).rstrip("\n") + (
        "\n\n【篇幅核对】以上篇幅数字已按脚本对送审正文的统计归一"
        "（非空白字符含标点）；区间判定以送审信息里的"
        "【篇幅｜脚本已核验的事实】为准。\n")
    return fixed, "篇幅数字已按脚本统计归一"


_TS_HEADER_SEP_RE = re.compile(r"\r?\n---\r?\n")
_TS_TITLE_DATE_RE = re.compile(
    r"([—\-]{1,2})(20\d{2}-\d{2}-\d{2}|20\d{6})(?=\s*$|\s*[（(])")
_TS_LINE_RE = re.compile(
    r"^(\s*(?:[-*•·]\s+)?(?:\*\*)?【?审核时间】?(?:\*\*)?)(\s*[：:]\s*|\s+)(.+?)(\s*)$")
_TS_BODY_STOP_RE = re.compile(
    r"^\s*(?:[#*]*\s*)?(?:第[一二三四五六七八九十]+大项|[一二三四五]、|【复查对照】|\|\s*:?---)")


def reconcile_review_time(report, ts, key=""):
    """落盘前把 200 集模型正文头部自编的「审核时间」归一到脚本权威时间 ts。

    仅作用于 s200_*（或未传 key 时含「评分汇总／本轮总分」的新格式报告），
    跳过脚本头与首个 --- 之前内容，只扫模型正文头部窗口（遇到正文大项即停），
    绝不触碰「上次审核时间」与正文引述，老八关逐字不变。
    """
    text = str(report or "")
    ts_s = str(ts or "").strip()
    if not ts_s:
        return text, ""
    if key:
        if not str(key).startswith("s200_"):
            return text, ""
    elif not _S200_MARK_RE.search(text):
        return text, ""

    prefix, model_body = "", text
    sep = _TS_HEADER_SEP_RE.search(text)
    if sep:
        head_cand = text[:sep.start()]
        if (len(head_cand.splitlines()) <= 18
                and "- 剧本文件：" in head_cand
                and "- 审核时间：" in head_cand):
            prefix = text[:sep.end()]
            model_body = text[sep.end():]

    day_dash = ts_s[:10]
    day_compact = day_dash.replace("-", "")
    changed = False
    stopped = False
    non_empty = 0
    out = []

    for idx, ln in enumerate(model_body.splitlines(keepends=True)):
        if not stopped:
            eol = ln[len(ln.rstrip("\r\n")):]
            core = ln[:len(ln) - len(eol)]
            stripped = core.strip()
            if idx >= 30 or _TS_BODY_STOP_RE.match(stripped):
                stopped = True
            else:
                m_line = _TS_LINE_RE.match(core)
                if m_line:
                    val = m_line.group(3).strip().rstrip("。.")
                    if val != ts_s:
                        core = m_line.group(1) + m_line.group(2) + ts_s + m_line.group(4)
                        ln = core + eol
                        changed = True
                elif stripped:
                    non_empty += 1
                    if non_empty <= 5:
                        m_tit = _TS_TITLE_DATE_RE.search(core)
                        if m_tit:
                            cur_d = m_tit.group(2)
                            want_d = day_dash if "-" in cur_d else day_compact
                            if cur_d != want_d:
                                core = (core[:m_tit.start(2)] + want_d
                                        + core[m_tit.end(2):])
                                ln = core + eol
                                changed = True
        out.append(ln)

    if not changed:
        return text, ""
    return prefix + "".join(out), f"模型头部审核时间已按脚本时间归一（{ts_s}）"


_S200_SCORE_LABELS = {
    "s200_apply": "申报表总分",
    "s200_card1": "一卡总分",
    "s200_30": "11-30集总分",
    "s200_60": "31-60集总分",
    "s200_90": "61-90集总分",
    "s200_120": "91-120集总分",
    "s200_160": "121-160集总分",
    "s200_200": "161-200集总分",
}
_S200_FMT_DONE_RE = re.compile(r"^\s*#{1,4}\s*二\s*、\s*整体结论（评分汇总）", re.M)
_S200_FMT_STOP_RE = re.compile(
    r"^\s*(?:(?:#{1,4}\s*)?(?:第[一二三四五六七八九十]+大项|[一二三四五六七八九十]+、)"
    r"|\d+[.、．]\s*(?:十个一卡|共用剧情|修改要求)|【复查对照】|\|\s*:?---)"
)
_S200_DROP_FIELDS = (
    "剧本文件", "送审文件／材料", "送审文件/材料", "送审文件", "送审材料",
    "审核时间", "基稿", "本轮性质", "关卡准入", "关卡状态",
    "机会及锁定状态", "审核次数",
)
_S200_SCOPE_FIELDS = ("审核依据与范围", "审核范围", "实读范围")
_S200_PASS_FIELDS = ("通过标准", "过关线")
_S200_VERDICT_FIELDS = ("报告结论", "本轮结论", "本关结论", "最终结论", "【最终审核结论】")


def _fmt_s200_num(val):
    try:
        fv = float(val)
    except (TypeError, ValueError):
        return str(val)
    return str(int(fv)) if fv == int(fv) else f"{fv:g}"


def _split_s200_field(line):
    """把头部字段行拆成 (字段名, 值)；非字段行返回 ('', stripped)。"""
    s = line.strip()
    s = re.sub(r"^(?:[-*•·]\s+)", "", s)
    s_clean = s.replace("**", "").strip().rstrip("\\").strip()
    for name in (
        _S200_DROP_FIELDS + _S200_SCOPE_FIELDS + ("评分汇总", "本轮总分")
        + _S200_PASS_FIELDS + _S200_VERDICT_FIELDS
    ):
        if not s_clean.startswith(name):
            continue
        rest = s_clean[len(name):]
        if rest and rest[0] not in "：: \t／/":
            continue
        if rest and rest[0] in ("／", "/") and name == "送审文件":
            continue
        val = rest.lstrip("：: \t").strip()
        return name, val
    return "", s


def reformat_s200_report(report, key=""):
    """增强版 C 方案：落盘前把 200 集报告模型头部去重并将评分汇总移至整体结论位。

    不动 8 份审核词原文，仅在 s200_* 头部含「评分汇总／本轮总分」时确定性重排：
    - 保留脚本头与首个 --- 不变；
    - 剔除模型重复输出的剧本文件/审核时间/基稿/本轮性质/关卡准入/关卡状态等元信息；
    - 把审核范围移入「## 一、审核范围」，把总分/真实维度/通过标准/报告结论移入
      「## 二、整体结论（评分汇总）」，用【XX总分】【维度】样式对齐老海外一卡观感；
    - 从正文大项/编号表格起全部原样保留，且保证前后 score/verdict/math 解析一致、幂等。
    """
    text = str(report or "")
    if key:
        if not str(key).startswith("s200_"):
            return text, ""
    elif not _S200_MARK_RE.search(text):
        return text, ""

    prefix, model_body = "", text
    sep = _TS_HEADER_SEP_RE.search(text)
    if sep:
        head_cand = text[:sep.start()]
        if (len(head_cand.splitlines()) <= 18
                and "- 剧本文件：" in head_cand
                and "- 审核时间：" in head_cand):
            prefix = text[:sep.end()]
            model_body = text[sep.end():]

    if _S200_FMT_DONE_RE.search(model_body[:600]):
        return text, ""

    lines = model_body.splitlines(keepends=True)
    first_non_empty = next((ln.strip() for ln in lines if ln.strip()), "")
    if first_non_empty.startswith("【复查对照】"):
        return text, ""

    stop_idx = len(lines)
    for idx, ln in enumerate(lines):
        if idx >= 40 or _S200_FMT_STOP_RE.match(ln.strip()):
            stop_idx = idx
            break

    head_lines = lines[:stop_idx]
    rest_body = "".join(lines[stop_idx:]).lstrip("\r\n")
    head_blob = "".join(head_lines)
    if not _S200_MARK_RE.search(head_blob):
        return text, ""

    titles = []
    seen_field = False
    scope_lines = []
    dims = []
    seen_dims = set()
    total_val = None
    score_pending = False
    pass_stds = []
    verdicts = []
    legacy_verdicts = []
    status_blocks = []
    extra_lines = []

    for raw_ln in head_lines:
        core = raw_ln.strip().rstrip("\\").strip()
        if not core:
            continue
        fname, fval = _split_s200_field(core)
        if not fname:
            # 没归入固定字段的非空行：出现字段前视作报告标题；之后视作补充结论/散文
            plain = core.lstrip("# ").strip()
            if not seen_field and len(plain) <= 80 and "评分汇总" not in plain and "总分" not in plain:
                titles.append(plain)
            else:
                extra_lines.append(core)
                if total_val is None:
                    tm = _TOTAL_INLINE_RE.search(_norm_scores(core))
                    if tm:
                        total_val = extract_score(tm.group(0))
            continue

        seen_field = True
        if fname in _S200_DROP_FIELDS:
            if fname == "关卡状态" and _S200_BLOCK_RE.search(fval):
                status_blocks.append(fval)
            continue
        if fname in _S200_SCOPE_FIELDS:
            if fval:
                scope_lines.append(fval)
            continue
        if fname == "评分汇总":
            norm_v = _norm_scores(fval)
            dims.extend(_dim_parts(norm_v, _DIM_RE_INLINE, seen_dims, meta_re=_DIM_META_RE))
            tm = _TOTAL_INLINE_RE.search("总分" + norm_v if norm_v.startswith("：") else norm_v)
            if tm:
                tv = extract_score(tm.group(0))
                if tv is not None:
                    total_val = tv
            elif re.search(r"总分\s*[：:]?\s*(\d{1,3}(?:\.\d)?)\s*[／/]\s*100", norm_v):
                m_t = re.search(r"总分\s*[：:]?\s*(\d{1,3}(?:\.\d)?)\s*[／/]\s*100", norm_v)
                total_val = float(m_t.group(1))
            if total_val is None and ("暂不形成" in norm_v or "待核" in norm_v):
                score_pending = True
            continue
        if fname == "本轮总分":
            norm_v = _norm_scores(fval)
            parts = re.split(r"[；;]\s*(?=过关线|通过标准)", norm_v, maxsplit=1)
            tv = extract_score("本轮总分：" + parts[0])
            if tv is not None:
                total_val = tv
            elif "暂不形成" in parts[0] or "待核" in parts[0]:
                score_pending = True
            if len(parts) > 1:
                pv = re.sub(r"^(?:过关线|通过标准)\s*[：:]?\s*", "", parts[1]).strip()
                if pv and pv not in pass_stds:
                    pass_stds.append(pv)
            continue
        if fname in _S200_PASS_FIELDS:
            if fval and fval not in pass_stds:
                pass_stds.append(fval)
            continue
        if fname in _S200_VERDICT_FIELDS:
            if not fval:
                continue
            if fname == "【最终审核结论】":
                if fval not in legacy_verdicts:
                    legacy_verdicts.append(fval)
            else:
                if fval not in verdicts:
                    verdicts.append(fval)

    if not verdicts and legacy_verdicts:
        verdicts = legacy_verdicts
    if total_val is None and not score_pending and not dims:
        # 没有提取到评分信息且非明确待核，稳妥起见不动原文
        if not any("暂不形成" in x or "待核" in x for x in verdicts + extra_lines):
            return text, ""

    # 选标题：优先带「审核报告」的行，否则首行
    title = next((t for t in titles if "审核报告" in t), titles[0] if titles else "海外200集审核报告")
    score_label = _S200_SCORE_LABELS.get(str(key), "")
    if not score_label:
        if "申报" in title or "第一关" in title:
            score_label = "申报表总分"
        elif "一卡" in title:
            score_label = "一卡总分"
        else:
            score_label = "本轮总分"

    out_parts = ["", f"# {title}", ""]
    if scope_lines:
        out_parts.extend(["## 一、审核范围", "", "\n".join(scope_lines), ""])
    out_parts.extend(["## 二、整体结论（评分汇总）", ""])
    if total_val is not None:
        out_parts.append(f"【{score_label}】{_fmt_s200_num(total_val)}／100分")
    else:
        out_parts.append(f"【{score_label}】暂不形成（待核）")

    if dims:
        out_parts.append("")
        for dname, dgot, dfull in dims:
            out_parts.append(f"【{dname}】{_fmt_s200_num(dgot)}／{_fmt_s200_num(dfull)}分")

    if pass_stds:
        out_parts.extend(["", f"【通过标准】{'；'.join(pass_stds)}"])

    for vline in verdicts:
        out_parts.extend(["", f"报告结论：{vline}"])

    joined_check = "\n".join(verdicts + extra_lines)
    for sb in status_blocks:
        if _S200_BLOCK_RE.search(sb) and not _S200_BLOCK_RE.search(joined_check):
            out_parts.extend(["", f"关卡放行提示：{sb}"])

    if extra_lines:
        out_parts.append("")
        out_parts.extend(extra_lines)

    if rest_body:
        out_parts.extend(["", "---", "", rest_body.rstrip("\r\n"), ""])
    else:
        out_parts.append("")

    rebuilt = "\n".join(out_parts)
    if prefix:
        # 避免 prefix 末尾已带 \n 与 out_parts 首行空行叠出过多空行
        rebuilt = rebuilt.lstrip("\n")
    return prefix + rebuilt, "已按老格式位置重组200集报告头部与评分汇总（未改动审核标准）"


def coverage_verify(report, recheck=False, flow_key=""):
    """全量覆盖声明的**宽松提示**，返回提示文本列表；永不判报告不合格。

    v2.1.21 的教训：模型能自由换写法的地方，机器要么放宽识别、要么放弃判定，
    不能把「我没认出来」变成「你不合格」。所以这里只认几种明显写法给一句提醒，
    结果不进 format_verify / struct_bad，不触发重生成、不占机会、不推群。
    """
    if recheck or str(flow_key or "").startswith("s200_"):
        return []
    body = str(report or "")
    if any(p in body for p in _COVERAGE_DECL_PATS):
        return []
    return ["首次审核未见「全量覆盖声明」（仅提示，不影响成绩）：请确认本轮已按"
            "全部检查维度逐集列全所有问题，本关今日仅 2 次机会"]


def format_verify(report, flow_key):
    """核对报告结构。返回问题列表，空列表 = 合规。"""
    tok = SCORE_TOKENS.get(flow_key)
    if not tok:
        return []
    sec_name = ("二、整体审核结论" if flow_key in ("card2", "card2_cn")
                else "二、整体结论")
    # 模型爱加 markdown 加粗，先剥掉再核对位置，避免位置错位
    text = report.replace("*", "")
    problems = []
    m = re.search(r"【" + tok + r"】", text)
    if not m:
        return [f"缺少【{tok}】总分标注（固定报告结构要求）"]
    if "【评分等级】" not in text:
        problems.append("缺少【评分等级】标注")
    sec = re.search(_SCORE_SEC_RE, text, re.M)
    if not sec:
        problems.append(f"未找到「{sec_name}」章节标题")
        return problems
    nxt = re.search(_ANY_SEC_RE, text[sec.end():], re.M)
    end = sec.end() + (nxt.start() if nxt else len(text) - sec.end())
    if not (sec.start() <= m.start() < end):
        where = ""
        heads = re.findall(_ANY_SEC_RE + r"[^\n]*", text[:m.start()], re.M)
        if heads:
            where = "（现在放在「" + heads[-1].lstrip("#").strip()[:30] + "」里）"
        problems.append(f"评分块没有放在「{sec_name}」章节内{where}，必须整体移入")
    return problems


# 引述往次成绩的行不能当本次分数。模型写复查报告时常见的句式是
# 「上次正式结果 78／100分」「基线 78 分」「若按上轮标准…」，这些都不是本次成绩。
_PREV_HINTS = ("上次", "上轮", "上回", "上一次", "上一版", "先前", "此前",
               "基线", "往次", "前次", "同上次", "较上次")


# 200集专线（v2.4.18）：新 8 份审核词的总分写法是「评分汇总：…；总分86/100」
# 「本轮总分：91／100分」，既没有【XX总分】方括号标签，也不在行首。
# 只认「总分」二字紧邻数字且带 /100 分母的片段；裸的「78／100分」仍然不认
# ——v2.1.3 那份拒答报告就是被裸分兜底读成 78 分的。片段逐条查前缀，
# 「上次总分82/100」不收，「总分86/100（较上次 +7）」照收。
_TOTAL_INLINE_RE = re.compile(
    r"(?:(?:本轮|本次)(?:总分|得分)|总分)\s*\*{0,2}\s*[：:]?\s*\*{0,2}\s*\d{1,3}(?:\.\d)?\s*[／/]\s*100\s*分?")
# 「较上次 +7，总分86/100」是本次成绩，只是拿往次做对比；不是引述往次。
_COMPARE_HINTS = ("较", "比", "相比", "提升", "下降", "回升", "+")
# 只给新写法的片段判定用：往次词还有「上一轮」「前一轮」这类说法，
# 不扩全局 _PREV_HINTS，免得改动老八关 labelled 行的既有口径。
_PREV_INLINE_HINTS = _PREV_HINTS + ("上一轮", "前一轮", "上一回", "上一稿",
                                   "旧版", "原版")

_SCORE_PATS = (
    r"【[^】\n]*总分】\s*[：:]?\s*(\d{1,3}(?:\.\d)?)\s*(?:分)?\s*[／/]\s*100",
    r"【[^】\n]*总分】\s*[：:]?\s*(\d{1,3}(?:\.\d)?)\s*分",
    r"^[\s\-—•·>#|]*总分\s*[：:]\s*(\d{1,3}(?:\.\d)?)",
    r"^[\s\-—•·>#|]*评分\s*[：:]\s*(\d{1,3}(?:\.\d)?)",
    r"(?:(?:本轮|本次)(?:总分|得分)|总分)\s*\*{0,2}\s*[：:]?\s*\*{0,2}\s*(\d{1,3}(?:\.\d)?)\s*[／/]\s*100\s*分?",
)


def _score_scope(report):
    """取「本次成绩」可用的文本：只留带本次总分标签的行。

    v2.1.3 及以前有一条兜底正则 `(\\d{1,3})[／/]100分`，正文里任何
    「x／100分」都认。代价是：一份拒答报告写「本次暂缓审核……上次正式结果
    78／100分」，就被读成本次 78 分——写进审核记录、按 78 分推群、还触发
    未达标 @。报告明写「尚未评分」，系统却记了一个成绩。这是最坏的一种错：
    它伪造的是一份看起来正常的记录，事后没人会怀疑。

    所以老口径只留两种行：带【XX总分】括号标签的，和以「总分：」「评分：」
    开头的。「上次总分：78」以「上次」开头，自然被排除；而「【选题总分】
    85／100分（较上次 +7）」带括号标签，仍然照收。
    v2.4.18 再收第三种：200集专线的「评分汇总：…；总分86/100」——只把
    「总分86/100」这一段收进来，逐段检查前缀，引述往次的不收。
    v2.5.2 再兼容带明确本轮前缀与 /100 分母的「本次得分：98/100」「本轮得分：87/100」。
    """
    keep = []
    for ln in _norm_scores(report).splitlines():
        if ("总分" not in ln and "评分" not in ln
                and "本次得分" not in ln and "本轮得分" not in ln):
            continue
        body = ln.strip().lstrip("-—•·>#| \t")
        bracket = "总分】" in ln
        labelled = bool(re.match(r"^(总分|评分)\s*[：:]", body))
        if bracket:
            for match in _TOTAL_RE.finditer(ln):
                name = match["name"]
                before = re.split(r"[，,。；;→]", ln[:match.start()])[-1]
                if any(h in name for h in _PREV_INLINE_HINTS):
                    continue
                if (not name.startswith(("本次", "本轮"))
                        and any(h in before for h in _PREV_INLINE_HINTS)
                        and not any(h in before for h in _COMPARE_HINTS)):
                    continue
                keep.append(match[0])
            # 同一行有时用括号标上次分数，用行内格式写本次分数。
            for match in _TOTAL_INLINE_RE.finditer(ln):
                if match[0].startswith(("本次", "本轮")):
                    keep.append(match[0])
            continue
        if labelled:
            if not any(h in ln for h in _PREV_HINTS):
                keep.append(ln)
            continue
        # 200集专线的新写法：只把「总分86/100」这类片段单独收进来，不收整行。
        # 逐片段区分「本次成绩」与「引述往次」：提到往次不等于引述往次
        # （复查报告常写「较上次 +7，总分86/100」），而「上次总分82/100」
        # 「上轮正式结果（总分82/100）」必须丢——v2.1.3 就是把拒答报告里的
        # 往次裸分读成本次 78 分，记了一份看起来正常的假记录。
        dropped_prev = False
        for m in _TOTAL_INLINE_RE.finditer(ln):
            piece = m.group(0)
            before = ln[:m.start()]
            prev = any(h in before for h in _PREV_INLINE_HINTS)
            compare = any(c in before for c in _COMPARE_HINTS)
            if piece.startswith(("本次", "本轮")) or (prev and compare):
                keep.append(piece)
                continue
            if prev and not dropped_prev:
                dropped_prev = True
                continue
            keep.append(piece)
    return "\n".join(keep)


def extract_score(report):
    """从报告里抓总分，只做取值，不做规则判断。

    只认**带标签**的写法（【XX总分】/「总分：」/「评分：」/ v2.4.18 起的
    「总分86/100」「本轮总分：91／100分」），不再拿裸的「x／100分」兜底——
    裸文本分不清是本次成绩还是引述往次，宁可记成未评分，也不能记一个假分。
    200集专线那 8 份审核词规定的就是这种带「总分」标签、带 /100 分母的写法，
    以前只认老八关的方括号标签，报告出了 86 分却判「本次未出分」。
    模型不总是给数字（「暂不形成正式总分」「总分待补」），
    这种情况返回 None，记录里显示为未评分，不要伪造 0 分。
    """
    value = check_report_math(report)["total"]
    if value is None:
        return None
    return int(value) if value == int(value) else value


def extract_verdict(report):
    """结论原文，供群消息 / 终端展示。老八关只认【最终审核结论】；
    200集专线补「报告结论／本轮结论／最终审核结论／最终结论／本关结论」字段（兼容加粗与管道表格），
    取不到时返回空字符串（调用方已有「见报告」兜底，不伪造结论）。
    """
    m = re.search(r"【最终审核结论】\s*([^\n【]+)", report)
    if m:
        return m.group(1).strip().strip("*").strip()
    m = re.search(
        r"(?m)^[ \t>#*\-|]*(?:报告结论|本轮结论|最终审核结论|最终结论|本关结论)"
        r"(?=[ \t*：:\t|])[ \t*]*(?:[：:\t|][ \t*]*|[ \t]+)([^\n\t|]{1,60})", report)
    if m:
        return m.group(1).strip().strip("*").strip("：:").strip()
    return ""


def mock_report(flow, filename, chars, nbase, missing, key=""):
    # 总分行按流程的固定标签写（选题/一卡/二卡/完本），与真实报告和机器校验一致。
    # 不要拿显示名截前两个字——「国外选题」截出来是「国外总分」，校验会对不上；
    # 200集专线截出来更会是「海外总分」，既不是任何一份审核词规定的写法。
    tok = SCORE_TOKENS.get(key)
    if not tok:
        if str(key or "").startswith("s200_"):
            tok = "200集总分"
        else:
            tok = f"{flow['name'][:2]}总分"
    return (
        f"> 模拟模式产出，未实际审核。真实审核请配置 OpenAI Key 后重跑。\n\n"
        f"【审核范围】{filename}，共 {chars:,} 字，基稿 {nbase} 份"
        + (f"，缺 {'、'.join(missing)}" if missing else "") + "。\n\n"
        f"【整体结论】\n【{tok}】0／100分\n"
        f"【最终审核结论】模拟模式，不产生真实结论。\n\n"
        f"提示词链路已通：审核词全文已作为 system，正文与基稿已作为 user 组装，"
        f"仅缺调用凭证。\n"
    )


# ── 报告落盘：md + 同名 html ─────────────────────────────────────────────
# 为什么两套：资料库里的报告页只对「剧本审核记录」空间成员开放。链接转给
# 外部人时，平台为不暴露"文档存在"会返回 11510，前端统一显示「该资源已被
# 删除或不存在」——看起来像文件丢了，实际是没权限。所以每份报告都在本机
# 落一份自包含 html：双击就能看，不登录、不要权限，发文件也不经资料库。


def _md_inline(s):
    """行内：粗体、行内代码。先转义再套标签，报告里没有人写裸 HTML。"""
    s = html.escape(str(s), quote=False)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    return s


def _md_table_row(s):
    t = (s or "").strip()
    return t.startswith("|") and t.endswith("|") and t.count("|") >= 2


_HTML_CSS = """
  :root { color-scheme: light; }
  * { box-sizing: border-box; }
  body { margin: 0; padding: 40px 20px 80px; background: #f6f7f9; color: #1f2328;
         font: 15px/1.85 -apple-system, BlinkMacSystemFont, "Segoe UI",
               "PingFang SC", "Microsoft YaHei", sans-serif; }
  main { max-width: 880px; margin: 0 auto; background: #fff; padding: 44px 52px 56px;
         border-radius: 14px; box-shadow: 0 1px 3px rgba(0,0,0,.06),
         0 12px 32px rgba(0,0,0,.05); }
  h1 { font-size: 24px; margin: 0 0 20px; padding-bottom: 14px;
       border-bottom: 1px solid #e6e8eb; }
  h2 { font-size: 19px; margin: 32px 0 12px; }
  h3 { font-size: 16px; margin: 24px 0 10px; }
  h4, h5, h6 { font-size: 15px; margin: 20px 0 8px; }
  p { margin: 10px 0; }
  ul, ol { margin: 10px 0; padding-left: 26px; }
  li { margin: 4px 0; }
  hr { border: 0; border-top: 1px solid #e6e8eb; margin: 26px 0; }
  blockquote { margin: 14px 0; padding: 10px 16px; background: #f7f8fa;
               border-left: 3px solid #d0d4d9; color: #4a5057; }
  code { background: #f1f3f5; padding: 1px 5px; border-radius: 4px;
         font-size: 13px; }
  pre { margin: 14px 0; padding: 14px 16px; background: #f7f8fa;
        border: 1px solid #e6e8eb; border-radius: 8px; overflow-x: auto; }
  pre code { display: block; background: none; padding: 0; font-size: 12.5px;
             line-height: 1.75; white-space: pre-wrap; word-break: break-word;
             color: #2f353b; }
  table { border-collapse: collapse; width: 100%; margin: 16px 0; font-size: 14px; }
  th, td { border: 1px solid #e2e5e9; padding: 8px 12px; text-align: left;
           vertical-align: top; }
  th { background: #f6f8fa; font-weight: 600; }
  footer { max-width: 880px; margin: 18px auto 0; color: #8b949e;
           font-size: 12px; text-align: center; }
  @media print { body { background: #fff; padding: 0; }
    main { box-shadow: none; padding: 0; max-width: none; } footer { display: none; } }
"""


def md_to_html(text, title=""):
    """极简 Markdown → HTML：只覆盖报告实际用到的语法。

    报告是我们自己生成的，语法面很窄（标题/列表/表格/引用/分隔线/粗体），
    所以不引第三方库——分发包要小，也不能因为环境缺包就出不了 html。
    """
    lines = str(text or "").splitlines()
    out, i, n = [], 0, len(lines)
    while i < n:
        raw = lines[i]
        s = raw.strip()
        if not s:
            i += 1
            continue
        # 代码围栏（```text … ```）：送审提示词留档用。内部一律不解析 Markdown，
        # 否则材料里的 ## 标题、表格会把报告结构搞乱——那正是留档区要避免的。
        m = re.match(r"^(`{3,})", s)
        if m:
            fence = m.group(1)
            i += 1
            buf = []
            while i < n and lines[i].strip() != fence:
                buf.append(lines[i])
                i += 1
            i += 1                      # 跳过收尾围栏（截断时可能没有，越界也无妨）
            out.append("<pre><code>" + html.escape("\n".join(buf)) + "</code></pre>")
            continue
        if re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", s):
            out.append("<hr>")
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            lv = len(m.group(1))
            out.append(f"<h{lv}>{_md_inline(m.group(2))}</h{lv}>")
            i += 1
            continue
        if _md_table_row(s) and i + 1 < n \
                and re.fullmatch(r"\|[\s:|-]+\|", lines[i + 1].strip()):
            head = [c.strip() for c in s.strip("|").split("|")]
            i += 2
            rows = []
            while i < n and _md_table_row(lines[i]):
                rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            th = "".join(f"<th>{_md_inline(c)}</th>" for c in head)
            tb = "".join("<tr>" + "".join(f"<td>{_md_inline(c)}</td>" for c in r) + "</tr>"
                         for r in rows)
            out.append(f"<table><thead><tr>{th}</tr></thead><tbody>{tb}</tbody></table>")
            continue
        if s.startswith(">"):
            quoted = []
            while i < n and lines[i].strip().startswith(">"):
                quoted.append(lines[i].strip().lstrip(">").strip())
                i += 1
            out.append("<blockquote>"
                       + "<br>".join(_md_inline(q) for q in quoted if q)
                       + "</blockquote>")
            continue
        if re.match(r"^[-*+]\s+", s):
            items = []
            while i < n:
                mm = re.match(r"^[-*+]\s+(.*)$", lines[i].strip())
                if not mm:
                    break
                items.append(mm.group(1))
                i += 1
            out.append("<ul>" + "".join(f"<li>{_md_inline(x)}</li>" for x in items) + "</ul>")
            continue
        if re.match(r"^\d+[.)]\s+", s):
            items = []
            while i < n:
                mm = re.match(r"^\d+[.)]\s+(.*)$", lines[i].strip())
                if not mm:
                    break
                items.append(mm.group(1))
                i += 1
            out.append("<ol>" + "".join(f"<li>{_md_inline(x)}</li>" for x in items) + "</ol>")
            continue
        para = [s]
        i += 1
        while i < n:
            t = lines[i].strip()
            if (not t or t.startswith(("#", ">", "|"))
                    or re.match(r"^[-*+]\s+", t) or re.match(r"^\d+[.)]\s+", t)
                    or re.fullmatch(r"(-{3,}|\*{3,}|_{3,})", t)):
                break
            para.append(t)
            i += 1
        out.append("<p>" + "<br>".join(_md_inline(x) for x in para) + "</p>")
    return "\n".join(out)


def write_report_html(report_path, title=""):
    """在报告 md 旁边写一份同名 html（自包含、可双击、可打印）。失败返回 None。"""
    p = Path(report_path)
    if not p.is_file():
        return None
    out = p.with_suffix(".html")
    try:
        text = p.read_text(encoding="utf-8")
        doc = (
            "<!DOCTYPE html>\n<html lang=\"zh-CN\">\n<head>\n"
            "<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            f"<title>{html.escape(title or p.stem)}</title>\n"
            f"<style>{_HTML_CSS}</style>\n</head>\n<body>\n<main>\n"
            f"{md_to_html(text, title)}\n</main>\n"
            "<footer>本文件为本机副本，无需登录与资料库权限，可直接转发。</footer>\n"
            "</body>\n</html>\n"
        )
        out.write_text(doc, encoding="utf-8")
        return out
    except OSError:
        return None


def write_report_docx(report_path):
    """在报告 md 旁边写一份同名 docx（逐段直写、不经 HTML、不经模型重写）。

    v2.4.11：报告落盘即出三件套 md/html/docx。以前只有用户点名要 Word 才转，
    于是同一份报告「有时有 Word 有时没有」。现在默认就出，失败只提示、不抛，
    绝不因为缺 python-docx 或转换异常打断审核主流程（账本、推送、上传都在后面）。
    返回生成的 Path，失败返回 None。
    """
    p = Path(report_path)
    if not p.is_file():
        return None
    out = p.with_suffix(".docx")
    try:
        import importlib.util
        here = Path(__file__).resolve().parent
        mod_path = here / "md2docx.py"
        if not mod_path.is_file():
            say("[报告] 本机 md2docx.py 缺失，跳过 Word 生成（.md/.html 不受影响）")
            return None
        spec = importlib.util.spec_from_file_location("_sr_md2docx_auto", mod_path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        if getattr(mod, "Document", None) is None:
            say("[报告] 本机没装 python-docx，跳过 Word 生成（.md/.html 不受影响）")
            return None
        r = mod.md_to_docx(p, out)
        if not r.get("ok"):
            say(f"[报告] Word 字数核对仅 {r.get('ratio', 0)*100:.1f}%，内容可能不全，外发请用 .html")
        return out
    except Exception as e:
        say(f"[报告] Word 生成失败（不影响审核）：{type(e).__name__}: {e}")
        return None


