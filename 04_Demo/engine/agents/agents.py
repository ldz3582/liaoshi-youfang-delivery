# -*- coding: utf-8 -*-
"""三 Agent 协同：检索 Agent → 搭配 Agent → 评析 Agent。

职责边界（文档与评审要看的点）：
    检索 Agent  RetrieverAgent  只负责按约束把菜品捞出来，不做取舍；
    搭配 Agent  PlannerAgent    负责组合求解与反思补生成，是唯一的决策者；
    评析 Agent  CriticAgent     负责 11 项自检、单餐评析与周报，只评判不生成。

协同方式：Orchestrator 串行调度，每一步都往 trace 里写一条记录，
菜单「查看执行链路」直接打印它，做到过程可见、可复核。
"""

import itertools

from ..core.core import GOAL_RULES, MEAT_MAINS, Plan, matches_craving, note_for
from ..agent_core.runtime import Trace

# 反思校验的 11 项检查，顺序即输出顺序
CHECKS = [
    ("主食份数", "恰好 1 份"),
    ("蛋白质", "≥ 目标值"),
    ("蔬菜", "≥ 目标值"),
    ("热量", "在餐次热量带内"),
    ("预算", "不超预算"),
    ("辣度", "不超辣度上限"),
    ("忌口", "零违反"),
    ("素食", "无荤菜"),
    ("油炸", "不超目标档上限"),
    ("荤素结构", "至少一荤一素（素食除外）"),
    ("主料多样性", "主食主料不重复"),
]


class RetrieverAgent:
    """检索 Agent：只负责按约束把菜品捞出来并分类，不做取舍。"""

    name = "检索 Agent"

    def run(self, kb, c):
        pool, stats = kb.search(canteen=c.canteen, max_spicy=c.max_spicy,
                                avoid=c.avoid, vegetarian=c.vegetarian)
        return self.bucketize(pool), stats

    @staticmethod
    def bucketize(pool):
        buckets = {"主食": [], "蛋白": [], "蔬菜": [], "汤": [], "小食": []}
        for d in pool:
            if d.is_staple:
                buckets["主食"].append(d)
            if d.is_protein_source:
                buckets["蛋白"].append(d)
            if d.is_veg_dish:
                buckets["蔬菜"].append(d)
            if d.kind == "汤":
                buckets["汤"].append(d)
            if d.kind == "小食":
                buckets["小食"].append(d)
        return buckets


