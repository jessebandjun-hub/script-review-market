"""审核流程注册表。

一个流程 = 一份审核词（提示词）+ 一份待审正文 + 可选基稿。
不做规则拆解，审核词原文整体作为 system prompt 发给模型。

pass_score 字段 = 该流程的通过线（满分 100）。四道关卡统一 90（2026-11-01 起
唯一正式通过线，见 rubrics/_gates.md）。这个值只决定记录里写「通过」
还是「未通过」，不参与打分——打分永远由审核词决定。

model 字段 = 该流程的兜底模型 ID（v2.4.18 起十六个流程统一 gpt-6.1-terra）。
  实际取值优先走 SUPPLIER_DEFAULT，只有该表缺这家供应商时才回退到这里；
  两处写成同一个型号，回退也不会换尺子。历史 luna / astra 分级值已废弃，
  不再按难度挑型号 —— 换型号只改 SUPPLIER_DEFAULT 一处。
models 字段 = 流程级覆盖，键为供应商名。**十六个流程默认都不写**，
  统一吃下面的 SUPPLIER_DEFAULT；只有某个流程要特殊对待才在这里写一行。

供应商由 ~/.script-review/.env 的 SR_PROVIDER 指定（openai / tuantuan / deepseek），
换一家不用改代码。命令行 --model 可临时覆盖，优先级最高。
"""

