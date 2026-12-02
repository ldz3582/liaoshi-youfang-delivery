# -*- coding: utf-8 -*-
"""HTTP 服务：JSON API + 静态页面。

刻意只用标准库（http.server + sqlite3），不引第三方依赖：
教师机解压即可运行，避免了 pip 安装失败导致现场无法演示。
"""

import argparse
import datetime
import json
import mimetypes
import re
import sys
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import ai, auth, config, db, llm, order_service, plan_service
from .constitution import QUESTIONS, assess, validate

MAX_BODY = 1_000_000


def ok(**kw):
    kw["ok"] = True
    return kw


def err(msg, code=400):
    return {"ok": False, "error": msg, "_code": code}


class Handler(BaseHTTPRequestHandler):
    server_version = "LiaoShiYouFang/2.0"
    protocol_version = "HTTP/1.1"

    # ------------------------------------------------------------ 基础
    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        try:
            print(f"[{time.strftime('%H:%M:%S')}] {getattr(self, '_req', '-')} -> {code}", flush=True)
        except Exception:  # noqa: BLE001
            pass
        if isinstance(body, str):
            body = body.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj):
        code = obj.pop("_code", 200)
        token = obj.pop("_set_cookie", None)
        clear = obj.pop("_clear_cookie", False)
        headers = {}
        if token:
            headers["Set-Cookie"] = (
                f"{config.COOKIE_NAME}={token}; Path=/; HttpOnly; SameSite=Lax; "
                f"Max-Age={config.SESSION_DAYS * 86400}")
        if clear:
            headers["Set-Cookie"] = f"{config.COOKIE_NAME}=; Path=/; HttpOnly; Max-Age=0"
        self._send(code, json.dumps(obj, ensure_ascii=False), headers=headers)

    def _body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            return {}
        if length <= 0 or length > MAX_BODY:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8")) or {}
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def _cookie_token(self):
        raw = self.headers.get("Cookie") or ""
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == config.COOKIE_NAME:
                return v
        return ""

    def _user(self):
        return auth.user_for_token(self._cookie_token())

    def log_message(self, fmt, *args):
        pass

    def _is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1", "::ffff:127.0.0.1")

    def _error_log(self, exc):
        try:
            config.DATA.mkdir(parents=True, exist_ok=True)
            with open(config.DATA / "server_error.log", "a", encoding="utf-8") as f:
                f.write(traceback.format_exc() + "\n")
        except OSError:
            pass

    # ------------------------------------------------------------ GET
    def do_GET(self):
        parsed = urlparse(self.path)
        path, qs = parsed.path, parse_qs(parsed.query)
        self._req = f"GET {path}"
        try:
            if path.startswith("/api/"):
                return self._dispatch_get(path, qs)
            return self._static(path)
        except Exception as exc:  # noqa: BLE001
            self._error_log(exc)
            return self._json(err(f"服务异常：{type(exc).__name__}", 500))

    def _dispatch_get(self, path, qs):
        me = self._user()

        if path == "/api/health":
            return self._json(ok(status="up", time=db.q1("SELECT datetime('now','localtime') AS t")["t"]))
        if path == "/api/meta":
            raw = json.loads(config.DISHES_JSON.read_text(encoding="utf-8"))
            return self._json(ok(brand="聊食有方", canteens=config.CANTEENS,
                                 dish_count=len(raw["dishes"]), source=raw["meta"]["source"],
                                 disclaimer=raw["meta"]["disclaimer"],
                                 demo_students=[{"sid": s["sid"], "name": s["name"]} for s in config.DEMO_STUDENTS],
                                 demo_merchants=[{"sid": m["sid"], "name": m["name"]} for m in config.DEMO_MERCHANTS],
                                 demo_riders=[{"sid": r["sid"], "name": r["name"]} for r in config.DEMO_RIDERS],
                                 dorm_groups=config.DORM_GROUPS, dorm_buildings=config.DORM_BUILDINGS,
                                 delivery_fee=config.DELIVERY_FEE))
        if path == "/api/quiz":
            return self._json(ok(questions=QUESTIONS, canteens=config.CANTEENS))
        if path == "/api/settings/llm":
            return self._json(ok(config=llm.public(), ai=ai.status()))
        if path == "/api/ai/status":
            return self._json(ok(**ai.status()))

        if not me:
            return self._json(err("请先登录", 401))
        if path == "/api/me":
            p = auth.profile_for(me["id"])
            return self._json(ok(user=me, has_profile=bool(p),
                                 profile=(p["result"] if p else None)))
        if path == "/api/profile":
            p = auth.profile_for(me["id"])
            return self._json(ok(profile=(p["result"] if p else None),
                                 answers=(p["answers"] if p else None)))
        if path == "/api/plan/latest":
            return self._json(ok(plan=plan_service.latest_plan(me["id"])))
        if path == "/api/plans":
            rows = db.q("SELECT id,date,canteen,goal,created_at FROM plans WHERE user_id=?"
                        " ORDER BY created_at DESC, rowid DESC LIMIT 10", (me["id"],))
            return self._json(ok(plans=[dict(r) for r in rows]))

        m = re.match(r"^/api/orders/([A-Za-z0-9]+)$", path)
        if m:
            o = order_service.get(m.group(1))
            if not o or not self._can_view_order(me, o):
                return self._json(err("订单不存在", 404))
            return self._json(ok(order=o))
        if path == "/api/orders":
            return self._json(ok(orders=order_service.for_user(me["id"])))

        if path.startswith("/api/rider/"):
            if me["role"] != "rider":
                return self._json(err("需要骑手账号", 403))
            if path == "/api/rider/orders":
                return self._json(ok(**order_service.for_rider(me["id"])))
            if path == "/api/rider/stats":
                return self._json(ok(stats=order_service.rider_stats(me["id"])))
            return self._json(err("接口不存在", 404))

        if path.startswith("/api/merchant/"):
            if me["role"] != "merchant":
                return self._json(err("需要商家账号", 403))
            if path == "/api/merchant/orders":
                status = (qs.get("status") or [""])[0]
                return self._json(ok(orders=order_service.for_shop(me["shop_id"], status or None)))
            if path == "/api/merchant/stats":
                return self._json(ok(stats=order_service.stats(me["shop_id"])))
            if path == "/api/merchant/dishes":
                kb = plan_service.load_kb(include_soldout=True)
                off = db.soldout_ids()
                dishes = [dict(id=d.id, name=d.name, canteen=d.canteen, window=d.window,
                               price=d.price, kcal=d.kcal, protein=d.protein, kind=d.kind,
                               status=("off" if d.id in off else "on"))
                          for d in kb.dishes if d.canteen == self._canteen_of(me)]
                return self._json(ok(dishes=dishes))
            return self._json(err("接口不存在", 404))

        if path == "/api/fitness/today":
            return self._json(ok(**self._fitness_today(me)))
        if path == "/api/fitness/report":
            pid = (qs.get("plan_id") or [""])[0]
            plan = plan_service.get_plan(pid, me["id"]) if pid else plan_service.latest_plan(me["id"])
            if not plan:
                return self._json(ok(report=None, checkins=[]))
            rows = db.q("SELECT week,day,rpe,note,done_at FROM checkins WHERE user_id=? AND plan_id=?"
                        " ORDER BY week,day", (me["id"], plan["id"]))
            checkins = [dict(r) for r in rows]
            from . import fitness
            return self._json(ok(report=fitness.report(plan["fitness"], checkins),
                                 checkins=checkins, plan_id=plan["id"]))
        return self._json(err("接口不存在", 404))

    @staticmethod
    def _can_view_order(user, order):
        role = user["role"]
        if role == "student":
            return order["user_id"] == user["id"]
        if role == "merchant":
            return order["shop_id"] == user.get("shop_id")
        if role == "rider":
            return ((order["rider_id"] in (None, 0) and order["status"] == "ready")
                    or order["rider_id"] == user["id"])
        return False

    # ------------------------------------------------------------ 今日训练
    def _fitness_today(self, me, mode=None):
        """今日训练 + 按今天饮食的加减量。mode: auto/up/down（空=沿用已保存）。"""
        from . import fitness
        plan = plan_service.latest_plan(me["id"])
        if not plan:
            return {"session": None, "reason": "先生成今日方案，才有对应训练", "mode": "auto"}
        p = auth.profile_for(me["id"])
        profile = (p["result"] if p else {}) or {}
        week, day = fitness.locate_today(plan.get("fitness") or {}, plan.get("date"))
        base = fitness.session_of(plan.get("fitness") or {}, week, day)
        intake = round(sum(float((m or {}).get("kcal") or 0) for m in (plan.get("meals") or {}).values()))
        target = round(float(profile.get("kcal_target") or 0))
        auto_mode, _ = fitness.eating_advice(intake - target)
        key = f"{me['id']}|{datetime.date.today().isoformat()}"
        saved = _FIT_TODAY.get(key) or "auto"
        if mode:
            saved = mode
            _FIT_TODAY[key] = mode
            _fit_today_save()
        use = saved if saved != "auto" else auto_mode
        reason = fitness.mode_reason(use, intake - target)
        adjusted = fitness.adjust_session(base, use, float(profile.get("weight") or 65))
        return {"week": week, "day": day, "session": adjusted, "base": base, "mode": saved,
                "auto_mode": auto_mode, "reason": reason, "intake": intake, "target": target,
                "delta": intake - target}

    @staticmethod
    def _canteen_of(user):
        mp = {"SH-NY": "楠苑", "SH-YY": "雅苑", "SH-HY": "湖苑"}
        return mp.get(user.get("shop_id"), "")

    # ------------------------------------------------------------ POST
    def do_POST(self):
        path = urlparse(self.path).path
        self._req = f"POST {path}"
        try:
            if path.startswith("/api/"):
                return self._dispatch_post(path, self._body())
            return self._json(err("接口不存在", 404))
        except Exception as exc:  # noqa: BLE001
            self._error_log(exc)
            return self._json(err(f"服务异常：{type(exc).__name__}", 500))

    def _dispatch_post(self, path, body):
        if path == "/api/auth/register":
            u, msg = auth.register(body.get("sid"), body.get("name"), body.get("password"),
                                   body.get("dorm"), body.get("phone_tail"))
            if not u:
                return self._json(err(msg, 409))
            token = auth.create_session(u["id"])
            resp = ok(user=u)
            resp["_set_cookie"] = token
            return self._json(resp)
        if path == "/api/auth/login":
            u, msg = auth.login(body.get("sid"), body.get("password"))
            if not u:
                return self._json(err(msg, 401))
            token = auth.create_session(u["id"])
            resp = ok(user=u)
            resp["_set_cookie"] = token
            return self._json(resp)
        if path == "/api/auth/logout":
            auth.drop_session(self._cookie_token())
            return self._json(ok(bye=True, _clear_cookie=True))

        if path == "/api/settings/llm":
            if not self._is_local():
                return self._json(err("模型设置仅允许在本机修改", 403))
            cfg, msg = llm.save(body)
            if cfg is None:
                return self._json(err(msg, 422))
            return self._json(ok(config=cfg, ai=ai.status()))
        if path == "/api/settings/llm/test":
            if not self._is_local():
                return self._json(err("模型测试仅允许在本机执行", 403))
            if not llm.available():
                return self._json(err("请先填写并保存 BaseURL、API Key 与模型名", 409))
            res = llm.test()
            return self._json(ok(**res) if res.get("ok") else err(res.get("error") or "连接失败", 502))
        if path == "/api/settings/llm/models":
            if not self._is_local():
                return self._json(err("模型列表仅允许在本机获取", 403))
            ids, msg = llm.models(base_url=body.get("base_url"), api_key=body.get("api_key"))
            if ids is None:
                return self._json(err(msg or "拉取模型列表失败", 502))
            return self._json(ok(models=ids))


        me = self._user()
        if not me:
            return self._json(err("请先登录", 401))

        if path == "/api/profile":
            answers = body.get("answers") or {}
            valid, msg = validate(answers)
            if not valid:
                return self._json(err(msg, 422))
            result = assess(answers)
            auth.save_profile(me["id"], answers, result)
            return self._json(ok(profile=result))
        if path == "/api/plan/generate":
            p = auth.profile_for(me["id"])
            if not p:
                return self._json(err("请先完成体质检测", 409))
            if me["role"] != "student":
                return self._json(err("只有学生账号可以生成方案", 403))
            profile = dict(p["result"])
            if body.get("canteen") in config.CANTEENS:
                profile["canteen"] = body["canteen"]
            profile["_weight"] = float((p["answers"] or {}).get("weight") or 65)
            plan = plan_service.generate(me["id"], profile)
            return self._json(ok(plan=plan))

        m = re.match(r"^/api/plan/([A-Za-z0-9]+)/(shuffle|items)$", path)
        if m:
            plan_id, action = m.group(1), m.group(2)
            if me["role"] != "student":
                return self._json(err("只有学生账号可以调整方案", 403))
            if action == "shuffle":
                meal = body.get("meal")
                if meal not in plan_service.MEALS:
                    return self._json(err("餐次不合法", 422))
                payload, msg = plan_service.rotate_meal(plan_id, me["id"], meal)
                if payload is None:
                    return self._json(err(msg, 409))
                return self._json(ok(meal=payload))
            meal = body.get("meal")
            if meal not in plan_service.MEALS:
                return self._json(err("餐次不合法", 422))
            payload, msg = plan_service.update_items(plan_id, me["id"], meal, body.get("dish_ids") or [])
            if payload is None:
                return self._json(err(msg, 409))
            return self._json(ok(meal=payload))

        if path == "/api/orders":
            if me["role"] != "student":
                return self._json(err("只有学生账号可以下单", 403))
            plan = plan_service.get_plan(body.get("plan_id"), me["id"])
            if not plan:
                return self._json(err("方案不存在", 404))
            o, msg = order_service.create(me, plan, body.get("meal"), body.get("note", ""),
                                          body.get("building", ""), body.get("room", ""),
                                          body.get("phone_tail", ""))
            if not o:
                return self._json(err(msg, 409))
            return self._json(ok(order=o))

        m = re.match(r"^/api/orders/([A-Za-z0-9]+)/cancel$", path)
        if m:
            o, msg = order_service.advance(m.group(1), me, "cancel")
            if not o:
                return self._json(err(msg, 403))
            return self._json(ok(order=o))

        if path.startswith("/api/rider/"):
            if me["role"] != "rider":
                return self._json(err("需要骑手账号", 403))
            m = re.match(r"^/api/rider/orders/([A-Za-z0-9]+)/(accept|pickup|deliver)$", path)
            if m:
                fn = {"accept": order_service.rider_accept, "pickup": order_service.rider_pickup,
                      "deliver": order_service.rider_deliver}[m.group(2)]
                o, msg = fn(m.group(1), me)
                if not o:
                    return self._json(err(msg, 409))
                return self._json(ok(order=o))
            return self._json(err("接口不存在", 404))

        if path.startswith("/api/merchant/"):
            if me["role"] != "merchant":
                return self._json(err("需要商家账号", 403))
            m = re.match(r"^/api/merchant/orders/([A-Za-z0-9]+)/advance$", path)
            if m:
                o, msg = order_service.advance(m.group(1), me, body.get("action") or "next")
                if not o:
                    return self._json(err(msg, 403))
                return self._json(ok(order=o))
            m = re.match(r"^/api/merchant/dishes/([A-Za-z0-9\-]+)$", path)
            if m:
                status = body.get("status")
                if status not in ("on", "off"):
                    return self._json(err("状态只能是 on/off", 422))
                kb = plan_service.load_kb(include_soldout=True)
                d = kb.find(m.group(1))
                if not d or d.canteen != self._canteen_of(me):
                    return self._json(err("菜品不存在或不属于本食堂", 404))
                db.set_dish_status(d.id, status)
                return self._json(ok(dish_id=d.id, status=status))
            return self._json(err("接口不存在", 404))

        if path == "/api/ai/parse":
            p = auth.profile_for(me["id"])
            profile = (p["result"] if p else {})
            parsed = ai.parse_request(body.get("text") or "", profile)
            return self._json(ok(parsed=parsed, available=llm.available()))
        if path == "/api/ai/plan":
            if me["role"] != "student":
                return self._json(err("只有学生账号可以生成方案", 403))
            p = auth.profile_for(me["id"])
            if not p:
                return self._json(err("请先完成体质检测", 409))
            base = dict(p["result"])
            parsed = ai.parse_request(body.get("text") or "", base)
            # 原话里点名的菜（如"香辣鸡腿堡"）直接进 craving，别指望关键词词表穷举
            named = plan_service.dishes_mentioned(body.get("text") or "")
            if named:
                parsed["craving"] = list(dict.fromkeys(list(parsed.get("craving") or []) + named))
                parsed["cheat"] = True
            override = dict(base)
            override.update({
                "goal": parsed["goal"], "budget": parsed["budget"], "canteen": parsed["canteen"],
                "_cheat_meal": (parsed.get("meal") or "") if parsed.get("cheat") else "",
                "_craving": list(parsed.get("craving") or []),
                "_spicy_want": bool(parsed.get("spicy_want")),
                "_spicy": parsed["max_spicy"],
                "avoid": list(dict.fromkeys((base.get("avoid") or []) + parsed.get("avoid", []))),
                "_weight": float((p["answers"] or {}).get("weight") or 65),
            })
            plan = plan_service.generate(me["id"], override)
            return self._json(ok(plan=plan, parsed=parsed, available=llm.available()))
        if path == "/api/ai/plan-review":
            p = auth.profile_for(me["id"])
            plan = plan_service.get_plan(body.get("plan_id"), me["id"]) if body.get("plan_id") else plan_service.latest_plan(me["id"])
            if not plan:
                return self._json(err("方案不存在", 404))
            review = ai.plan_review(plan, (p["result"] if p else {}), force=bool(body.get("force", True)))
            return self._json(ok(review=review, available=llm.available()))
        if path == "/api/ai/coach":
            p = auth.profile_for(me["id"])
            plan = plan_service.latest_plan(me["id"])
            answer = ai.coach(body.get("question") or "", (p["result"] if p else {}), plan)
            return self._json(ok(answer=answer, available=llm.available()))
        if path == "/api/ai/profile-read":
            p = auth.profile_for(me["id"])
            if not p:
                return self._json(err("请先完成体质检测", 409))
            reading = ai.profile_reading(p["result"])
            return self._json(ok(reading=reading, available=llm.available()))

        if path == "/api/fitness/today":
            mode = (body.get("mode") or "auto").strip().lower()
            if mode not in ("auto", "up", "down"):
                return self._json(err("mode 只能是 auto / up / down", 422))
            return self._json(ok(**self._fitness_today(me, mode)))
        if path == "/api/fitness/checkin":
            plan = plan_service.get_plan(body.get("plan_id"), me["id"])
            if not plan:
                return self._json(err("方案不存在", 404))
            week, day = int(body.get("week") or 0), int(body.get("day") or 0)
            if not (1 <= week <= 4 and 1 <= day <= 7):
                return self._json(err("周次或训练日不合法", 422))
            target = next((d for w in plan["fitness"]["weeks"] if w["week"] == week
                           for d in w["days"] if d["day"] == day), None)
            if not target:
                return self._json(err("训练日不存在", 404))
            if target["type"] == "休息":
                return self._json(err("休息日不需要打卡", 409))
            rpe = max(1, min(10, int(body.get("rpe") or 6)))
            with db.tx() as conn:
                conn.execute(
                    "INSERT INTO checkins(user_id,plan_id,week,day,rpe,note,done_at)"
                    " VALUES(?,?,?,?,?,?,datetime('now','localtime'))"
                    " ON CONFLICT(user_id,plan_id,week,day) DO UPDATE SET"
                    " rpe=excluded.rpe, note=excluded.note, done_at=excluded.done_at",
                    (me["id"], plan["id"], week, day, rpe, (body.get("note") or "")[:120]))
            from . import fitness
            rows = db.q("SELECT week,day,rpe,note,done_at FROM checkins WHERE user_id=? AND plan_id=?"
                        " ORDER BY week,day", (me["id"], plan["id"]))
            checkins = [dict(r) for r in rows]
            return self._json(ok(report=fitness.report(plan["fitness"], checkins),
                                 checkins=checkins))
        return self._json(err("接口不存在", 404))

    # ------------------------------------------------------------ 静态
    def _static(self, path):
        rel = path.lstrip("/") or "index.html"
        target = (config.WEB / rel).resolve()
        if not str(target).startswith(str(config.WEB.resolve())):
            return self._send(403, "forbidden", "text/plain; charset=utf-8")
        if target.is_dir():
            target = target / "index.html"
        if not target.is_file():
            # SPA 回退
            target = config.WEB / "index.html"
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
            ctype += "; charset=utf-8"
        data = target.read_bytes()
        headers = {}
        if target.name == "index.html":
            headers["Cache-Control"] = "no-store"
            # 给静态资源加 mtime 版本号，避免浏览器继续用旧的 app.js
            ver = "0"
            try:
                ver = str(int(max((config.WEB / n).stat().st_mtime for n in ("app.js", "styles.css"))))
            except (OSError, ValueError):
                pass
            data = data.replace(b'/app.js"', f'/app.js?v={ver}"'.encode())
            data = data.replace(b'/styles.css"', f'/styles.css?v={ver}"'.encode())
        self._send(200, data, ctype, headers)


