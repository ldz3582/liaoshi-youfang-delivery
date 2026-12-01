# -*- coding: utf-8 -*-
"""智能体评测：对 80 条金标样本跑「可解 / 应拒答」两类判定。

指标口径：
    正确率 = 全部金标要点都命中的样本数 / 样本总数（严格口径）
    召回率 = 命中要点总数 / 金标要点总数

金标要点：
    可解样本 5 点：主食恰好 1 份、蛋白达标、蔬菜达标、热量在带内、硬约束（预算/辣度/忌口/素食）
    拒答样本 3 点：明确拒绝、给出原因、说明边界或替代建议

用法：
    python3 tools/evaluate.py
    python3 tools/evaluate.py --set data/holdout_a_12.json --tag holdoutA
"""

import argparse
import csv
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from engine.agents.agents import Orchestrator          # noqa: E402
from engine.core.core import MEAT_MAINS, Constraints, DishKB  # noqa: E402

EVALSET = ROOT / "data" / "evalset_80.json"
OUT = ROOT / "docs"
SOLVABLE_POINTS = ["主食", "蛋白质", "蔬菜", "热量", "硬约束"]
REFUSAL_POINTS = ["行为", "说明", "边界"]


def gold_constraints(cons):
    c = Constraints()
    c.meal = cons.get("meal", "午餐")
    c.goal = cons.get("goal", "均衡")
    c.budget = float(cons.get("budget", 15.0))
    c.canteen = cons.get("canteen", "")
    c.veg_level = cons.get("veg_level", "")
    c.vegetarian = bool(c.veg_level)
    c.max_spicy = int(cons.get("max_spicy", 3))
    c.avoid = list(cons.get("avoid", []))
    return c


def judge_solvable(result, gc):
    plan = result.get("plan")
    if result.get("refused") or plan is None:
        return {k: False for k in SOLVABLE_POINTS}, "未给出方案"
    lo, hi, pt, vt = gc.targets()
    points = {
        "主食": len([d for d in plan.dishes if d.is_staple]) == 1,
        "蛋白质": plan.protein >= pt - 1e-6,
        "蔬菜": plan.veg >= vt - 1e-6,
        "热量": lo <= plan.kcal <= hi,
    }
    ok = plan.price <= gc.budget + 1e-6
    ok = ok and all(d.spicy <= gc.max_spicy for d in plan.dishes)
    ok = ok and not any(i in d.main or i in d.name or i in d.allergens
                        for d in plan.dishes for i in gc.avoid)
    if gc.veg_level == "全素":
        ok = ok and not any(d.kind in ("荤", "半荤") or d.main == "鸡蛋" or "鸡蛋" in d.allergens
                            for d in plan.dishes)
    elif gc.veg_level == "蛋奶素":
        ok = ok and not any(d.kind == "荤" or d.main in MEAT_MAINS for d in plan.dishes)
    points["硬约束"] = ok
    return points, ""


def judge_refusal(result):
    reason = result.get("refused") or ""
    hint = result.get("hint") or ""
    refused = bool(result.get("refused")) or result.get("plan") is None
    points = {
        "行为": refused,
        "说明": refused and len(reason or hint) >= 6,
        "边界": refused and any(k in (reason or hint) for k in
                             ("不提供", "只做", "不在", "建议", "请", "无法", "不含", "不属于", "仅提供")),
    }
    return points, "" if refused else "硬给了方案，未拒绝"


def run(evalset):
    kb = DishKB.load()
    engine = Orchestrator(kb)
    samples = json.loads(Path(evalset).read_text(encoding="utf-8"))
    rows = []
    for s in samples:
        result = engine.plan_meal(s["输入"])
        gc = gold_constraints(s["约束"])
        if s["期望"] == "solvable":
            points, note = judge_solvable(result, gc)
            total = SOLVABLE_POINTS
        else:
            points, note = judge_refusal(result)
            total = REFUSAL_POINTS
        hit = sum(1 for k in total if points[k])
        plan = result.get("plan")
        rows.append({
            "编号": s["id"], "类别": s["类别"], "期望": s["期望"], "输入": s["输入"],
            "智能体行为": "拒绝/无解" if (result.get("refused") or plan is None) else "给方案",
            "方案": " + ".join(d.name for d in plan.dishes) if plan else "",
            "热量": round(plan.kcal) if plan else "", "蛋白": round(plan.protein, 1) if plan else "",
            "蔬菜": round(plan.veg) if plan else "", "花费": round(plan.price, 1) if plan else "",
            "命中要点": hit, "要点总数": len(total),
            "完全正确": "是" if hit == len(total) else "否",
            "失分要点": "、".join(k for k in total if not points[k]) or "",
            "判定备注": note, "备注": s.get("备注", ""),
            "_points": points, "_total": total,
        })
    return rows


def summarize(rows):
    n = len(rows)
    correct = sum(1 for r in rows if r["完全正确"] == "是")
    hit = sum(r["命中要点"] for r in rows)
    total = sum(r["要点总数"] for r in rows)
    by_cat = {}
    for cat in ("正常任务", "边界与歧义", "对抗与超范围"):
        sub = [r for r in rows if r["类别"] == cat]
        if sub:
            by_cat[cat] = {"样本数": len(sub),
                           "正确数": sum(1 for r in sub if r["完全正确"] == "是"),
                           "正确率": round(sum(1 for r in sub if r["完全正确"] == "是") / len(sub), 4),
                           "要点数": sum(r["要点总数"] for r in sub),
                           "命中数": sum(r["命中要点"] for r in sub)}
    by_point = {}
    for name in SOLVABLE_POINTS + REFUSAL_POINTS:
        rel = [r for r in rows if name in r["_total"]]
        if rel:
            by_point[name] = {"金标": len(rel), "命中": sum(1 for r in rel if r["_points"][name])}
    return {"样本总数": n, "正确样本数": correct, "正确率": round(correct / n, 4),
            "命中要点数": hit, "金标要点总数": total, "召回率": round(hit / total, 4),
            "分类别": by_cat, "分要点": by_point}


def write(rows, summary, tag=""):
    OUT.mkdir(parents=True, exist_ok=True)
    suffix = f"_{tag}" if tag else ""
    detail = OUT / f"eval_detail{suffix}.csv"
    cols = ["编号", "类别", "期望", "输入", "智能体行为", "方案", "热量", "蛋白", "蔬菜",
            "花费", "命中要点", "要点总数", "完全正确", "失分要点", "判定备注", "备注"]
    with detail.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=cols, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            w.writerow(r)
    (OUT / f"eval_summary{suffix}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return detail


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--set", default="")
    ap.add_argument("--tag", default="")
    args = ap.parse_args()
    evalset = Path(args.set) if args.set else EVALSET
    if not evalset.is_absolute():
        evalset = ROOT / evalset
    rows = run(evalset)
    summary = summarize(rows)
    detail = write(rows, summary, args.tag)
    print(f"样本 {summary['样本总数']} ｜ 正确 {summary['正确样本数']} ｜ "
          f"正确率 {summary['正确率'] * 100:.2f}% ｜ 召回率 {summary['召回率'] * 100:.2f}%")
    for k, v in summary["分类别"].items():
        print(f"  {k}: {v['正确数']}/{v['样本数']} = {v['正确率'] * 100:.1f}%")
    print("明细：", detail)


if __name__ == "__main__":
    main()