# ── 供应商默认模型（统一型号，内部资料不对外）──────────────────────────────
# 改模型只改这一行，十六个流程同时生效；某个流程要特殊对待，就在该流程里写
# "models": {"tuantuan": "<型号>"} 覆盖。
#
# 可用型号清单不在这里明文列出（v2.1.24）：能不能用取决于 key 所属分组，
# 且型号名属于内部资料，文档、报告、企微推送一律不出现；对外文本在
# review.py 的 scrub_external 里统一脱敏。历史型号名只留在 PRICES 价目表，
# 那是算费用要用的，不要搬到文档或输出里。
#
# openai 这一行不能省。没有它，切到官方后 model_for() 会掉回各流程自带的
# "model"；现在两处是同一个型号，即使掉回也不会让分数整体偏移。
# 保留这一行，是为了让「换供应商只换钱包不换尺子」由一处显式表达。
# 两家都指到同一个默认；
# --model 命令行覆盖只允许发布方排障（review.py resolve_model）。
SUPPLIER_DEFAULT = {
    "tuantuan": "gpt-6.1-terra",
    "openai": "gpt-6.1-terra",
    "deepseek": "deepseek-v4-pro",
}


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
        "model": "gpt-6.1-terra",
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
        "model": "gpt-6.1-terra",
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
        "model": "gpt-6.1-terra",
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
        "model": "gpt-6.1-terra",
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
        "model": "gpt-6.1-terra",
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
        "model": "gpt-6.1-terra",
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
        "model": "gpt-6.1-terra",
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
        "model": "gpt-6.1-terra",
    },
    # ── 海外200集八关（2026-12-04 接入）───────────────────────────────
    # 独立于老四关的一条新线：申报表→一卡→6 个分段，同一版共用正文只审一次。
    # 审核词来自资料库「海外200集XX审核词」，与老海外四流程是两套独立标准，
    # 不要混用。这八关 pass_score 都是 90；单项门槛（如第二关开篇≥10/卡点≥8）
    # 由审核词约束、报告里体现，脚本不另设硬门槛。
    # 默认 bases 为空：除第二关外这七关的词都明确「无需提交前几关正文，按本段
    # 自身判断」，需要跨关核对时用 --base 显式给，或 --base-digest 走确定性摘要。
    # 第二关例外：审核词第一大项要求本项目申报表（「已在当前对话中能完整读取的
    # 不要求重复上传，换平台或新对话时应一并提供」）。脚本先自动从正文同目录 /
    # 工作区 inbox 带，找不到则由 material_sanity 明确要求使用者传 --base。
    "s200_apply": {
        "name": "海外200集申报表", "db_label": "海外200集申报表",
        "alias": ["海外200集申报表", "海外200集第一关", "200集申报表"],
        "rubric": "overseas-200-apply.md", "rubric_ver": "2026-12-04",
        "script_label": "申报方案", "bases": [], "tier": "轻",
        "brief": "第一关：十个一卡入口能否接入同一套后续剧情，申报方案初审",
        "needs": "申报表（十套一卡简介＋11-200集共用剧情说明）",
        "pass_score": 90, "price": "¥1–2", "model": "gpt-6.1-terra",
    },
    "s200_card1": {
        "name": "海外200集一卡", "db_label": "海外200集一卡",
        "alias": ["海外200集一卡", "海外200集第二关", "200集一卡"],
        "rubric": "overseas-200-card1.md", "rubric_ver": "2026-12-04",
        "script_label": "一卡正文", "bases": [("s200_apply", "申报表")], "tier": "中",
        "brief": "第二关：单套第1-10集一卡正文＋第10-11集承接初审",
        "needs": "一套第1-10集正文＋第11集（共用）",
        "pass_score": 90, "price": "¥1.5–3", "model": "gpt-6.1-terra",
    },
    "s200_30": {
        "name": "海外200集11-30集", "db_label": "海外200集11-30集",
        "alias": ["海外200集11-30", "海外200集11—30", "海外200集第三关"],
        "rubric": "overseas-200-30.md", "rubric_ver": "2026-12-04",
        "script_label": "正文", "bases": [], "tier": "重",
        "brief": "第三关：共用剧情第11-30集初审（起步/推进/回报/追看）",
        "needs": "第11-30集完整分场正文",
        "pass_score": 90, "price": "¥2–4", "model": "gpt-6.1-terra",
    },
    "s200_60": {
        "name": "海外200集31-60集", "db_label": "海外200集31-60集",
        "alias": ["海外200集31-60", "海外200集31—60", "海外200集第四关"],
        "rubric": "overseas-200-60.md", "rubric_ver": "2026-12-04",
        "script_label": "正文", "bases": [], "tier": "重",
        "brief": "第四关：共用主线第31-60集初审（方向/因果/本土化/回报）",
        "needs": "第31-60集完整分场正文",
        "pass_score": 90, "price": "¥2–4", "model": "gpt-6.1-terra",
    },
    "s200_90": {
        "name": "海外200集61-90集", "db_label": "海外200集61-90集",
        "alias": ["海外200集61-90", "海外200集61—90", "海外200集第五关"],
        "rubric": "overseas-200-90.md", "rubric_ver": "2026-12-04",
        "script_label": "正文", "bases": [], "tier": "重",
        "brief": "第五关：第61-90集中段重复与主线推进初审",
        "needs": "第61-90集完整分场正文",
        "pass_score": 90, "price": "¥2–4", "model": "gpt-6.1-terra",
    },
    "s200_120": {
        "name": "海外200集91-120集", "db_label": "海外200集91-120集",
        "alias": ["海外200集91-120", "海外200集91—120", "海外200集第六关"],
        "rubric": "overseas-200-120.md", "rubric_ver": "2026-12-04",
        "script_label": "正文", "bases": [], "tier": "重",
        "brief": "第六关：第91-120集核心看点兑现与追看动力初审",
        "needs": "第91-120集完整分场正文",
        "pass_score": 90, "price": "¥2–4", "model": "gpt-6.1-terra",
    },
    "s200_160": {
        "name": "海外200集121-160集", "db_label": "海外200集121-160集",
        "alias": ["海外200集121-160", "海外200集121—160", "海外200集第七关"],
        "rubric": "overseas-200-160.md", "rubric_ver": "2026-12-04",
        "script_label": "正文", "bases": [], "tier": "重",
        "brief": "第七关：第121-160集主线推进与结局铺垫初审",
        "needs": "第121-160集完整分场正文",
        "pass_score": 90, "price": "¥2–4", "model": "gpt-6.1-terra",
    },
    "s200_200": {
        "name": "海外200集161-200集", "db_label": "海外200集161-200集",
        "alias": ["海外200集161-200", "海外200集161—200", "海外200集第八关"],
        "rubric": "overseas-200-200.md", "rubric_ver": "2026-12-04",
        "script_label": "正文", "bases": [], "tier": "重",
        "brief": "第八关：第161-200集主线收束与核心看点兑现完结初审",
        "needs": "第161-200集完整分场正文",
        "pass_score": 90, "price": "¥2–4", "model": "gpt-6.1-terra",
    },
}


