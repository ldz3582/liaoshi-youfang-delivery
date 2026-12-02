# -*- coding: utf-8 -*-
"""HTTP 接口测试：真实启动服务、真实 Cookie、真实下单与接单。

BYOK 用本地 mock OpenAI 兼容服务验证，不依赖外网。
"""

import http.cookiejar
import json
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from app import config, db, llm
from app.server import make_server

TMP = Path(tempfile.mkdtemp(prefix="lsyf-api-"))
ANS = {
    "sex": "男", "height": "175", "weight": "70", "age": "20",
    "activity": "轻度（偶尔走动）", "exercise": "1–2 次", "regular": "一般",
    "sleep": "一般，偶尔熬夜", "temperature": "都还好", "energy": "一般",
    "goal": "减脂（降体重降体脂）", "taste": "清淡", "avoid": ["香菜"],
    "budget": "12", "canteen": "楠苑", "dorm": "学苑3号楼", "phone_tail": "8899",
}


class MockLLM(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(n) or b"{}")
        msgs = body.get("messages") or []
        system = next((m.get("content", "") for m in msgs if m.get("role") == "system"), "")
        if "意图解析器" in system:
            text = json.dumps({"meal": "午餐", "goal": "减脂", "budget": 12, "canteen": "楠苑",
                               "max_spicy": 0, "avoid": [], "reply": "mock 解析"}, ensure_ascii=False)
        elif "营养师" in system:
            text = "mock 营养师点评"
        elif "教练" in system:
            text = "mock 教练回答"
        elif "健康顾问" in system:
            text = "mock 报告解读"
        else:
            text = "连通正常"
        out = {"choices": [{"message": {"role": "assistant", "content": text}}]}
        data = json.dumps(out, ensure_ascii=False).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class Client:
    _n = 0

    def __init__(self):
        self.cj = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cj))

    def call(self, method, path, data=None):
        body = json.dumps(data).encode() if data is not None else None
        req = urllib.request.Request(BASE + path, data=body, method=method,
                                     headers={"Content-Type": "application/json"})
        try:
            with self.op.open(req) as r:
                return r.status, json.loads(r.read())
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read())

    def login(self, sid, pwd="123456"):
        return self.call("POST", "/api/auth/login", {"sid": sid, "password": pwd})


BASE = ""


def setUpModule():
    global BASE
    config.DB_PATH = TMP / "api.db"
    db._conn = None
    db.init()
    llm.CONFIG_PATH = TMP / "llm.json"
    global _srv, _mock
    _srv = make_server("127.0.0.1", 0)
    threading.Thread(target=_srv.serve_forever, daemon=True).start()
    BASE = f"http://127.0.0.1:{_srv.server_address[1]}"
    _mock = ThreadingHTTPServer(("127.0.0.1", 0), MockLLM)
    threading.Thread(target=_mock.serve_forever, daemon=True).start()


def tearDownModule():
    try:
        _srv.shutdown()
        _mock.shutdown()
    except Exception:  # noqa: BLE001
        pass
    try:
        if db._conn:
            db._conn.close()
    except Exception:  # noqa: BLE001
        pass
    db._conn = None
    shutil.rmtree(TMP, ignore_errors=True)


