"""审核流程注册表。

一个流程 = 一份审核词（提示词）+ 一份待审正文 + 可选基稿。
不做规则拆解，审核词原文整体作为 system prompt 发给模型。

pass_score 字段 = 该流程的通过线（满分 100）。四道关卡统一 90（2026-11-01 起
唯一正式通过线，见 rubrics/_gates.md）。这个值只决定记录里写「通过」
还是「未通过」，不参与打分——打分永远由审核词决定。

model 字段 = 该流程在 openai 官方接口上用的模型 ID（按难度分级）。
  官方没有 terra / sol 这些名字，切回官方时靠它兜底。
models 字段 = 流程级覆盖，键为供应商名。**八个流程默认都不写**，
  统一吃下面的 SUPPLIER_DEFAULT，所以换模型只改一处。
  只有某个流程要特殊对待（比如全本想单独上更强的）才在这里写一行。

供应商由 ~/.script-review/.env 的 SR_PROVIDER 指定（openai / tuantuan），
换一家不用改代码。命令行 --model 可临时覆盖，优先级最高。
"""

# ── 供应商默认模型（2026-10-31 起全部流程统一走 gpt-6.1-terra）─────────────
# 改模型只改这一行，八个流程同时生效；某个流程要特殊对待，就在该流程里写
# "models": {"tuantuan": "gpt-6.1-sol"} 覆盖。
# 团团AI 实测可用清单（2026-10-31）：gpt-6-astra / gpt-6-sol / gpt-6.1-sol /
# gpt-6.1-terra / gpt-5.6-sol / gpt-5.6-terra；gpt-6-luna 在该 key 分组下 404。
# terra 冷启动约 38s，预热后单轮约 7s；整篇审核（1–4 分钟）影响可忽略。
SUPPLIER_DEFAULT = {"tuantuan": "gpt-6.1-terra"}


FLOWS = {
    "topic": {
        "name": "国外选题",
        "db_label": "国外选题",
        "alias": ["国外选题", "国外选题审核", "选题审核", "选题申报审核",
                  "选题", "海外选题"],
        "rubric": "overseas-topic.md",
        "rubric_ver": "2026-11-02",
        "script_label": "选题内容",
        "bases": [],
        "tier": "轻",
        "brief": "看一句话故事、人物和前几集节奏，判断这个题材能不能立项",
        "needs": "选题申报稿（标题、类型、一句话、人物、梗概）",
        "price": "¥0.6–1.0",
        "pass_score": 90,
        "model": "gpt-6-luna",
    },
    "card1": {
        "name": "国外一卡",
        "db_label": "国外一卡",
        "alias": ["国外一卡", "国外一卡审核", "一卡审核", "一卡", "海外一卡"],
        "rubric": "overseas-card1.md",
        "rubric_ver": "2026-11-02",
        "script_label": "一卡正文",
        "bases": [],
        "tier": "中",
        "brief": "审一卡完整正文：开篇留存、强冲突、主角主动性、卡点",
        "needs": "一卡正文（全部分集）",
        "pass_score": 90,
        "price": "¥1.5–3",
        "model": "gpt-6-luna",
    },
    "card2": {
        "name": "国外二卡",
        "db_label": "国外二卡",
        "alias": ["国外二卡", "国外二卡审核", "二卡审核", "二卡", "海外二卡"],
        "rubric": "overseas-card2.md",
        "rubric_ver": "2026-11-02",
        "script_label": "二卡正文",
        "bases": [("card1", "一卡正文")],
        "tier": "重",
        "brief": "对照一卡查冲突：人设、伏笔、信息与付费卡点是否打架",
        "needs": "二卡正文 + 一卡正文（建议给）",
        "pass_score": 90,
        "price": "¥2–4",
        "model": "gpt-6-luna",
    },
    "full": {
        "name": "国外三卡",
        "db_label": "国外三卡",
        "alias": ["国外三卡", "国外三卡审核", "国外全本", "国外完本",
                  "全本审核", "完本审核", "全本", "完本", "海外全本", "海外三卡"],
        "rubric": "overseas-full.md",
        "rubric_ver": "2026-11-02",
        "script_label": "全文正文",
        "bases": [("card1", "一卡正文"), ("card2", "二卡正文")],
        "tier": "重",
        "brief": "全本通读：主线、逐集推进、伏笔回收、跨卡一致性",
        "needs": "全文 + 一卡/二卡（建议给）",
        "pass_score": 90,
        "price": "¥6–10",
        "model": "gpt-6-astra",
    },
    # ── 国内四流程（2026-10-31 接入）──────────────────────────────
    # 审核词来自资料库「国内选题／一卡／二卡／完本」，与海外是两套独立标准，
    # 不要混用：国内看抖音与微信视频号双端、国内内容导向与合规；
    # 海外看跨地区融梗、欧美本土化与 TikTok。选题两版都是 90 分唯一通过线，
    # 一卡/二卡/完本都是 80 分及格线 + 硬性过稿条件。
    "topic_cn": {
        "name": "国内选题",
        "db_label": "国内选题",
        "alias": ["国内选题", "国内选题审核", "内销选题", "国内选题申报"],
        "rubric": "domestic-topic.md",
        "rubric_ver": "2026-11-02",
        "script_label": "选题内容",
        "bases": [],
        "tier": "轻",
        "brief": "看一句话故事与爽点设计，判国内双端（抖音/视频号）能不能立",
        "needs": "选题申报稿（标题、类型、一句话、人物、梗概）",
        "price": "¥0.6–1.0",
        "pass_score": 90,
        "model": "gpt-6-luna",
    },
    "card1_cn": {
        "name": "国内一卡",
        "db_label": "国内一卡",
        "alias": ["国内一卡", "国内一卡审核", "内销一卡"],
        "rubric": "domestic-card1.md",
        "rubric_ver": "2026-11-02",
        "script_label": "一卡正文",
        "bases": [],
        "tier": "中",
        "brief": "审国内一卡：开篇钩子、情绪回报、逐集悬念、付费卡点",
        "needs": "一卡正文（全部分集）",
        "pass_score": 90,
        "price": "¥1.5–3",
        "model": "gpt-6-luna",
    },
    "card2_cn": {
        "name": "国内二卡",
        "db_label": "国内二卡",
        "alias": ["国内二卡", "国内二卡审核", "内销二卡"],
        "rubric": "domestic-card2.md",
        "rubric_ver": "2026-11-02",
        "script_label": "二卡正文",
        "bases": [("card1_cn", "一卡正文")],
        "tier": "重",
        "brief": "对照一卡查国内二卡的剧情与人设冲突、卡点衔接",
        "needs": "二卡正文 + 一卡正文（建议给）",
        "pass_score": 90,
        "price": "¥2–4",
        "model": "gpt-6-luna",
    },
    "full_cn": {
        "name": "国内三卡",
        "db_label": "国内三卡",
        "alias": ["国内三卡", "国内三卡审核", "国内全本", "国内全本审核",
                  "国内完本审核", "国内完本", "内销全本"],
        "rubric": "domestic-full.md",
        "rubric_ver": "2026-11-02",
        "script_label": "全文正文",
        "bases": [("card1_cn", "一卡正文"), ("card2_cn", "二卡正文")],
        "tier": "重",
        "brief": "全本通读：主线闭环、已过审内容保护、跨卡一致、结局",
        "needs": "全文 + 一卡/二卡（建议给）",
        "pass_score": 90,
        "price": "¥6–10",
        "model": "gpt-6-astra",
    },
}


