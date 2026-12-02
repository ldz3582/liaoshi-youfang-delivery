# -*- coding: utf-8 -*-
"""领域层测试：体质、健身、账号、方案、订单、AI 回退。"""

import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path

from app import ai, auth, config, db, fitness, llm, order_service, plan_service
from app.constitution import assess, validate

TMP = Path(tempfile.mkdtemp(prefix="lsyf-test-"))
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
    llm.CONFIG_PATH = TMP / "llm.json"


def tearDownModule():
    try:
        if db._conn:
            db._conn.close()
    except Exception:  # noqa: BLE001
        pass
    db._conn = None
    shutil.rmtree(TMP, ignore_errors=True)


def make_user(prefix="t"):
    import time
    # 学号必须是数字：用 9 + 时间戳后 9 位，既唯一又满足 6–16 位
    sid = f"9{int(time.time() * 1000000) % 10**9:09d}"
    u, msg = auth.register(sid, "测试同学", "123456")
    assert u, msg
    return u


def make_plan(uid=None, profile=None):
    u = {"id": uid} if uid else make_user()
    p = dict(profile or assess(ANS))
    p["_weight"] = 70
    return u, plan_service.generate(u["id"], p), p


class ConstitutionTest(unittest.TestCase):
    def test_assess_normal(self):
        r = assess(ANS)
        self.assertEqual(r["goal"], "减脂")
        self.assertAlmostEqual(r["bmi"], 22.9, places=1)
        self.assertGreaterEqual(r["kcal_target"], 1200)
        self.assertEqual(r["protein_target"], 112)
        self.assertTrue(0 <= r["score"] <= 100)

    def test_bmi_low_override(self):
        ans = dict(ANS, weight="45")
        r = assess(ans)
        self.assertLess(r["bmi"], 18.5)
        self.assertEqual(r["goal"], "均衡")
        self.assertTrue(any("偏低" in w for w in r["warnings"]))

    def test_validation_missing(self):
        ok, msg = validate({})
        self.assertFalse(ok)
        self.assertIn("请回答", msg)

    def test_validation_out_of_range(self):
        ok, msg = validate(dict(ANS, height="300"))
        self.assertFalse(ok)
        self.assertIn("身高", msg)
        ok, msg = validate(dict(ANS, budget="3"))
        self.assertFalse(ok)
        self.assertIn("预算", msg)

    def test_assess_deterministic(self):
        a, b = assess(ANS), assess(ANS)
        a.pop("assessed_at"), b.pop("assessed_at")
        self.assertEqual(a, b)


class FitnessTest(unittest.TestCase):
    def profile(self, bmi=22.9):
        return {"goal": "减脂", "fitness_level": "新手", "bmi": bmi, "constitution": "平和"}

    def test_program_structure(self):
        p = fitness.build_program(self.profile(), 70)
        self.assertEqual(len(p["weeks"]), 4)
        for w in p["weeks"]:
            self.assertEqual(len(w["days"]), 7)
        self.assertTrue(any(d["type"] == "休息" for d in p["weeks"][0]["days"]))
        self.assertGreater(p["sessions_per_week"], 0)

    def test_progression(self):
        p = fitness.build_program(self.profile(), 70)
        w1 = next(d for d in p["weeks"][0]["days"] if d["type"] == "力量")
        w3 = next(d for d in p["weeks"][2]["days"] if d["type"] == "力量")
        self.assertGreaterEqual(sum(b["sets"] for b in w3["blocks"]),
                                sum(b["sets"] for b in w1["blocks"]))

    def test_deload_week4(self):
        p = fitness.build_program(self.profile(), 70)
        total = lambda w: sum(d["minutes"] for d in p["weeks"][w]["days"])  # noqa: E731
        self.assertLessEqual(total(3), total(2))

    def test_high_bmi_substitution(self):
        p = fitness.build_program(self.profile(30), 90)
        swapped = [b for w in p["weeks"] for d in w["days"] for b in d["blocks"] if b["swapped_from"]]
        self.assertTrue(swapped)
        names = {b["name"] for w in p["weeks"] for d in w["days"] for b in d["blocks"]}
        self.assertNotIn("慢跑", names)
        self.assertTrue(any("低冲击" in s for s in p["safety"]))

    def test_report(self):
        p = fitness.build_program(self.profile(), 70)
        r0 = fitness.report(p, [])
        self.assertEqual(r0["done"], 0)
        self.assertEqual(r0["pct"], 0)
        r1 = fitness.report(p, [{"week": 1, "day": 1, "rpe": 7, "done_at": "2026-12-01 10:00:00"}])
        self.assertEqual(r1["done"], 1)
        self.assertGreater(r1["minutes"], 0)
        self.assertIn("advice", r1)


