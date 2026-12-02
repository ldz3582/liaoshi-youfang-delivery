# -*- coding: utf-8 -*-
"""放纵餐（欺骗餐）联动测试。

需求：中午说"来顿放纵餐/想吃炸鸡"，中午就该给到炸物快餐，
且当天剩余餐次自动转清淡，训练计划补一段有氧把热量抵回来。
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

TMP = Path(tempfile.mkdtemp(prefix="lsyf-cheat-"))
ANS = {
    "sex": "男", "height": "175", "weight": "70", "age": "20",
    "activity": "轻度（偶尔走动）", "exercise": "1–2 次", "regular": "一般",
    "sleep": "一般，偶尔熬夜", "temperature": "都还好", "energy": "一般",
    "goal": "减脂（降体重降体脂）", "taste": "清淡", "avoid": ["香菜"],
    "budget": "30", "canteen": "楠苑", "dorm": "学苑3号楼", "phone_tail": "8899",
}
CHEAT_TEXT = "中午想吃顿放纵餐，要炸鸡和汉堡，预算30"


def setUpModule():
    """用临时库，不碰演示数据。"""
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


def build_plan(text=CHEAT_TEXT):
    profile = dict(assess(ANS))
    profile["budget"] = 30.0
    parsed = ai.parse_request(text, profile)
    profile.update({
        "goal": parsed["goal"], "budget": parsed["budget"], "canteen": parsed["canteen"],
        "_spicy": parsed["max_spicy"], "_weight": 70,
        "_cheat_meal": parsed["meal"] if parsed.get("cheat") else "",
        "_craving": list(parsed.get("craving") or []),
    })
    return parsed, plan_service.generate(1, profile)


class TestCheatParsing(unittest.TestCase):
    def test_cheat_words(self):
        for text in ("来顿放纵餐", "想吃欺骗餐", "今天想吃炸鸡", "想吃汉堡"):
            c = parse_requirement(text)
            self.assertTrue(c.cheat, f"{text} 应当识别为放纵餐")

    def test_light_after_cheat(self):
        c = parse_requirement("晚上清淡一点")
        self.assertFalse(c.cheat)
        self.assertTrue(c.light)

    def test_cheat_widens_kcal_band(self):
        normal = parse_requirement("午餐，想减脂")
        cheat = parse_requirement("午餐，放纵餐，想减脂")
        self.assertGreater(cheat.targets()[1], normal.targets()[1])

    def test_light_narrows_kcal_band(self):
        normal = parse_requirement("晚餐，想减脂")
        light = parse_requirement("晚餐，清淡一点，想减脂")
        self.assertLess(light.targets()[1], normal.targets()[1])


class TestCheatDayLinkage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parsed, cls.plan = build_plan()

    def test_cheat_meal_has_treat(self):
        meal = self.plan["meals"]["午餐"]
        self.assertTrue(meal["available"], "放纵餐应当能生成方案")
        names = [d["name"] for d in meal["dishes"]]
        hit = any(("炸" in n) or ("汉堡" in n) or ("鸡排" in n) for n in names)
        self.assertTrue(hit, f"放纵餐没给到炸物/汉堡：{names}")

    def test_cheat_meal_kcal_above_normal_band(self):
        meal = self.plan["meals"]["午餐"]
        self.assertGreaterEqual(meal["kcal"], 700,
                                f"放纵餐热量 {meal['kcal']} 看起来还是普通餐")

    def test_dinner_turned_light(self):
        dinner = self.plan["meals"]["晚餐"]
        lunch = self.plan["meals"]["午餐"]
        self.assertTrue(dinner["available"])
        self.assertLess(dinner["kcal"], lunch["kcal"], "放纵餐之后的晚餐应当更清淡")
        fried = [d["name"] for d in dinner["dishes"] if d["fried"]]
        self.assertEqual(fried, [], f"清淡晚餐不该出现炸物：{fried}")

    def test_fitness_makeup_added(self):
        cheat = self.plan.get("cheat") or {}
        makeup = cheat.get("makeup") or {}
        self.assertGreater(makeup.get("minutes", 0), 0, "放纵餐应当配补偿有氧")
        names = [b["name"] for b in self.plan["fitness"]["weeks"][0]["days"][0]["blocks"]]
        self.assertIn("放纵餐补偿有氧", names)

    def test_normal_plan_has_no_cheat(self):
        _, plan = build_plan("午餐，预算15，均衡")
        self.assertIsNone(plan.get("cheat"))
        self.assertFalse(any(b["name"] == "放纵餐补偿有氧"
                             for b in plan["fitness"]["weeks"][0]["days"][0]["blocks"]))


if __name__ == "__main__":
    unittest.main(verbosity=2)
