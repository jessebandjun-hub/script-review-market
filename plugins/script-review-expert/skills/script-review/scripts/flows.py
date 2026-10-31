"""审核流程注册表。

一个流程 = 一份审核词（提示词）+ 一份待审正文 + 可选基稿。
不做规则拆解，审核词原文整体作为 system prompt 发给模型。

pass_score 字段 = 该流程的通过线（满分 100）。选题两版用 90（唯一正式通过线），
一卡/二卡/全本用 80（及格线，且仍有硬性过稿条件）。这个值只决定记录里写「通过」
还是「未通过」，不参与打分——打分永远由审核词决定。

model 字段 = 该流程默认用的模型（openai 官方），按任务难度分级：
  轻量判断（选题）→ 便宜模型够用；重判断（二卡、全本）→ 顶配模型。
models 字段 = 其它供应商（中转）上的模型 ID 映射，键为供应商名：
  供应商由 .env 的 SR_PROVIDER 指定（openai / tuantuan），换一家不用改代码。
  团团AI 实测（2026-10-31）：luna 在该 key 的分组下不可用（404 model_not_found
  for this group），可用的有 gpt-6-astra / gpt-6-sol / gpt-6.1-sol / gpt-6.1-terra。
  因此轻活也走 sol，全本走 astra；后台给该 key 开通 luna 后把映射改回 luna 即可。
  某家没写映射就回落到 model 字段。
  命令行 --model 可临时覆盖；设为 None 表示回退到 config.yaml 的 models.default。
  注意：账号里没有的模型 ID 会直接报错，改这里即可。
"""

