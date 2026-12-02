# -*- coding: utf-8 -*-
""""我想吃某个具体的菜"必须真的给出来。

背景：用户说"我想吃汉堡"，方案里一个堡都没有——旧实现只在文本里做关键词加分，
一旦这个菜被辣度/预算/结构卡掉，系统就静默换成别的菜，用户体感是"AI 听不懂我"。
这里锁死四条：
1. 点名想吃的菜，只要可行就必须出现在该餐；
2. 不辣的人想吃汉堡，给不辣汉堡，而不是强行放宽辣度；
3. 只有辣版时，放宽辣度必须在 conflicts 里留痕；
4. 真的排不进去（预算/营养冲突），必须给出原因，不能静默。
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

TMP = Path(tempfile.mkdtemp(prefix="lsyf-crave-"))
ANS = {
    "sex": "男", "height": "175", "weight": "70", "age": "20",
    "activity": "轻度（偶尔走动）", "exercise": "1–2 次", "regular": "一般",
    "sleep": "一般，偶尔熬夜", "temperature": "都还好", "energy": "一般",
    "goal": "减脂（降体重降体脂）", "taste": "清淡", "avoid": ["香菜"],
    "budget": "12", "canteen": "楠苑", "dorm": "学苑3号楼", "phone_tail": "8899",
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


def build_plan(text, budget=None):
    """复刻服务端 /api/ai/plan 的构造流程。"""
    profile = dict(assess(ANS))
    parsed = ai.parse_request(text, profile)
    named = plan_service.dishes_mentioned(text)
    if named:
        parsed["craving"] = list(dict.fromkeys(list(parsed.get("craving") or []) + named))
        parsed["cheat"] = True
    if budget is not None:
        parsed["budget"] = float(budget)
    profile.update({
        "goal": parsed["goal"], "budget": parsed["budget"], "canteen": parsed["canteen"],
        "_spicy": parsed["max_spicy"], "_spicy_want": bool(parsed.get("spicy_want")),
        "_weight": 70,
        "_cheat_meal": (parsed.get("meal") or "") if parsed.get("cheat") else "",
        "_craving": list(parsed.get("craving") or []),
    })
    plan = plan_service.generate(1, profile)
    return parsed, plan


def all_dishes(plan):
    return [d for m in plan["meals"].values() for d in m["dishes"]]


class TestCravingHonored(unittest.TestCase):
    def test_burger_appears(self):
        _, plan = build_plan("我想吃汉堡", budget=25)
        names = [d["name"] for d in all_dishes(plan)]
        self.assertTrue(any("堡" in n for n in names), f"说了想吃汉堡却没有汉堡：{names}")

    def test_nonspicy_user_gets_nonspicy_burger(self):
        _, plan = build_plan("我想吃汉堡", budget=25)
        burgers = [d for d in all_dishes(plan) if "堡" in d["name"]]
        self.assertTrue(burgers)
        self.assertTrue(all(d["spicy"] == 0 for d in burgers),
                        f"档案是不要辣，却给了辣汉堡：{[(d['name'], d['spicy_label']) for d in burgers]}")

    def test_named_dish_exact(self):
        _, plan = build_plan("想吃香辣鸡腿堡", budget=20)
        names = [d["name"] for d in all_dishes(plan)]
        self.assertIn("香辣鸡腿堡", names, f"点名的菜没出现：{names}")

    def test_spicy_relaxation_is_traced(self):
        """只有辣版时允许放宽，但必须在 conflicts 里写明。"""
        from engine.agents.agents import Orchestrator
        kb = plan_service.load_kb()
        out = Orchestrator(kb).plan_meal("楠苑午餐，预算20元，放纵餐，想吃香辣鸡腿堡，不要辣",
                                         extra={"craving": ["香辣鸡腿堡"], "cheat": True})
        self.assertTrue(any("辣度上限" in c for c in out["constraints"].conflicts),
                        f"放宽辣度没有留痕：{out['constraints'].conflicts}")

    def test_impossible_craving_explains(self):
        """奶茶当正餐排不进去，必须给出原因，不能静默换菜。"""
        _, plan = build_plan("我想喝奶茶", budget=12)
        meal = plan["meals"]["午餐"]
        joined = " ".join(meal.get("warnings") or [])
        self.assertIn("奶茶", joined, f"没排进去却没说明原因：{meal.get('warnings')}")

    def test_tight_budget_still_serves_the_dish(self):
        """预算只够单点时，宁可只给一个汉堡，也不要换成别的菜。"""
        _, plan = build_plan("我想吃汉堡", budget=12)
        names = [d["name"] for d in all_dishes(plan)]
        self.assertTrue(any("堡" in n for n in names), f"预算紧就把汉堡丢了：{names}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