class AuthTest(unittest.TestCase):
    def test_register_and_login(self):
        u = make_user("a")
        u2, msg = auth.login(u["sid"], "123456")
        self.assertIsNotNone(u2, msg)
        self.assertEqual(u2["id"], u["id"])

    def test_duplicate_register(self):
        u = make_user("b")
        u2, msg = auth.register(u["sid"], "另一个人", "123456")
        self.assertIsNone(u2)
        self.assertIn("已注册", msg)

    def test_wrong_password(self):
        u = make_user("c")
        u2, msg = auth.login(u["sid"], "bad-password")
        self.assertIsNone(u2)
        self.assertIn("不正确", msg)

    def test_session(self):
        u = make_user("d")
        token = auth.create_session(u["id"])
        self.assertIsNotNone(auth.user_for_token(token))
        auth.drop_session(token)
        self.assertIsNone(auth.user_for_token(token))


class PlanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.user, cls.plan, cls.profile = make_plan()

    def test_generate_three_meals(self):
        self.assertEqual(set(self.plan["meals"].keys()), {"早餐", "午餐", "晚餐"})
        for meal in ("早餐", "午餐", "晚餐"):
            m = self.plan["meals"][meal]
            self.assertTrue(m["available"], f"{meal}: {m.get('hint')}")
            self.assertEqual(m["checks_passed"], m["checks_total"])
            self.assertGreater(len(m["dishes"]), 1)

    def test_requirement_text(self):
        text = plan_service.requirement_text({"canteen": "楠苑", "budget": 12, "goal": "减脂",
                                              "taste": "清淡", "avoid": ["香菜"]}, "午餐")
        for kw in ("楠苑", "午餐", "预算12元", "不要辣", "不吃香菜"):
            self.assertIn(kw, text)

    def test_soldout_excluded(self):
        target = next((d for m in self.plan["meals"].values() for d in m["dishes"]
                       if d["id"] == "NY-09"), None)
        db.set_dish_status("NY-09", "off")
        try:
            p = plan_service.generate(self.user["id"], self.profile)
            ids = {d["id"] for m in p["meals"].values() for d in m["dishes"]}
            self.assertNotIn("NY-09", ids)
        finally:
            db.set_dish_status("NY-09", "on")

    def test_rotate_meal(self):
        m, msg = plan_service.rotate_meal(self.plan["id"], self.user["id"], "午餐")
        if m is None:
            self.assertIn("一个可行方案", msg)
        else:
            self.assertTrue(m["available"])

    def test_update_items(self):
        m = self.plan["meals"]["午餐"]
        keep = [d["id"] for d in m["dishes"][:-1]]
        new, msg = plan_service.update_items(self.plan["id"], self.user["id"], "午餐", keep)
        self.assertIsNotNone(new, msg)
        self.assertEqual(len(new["dishes"]), len(keep))
        self.assertLessEqual(new["kcal"], m["kcal"])


class OrderTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ny, _ = auth.login("ny001", "123456")
        cls.hy, _ = auth.login("hy001", "123456")
        cls.rider, _ = auth.login("rider001", "123456")
        cls.rider2, _ = auth.login("rider002", "123456")

    def new_order(self, meal="午餐"):
        """每个用例用独立学生与方案，避免进行中订单互相干扰。"""
        student, plan, _ = make_plan()
        o, msg = order_service.create(student, plan, meal, "少放盐",
                                      building="学苑3号楼", room="412", phone_tail="8899")
        self.assertIsNotNone(o, msg)
        return o, student, plan

    def test_create_and_duplicate(self):
        o, student, plan = self.new_order("早餐")
        self.assertEqual(o["status"], "pending")
        self.assertEqual(len(o["pickup_code"]), 4)
        self.assertEqual(o["address"], "学苑3号楼 412室")
        self.assertEqual(o["delivery_fee"], config.DELIVERY_FEE)
        self.assertEqual(o["total"], round(o["amount"] + config.DELIVERY_FEE, 1))
        o2, msg = order_service.create(student, plan, "早餐")
        self.assertIsNone(o2)
        self.assertIn("重复", msg)
        # 配送地址是必填项：没选楼栋或房间号不合法都拒绝
        s2, p2, _ = make_plan()
        o3, msg = order_service.create(s2, p2, "午餐")
        self.assertIsNone(o3)
        self.assertIn("宿舍楼", msg)
        o4, msg = order_service.create(s2, p2, "午餐", building="学苑3号楼", room="abc")
        self.assertIsNone(o4)
        self.assertIn("房间号", msg)

    def test_student_cannot_advance(self):
        o, student, _ = self.new_order("午餐")
        o2, msg = order_service.advance(o["id"], student, "next")
        self.assertIsNone(o2)
        self.assertIn("商家", msg)

    def test_merchant_full_flow(self):
        """出餐前由商家推进，出餐后由骑手接单、取餐、送达。"""
        o, _, _ = self.new_order("晚餐")
        for expect in ("accepted", "cooking", "ready"):
            o, msg = order_service.advance(o["id"], self.ny, "next")
            self.assertIsNotNone(o, msg)
            self.assertEqual(o["status"], expect)
        # 出餐后商家不能再推进
        o2, msg = order_service.advance(o["id"], self.ny, "next")
        self.assertIsNone(o2)
        self.assertIn("骑手", msg)

        o, msg = order_service.rider_accept(o["id"], self.rider)
        self.assertIsNotNone(o, msg)
        self.assertEqual(o["status"], "rider_taken")
        self.assertEqual(o["rider_id"], self.rider["id"])
        # 同一单不能被第二个骑手抢走
        o2, msg = order_service.rider_accept(o["id"], self.rider2)
        self.assertIsNone(o2)
        self.assertIn("其他骑手", msg)
        # 未取餐不能直接送达
        o2, msg = order_service.rider_deliver(o["id"], self.rider)
        self.assertIsNone(o2)
        o, msg = order_service.rider_pickup(o["id"], self.rider)
        self.assertIsNotNone(o, msg)
        self.assertEqual(o["status"], "picked")
        o, msg = order_service.rider_deliver(o["id"], self.rider)
        self.assertIsNotNone(o, msg)
        self.assertEqual(o["status"], "done")
        self.assertEqual(len(o["timeline"]), 7)

    def test_cross_shop_forbidden(self):
        o, _, _ = self.new_order("早餐")
        o2, msg = order_service.advance(o["id"], self.hy, "next")
        self.assertIsNone(o2)
        self.assertIn("其他食堂", msg)

    def test_cancel_rules(self):
        o, student, _ = self.new_order("午餐")
        o2, msg = order_service.advance(o["id"], student, "cancel")
        self.assertIsNotNone(o2, msg)
        self.assertEqual(o2["status"], "cancelled")

        o3, student3, _ = self.new_order("晚餐")
        order_service.advance(o3["id"], self.ny, "next")
        o4, msg = order_service.advance(o3["id"], student3, "cancel")
        self.assertIsNone(o4)
        self.assertIn("联系食堂", msg)

        # 出餐后商家也不能取消，只能由骑手继续配送
        order_service.advance(o3["id"], self.ny, "next")
        order_service.advance(o3["id"], self.ny, "next")
        o5, msg = order_service.advance(o3["id"], self.ny, "cancel")
        self.assertIsNone(o5)
        self.assertIn("交给骑手", msg)


class AiFallbackTest(unittest.TestCase):
    def setUp(self):
        os.environ.pop("LSYF_LLM_API_KEY", None)
        if llm.CONFIG_PATH.exists():
            llm.CONFIG_PATH.unlink()

    @classmethod
    def setUpClass(cls):
        os.environ.pop("LSYF_LLM_API_KEY", None)
        if llm.CONFIG_PATH.exists():
            llm.CONFIG_PATH.unlink()
        cls.profile = assess(ANS)
        u = make_user("ai")
        cls.plan = plan_service.generate(u["id"], dict(cls.profile, _weight=70))

    def test_fallbacks(self):
        parsed = ai.parse_request("楠苑午餐 12 元 不要辣", self.profile)
        self.assertEqual(parsed["source"], "rule")
        review = ai.plan_review(self.plan, self.profile)
        self.assertEqual(review["source"], "rule")
        coach = ai.coach("膝盖疼还能练吗", self.profile, self.plan)
        self.assertEqual(coach["source"], "rule")
        reading = ai.profile_reading(self.profile)
        self.assertEqual(reading["source"], "rule")

    def test_config_masking(self):
        cfg, _ = llm.save({"base_url": "https://api.deepseek.com/v1", "model": "deepseek-chat",
                           "api_key": "sk-test-placeholder-not-real"})
        self.assertIsNotNone(cfg)
        self.assertTrue(cfg["api_key_set"])
        self.assertNotIn("placeholder-not-real", cfg["api_key_masked"])
        self.assertTrue(cfg["available"])

    def test_invalid_base_url(self):
        cfg, msg = llm.save({"base_url": "ftp://example.com"})
        self.assertIsNone(cfg)
        self.assertIn("http", msg)


if __name__ == "__main__":
    unittest.main(verbosity=2)
