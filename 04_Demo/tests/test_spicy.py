# -*- coding: utf-8 -*-
"""辣度偏好测试。

背景：用户说"我想吃辣的"，但旧逻辑只把 max_spicy 当"上限"（默认已经是不限），
于是"想吃辣"和"随便"解析结果完全一样，推荐里一道辣的都没有。
这里锁死：说了想吃辣，每餐必须至少有一道带辣的菜。
"""

import shutil
import tempfile
import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app import ai, config, db, plan_service  # noqa: E402
from app.constitution import assess  # noqa: E402
from engine.core.parser import parse_requirement  # noqa: E402

TMP = Path(tempfile.mkdtemp(prefix="lsyf-spicy-"))
ANS = {
    "sex": "男", "height": "175", "weight": "70", "age": "20",
    "activity": "轻度（偶尔走动）", "exercise": "1–2 次", "regular": "一般",
    "sleep": "一般，偶尔熬夜", "temperature": "都还好", "energy": "一般",
    "goal": "均衡", "taste": "清淡", "avoid": [],
    "budget": "20", "canteen": "楠苑", "dorm": "学苑3号楼", "phone_tail": "8899",
}


def setUpModule():
    config.DB_PATH = TMP / "test.db"
    db._conn = None
    db.init()


def tearDownModule():
    try:
        if db._conn:
            db._conn.close()
    except Exception:  # noqa: BLE001
        pass
    db._conn = None
    shutil.rmtree(TMP, ignore_errors=True)


def build_plan(text):
    profile = dict(assess(ANS))
    profile["budget"] = 20.0
    parsed = ai.parse_request(text, profile)
    profile.update({
        "goal": parsed["goal"], "budget": parsed["budget"], "canteen": parsed["canteen"],
        "_spicy": parsed["max_spicy"], "_spicy_want": bool(parsed.get("spicy_want")),
        "_weight": 70, "_cheat_meal": "", "_craving": [],
    })
    return parsed, plan_service.generate(1, profile)


class TestSpicyParsing(unittest.TestCase):
    def test_want_spicy(self):
        for text in ("我想吃辣的", "来点辣的", "越辣越好", "无辣不欢", "想吃辣子鸡"):
            c = parse_requirement(text)
            self.assertTrue(c.spicy_want, f"{text} 应当识别为想吃辣")

    def test_no_spicy(self):
        c = parse_requirement("不要辣")
        self.assertFalse(c.spicy_want)
        self.assertEqual(c.max_spicy, 0)

    def test_mild_cap_not_want(self):
        c = parse_requirement("微辣就行")
        self.assertFalse(c.spicy_want)
        self.assertEqual(c.max_spicy, 1)


class TestSpicyPlan(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parsed, cls.plan = build_plan("我想吃辣的，预算20")

    def test_every_meal_has_chili(self):
        for meal, m in self.plan["meals"].items():
            if not m["available"]:
                continue
            hot = [d["name"] for d in m["dishes"] if d["spicy"] >= 1]
            self.assertTrue(hot, f"{meal} 一道辣的都没有：{[d['name'] for d in m['dishes']]}")

    def test_at_least_one_really_hot(self):
        hot_levels = [d["spicy"] for m in self.plan["meals"].values() if m["available"]
                      for d in m["dishes"]]
        self.assertGreaterEqual(max(hot_levels or [0]), 2, "想吃辣却连中辣都没有")

    def test_no_spicy_request_stays_clean(self):
        _, plan = build_plan("不要辣，预算20")
        for meal, m in plan["meals"].items():
            if not m["available"]:
                continue
            hot = [d["name"] for d in m["dishes"] if d["spicy"] >= 1]
            self.assertEqual(hot, [], f"{meal} 说了不要辣却出现了辣菜：{hot}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