def model_for(flow, provider=None, default=None):
    """按供应商取该流程该用的模型 ID。

    优先级：流程级 models[供应商] > 全局 SUPPLIER_DEFAULT[供应商] > 流程 model > default。
    十六个流程都不写 models，全部吃全局默认；要单独调某个流程再写 models 覆盖。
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
    """所有出现过的模型 ID（去重），供 doctor 展示。"""
    out = []
    for m in (list(SUPPLIER_DEFAULT.values())
              + [f.get("model") for f in FLOWS.values()]
              + [v for f in FLOWS.values() for v in (f.get("models") or {}).values()]):
        if m and m not in out:
            out.append(m)
    return out


# ── 叫法归一：用户嘴里的名字千变万化，这里统一折成 key ──────────────────
# 「国外 = 海外 = 境外 = 出海」，「三卡 = 全本 = 完本 = 全文」，「审核/审核词/
# 标准/报告」这类尾巴一律剥掉。所以「海外一卡」「国外一卡审核」「境外二卡」
# 「海外完本审核」都落到同一个流程，不必每多一种说法就回来补一次别名表。
_REGION_WORDS = (
    ("国内", "国内"), ("内销", "国内"), ("domestic", "国内"),
    ("国外", "国外"), ("海外", "国外"), ("境外", "国外"), ("出海", "国外"),
    ("overseas", "国外"), ("foreign", "国外"),
)
_STAGE_WORDS = (
    ("选题", "t"), ("立项", "t"), ("topic", "t"),
    ("一卡", "1"), ("card1", "1"),
    ("二卡", "2"), ("card2", "2"),
    ("三卡", "3"), ("全本", "3"), ("完本", "3"), ("全文", "3"),
    ("card3", "3"), ("full", "3"),
)
_NOISE_TAIL = ("审核词", "审核报告", "审核标准", "审核", "标准", "报告",
               "流程", "环节", "的")
_CANON = {
    ("国外", "t"): "topic", ("国外", "1"): "card1",
    ("国外", "2"): "card2", ("国外", "3"): "full",
    ("国内", "t"): "topic_cn", ("国内", "1"): "card1_cn",
    ("国内", "2"): "card2_cn", ("国内", "3"): "full_cn",
}

# 海外200集八关：前置短路，必须在老的「地区+阶段」两段式之前判。
# 否则「海外200集一卡」会被拆成 海外(地区)+一卡(阶段) 误折成老 card1。
# 只认带「200集」的输入；不带的一律走老路径，行为逐字不变。
# 集段用归一化后的数字比（破折号—/－/–、汉字「至」都折成连字符），
# 顺序长的在前，避免 11-30 被 11 抢先匹配。
_S200_STAGES = (
    ("161200", "s200_200"), ("121160", "s200_160"),
    ("91120", "s200_120"), ("6190", "s200_90"),
    ("3160", "s200_60"), ("1130", "s200_30"),
    ("申报表", "s200_apply"), ("申报", "s200_apply"),
    ("第一关", "s200_apply"), ("一卡", "s200_card1"),
    ("第二关", "s200_card1"),
)


def _canonical_200(s):
    """输入已剥过噪音与标点；带 200集 时折成 s200_*，否则 None。"""
    if "200集" not in s:
        return None
    body = s.replace("200集", "")
    # 集段的破折号/汉字写法归一：11—30 / 11至30 / 11到30 → 1130。
    # 只在这条短路里做，老流程的剥字符表一个字不改。
    for ch in "—–－~～至到":
        body = body.replace(ch, "")
    for w, key in _S200_STAGES:
        if w in body:
            return key
    return None


def canonical(text):
    """把口语叫法折成流程 key（如「海外一卡」→ card1）；折不出来返回 None。"""
    s = str(text or "").strip().lower()
    if not s:
        return None
    for ch in " \t\r\n-_·、,，.。:：/\\|()（）「」《》【】'\"“”":
        s = s.replace(ch, "")
    # 200集八关前置短路：先剥噪音尾巴（「审核词」「报告」等）再判，
    # 老流程走原来的 while 剥离——这里对 200集 单独剥一遍，不改老循环。
    t = s
    changed200 = True
    while changed200:
        changed200 = False
        for w in _NOISE_TAIL:
            if len(t) > len(w) and t.endswith(w):
                t = t[: -len(w)]
                changed200 = True
    hit = _canonical_200(t)
    if hit:
        return hit
    changed = True
    while changed:
        changed = False
        for w in _NOISE_TAIL:
            if len(s) > len(w) and s.endswith(w):
                s = s[: -len(w)]
                changed = True
    region = ""
    for w, r in _REGION_WORDS:
        if w in s:
            region = r
            s = s.replace(w, "")
            break
    stage = ""
    for w, t in _STAGE_WORDS:
        if w in s:
            stage = t
            s = s.replace(w, "")
            break
    if not stage:
        return None
    # 只说「一卡」「完本」不点区域时按国外算，跟历史口径一致
    return _CANON.get((region or "国外", stage))


def resolve(name):
    """按 id、中文别名、口语叫法或菜单编号（1-8）找流程，返回 (key, flow)。"""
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
    # 最后一层：口语归一（海外一卡 / 境外二卡 / 海外完本审核 / overseas card1）
    ck = canonical(key)
    if ck:
        return ck, FLOWS[ck]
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
    ck = canonical(text)
    return FLOWS[ck] if ck else None


def is_domestic(flow):
    """国内流程判断：显示名、资料库标签任一带「国内」前缀即算国内。"""
    if not isinstance(flow, dict):
        return False
    return any(str(flow.get(f, "")).startswith("国内")
               for f in ("name", "db_label"))


def is_s200(flow):
    """海外200集专线判断：显示名或资料库标签以「海外200集」开头。"""
    if not isinstance(flow, dict):
        return False
    return any(str(flow.get(f, "")).startswith("海外200集")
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
    """国内 / 国外 / 海外200集，用来填资料库「标准」列。"""
    if is_s200(flow):
        return "海外200集"
    return "国内" if is_domestic(flow) else "国外"
