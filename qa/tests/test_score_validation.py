"""脱敏复现 12 月 22 日的复查评分冲突。"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(ROOT / "scripts"))
import review as R


def block(scores, total):
    limits = (15, 15, 15, 10, 10, 10, 20, 5)
    return "".join(f"【维度{n}】{v}／{limits[n]}分\n" for n, v in enumerate(scores)) + f"【一卡总分】{total}／100分\n"


OLD = block([13, 13, 12, 6, 8, 8, 18, 7], 85)
NEW = block([13, 12, 12, 6, 8, 8, 18, 4], 81)
MARK = "**计分校正：**上列分项有误，以以下正式分数为准：\n"
HEAD = "## 二、整体结论\n"


class Scores(unittest.TestCase):
    def test_history(self):
        for previous in ("【上次总分】65分", "【上一轮总分】65／100分", "上次【一卡总分】65分"):
            for parse in (R.extract_score, R._report_total):
                self.assertIsNone(parse(previous))
                self.assertEqual(parse(previous + " → 【本次总分】88／100分"), 88)
                self.assertEqual(parse(previous + "\n【完本总分】88／100分（较上次+23）"), 88)
        self.assertEqual(R._report_total("【一卡总分】85"), 85)

    def test_corrected(self):
        text = HEAD + OLD + MARK + NEW + "\n## 三、复查对照\n【上次总分】74分"
        self.assertEqual(R.extract_score(text), 81)
        self.assertEqual(R._report_total(text), 81)
        math = R.check_report_math(text)
        self.assertTrue(math["ok"])
        self.assertEqual((math["sum"], math["dims"], math["full_sum"]), (81, 8, 100))
        self.assertFalse(R.recheck_verify("", text)["hard"])

    def test_conflicts(self):
        for text in (NEW + "【一卡总分】85分", OLD + NEW,
                     OLD + MARK + "【一卡总分】81分", OLD + MARK + NEW.replace("81／", "82／"),
                     OLD + MARK + "【维度甲】40/50分\n【维度乙】41/50分\n【一卡总分】81分"):
            with self.subTest(text=text[-40:]):
                self.assertFalse(R.check_report_math(HEAD + text)["ok"])
                self.assertIsNone(R.extract_score(HEAD + text))
                self.assertTrue(R.recheck_verify("", HEAD + text)["hard"])

    def test_overflow(self):
        for text in (OLD, "评分汇总：开篇7/5；框架40/45；人物40/50；总分87/100",
                     "|开篇|5|7|\n|框架|45|40|\n|人物|50|40|\n【总分】87分"):
            with self.subTest(text=text[:18]):
                self.assertFalse(R.check_report_math(text)["ok"])
                self.assertIn("超过", str(R.recheck_verify("", text)["hard"]))

    def test_references(self):
        self.assertEqual(R.extract_score("【上次总分】65分，本次总分88/100"), 88)
        self.assertIsNone(R.extract_score("【上次总分】65/100，上一轮总分65/100"))
        self.assertEqual(R.extract_score(HEAD + NEW + "## 三、复查对照\n上次【一卡总分】74分"), 81)
        self.assertEqual(R.extract_score("上次总分65/100，本次总分88/100"), 88)
        self.assertIsNone(R.extract_score("未评分，上次正式结果78/100"))

    def test_explicit_baseline(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "baseline.md"
            path.write_text(HEAD + OLD, encoding="utf-8")
            with self.assertRaises(SystemExit):
                R.find_prev_report({}, "card1", "sample", explicit=path)
            path.write_text(HEAD + OLD + MARK + NEW, encoding="utf-8")
            self.assertEqual(R.find_prev_report({}, "card1", "sample", explicit=path)["score"], 81)


if __name__ == "__main__":
    unittest.main()