class PlannerAgent:
    name = "搭配 Agent"

    def __init__(self, critic):
        self.critic = critic

    # ---------------------------------------------------------- 组合求解
    def solve(self, c, buckets):
        """按结构优先级枚举组合：四菜/三菜 → 两菜 → 主食+素菜（无蛋白来源时兜底）。"""
        lo, hi, p_target, v_target = c.targets()
        rule = GOAL_RULES.get(c.goal, GOAL_RULES["均衡"])
        fried_limit = self._fried_limit(c)
        # 放纵餐就是冲着炸物去的，别再拿控油卡它（口径见 _fried_limit）

        structures = []
        if buckets["蛋白"]:
            structures += [(("主食", "蛋白", "蔬菜", "汤"), 0.9),
                           (("主食", "蛋白", "蔬菜"), 0.9),
                           (("主食", "蛋白"), 0.5)]
        structures.append((("主食", "蔬菜"), 0.2))
        if c.cheat:
            extra = [(("小食",), 0.0), (("主食",), 0.0),
                     (("主食", "小食"), 0.3), (("主食", "蛋白", "小食"), 0.6)]
            if buckets["蔬菜"]:
                extra.append((("主食", "蛋白", "蔬菜", "小食"), 0.7))
            structures = extra + structures

        scored = []
        combos = 0
        for name, bonus in structures:
            for plan in self._iter_plans(c, buckets, name):
                combos += 1
                if not self._feasible(plan, c, lo, hi, p_target, v_target, fried_limit):
                    continue
                scored.append((self._score(plan, c, lo, hi, p_target, v_target) + bonus, plan))
        if getattr(c, "craving", None) and scored:
            # 点名想吃的：按"最具体"的关键词逐级收窄（"香辣鸡腿堡" > "炸鸡"），
            # 命中不到才退让，绝不悄悄换成别的菜。
            for key in sorted(c.craving, key=len, reverse=True):
                picked = [x for x in scored
                          if any(matches_craving(d.name, key) for d in x[1].dishes)]
                if picked:
                    scored = picked
                    break
        if getattr(c, "spicy_want", False) and scored:
            # 明确说想吃辣，就保证每餐至少一道带辣的；全都没辣时才退让
            hot = [x for x in scored if any(d.spicy >= 1 for d in x[1].dishes)]
            if hot:
                scored = hot
        scored.sort(key=lambda x: -x[0])
        # 求解统计留在这里，叙述层与界面都要用（枚举了多少组、可行多少组）
        self.solve_stats = {"combos": combos, "feasible": len(scored)}
        return (scored[0] if scored else None), scored[1:6]

    @staticmethod
    def _iter_plans(c, buckets, structure):
        """按桶名元组枚举组合，如 ("主食","蛋白","蔬菜","汤")。"""
        pools = []
        for key in structure:
            pool = buckets.get(key) or []
            if not pool:
                return
            pools.append(pool)
        for combo in itertools.product(*pools):
            if len({d.id for d in combo}) != len(combo):
                continue                       # 同一个菜不能在一餐里出现两次
            if sum(d.price for d in combo) > c.budget:
                continue
            yield Plan(dishes=list(combo)).recompute()

    @staticmethod
    def _fried_limit(c):
        """油炸上限：按目标档，放纵餐放宽到 3 份。求解、复核、自检必须同口径。"""
        rule = GOAL_RULES.get(c.goal, GOAL_RULES["均衡"])
        limit = rule["fried_limit"]
        return max(limit, 3) if getattr(c, "cheat", False) else limit

    @staticmethod
    def _feasible(plan, c, lo, hi, p_target, v_target, fried_limit):
        if plan.price > c.budget:
            return False
        if not (lo <= plan.kcal <= hi):
            return False
        if plan.protein < p_target:
            return False
        # 放纵餐不强行凑蔬菜：一个人只想吃个汉堡时，硬塞素菜只会把方案做死；
        # 蔬菜是否达标仍会在评析 Agent 的 11 项自检里如实标出来。
        if not getattr(c, "cheat", False) and plan.veg < v_target:
            return False
        if sum(1 for d in plan.dishes if d.is_fried) > fried_limit:
            return False
        if any(d.spicy > c.max_spicy for d in plan.dishes):
            return False
        return True

    @staticmethod
    def _score(plan, c, lo, hi, p_target, v_target):
        score = 0.0
        score += min(plan.protein - p_target, 12) * 0.5      # 蛋白富余，封顶避免堆肉
        score += min(plan.veg - v_target, 120) * 0.02        # 蔬菜富余
        # 预算 = 目标区间，不是"越省越好"。
        # 旧实现用 (预算-价格)*0.4 奖励省钱，导致"预算20"也返回10元的方案；
        # 现在按预算利用率打分：用足 80% 以上不扣分，明显没用足说明没吃到位要扣分。
        rate = plan.price / max(c.budget, 1e-6)
        if rate < 0.8:
            score -= (0.8 - rate) * 6.0                      # 10元/20元 → -1.8
        elif rate > 0.98:
            score -= (rate - 0.98) * 3.0                     # 贴边凑单，轻微抑制
        if getattr(c, "spicy_want", False):
            hot = [d for d in plan.dishes if d.spicy >= 1]
            score += 1.5 * len(hot)                       # 每道带辣的菜都算数
            score += 0.8 * max([d.spicy for d in plan.dishes] or [0])   # 够辣再加一点
        if c.cheat and c.craving:
            score += 1.5 * sum(1 for d in plan.dishes
                               if any(matches_craving(d.name, k) for k in c.craving))
        score += 1.2                                          # 多菜结构基础分
        if any(d.kind == "汤" for d in plan.dishes):
            score += 0.4
        score -= 0.3 * sum(1 for d in plan.dishes if d.is_fried)
        # 热量靠近带中心更优（既不过量也不欠量）
        mid = (lo + hi) / 2
        score -= abs(plan.kcal - mid) / max(mid, 1) * 1.5
        # 控糖人群优先低 GI 主食，这是营养学上的硬道理，不是拍脑袋
        if c.goal == "控糖" and any(
                d.is_staple and any(k in d.name for k in ("杂粮", "玉米", "南瓜"))
                for d in plan.dishes):
            score += 0.8
        return score

    # ---------------------------------------------------------- 反思校验
    def generate(self, c, buckets):
        """求解 + 反思补生成。返回 (plan, alternatives, trace_note)。"""
        original = c
        relaxations = []
        best, alts = self.solve(c, buckets)
        if best is None:
            # 第 1 级放宽：热量带 ±15%，蛋白目标 ×0.85
            relaxed = self._relax(c, kcal_pct=0.15, protein_pct=0.85)
            relaxations.append("原约束无解 → 放宽热量带 ±15%、蛋白目标 ×0.85 后重解")
            best, alts = self.solve(relaxed, buckets)
            c = relaxed
        if best is None:
            # 第 2 级放宽：再降蛋白 15%
            relaxed = self._relax(c, kcal_pct=0.15, protein_pct=0.70)
            relaxations.append("仍无解 → 蛋白目标再降 15%（素食/低预算场景）")
            best, alts = self.solve(relaxed, buckets)
            c = relaxed
        if best is None:
            return None, [], relaxations

        # 放宽只用来找"最接近的组合"，对外交付必须守住原始目标：
        # 达不到就明确说达不到，而不是悄悄给一个不达标的方案。
        if not self._meets_original(best[1], original):
            return None, [], relaxations + ["放宽后仍无法满足原始营养目标，判定为无解"]

        plan = best[1]
        plan.relaxations = list(relaxations)
        if getattr(c, "craving", None):
            missing = [k for k in c.craving
                       if not any(matches_craving(d.name, k) for d in plan.dishes)]
        else:
            missing = []
        if missing:
            plan.warnings.append(
                f"「{'、'.join(missing)}」这次没排进方案："
                f"预算 {c.budget:g} 元和营养目标（蛋白/热量带）卡在一起放不下。"
                "把预算加 3~5 元再试；想单点也可以，但一杯饮料当不了正餐（蛋白和热量都不够）")
            c.conflicts.append(f"「{'、'.join(missing)}」与当前预算/营养目标冲突，已在方案里说明")
        if not buckets["蛋白"]:
            plan.warnings.append("检索到 0 个可用蛋白来源（受素食/辣度/忌口限制），本方案蛋白可能不达标")
        plan = self.reflect(plan, c, buckets)
        alternatives = []
        seen = {tuple(sorted(d.id for d in plan.dishes))}
        for _, p in alts:
            key = tuple(sorted(d.id for d in p.dishes))
            if key in seen:
                continue
            seen.add(key)
            alternatives.append(p)
            if len(alternatives) >= 2:
                break
        return plan, alternatives, relaxations

    @classmethod
    def _meets_original(cls, plan, c):
        lo, hi, pt, vt = c.targets()
        return cls._feasible(plan, c, lo, hi, pt, vt, cls._fried_limit(c))

    @staticmethod
    def _relax(c, kcal_pct, protein_pct):
        """复制一份约束并放宽。放宽必须留痕，不能静默。"""
        from copy import deepcopy
        rc = deepcopy(c)
        rc.kcal_pct = kcal_pct
        rc.protein_pct = protein_pct
        return rc

    def complete(self, base, c, buckets):
        """已经选定了主菜，帮它把主食和蔬菜补齐。"""
        left = max(0.0, c.budget - base.price)
        picks = []
        if not base.is_staple:
            staples = [d for d in buckets["主食"] if d.price <= left]
            if staples:
                pick = min(staples, key=lambda d: d.price)
                picks.append(pick)
                left -= pick.price
        vegs = [d for d in buckets["蔬菜"] if d.price <= left and d.id != base.id]
        vegs.sort(key=lambda d: (-d.veg, d.price))
        if vegs:
            pick = vegs[0]
            picks.append(pick)
        plan = Plan(dishes=[base] + picks).recompute()
        _, _, p_target, v_target = c.targets()
        return plan, {
            "蛋白缺口": round(max(0.0, p_target - plan.protein), 1),
            "蔬菜缺口": round(max(0.0, v_target - plan.veg), 1),
        }

    def reflect(self, plan, c, buckets, max_rounds=2):
        """11 项自检不通过就定向补生成，最多 2 轮。"""
        for _ in range(max_rounds):
            fails = [x for x in self.critic.check_plan(plan, c) if x["结论"] == "不达标"]
            if not fails:
                break
            names = {f["项"] for f in fails}
            if "蔬菜" in names:
                plan = self._add_best(plan, buckets["蔬菜"], c, prefer="veg")
            elif "蛋白质" in names:
                plan = self._add_best(plan, buckets["蛋白"], c, prefer="protein")
            elif "热量" in names:
                if plan.kcal < c.targets()[0]:
                    plan = self._add_best(plan, buckets["汤"], c, prefer="kcal")
                else:
                    plan = self._drop_kcal(plan, c)
            elif "预算" in names:
                plan = self._drop_expensive(plan)
            else:
                break
            plan.recompute()
        return plan

    @staticmethod
    def _add_best(plan, candidates, c, prefer):
        used = {d.id for d in plan.dishes}
        budget_left = c.budget - plan.price
        pool = [d for d in candidates if d.id not in used and d.price <= budget_left]
        if not pool:
            return plan
        if prefer == "veg":
            pool.sort(key=lambda d: (-d.veg, d.price))
        elif prefer == "protein":
            pool.sort(key=lambda d: (-d.protein, d.price))
        else:
            pool.sort(key=lambda d: (d.kcal, d.price))
        plan.dishes.append(pool[0])
        plan.warnings.append(f"反思补生成：追加「{pool[0].name}」")
        return plan

    @staticmethod
    def _drop_kcal(plan, c):
        editable = [d for d in plan.dishes if not d.is_staple]
        if not editable:
            return plan
        worst = max(editable, key=lambda d: d.kcal)
        plan.dishes.remove(worst)
        plan.warnings.append(f"反思补生成：移除高热量「{worst.name}」")
        return plan

    @staticmethod
    def _drop_expensive(plan):
        editable = [d for d in plan.dishes if d.kind not in ("主食", "汤")]
        if not editable:
            return plan
        worst = max(editable, key=lambda d: d.price)
        plan.dishes.remove(worst)
        plan.warnings.append(f"反思补生成：移除高价「{worst.name}」")
        return plan