class ApiTest(unittest.TestCase):
    def test_unauthorized(self):
        c = Client()
        status, d = c.call("GET", "/api/me")
        self.assertEqual(status, 401)
        self.assertFalse(d["ok"])

    def test_login_and_me(self):
        c = Client()
        status, d = c.login("20240001")
        self.assertEqual(status, 200)
        self.assertEqual(d["user"]["sid"], "20240001")
        status, me = c.call("GET", "/api/me")
        self.assertEqual(status, 200)
        self.assertEqual(me["user"]["role"], "student")

    def test_profile_plan_order(self):
        c = Client()
        c.login("20240002")
        status, d = c.call("POST", "/api/profile", {"answers": ANS})
        self.assertEqual(status, 200, d)
        self.assertEqual(d["profile"]["goal"], "减脂")
        status, p = c.call("POST", "/api/plan/generate", {})
        self.assertEqual(status, 200, p)
        plan = p["plan"]
        for meal in ("早餐", "午餐", "晚餐"):
            self.assertTrue(plan["meals"][meal]["available"])
        status, o = c.call("POST", "/api/orders", {"plan_id": plan["id"], "meal": "午餐", "note": "少放盐",
                                                   "building": "学苑3号楼", "room": "412", "phone_tail": "8899"})
        self.assertEqual(status, 200, o)
        self.assertEqual(o["order"]["status"], "pending")
        self.assertEqual(o["order"]["address"], "学苑3号楼 412室")
        self.assertEqual(o["order"]["total"], round(o["order"]["amount"] + o["order"]["delivery_fee"], 1))
        status, dup = c.call("POST", "/api/orders", {"plan_id": plan["id"], "meal": "午餐"})
        self.assertEqual(status, 409)
        # 不填配送地址不能下单
        status, bad = c.call("POST", "/api/orders", {"plan_id": plan["id"], "meal": "晚餐"})
        self.assertEqual(status, 409)
        self.assertIn("宿舍楼", bad["error"])

        m = Client()
        m.login("ny001")
        status, mo = m.call("GET", "/api/merchant/orders?status=pending")
        self.assertEqual(status, 200)
        self.assertTrue(any(x["id"] == o["order"]["id"] for x in mo["orders"]))
        status, adv = m.call("POST", f"/api/merchant/orders/{o['order']['id']}/advance", {"action": "next"})
        self.assertEqual(status, 200, adv)
        self.assertEqual(adv["order"]["status"], "accepted")
        for expect in ("cooking", "ready"):
            status, adv = m.call("POST", f"/api/merchant/orders/{o['order']['id']}/advance", {"action": "next"})
            self.assertEqual(status, 200, adv)
            self.assertEqual(adv["order"]["status"], expect)
        # 出餐后商家不能再推进，交给骑手
        status, adv = m.call("POST", f"/api/merchant/orders/{o['order']['id']}/advance", {"action": "next"})
        self.assertEqual(status, 403)

        r = Client()
        r.login("rider001")
        status, ro = r.call("GET", "/api/rider/orders")
        self.assertEqual(status, 200)
        self.assertTrue(any(x["id"] == o["order"]["id"] for x in ro["available"]))
        for action, expect in (("accept", "rider_taken"), ("pickup", "picked"), ("deliver", "done")):
            status, d = r.call("POST", f"/api/rider/orders/{o['order']['id']}/{action}", {})
            self.assertEqual(status, 200, d)
            self.assertEqual(d["order"]["status"], expect)
            self.assertEqual(d["order"]["rider_name"], "骑手 · 王师傅")

    def test_byok_end_to_end(self):
        c = Client()
        c.login("20240001")
        base = f"http://127.0.0.1:{_mock.server_address[1]}/v1"
        status, d = c.call("POST", "/api/settings/llm",
                           {"preset": "custom", "base_url": base, "api_key": "sk-mock", "model": "mock"})
        self.assertEqual(status, 200, d)
        status, t = c.call("POST", "/api/settings/llm/test", {})
        self.assertEqual(status, 200, t)
        self.assertTrue(t["ok"])
        status, parsed = c.call("POST", "/api/ai/parse", {"text": "楠苑午餐 12 元 不要辣"})
        self.assertEqual(status, 200, parsed)
        self.assertEqual(parsed["parsed"]["source"], "llm")
        c.call("POST", "/api/profile", {"answers": ANS})
        status, plan = c.call("POST", "/api/ai/plan", {"text": "楠苑午餐 12 元 不要辣"})
        self.assertEqual(status, 200, plan)
        status, rev = c.call("POST", "/api/ai/plan-review", {"plan_id": plan["plan"]["id"]})
        self.assertEqual(status, 200, rev)
        self.assertEqual(rev["review"]["source"], "llm")
        # 恢复为未配置，避免影响其他用例
        if llm.CONFIG_PATH.exists():
            llm.CONFIG_PATH.unlink()


if __name__ == "__main__":
    unittest.main(verbosity=2)