_FIT_TODAY_PATH = config.DATA / "fitness_today.json"
_FIT_TODAY = {}


def _fit_today_load():
    try:
        raw = json.loads(_FIT_TODAY_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            _FIT_TODAY.update({str(k): str(v) for k, v in raw.items()})
    except (OSError, ValueError):
        pass


def _fit_today_save():
    try:
        _FIT_TODAY_PATH.parent.mkdir(parents=True, exist_ok=True)
        _FIT_TODAY_PATH.write_text(json.dumps(_FIT_TODAY, ensure_ascii=False, indent=2), encoding="utf-8")
    except OSError:
        pass


_fit_today_load()


class AppServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_server(host="127.0.0.1", port=8770):
    return AppServer((host, port), Handler)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--host", default="127.0.0.1")
    args = ap.parse_args(argv)
    db.init()
    url = f"http://{args.host}:{args.port}"
    print("═" * 64)
    print("  聊食有方 · 校园体质 · 三餐 · 健身智能体")
    print("  三 Agent 协同（检索 → 搭配 → 评析）· 学生端 + 商家端 + 骑手端")
    print("═" * 64)
    print(f"  打开浏览器访问：{url}")
    print("  学生演示账号：20240001 / 123456")
    print("  商家演示账号：ny001 / 123456（楠苑）")
    print("  骑手演示账号：rider001 / 123456（送到学苑/紫藤宿舍楼下）")
    print("  按 Ctrl+C 停止")
    print("═" * 64)
    try:
        make_server(args.host, args.port).serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
