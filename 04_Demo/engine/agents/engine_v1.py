# -*- coding: utf-8 -*-
"""第一轮基线版引擎（保留用于缺陷复现与两轮对照）。

刻意做成"朴素版"，复现初版智能体的真实问题：
    只认食堂名，不看预算、不看辣度、不看忌口、不看营养目标，固定一荤一素一主食。
两轮评测的第一轮数据由它产生，第二轮由 agent/agents.py 的三 Agent 版产生。
保留它不是为了好看，是为了让"迭代有效"这件事可复核。
"""

from ..core.core import Plan


class EngineV1:
    name = "v1 基线引擎"

    def __init__(self, kb):
        self.kb = kb

    def plan_meal(self, text, meal_override=None):
        text = text or ""
        canteen = next((c for c in ("楠苑", "雅苑", "湖苑") if c in text), "楠苑")
        pool = [d for d in self.kb.dishes if d.canteen == canteen]
        staple = next((d for d in pool if d.kind == "主食"), None)
        meat = next((d for d in pool if d.kind in ("荤", "半荤")), None)
        veg = next((d for d in pool if d.kind == "素"), None)
        dishes = [d for d in (staple, meat, veg) if d is not None]
        plan = Plan(dishes=dishes).recompute() if dishes else None
        return {"plan": plan, "constraints": None, "refused": "", "hint": "",
                "checks": [], "trace": [], "alternatives": []}