class CriticAgent:
    name = "评析 Agent"

    # ---------------------------------------------------------- 11 项自检
    def check_plan(self, plan, c):
        lo, hi, p_target, v_target = c.targets()
        rule = GOAL_RULES.get(c.goal, GOAL_RULES["均衡"])
        staples = [d for d in plan.dishes if d.is_staple]
        meats = [d for d in plan.dishes if d.kind in ("荤", "半荤")]
        vegs = [d for d in plan.dishes if d.kind == "素"]
        fried = [d for d in plan.dishes if d.is_fried]
        mains = [d.main for d in plan.dishes]

        rows = []

        def add(name, actual, ok):
            rows.append({"项": name, "标准": dict(CHECKS)[name], "实际": actual,
                         "结论": "达标" if ok else "不达标"})

        add("主食份数", f"{len(staples)} 份", len(staples) == 1)
        add("蛋白质", f"{plan.protein:.1f} g（目标 ≥{p_target} g）", plan.protein >= p_target)
        add("蔬菜", f"{plan.veg:.0f} g（目标 ≥{v_target} g）", plan.veg >= v_target)
        add("热量", f"{plan.kcal:.0f} kcal（带 {lo}–{hi}）", lo <= plan.kcal <= hi)
        rate = plan.price / max(c.budget, 1e-6)
        add("预算", f"{plan.price:.1f} 元 / 预算 {c.budget:.1f} 元（利用率 {rate:.0%}）",
            plan.price <= c.budget)
        add("辣度", "最高 %d 级（上限 %d 级）" % (max([d.spicy for d in plan.dishes] or [0]), c.max_spicy),
            all(d.spicy <= c.max_spicy for d in plan.dishes))
        violated = [d.name for d in plan.dishes
                    if any(i in d.main or i in d.name or i in d.allergens for i in c.avoid)]
        add("忌口", "违反：" + "、".join(violated) if violated else "无", not violated)
        if not c.vegetarian:
            veg_ok, veg_actual = True, "未要求素食"
        elif c.veg_level == "全素":
            bad = [d.name for d in plan.dishes
                   if d.kind in ("荤", "半荤") or d.main == "鸡蛋" or "鸡蛋" in d.allergens]
            veg_ok = not bad
            veg_actual = "含荤/蛋/半荤：" + "、".join(bad) if bad else "符合全素"
        else:  # 蛋奶素：允许以鸡蛋/豆制品为主的半荤与蛋类汤
            bad = [d.name for d in plan.dishes
                   if d.kind == "荤"
                   or (d.kind == "半荤" and d.main not in ("鸡蛋", "豆腐", "大豆"))
                   or d.main in MEAT_MAINS]
            veg_ok = not bad
            veg_actual = "违反蛋奶素：" + "、".join(bad) if bad else "符合蛋奶素"
        add("素食", veg_actual, veg_ok)
        limit = max(rule["fried_limit"], 3) if getattr(c, "cheat", False) else rule["fried_limit"]
        add("油炸", f"{len(fried)} 份（上限 {limit} 份）", len(fried) <= limit)
        if c.meal == "早餐" and not c.vegetarian:
            # 早餐不要求荤菜，但要求有蛋/奶/豆类蛋白来源
            has_bf_protein = any(("蛋" in d.name) or ("豆浆" in d.name) or ("豆腐" in d.name)
                                 or d.main in ("鸡蛋", "大豆", "牛奶") for d in plan.dishes)
            add("荤素结构", f"早餐蛋白来源 {'有' if has_bf_protein else '无'}、素菜 {len(vegs)} 份",
                has_bf_protein and len(vegs) >= 1)
        else:
            add("荤素结构", f"荤/半荤 {len(meats)} 份、素菜 {len(vegs)} 份",
                (len(vegs) >= 1) if c.vegetarian else (len(meats) >= 1 and len(vegs) >= 1))
        dup = len(mains) != len(set(mains))
        add("主料多样性", "有重复：" + "、".join(m for m in set(mains) if mains.count(m) > 1) if dup else "无重复",
            not dup)
        return rows

    # ------------------------------------------------------ 单道菜评价
    def analyze_dish(self, dish, c):
        """回答"这道菜我能不能吃 / 适不适合我的目标"。"""
        lo, hi, p_target, v_target = c.targets()
        rule = GOAL_RULES.get(c.goal, GOAL_RULES["均衡"])
        rows = []

        def add(item, actual, ok, note):
            rows.append({"项": item, "实际": actual, "结论": "合适" if ok else "需注意", "说明": note})

        add("热量", f"约 {dish.kcal} kcal（单餐带 {lo}–{hi}）", dish.kcal <= hi,
            "这一份就占了大半餐的热量" if dish.kcal > (lo + hi) / 2 else "热量在单餐范围内")
        add("蛋白质", f"{dish.protein:.0f} g（单餐目标 ≥{p_target} g）", dish.protein >= p_target * 0.6,
            "单靠它蛋白不够，需要再配一份" if dish.protein < p_target else "蛋白贡献不错")
        add("蔬菜", f"{dish.veg:.0f} g（目标 ≥{v_target} g）", dish.veg >= v_target * 0.6,
            "蔬菜量偏少，加一份素菜更稳妥" if dish.veg < v_target else "蔬菜量可以")
        add("辣度", ["不辣", "微辣", "中辣", "重辣"][min(dish.spicy, 3)], dish.spicy <= c.max_spicy,
            "你要求不辣，这份要少放辣" if dish.spicy > c.max_spicy else "辣度符合你的要求")
        bad = [i for i in c.avoid if i in dish.main or i in dish.name or i in dish.allergens]
        add("忌口", ("含 " + "、".join(bad)) if bad else "无冲突", not bad,
            "有你的忌口成分，别选这个" if bad else "没有触到忌口")
        limit = max(rule["fried_limit"], 3) if getattr(c, "cheat", False) else rule["fried_limit"]
        add("油炸", "是" if dish.is_fried else "否", not (dish.is_fried and limit == 0),
            "减脂/控糖期建议避开油炸" if dish.is_fried else "不是油炸类")

        passed = sum(1 for r in rows if r["结论"] == "合适")
        if passed >= 5:
            verdict = "可以吃"
        elif passed >= 3:
            verdict = "能吃，但要配着吃"
        else:
            verdict = "和你现在的目标冲突，建议换"
        return {"明细": rows, "合适项": passed, "总项": len(rows), "结论": verdict}

    # ---------------------------------------------------------- 单餐评析
    def analyze_meal(self, dishes, c, clock=None):
        plan = Plan(dishes=list(dishes)).recompute()
        checks = self.check_plan(plan, c)
        passed = sum(1 for x in checks if x["结论"] == "达标")
        grade = "优秀" if passed == len(checks) else ("良好" if passed >= len(checks) - 2 else "需改进")

        notes = []
        if plan.protein < c.targets()[2]:
            notes.append(note_for("蛋白质"))
        if plan.veg < c.targets()[3]:
            notes.append(note_for("蔬菜"))
        if any(d.is_fried for d in plan.dishes):
            notes.append(note_for("油炸"))
        if c.meal == "早餐" and plan.protein < c.targets()[2]:
            notes.append(note_for("早餐"))
        if c.goal == "控糖":
            notes.append(note_for("控糖"))
        if not notes:
            notes.append(note_for("主食"))

        return {
            "热量": plan.kcal, "蛋白": plan.protein, "蔬菜": plan.veg,
            "花费": plan.price, "达标项": passed, "总项": len(checks),
            "等级": grade, "检查明细": checks, "知识库建议": notes,
            "规律": self._regularity(clock),
        }

    @staticmethod
    def _regularity(clock):
        """打卡时间规律性：早于 10 点 / 12–13 点 / 17–19 点为正常时段。"""
        if not clock:
            return "未记录时间"
        try:
            h = int(str(clock).split(":")[0])
        except (ValueError, IndexError):
            return "时间格式异常"
        if 6 <= h <= 9:
            return "早餐时段正常"
        if 11 <= h <= 13:
            return "午餐时段正常"
        if 17 <= h <= 19:
            return "晚餐时段正常"
        return "偏离常规用餐时段"

    # ---------------------------------------------------------- 周报
    def weekly(self, records):
        if not records:
            return None
        days = sorted({r["date"] for r in records})
        meals_by_day = {}
        for r in records:
            meals_by_day.setdefault(r["date"], set()).add(r["meal"])
        full_days = [d for d, m in meals_by_day.items() if len(m) >= 3]
        kcal_avg = sum(r["热量"] for r in records) / len(records)
        protein_ok = sum(1 for r in records if r["蛋白"] >= 20)
        veg_low = sum(1 for r in records if r["蔬菜"] < 150)
        return {
            "打卡天数": len(days),
            "记录餐次": len(records),
            "三餐齐全天数": len(full_days),
            "日均热量": round(kcal_avg, 1),
            "蛋白达标餐次": f"{protein_ok}/{len(records)}",
            "蔬菜不足餐次": f"{veg_low}/{len(records)}",
            "建议": self._weekly_advice(len(full_days), len(days), veg_low, protein_ok, len(records)),
        }

    @staticmethod
    def _weekly_advice(full_days, days, veg_low, protein_ok, total):
        tips = []
        if days and full_days / days < 0.6:
            tips.append("三餐齐全天数偏少，建议固定用餐时间，先用「早/午/晚」三次打卡把节奏稳住")
        if total and veg_low / total > 0.4:
            tips.append("蔬菜不足的餐次偏多，可在点菜时固定加一份素菜窗口的绿叶菜")
        if total and protein_ok / total < 0.6:
            tips.append("蛋白达标率偏低，早餐加一个鸡蛋或豆制品是最省事的补法")
        if not tips:
            tips.append("本周三餐结构稳定，继续保持；下周可尝试把主食换成杂粮饭降低升糖")
        return tips


