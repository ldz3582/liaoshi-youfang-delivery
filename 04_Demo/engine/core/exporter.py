# -*- coding: utf-8 -*-
"""导出：方案 CSV / 周报 CSV / Markdown 摘要。UTF-8-SIG 保证 Excel 中文不乱码。"""

import csv
import json
from pathlib import Path

PLAN_HEADERS = ["餐次", "序号", "菜名", "食堂", "窗口", "类别", "价格(元)",
                "热量(kcal)", "蛋白(g)", "蔬菜(g)", "辣度", "是否油炸"]


def export_plan_csv(result, path):
    c = result["constraints"]
    plan = result["plan"]
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(PLAN_HEADERS)
        for i, d in enumerate(plan.dishes, 1):
            w.writerow([c.meal, i, d.name, d.canteen, d.window, d.kind, d.price,
                        d.kcal, d.protein, d.veg,
                        ["不辣", "微辣", "中辣", "重辣"][min(d.spicy, 3)],
                        "是" if d.is_fried else "否"])
        w.writerow([])
        w.writerow(["合计", "", "", "", "", "", round(plan.price, 2), plan.kcal,
                    plan.protein, plan.veg, "", ""])
    return path


def export_day_csv(day_result, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["餐次", "方案", "菜名", "食堂", "价格(元)", "热量(kcal)", "蛋白(g)", "蔬菜(g)"])
        for meal, res in day_result.items():
            if not res.get("plan"):
                w.writerow([meal, "无可行方案", "", "", "", "", "", ""])
                continue
            for tag, p in [("主方案", res["plan"])] + [(f"备选{i + 1}", a) for i, a in enumerate(res["alternatives"])]:
                for d in p.dishes:
                    w.writerow([meal, tag, d.name, d.canteen, d.price, d.kcal, d.protein, d.veg])
                w.writerow([meal, tag, "小计", "", round(p.price, 2), p.kcal, p.protein, p.veg])
    return path


def export_weekly_csv(report, records, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(["日期", "餐次", "菜名", "热量(kcal)", "蛋白(g)", "蔬菜(g)", "花费(元)", "评析等级"])
        for r in records:
            w.writerow([r["date"], r["meal"], "、".join(r["菜名"]), r["热量"],
                        r["蛋白"], r["蔬菜"], r["花费"], r.get("等级", "")])
        w.writerow([])
        for k, v in report.items():
            if k == "建议":
                continue
            w.writerow([k, v])
    return path


def plan_markdown(result):
    plan = result["plan"]
    c = result["constraints"]
    lines = [f"### {c.meal}搭配方案（{c.goal} · {c.canteen or '不限食堂'}）", "",
             "| 菜名 | 食堂 | 类别 | 价格 | 热量 | 蛋白 | 蔬菜 |", "| --- | --- | --- | --- | --- | --- | --- |"]
    for d in plan.dishes:
        lines.append(f"| {d.name} | {d.canteen} | {d.kind} | {d.price:.1f} 元 | {d.kcal} kcal | "
                     f"{d.protein:.0f} g | {d.veg:.0f} g |")
    lines.append(f"| **合计** | | | **{plan.price:.1f} 元** | **{plan.kcal:.0f} kcal** | "
                 f"**{plan.protein:.0f} g** | **{plan.veg:.0f} g** |")
    return "\n".join(lines)


def save_json(obj, path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def load_json(path, default):
    path = Path(path)
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default
