# -*- coding: utf-8 -*-
"""测试执行器：跑全部用例，并把真实结果导出为 CSV / JSON。

用法：
    python3 tests/run_tests.py
产物：
    docs/测试执行记录.csv
    docs/测试汇总.json
"""

import csv
import json
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.case_meta import CASES  # noqa: E402


class RecordingResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = []
        self._t0 = 0.0

    def startTest(self, test):
        super().startTest(test)
        self._t0 = time.time()

    def _key(self, test):
        parts = test.id().split(".")
        return ".".join(parts[-2:])

    def _add(self, test, status, detail):
        key = self._key(test)
        meta = CASES.get(key, {})
        self.records.append({
            "key": key,
            "module": meta.get("module", key.split(".")[0]),
            "title": getattr(test, "_testMethodDoc", None) or getattr(test, "_testMethodName", type(test).__name__),
            "pre": meta.get("pre", ""),
            "steps": meta.get("steps", ""),
            "expected": meta.get("expected", ""),
            "actual": detail,
            "status": status,
            "ms": round((time.time() - self._t0) * 1000),
            "at": time.strftime("%Y-%m-%d %H:%M:%S"),
        })

    def addSuccess(self, test):
        super().addSuccess(test)
        self._add(test, "通过", "通过：断言全部成立")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._add(test, "失败", "失败：" + str(err[1]).splitlines()[0][:200])

    def addError(self, test, err):
        super().addError(test, err)
        self._add(test, "错误", "错误：" + f"{err[0].__name__}: {str(err[1]).splitlines()[0][:180]}")

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self._add(test, "跳过", "跳过：" + reason)


def main():
    loader = unittest.TestLoader()
    suite = loader.discover(str(ROOT / "tests"), pattern="test_*.py", top_level_dir=str(ROOT))
    runner = unittest.TextTestRunner(verbosity=2, resultclass=RecordingResult)
    result = runner.run(suite)

    docs = ROOT / "docs"
    docs.mkdir(parents=True, exist_ok=True)
    rows = result.records
    csv_path = docs / "测试执行记录.csv"
    with open(csv_path, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["用例编号", "模块", "用例标题", "前置条件", "操作步骤", "预期结果",
                    "实际结果", "结论", "耗时(ms)", "执行时间"])
        for i, r in enumerate(rows, 1):
            w.writerow([f"TC-{i:03d}", r["module"], r["title"], r["pre"], r["steps"],
                        r["expected"], r["actual"], r["status"], r["ms"], r["at"]])

    passed = sum(1 for r in rows if r["status"] == "通过")
    summary = {
        "执行时间": time.strftime("%Y-%m-%d %H:%M:%S"),
        "用例总数": len(rows),
        "通过": passed,
        "失败": sum(1 for r in rows if r["status"] == "失败"),
        "错误": sum(1 for r in rows if r["status"] == "错误"),
        "跳过": sum(1 for r in rows if r["status"] == "跳过"),
        "通过率": f"{round(passed / len(rows) * 100, 1)}%" if rows else "0%",
        "按模块": {},
    }
    for r in rows:
        g = summary["按模块"].setdefault(r["module"], {"总数": 0, "通过": 0})
        g["总数"] += 1
        g["通过"] += 1 if r["status"] == "通过" else 0
    (docs / "测试汇总.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")

    print("\n" + "=" * 56)
    print(f"  用例 {summary['用例总数']} · 通过 {summary['通过']} · 失败 {summary['失败']} · 错误 {summary['错误']}")
    print(f"  通过率 {summary['通过率']}")
    print(f"  明细：{csv_path}")
    print("=" * 56)
    return 0 if not result.failures and not result.errors else 1


if __name__ == "__main__":
    sys.exit(main())