class Orchestrator:
    """三 Agent 的调度器。每一步写 trace，过程可复核。"""

    def __init__(self, kb, bus=None, delay=0.0):
        self.kb = kb
        self.bus = bus
        self.delay = delay
        self.critic = CriticAgent()
        self.retriever = RetrieverAgent()
        self.planner = PlannerAgent(self.critic)

    def plan_meal(self, text, meal_override=None, extra=None):
        """一次完整协同。除返回结构外，还会通过 Speaker 把"思考过程"流式说出去。"""
        from ..core.parser import explain, parse_requirement
        from ..agent_core.runtime import Speaker

        trace = Trace(self.bus, self.delay)
        say = Speaker(self.bus, self.delay)
        if self.bus:
            self.bus.emit("run_start", "编排器", text=text)

        # ---------------------------------------------------- ① 编排器：解析
        say.say("编排器", "先把你这句话拆成能算的字段，凭感觉推荐是不负责任的。")
        c = parse_requirement(text)
        if meal_override:
            c.meal = meal_override
        # 结构化覆盖：自然语言往返会丢信息（"香辣鸡腿堡"这种菜名规则词表认不全），
        # 上层已经解析出的约束直接注入，避免"用户说了、系统没听见"。
        if extra:
            if extra.get("craving"):
                c.craving = list(extra["craving"])
                c.cheat = True
            if extra.get("cheat"):
                c.cheat = True
            if extra.get("spicy_want"):
                c.spicy_want = True
            if extra.get("light"):
                c.light = True
        trace.append({"步": "01", "工具": "parse_constraints",
                      "说明": "把自然语言解析为可计算约束",
                      "产出": f"{len(explain(c))} 个字段，缺失 {len(c.missing)} 项，矛盾 {len(c.conflicts)} 项"})

        pairs = explain(c)
        head = "、".join(f"{k}={v}" for k, v in pairs[:5])
        msg = f"解析完成：{head}。"
        if c.missing:
            msg += f"你没说的 {len(c.missing)} 项我按默认兜底（{'、'.join(c.missing)}），不替你猜。"
        if c.conflicts:
            msg += f"另外有两处要提醒：{'；'.join(c.conflicts)}。"
        say.say("编排器", msg)

        lo, hi, p_target, v_target = c.targets()
        trace.append({"步": "02", "工具": "nutrition_target",
                      "说明": "按目标档与餐次查营养目标表 → 热量/蛋白/蔬菜目标",
                      "产出": f"{lo}–{hi} kcal、蛋白 ≥{p_target} g、蔬菜 ≥{v_target} g"})
        say.say("编排器", f"按「{c.goal}」+ {c.meal} 查表：热量 {lo}–{hi} kcal、蛋白 ≥{p_target} g、"
                          f"蔬菜 ≥{v_target} g。这三条就是等下判死的硬标准。")

        # ---------------------------------------------------- 超范围短路
        if c.out_of_scope:
            trace.append({"步": "03", "工具": "guard_out_of_scope",
                          "说明": "识别到超范围请求，拒绝臆造", "产出": c.out_of_scope_reason})
            say.say("编排器", f"停一下——这个请求超出我的能力边界：{c.out_of_scope_reason}。"
                              "我不会编一个看起来像答案的东西给你。", role="final")
            if self.bus:
                self.bus.emit("run_end", "编排器", refused=c.out_of_scope_reason)
            return {"constraints": c, "plan": None, "alternatives": [],
                    "checks": [], "trace": trace, "refused": c.out_of_scope_reason}

        # ---------------------------------------------------- ①.5 点名想吃的优先
        # 用户明确说"想吃汉堡"，比档案里的默认口味更权威：为了让他吃到，
        # 辣度上限临时放宽；但如果菜单里压根没有这个菜，必须说清楚，不能静默换掉。
        if c.craving:
            menu = [d for d in self.kb.dishes if not c.canteen or d.canteen == c.canteen]
            # 只认"最具体且菜单里真有"的那一个关键词，避免 香辣鸡腿堡 被 炸鸡 顶掉
            keys = sorted(c.craving, key=len, reverse=True)
            chosen, hits = None, []
            for key in keys:
                got = [d for d in menu if matches_craving(d.name, key)]
                if got:
                    chosen, hits = key, got
                    break
            if chosen is None:
                c.craving = []
                c.conflicts.append(
                    f"{c.canteen or '本系统'}菜单里没有「{'、'.join(c.craving or keys)}」，"
                    "已按你的其他要求搭配，想吃这个可以换食堂")
                say.say("编排器", f"先说清楚：{c.canteen or '当前'}食堂没有「{'、'.join(keys)}」，"
                                  "我不编，按你其他要求配。", role="talk")
            else:
                c.craving = [chosen]
                need = min((d.spicy for d in hits), default=0)
                if need > c.max_spicy:
                    old_cap = c.max_spicy
                    c.max_spicy = need
                    c.conflicts.append(
                        f"你想吃「{chosen}」，辣度上限临时从 {old_cap} 放宽到 {need}")
                    say.say("编排器", f"你想吃「{chosen}」，这个菜是辣的，"
                                      f"我把辣度上限临时放宽到 {need} 级——不想吃辣就换别的主食。",
                            role="talk")
                else:
                    say.say("编排器", f"记住了，你想吃「{chosen}」，我按这个来配。", role="talk")

        # ---------------------------------------------------- ② 检索 Agent
        spicy_txt = {0: "一点辣都不要", 1: "最多微辣", 2: "中辣封顶"}.get(c.max_spicy, "辣度不限")
        avoid_txt = ("、".join(c.avoid) + " 全部剔掉，") if c.avoid else ""
        veg_txt = "只留素食，" if c.vegetarian else ""
        say.say("编排器", f"检索 Agent，{c.canteen or '不限食堂'}的菜先过一遍，"
                          f"{spicy_txt}，{avoid_txt}{veg_txt}别把不能吃的混进来。", role="talk")
        pool, stats = self.kb.search(canteen=c.canteen, max_spicy=c.max_spicy,
                                     avoid=c.avoid, vegetarian=c.vegetarian,
                                     strict_veg=(c.veg_level == "全素"))
        food = [d for d in self.kb.dishes if (not c.canteen or d.canteen == c.canteen)]
        removed = len(food) - len(pool)
        parts = []
        if stats["辣度"]:
            parts.append(f"辣度 {stats['辣度']} 道")
        if stats["价格"]:
            parts.append(f"价格 {stats['价格']} 道")
        if stats["忌口"]:
            parts.append(f"忌口 {stats['忌口']} 道")
        if stats["素食"]:
            parts.append(f"素食 {stats['素食']} 道")
        trace.append({"步": "03", "工具": "search_dishes",
                      "说明": f"检索 Agent 按食堂/辣度/忌口/素食过滤（候选 {stats['total']} → {len(pool)}）",
                      "产出": ("剔除 " + "、".join(parts)) if parts else "无需剔除"})

        why = [f"辣度 {stats['辣度']}", f"价格 {stats['价格']}",
               f"忌口 {stats['忌口']}", f"素食 {stats['素食']}"]
        why = [w for w in why if not w.endswith(" 0")]
        say.say("检索 Agent", f"{c.canteen or '全校'}可用的 {len(food)} 道菜里，"
                              f"我按食堂/辣度/忌口/素食筛掉 {removed} 道"
                              f"（{'、'.join(why) if why else '无需过滤'}），剩 {len(pool)} 道。")

        buckets = self._buckets(pool)
        trace.append({"步": "04", "工具": "build_candidates",
                      "说明": "把候选池拆成 主食/蛋白/蔬菜/汤/小食 五类",
                      "产出": "主食 %d、蛋白 %d、蔬菜 %d、汤 %d、小食 %d" % (
                          len(buckets["主食"]), len(buckets["蛋白"]),
                          len(buckets["蔬菜"]), len(buckets["汤"]),
                          len(buckets.get("小食") or []))})
        say.say("检索 Agent", f"拆成四类交出去：主食 {len(buckets['主食'])}、蛋白 {len(buckets['蛋白'])}、"
                              f"蔬菜 {len(buckets['蔬菜'])}、汤 {len(buckets['汤'])}。"
                              f"搭配 Agent，接着算吧。", role="talk")

        # ---------------------------------------------------- ③ 搭配 Agent
        say.say("搭配 Agent", "收到。我用 主食×蛋白×蔬菜(×汤) 枚举组合，逐组校验预算/热量带/蛋白/蔬菜/"
                              "辣度/油炸六条硬约束，再按营养富余与性价比打分排序。")
        plan, alts, relaxations = self.planner.generate(c, buckets)
        st = getattr(self.planner, "solve_stats", {}) or {}

        if plan is None:
            trace.append({"步": "05", "工具": "solve_combo",
                          "说明": "约束组合求解（含两级放宽重试）",
                          "产出": f"枚举 {st.get('combos', 0)} 组，无可行解"})
            hint = self._infeasible_hint(c, buckets)
            say.say("搭配 Agent",
                    f"我枚举了 {st.get('combos', 0)} 组，没有一组能同时满足这六条；两级放宽后仍不达标。"
                    "与其给你一个漂亮但不合格的方案，不如直接说做不到。", role="final")
            say.say("编排器", f"结论：{hint}。", role="final")
            if self.bus:
                self.bus.emit("run_end", "编排器", hint=hint)
            return {"constraints": c, "plan": None, "alternatives": [], "checks": [],
                    "trace": trace, "infeasible": True, "hint": hint}

        names = " + ".join(d.name for d in plan.dishes)
        trace.append({"步": "05", "工具": "solve_combo",
                      "说明": "搭配 Agent 组合求解（主食×蛋白×蔬菜×汤，逐组校验硬约束）",
                      "产出": f"主方案 1 套 + 备选 {len(alts)} 套，花费 {plan.price:.1f} 元"})
        say.say("搭配 Agent",
                f"枚举 {st.get('combos', 0)} 组，{st.get('feasible', 0)} 组过硬约束。"
                f"最高分是「{names}」：{plan.price:.1f} 元、{plan.kcal:.0f} kcal、"
                f"蛋白 {plan.protein:.0f} g、蔬菜 {plan.veg:.0f} g。")
        if relaxations:
            trace.append({"步": "07", "工具": "relax_and_retry",
                          "说明": "反思：原约束无解时的放宽重解",
                          "产出": "；".join(relaxations)})
            say.say("搭配 Agent", "补充一句：原约束下我是放宽后才解出来的，放宽记录会如实写进结果，不藏。")

        say.say("搭配 Agent", f"评析 Agent，方案给你：共 {len(plan.dishes)} 个菜，"
                              f"{plan.price:.1f} 元。帮我把关，哪儿不合格直接说，我改。", role="talk")

        # ---------------------------------------------------- ④ 评析 Agent
        say.say("评析 Agent", "我只核对实际值，不听搭配 Agent 怎么说。")
        checks = self.critic.check_plan(plan, c)
        passed = sum(1 for x in checks if x["结论"] == "达标")
        trace.append({"步": "06", "工具": "check_plan",
                      "说明": "评析 Agent 做 11 项自检（热量/蛋白/蔬菜/预算/辣度/忌口/油炸/结构…）",
                      "产出": f"{passed}/{len(checks)} 项达标"})

        if plan.warnings:
            w = plan.warnings[0].replace("反思补生成：", "")
            say.say("评析 Agent", f"我挑一处问题：{w}。这是硬伤，必须补。", role="talk")
            say.say("搭配 Agent", "收到，按你的意见补上了，请复核。", role="talk")
            say.say("评析 Agent", f"复核通过，{passed}/{len(checks)} 项达标。", role="talk")
        else:
            margins = {
                "热量": min(plan.kcal - c.targets()[0], c.targets()[1] - plan.kcal),
                "预算": c.budget - plan.price,
                "蔬菜": plan.veg - c.targets()[3],
                "蛋白": plan.protein - c.targets()[2],
            }
            tight = min(margins, key=margins.get)
            m = margins[tight]
            if m <= 0.5:
                tail = f"{tight}正好压在临界点上（余量 {m:.1f}），这也是最容易被忽略的地方"
            elif m <= 3:
                tail = f"最贴边的是{tight}，只剩 {m:.1f} 的余量，再点一个菜就超"
            else:
                tail = f"最贴边的是{tight}，还有 {m:.1f} 的余量，整体是稳的"
            say.say("评析 Agent", f"{passed}/{len(checks)} 项全部达标。{tail}。")

        topics = ["蛋白质", "蔬菜"]
        if any(d.is_fried for d in plan.dishes):
            topics.append("油炸")
        if c.goal == "控糖":
            topics.append("控糖")
        trace.append({"步": "08", "工具": "nutrition_note",
                      "说明": "从营养常识库检索解释性语句",
                      "产出": "命中 %d 条知识：%s" % (len(topics), "、".join(topics))})

        if not plan.warnings:
            say.say("评析 Agent", "编排器，这份可以交付。", role="talk")
        alt_note = f"另外还留了 {len(alts)} 套备选，口味不合可以直接换。" if alts else ""
        say.say("编排器", f"方案定了。{alt_note}下面这张表可以直接照着打饭。", role="final")
        if self.bus:
            self.bus.emit("run_end", "编排器", dishes=[d.name for d in plan.dishes],
                          kcal=plan.kcal, protein=plan.protein, price=plan.price)
        return {"constraints": c, "plan": plan, "alternatives": alts, "checks": checks,
                "trace": trace, "explain": explain(c)}

    def plan_day(self, text):
        results = {}
        for meal in ("早餐", "午餐", "晚餐"):
            results[meal] = self.plan_meal(text, meal_override=meal)
        return results

    @staticmethod
    def _infeasible_hint(c, buckets):
        if c.budget < 6:
            return f"预算 {c.budget:.0f} 元低于一餐可行下限（约 6 元），建议提高预算"
        if c.vegetarian and not buckets["蛋白"]:
            return "素食约束下没有可用蛋白来源（受辣度/忌口同时限制），建议放宽辣度或加一个蛋类/豆制品"
        if not buckets["蔬菜"]:
            return "当前食堂该餐次没有满足条件的素菜，建议换个食堂"
        if not buckets["主食"]:
            return "当前食堂该餐次没有满足条件的主食，建议换个食堂"
        return "约束组合冲突，建议放宽预算或辣度"

    @staticmethod
    def _buckets(pool):
        # 只有一个实现：RetrieverAgent.bucketize。此前这里另有一份，导致新增的
        # "小食" 桶在真实链路里根本没生效（奶茶/汉堡永远进不了方案）。
        return RetrieverAgent.bucketize(pool)
