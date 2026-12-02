# -*- coding: utf-8 -*-
"""预算语义回归测试。

背景：v2.0 的打分把预算当"越省越好"（(预算-价格)*0.4 加分），
导致用户说"预算 20"时返回 10 元的方案——预算翻倍、方案不变。
这里锁死三条不变量：
1. 方案价格不得超过预算（硬约束）；
2. 预算够用时，方案要把预算用掉 80% 以上（"预算 20"不该给 10 元）；
3. 预算越高，落点价格不应下降（单调性）。
"""

import unittest
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.core.core import DishKB  # noqa: E402
from engine.agents.agents import Orchestrator  # noqa: E402

KB = DishKB.load(str(ROOT / "data" / "dishes.json"))


def plan_for(budget, text=None):
    orch = Orchestrator(KB)
    req = text or f"预算{budget:g}，午餐，想吃点肉"
    out = orch.plan_meal(req)
    return out, out.get("plan")


class TestBudgetSemantics(unittest.TestCase):
    def test_never_exceed_budget(self):
        for b in (6, 8, 10, 12, 15, 20, 25, 30):
            out, plan = plan_for(b)
            if plan is None:
                continue
            self.assertLessEqual(plan.price, out["constraints"].budget + 1e-9,
                                 f"预算 {b} 元却给出 {plan.price} 元方案")

    def test_budget_is_used_not_underspent(self):
        """预算 20 不能返回 10 元的方案（本轮真实缺陷）。"""
        out, plan = plan_for(20)
        self.assertIsNotNone(plan, "预算 20 元应当有解")
        rate = plan.price / out["constraints"].budget
        self.assertGreaterEqual(rate, 0.8,
                                f"预算 20 元只用了 {plan.price} 元（利用率 {rate:.0%}），"
                                "预算被当成了省钱目标")

    def test_budget_monotonic(self):
        prev = 0.0
        for b in (8, 12, 16, 20, 25):
            out, plan = plan_for(b)
            if plan is None:
                continue
            self.assertGreaterEqual(plan.price + 1e-9, prev,
                                    f"预算从上一档升到 {b} 元，落点价格反而降了")
            prev = plan.price

    def test_meal_targets_still_met(self):
        """放开预算不能以牺牲营养达标为代价。"""
        out, plan = plan_for(20)
        c = out["constraints"]
        lo, hi, p_target, v_target = c.targets()
        self.assertTrue(lo <= plan.kcal <= hi, f"热量 {plan.kcal} 不在 {lo}-{hi}")
        self.assertGreaterEqual(plan.protein, p_target)
        self.assertGreaterEqual(plan.veg, v_target)


if __name__ == "__main__":
    unittest.main(verbosity=2)
