# -*- coding: utf-8 -*-
"""对话指引的静态契约。分发包只含技能，开发目录另查专家入口。"""
import os
from pathlib import Path

root = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
skill = (root / "SKILL.md").read_text(encoding="utf-8")
agent = root / "plugins/script-review-expert/agents/script-review-expert.md"
guide = skill.partition("## 沿用上次稿")[2].split("\n## ", 1)[0]
cases = [
    ("无附件也能触发", skill.split("---", 2)[1], ("沿用上次稿", "看上次报告")),
    ("只查历史", guide, ("看上次报告", "不调用 `audit`")),
    ("确认来源", guide, ("同一剧名", "同一关", "多个版本", "找不到原稿")),
    ("局部改稿", guide, ("另存副本", "未改部分", "完整稿", "不自动送审")),
    ("完整新版", guide, ("以新文件为准", "--recheck", "不拼回旧内容")),
    ("长剧隔离", guide, ("200 集", "套号", "--append", "集段")),
    ("报告外引导", skill.partition("## 审完怎么回给用户")[2].split("\n## ", 1)[0],
     ("报告之外", "沿用上次稿", "已通过")),
]
if agent.is_file():
    cases.append(("专家入口", agent.read_text(encoding="utf-8"),
                  ("沿用上次稿", "看上次报告", "不自动送审")))

failed = 0
for label, content, terms in cases:
    missing = [term for term in terms if term not in content]
    failed += bool(missing)
    print("FAIL" if missing else "PASS", label, " ".join(missing))
print(f"PASS={len(cases) - failed} FAIL={failed}")
raise SystemExit(int(bool(failed)))
