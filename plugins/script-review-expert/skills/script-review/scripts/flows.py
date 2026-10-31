"""审核流程注册表。

一个流程 = 一份审核词（提示词）+ 一份待审正文 + 可选基稿。
不做规则拆解，审核词原文整体作为 system prompt 发给模型。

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
        "alias": ["选题审核", "选题申报审核", "选题", "海外选题"],
        "rubric": "overseas-topic.md",
        "rubric_ver": "2026-10-30",
        "script_label": "选题内容",
        "bases": [],
        "tier": "轻",
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "card1": {
        "name": "一卡审核",
        "alias": ["一卡审核", "一卡", "海外一卡"],
        "rubric": "overseas-card1.md",
        "rubric_ver": "2026-10-29",
        "script_label": "一卡正文",
        "bases": [],
        "tier": "中",
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "card2": {
        "name": "二卡审核",
        "alias": ["二卡审核", "二卡", "海外二卡"],
        "rubric": "overseas-card2.md",
        "rubric_ver": "2026-10-27",
        "script_label": "二卡正文",
        "bases": [("card1", "一卡正文")],
        "tier": "重",
        "model": "gpt-6-luna",
        "models": {"tuantuan": "gpt-6.1-sol"},
    },
    "full": {
        "name": "全本审核",
        "alias": ["全本审核", "完本审核", "全本", "完本", "海外全本"],
        "rubric": "overseas-full.md",
        "rubric_ver": "2026-10-27",
        "script_label": "全文正文",
        "bases": [("card1", "一卡正文"), ("card2", "二卡正文")],
        "tier": "重",
        "model": "gpt-6-astra",
        "models": {"tuantuan": "gpt-6-astra"},
    },
}


def model_for(flow, provider=None, default=None):
    """按供应商取该流程该用的模型 ID。没配映射就回落到 model / default。"""
    prov = str(provider or "openai").strip().lower()
    per = (flow.get("models") or {}) if isinstance(flow, dict) else {}
    return per.get(prov) or (flow.get("model") if isinstance(flow, dict) else None) or default


def known_models():
    """所有出现过的模型 ID，供 doctor 展示。"""
    out = []
    for f in FLOWS.values():
        for m in [f.get("model")] + list((f.get("models") or {}).values()):
            if m and m not in out:
                out.append(m)
    return out


def resolve(name):
    """按 id 或中文别名找流程，返回 (key, flow) 或 (None, None)。"""
    if not name:
        return None, None
    key = str(name).strip().lower()
    if key in FLOWS:
        return key, FLOWS[key]
    for k, f in FLOWS.items():
        if key in [a.lower() for a in f["alias"]]:
            return k, f
    return None, None


def list_all():
    return [(k, f) for k, f in FLOWS.items()]
