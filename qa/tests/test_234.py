# -*- coding: utf-8 -*-
"""v2.3.4 回归：报告要带分数（三条底线）+ 12607 归因不再甩锅发布方。

两件都是「审核没走到该走的路上」引发的假故障：

1. SKILL.md 补三条硬约束，钉死不能靠临场发挥绕过：分数只能由 audit 出（禁止
   用 A+/A/B+/优/良/中 一类评级代替百分制）、报告只能由脚本产出（对话里写的
   意见或自己做的 docx 不算报告）、审核环节不许改原件（改稿另走，改完要重送）。
2. 写表 12607 且目标 id 是 2026-11-07 被删的旧主表时，唯一的解是升级本机版本，
   不是申请空间权限、也不是等发布方改配置。归因必须先把人指向 `review.py update`。

覆盖 TC-VER-01..14。全程离线，不碰云端。
"""
import json
import os
import sys
import tempfile
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R          # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


tmp = Path(tempfile.mkdtemp(prefix="sr-234-"))
WS = tmp / "ws"
(WS / "records").mkdir(parents=True, exist_ok=True)
cfg = {"_workspace": WS}

LEGACY = "MulOXF8dKPCI2UuvoCIzUE"
NEW = "SNTZppeaSRJ8uCpPxrGtcR"
PERM_MSG = ("space.database.batch-add-records：code=12607; "
            "msg=spaceengine/database: permission denied")

# ------------------------------------------------- 1. 废弃主表清单
print("== 1. LEGACY_RECORD_DBS：只收被删的旧主表 ==")
ok(hasattr(R, "LEGACY_RECORD_DBS"), "TC-VER-01 有 LEGACY_RECORD_DBS 清单")
ok(LEGACY in R.LEGACY_RECORD_DBS,
   "TC-VER-02 旧主表 MulOXF8…（11-07 被删）在清单里", R.LEGACY_RECORD_DBS)
ok(NEW not in R.LEGACY_RECORD_DBS,
   "TC-VER-03 现用固定主表不在清单里（不能把正常目标判成废表）", R.LEGACY_RECORD_DBS)

# settings.json 只影响 perm_hint 分支，先把申请入口备好
(WS / "records" / "settings.json").write_text(json.dumps({
    "space_id": "S", "database_id": NEW,
    "apply_url": "https://example.invalid/apply",
}, ensure_ascii=False), encoding="utf-8")

# ------------------------------------------------- 2. 命中废弃 id → 只指升级
print("\n== 2. 命中废弃 id：指向 update，不指向权限申请 ==")
h = R.record_failure_hint(cfg, PERM_MSG, LEGACY)
ok("update" in h, "TC-VER-04 首句就让他 review.py update", h)
ok("旧" in h and LEGACY in h, "TC-VER-05 说明是旧主表，并打出那个 id", h)
ok("records push" in h, "TC-VER-06 升完给补报命令", h)
ok("example.invalid" not in h and "点这个链接申请" not in h,
   "TC-VER-07 不再把人引去申请空间权限（她有权限也写不进去）", h)
ok("发布方修好上报配置" not in h,
   "TC-VER-08 不再甩锅「发布方修好上报配置」", h)

h2 = R.record_failure_hint(cfg, "socket timeout", LEGACY)
ok("update" in h2,
   "TC-VER-09 报错文本里没有 12607 也照样判（先看 id、再看报错）", h2)

# ------------------------------------------------- 3. 正常目标照旧走权限分支
print("\n== 3. 非废弃 id：原有权限分支不变 ==")
h3 = R.record_failure_hint(cfg, PERM_MSG, NEW)
ok("apply" in h3, "TC-VER-10 新主表 + 12607 仍走权限申请指引", h3)
ok("update" not in h3, "TC-VER-11 不把正常目标误判成版本旧", h3)
ok(R.record_failure_hint(cfg, "socket timeout", NEW) == "",
   "TC-VER-12 跟权限无关的报错仍返回空串")


# 11510 / not found：探活说节点没了，也要先指向升级
class _FakeSpace:
    def __init__(self, msg):
        self.msg = msg

    def __call__(self, *a, **k):
        raise R.SpaceError("11510", self.msg)


_orig_call = R.space_call
try:
    R.space_call = _FakeSpace("11510 node not found")
    h4 = R.record_failure_hint(cfg, PERM_MSG, "SomeOtherOldDb")
finally:
    R.space_call = _orig_call
ok("update" in h4, "TC-VER-13 11510 分支同样先指向 update", h4)
ok("仍报同样的错" in h4, "TC-VER-14 升级后还错才找发布方，责任顺序写清", h4)

# ------------------------------------------------- 4. SKILL.md 三条底线
print("\n== 4. SKILL.md：三条硬约束在位 ==")
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("三条底线" in skill and "v2.3.4" in skill,
   "TC-RULE-01 新增「三条底线」小节并标注版本")
ok("禁止用 A+/A/B+/优/良/中" in skill,
   "TC-RULE-02 明令禁止用评级代替百分制")
ok("报告只能由脚本产出" in skill,
   "TC-RULE-03 明令报告只能由脚本产出")
ok("审核环节不许改原件" in skill,
   "TC-RULE-04 明令审核环节不许改原件")
ok("--recheck" in skill.split("## 三条底线")[1].split("---")[0],
   "TC-RULE-05 改稿后必须重新送审，并写出 --recheck 这条路")
ok(LEGACY in skill and "先看版本" in skill,
   "TC-RULE-06 资料库章节写明「12607 先看版本」，并带出旧主表 id")

# ------------------------------------------------- 5. 文案回退哨兵
print("\n== 5. 回退哨兵：旧归因文案不许回来 ==")
src = "\n".join(
    p.read_text(encoding="utf-8")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)
ok("发布方修好上报配置" not in src,
   "TC-VER-15 review.py 里已无「发布方修好上报配置」这句")
ok("python3 review.py update 升级到最新版" in src,
   "TC-VER-16 两处失败提示都给出 update 命令")

print(f"\n== 汇总：PASS {PASS} / FAIL {FAIL} ==")
sys.exit(0 if FAIL == 0 else 1)