FLOWS = {
    "topic": {
        "name": "选题审核",
        "db_label": "国外选题审核",
        "alias": ["选题审核", "选题申报审核", "选题", "海外选题"],
        "rubric": "overseas-topic.md",
        "rubric_ver": "2026-10-30",
        "script_label": "选题内容",
        "bases": [],
        "tier": "轻",
        "brief": "看一句话故事、人物和前几集节奏，判断这个题材能不能立项",
        "needs": "选题申报稿（标题、类型、一句话、人物、梗概）",
        "price": "¥0.6–1.0",
        "pass_score": 90,
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "card1": {
        "name": "一卡审核",
        "db_label": "国外一卡审核",
        "alias": ["一卡审核", "一卡", "海外一卡"],
        "rubric": "overseas-card1.md",
        "rubric_ver": "2026-10-29",
        "script_label": "一卡正文",
        "bases": [],
        "tier": "中",
        "brief": "审一卡完整正文：开篇留存、强冲突、主角主动性、卡点",
        "needs": "一卡正文（全部分集）",
        "price": "¥1.5–3",
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "card2": {
        "name": "二卡审核",
        "db_label": "国外二卡审核",
        "alias": ["二卡审核", "二卡", "海外二卡"],
        "rubric": "overseas-card2.md",
        "rubric_ver": "2026-10-27",
        "script_label": "二卡正文",
        "bases": [("card1", "一卡正文")],
        "tier": "重",
        "brief": "对照一卡查冲突：人设、伏笔、信息与付费卡点是否打架",
        "needs": "二卡正文 + 一卡正文（建议给）",
        "price": "¥2–4",
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "full": {
        "name": "全本审核",
        "db_label": "国外全本审核",
        "alias": ["全本审核", "完本审核", "全本", "完本", "海外全本"],
        "rubric": "overseas-full.md",
        "rubric_ver": "2026-10-27",
        "script_label": "全文正文",
        "bases": [("card1", "一卡正文"), ("card2", "二卡正文")],
        "tier": "重",
        "brief": "全本通读：主线、逐集推进、伏笔回收、跨卡一致性",
        "needs": "全文 + 一卡/二卡（建议给）",
        "price": "¥6–10",
        "model": "gpt-6-astra",
        "models": {"tuantuan": "gpt-6-astra"},
    },
    # ── 国内四流程（2026-10-31 接入）──────────────────────────────
    # 审核词来自资料库「国内选题／一卡／二卡／完本」，与海外是两套独立标准，
    # 不要混用：国内看抖音与微信视频号双端、国内内容导向与合规；
    # 海外看跨地区融梗、欧美本土化与 TikTok。选题两版都是 90 分唯一通过线，
    # 一卡/二卡/完本都是 80 分及格线 + 硬性过稿条件。
    "topic_cn": {
        "name": "国内选题审核",
        "db_label": "国内选题审核",
        "alias": ["国内选题审核", "国内选题", "内销选题", "国内选题申报"],
        "rubric": "domestic-topic.md",
        "rubric_ver": "2026-10-31",
        "script_label": "选题内容",
        "bases": [],
        "tier": "轻",
        "brief": "看一句话故事与爽点设计，判国内双端（抖音/视频号）能不能立",
        "needs": "选题申报稿（标题、类型、一句话、人物、梗概）",
        "price": "¥0.6–1.0",
        "pass_score": 90,
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "card1_cn": {
        "name": "国内一卡审核",
        "db_label": "国内一卡审核",
        "alias": ["国内一卡审核", "国内一卡", "内销一卡"],
        "rubric": "domestic-card1.md",
        "rubric_ver": "2026-10-27",
        "script_label": "一卡正文",
        "bases": [],
        "tier": "中",
        "brief": "审国内一卡：开篇钩子、情绪回报、逐集悬念、付费卡点",
        "needs": "一卡正文（全部分集）",
        "price": "¥1.5–3",
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "card2_cn": {
        "name": "国内二卡审核",
        "db_label": "国内二卡审核",
        "alias": ["国内二卡审核", "国内二卡", "内销二卡"],
        "rubric": "domestic-card2.md",
        "rubric_ver": "2026-10-27",
        "script_label": "二卡正文",
        "bases": [("card1_cn", "一卡正文")],
        "tier": "重",
        "brief": "对照一卡查国内二卡的剧情与人设冲突、卡点衔接",
        "needs": "二卡正文 + 一卡正文（建议给）",
        "price": "¥2–4",
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "full_cn": {
        "name": "国内全本审核",
        "db_label": "国内全本审核",
        "alias": ["国内全本审核", "国内完本审核", "国内全本", "国内完本", "内销全本"],
        "rubric": "domestic-full.md",
        "rubric_ver": "2026-10-27",
        "script_label": "全文正文",
        "bases": [("card1_cn", "一卡正文"), ("card2_cn", "二卡正文")],
        "tier": "重",
        "brief": "全本通读：主线闭环、已过审内容保护、跨卡一致、结局",
        "needs": "全文 + 一卡/二卡（建议给）",
        "price": "¥6–10",
        "model": "gpt-6-astra",
        "models": {"tuantuan": "gpt-6-astra"},
    },
}


def model_for(flow, provider=None, default=None):
    """按供应商取该流程该用的模型 ID。没配映射就回落到 model / default。"""
    prov = str(provider or "openai").strip().lower()
    per = (flow.get("models") or {}) if isinstance(flow, dict) else {}
    return per.get(prov) or (flow.get("model") if isinstance(flow, dict) else None) or default


def pass_score(flow, default=80):
    """该流程的通过线。没写就按 80（多数流程的及格线）。"""
    if isinstance(flow, dict):
        try:
            return int(flow.get("pass_score") or default)
        except (TypeError, ValueError):
            return default
    return default


def known_models():
    """所有出现过的模型 ID，供 doctor 展示。"""
    out = []
    for f in FLOWS.values():
        for m in [f.get("model")] + list((f.get("models") or {}).values()):
            if m and m not in out:
                out.append(m)
    return out


def resolve(name):
    """按 id、中文别名或菜单编号（1-8）找流程，返回 (key, flow) 或 (None, None)。"""
    if not name:
        return None, None
    key = str(name).strip().lower()
    # 菜单编号：用户回「3」等同他说「海外二卡」
    if key.isdigit():
        items = list(FLOWS.items())
        n = int(key)
        if 1 <= n <= len(items):
            return items[n - 1]
        return None, None
    if key in FLOWS:
        return key, FLOWS[key]
    for k, f in FLOWS.items():
        if key in [a.lower() for a in f["alias"]]:
            return k, f
    return None, None


def list_all():
    return [(k, f) for k, f in FLOWS.items()]


def numbered():
    """菜单顺序：(编号, key, flow)，编号从 1 开始，与 resolve 的数字解析一致。"""
    return [(i + 1, k, f) for i, (k, f) in enumerate(FLOWS.items())]


def by_name(name):
    """按流程显示名（记录里存的就是它）反查流程，找不到返回 None。"""
    text = str(name or "").strip()
    for f in FLOWS.values():
        if f["name"] == text:
            return f
    return None


def is_domestic(flow):
    """国内流程判断：看 key 后缀或名字前缀都行。"""
    if not isinstance(flow, dict):
        return False
    return str(flow.get("name", "")).startswith("国内")


def db_label(flow, default=""):
    """写进资料库「流程」字段的值。库里是 8 个选项时用它。"""
    if isinstance(flow, dict):
        return str(flow.get("db_label") or flow.get("name") or default)
    return default


def db_base(flow):
    """资料库「流程」还是老 4 个选项时的退路：剥掉国内/国外前缀。"""
    label = db_label(flow)
    for p in ("国内", "国外"):
        if label.startswith(p):
            return label[len(p):]
    return label


def series(flow):
    """国内 / 国外，用来填资料库「标准」列。"""
    return "国内" if is_domestic(flow) else "国外"