def model_for(flow, provider=None, default=None):
    """按供应商取该流程该用的模型 ID。

    优先级：流程级 models[供应商] > 全局 SUPPLIER_DEFAULT[供应商] > 流程 model（官方）> default。
    八个流程都不写 models，全部吃全局默认；要单独调某个流程再写 models 覆盖。
    """
    prov = str(provider or "openai").strip().lower()
    per = (flow.get("models") or {}) if isinstance(flow, dict) else {}
    return (per.get(prov)
            or SUPPLIER_DEFAULT.get(prov)
            or (flow.get("model") if isinstance(flow, dict) else None)
            or default)


def has_mapping(flow, provider=None):
    """该流程在这个供应商下是否拿得到模型 ID（用于 doctor 判红）。"""
    return bool(model_for(flow, provider))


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
    out = list(SUPPLIER_DEFAULT.values())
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
    # 菜单编号：用户回「3」等同他说「国外二卡」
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
    # 显示名 / 资料库标签也认（老记录里存的是「选题审核」，新名是「国外选题」）
    for k, f in FLOWS.items():
        if key in (str(f.get("name", "")).lower(), str(f.get("db_label", "")).lower()):
            return k, f
    return None, None


def list_all():
    return [(k, f) for k, f in FLOWS.items()]


def numbered():
    """菜单顺序：(编号, key, flow)，编号从 1 开始，与 resolve 的数字解析一致。"""
    return [(i + 1, k, f) for i, (k, f) in enumerate(FLOWS.items())]


def by_name(name):
    """按流程显示名（记录里存的就是它）反查流程，找不到返回 None。

    兼容历史记录：老版本存的是「选题审核/一卡审核/全本审核」，新版本存
    「国外选题/国外一卡/国外三卡」，所以名称、资料库标签、别名三处都认。
    """
    text = str(name or "").strip()
    if not text:
        return None
    for f in FLOWS.values():
        if f["name"] == text or f.get("db_label") == text:
            return f
    for f in FLOWS.values():
        if text in f.get("alias", []):
            return f
    return None


def is_domestic(flow):
    """国内流程判断：显示名、资料库标签任一带「国内」前缀即算国内。"""
    if not isinstance(flow, dict):
        return False
    return any(str(flow.get(f, "")).startswith("国内")
               for f in ("name", "db_label"))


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
