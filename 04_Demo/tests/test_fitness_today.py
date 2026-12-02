# -*- coding: utf-8 -*-
"""今日训练联动测试：按今天的饮食加量/减量。"""

import datetime
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import fitness  # noqa: E402
from app.constitution import assess  # noqa: E402

ANS = {
    "sex": "男", "height": "175", "weight": "70", "age": "20",
    "activity": "轻度（偶尔走动）", "exercise": "1–2 次", "regular": "一般",
    "sleep": "一般，偶尔熬夜", "temperature": "都还好", "energy": "一般",
    "goal": "减脂（降体重降体脂）", "taste": "清淡", "avoid": [],
    "budget": "12", "canteen": "楠苑", "dorm": "学苑3号楼", "phone_tail": "8899",
}


def program():
    return fitness.build_program(assess(ANS), 70)


class TestLocateToday(unittest.TestCase):
    def test_week_and_day(self):
        prog = program()
        start = datetime.date(2026, 12, 1)          # 周二
        week, day = fitness.locate_today(prog, start, datetime.date(2026, 12, 1))
        self.assertEqual((week, day), (1, 2))
        week, day = fitness.locate_today(prog, start, datetime.date(2026, 12, 10))
        self.assertEqual(week, 2)
        self.assertEqual(day, 4)

    def test_week_clamped(self):
        prog = program()
        week, _ = fitness.locate_today(prog, "2026-01-01", datetime.date(2026, 12, 1))
        self.assertEqual(week, 4)

    def test_session_of(self):
        prog = program()
        day = fitness.session_of(prog, 1, 1)
        self.assertIsNotNone(day)
        self.assertIn("blocks", day)


class TestEatingAdvice(unittest.TestCase):
    def test_thresholds(self):
        self.assertEqual(fitness.eating_advice(320)[0], "up")
        self.assertEqual(fitness.eating_advice(-340)[0], "down")
        self.assertEqual(fitness.eating_advice(10)[0], "same")
        self.assertIn("320", fitness.eating_advice(320)[1])


class TestAdjustSession(unittest.TestCase):
    def setUp(self):
        self.day = fitness.session_of(program(), 1, 1)     # 周一，力量日

    def test_up_adds_set_and_cardio(self):
        out = fitness.adjust_session(self.day, "up", 70)
        self.assertEqual(out["blocks"][0]["sets"], self.day["blocks"][0]["sets"] + 1)
        self.assertTrue(any(b["part"] == "有氧" for b in out["blocks"]), "加量应当补一段有氧")
        self.assertGreater(out["minutes"], self.day["minutes"])
        self.assertGreater(out["kcal"], self.day["kcal"])

    def test_down_reduces(self):
        out = fitness.adjust_session(self.day, "down", 70)
        self.assertEqual(out["blocks"][0]["sets"], self.day["blocks"][0]["sets"] - 1)
        self.assertFalse(any(b["part"] == "有氧" for b in out["blocks"]))
        self.assertLess(out["minutes"], self.day["minutes"])

    def test_same_untouched(self):
        out = fitness.adjust_session(self.day, "same", 70)
        self.assertEqual(out["minutes"], self.day["minutes"])
        self.assertEqual([b["sets"] for b in out["blocks"]],
                         [b["sets"] for b in self.day["blocks"]])

    def test_sets_never_below_one(self):
        day = dict(self.day)
        day["blocks"] = [dict(b, sets=1) for b in self.day["blocks"]]
        out = fitness.adjust_session(day, "down", 70)
        self.assertTrue(all(b["sets"] >= 1 for b in out["blocks"]))

    def test_rest_day_untouched(self):
        prog = program()
        rest = next((d for w in prog["weeks"] for d in w["days"] if d["type"] == "休息"), None)
        self.assertIsNotNone(rest)
        self.assertEqual(fitness.adjust_session(rest, "up", 70), rest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
