# -*- coding: utf-8 -*-
"""测试用例元数据：给每个 unittest 方法补上前置条件、步骤与预期结果。

运行 tests/run_tests.py 时会把真实执行结果写入 docs/测试执行记录.csv。
"""

CASES = {
    # ------------------------------------------------------------ 体质检测
    "ConstitutionTest.test_assess_normal": {
        "module": "体质检测", "pre": "已登录，填写 17 题问卷",
        "steps": "提交 175cm/70kg/20 岁/减脂答案",
        "expected": "goal=减脂，BMI≈22.9，热量≥1200，蛋白=112g，score 在 0–100",
    },
    "ConstitutionTest.test_bmi_low_override": {
        "module": "体质检测", "pre": "BMI 低于 18.5 的答案",
        "steps": "提交 175cm/45kg 减脂答案",
        "expected": "目标自动改为均衡，并给出 BMI 偏低的 warning",
    },
    "ConstitutionTest.test_validation_missing": {
        "module": "体质检测", "pre": "空答案",
        "steps": "调用 validate({})",
        "expected": "返回 False 并提示缺少的题目",
    },
    "ConstitutionTest.test_validation_out_of_range": {
        "module": "体质检测", "pre": "身高 300、预算 3 元",
        "steps": "调用 validate",
        "expected": "返回 False，提示身高/预算范围不合法",
    },
    "ConstitutionTest.test_assess_deterministic": {
        "module": "体质检测", "pre": "同一份答案",
        "steps": "连续评估两次并比较（忽略时间字段）",
        "expected": "两次结果完全一致（可重复演示）",
    },

    # ------------------------------------------------------------ 健身计划
    "FitnessTest.test_program_structure": {
        "module": "健身计划", "pre": "减脂/新手档案",
        "steps": "build_program",
        "expected": "4 周 × 7 天，每周有训练日与休息日",
    },
    "FitnessTest.test_progression": {
        "module": "健身计划", "pre": "减脂/新手档案",
        "steps": "比较第 1 周与第 3 周力量日组数",
        "expected": "第 3 周组数不少于第 1 周（渐进超负荷）",
    },
    "FitnessTest.test_deload_week4": {
        "module": "健身计划", "pre": "减脂/新手档案",
        "steps": "比较第 3 周与第 4 周总时长",
        "expected": "第 4 周总时长不超过第 3 周（减载）",
    },
    "FitnessTest.test_high_bmi_substitution": {
        "module": "健身计划", "pre": "BMI=30 档案",
        "steps": "build_program 并检查有氧动作",
        "expected": "高冲击动作被替换为低冲击动作，并写入 swapped_from",
    },
    "FitnessTest.test_report": {
        "module": "健身计划", "pre": "已生成计划",
        "steps": "无打卡 / 1 条打卡分别计算 report",
        "expected": "完成率、训练分钟数、连续天数计算正确",
    },

    # ------------------------------------------------------------ 账号
    "AuthTest.test_register_and_login": {
        "module": "账号", "pre": "学号未注册",
        "steps": "注册 → 用同一密码登录",
        "expected": "注册成功且登录返回同一用户",
    },
    "AuthTest.test_duplicate_register": {
        "module": "账号", "pre": "学号已存在",
        "steps": "再次注册同一学号",
        "expected": "拒绝并提示已注册",
    },
    "AuthTest.test_wrong_password": {
        "module": "账号", "pre": "用户已存在",
        "steps": "用错误密码登录",
        "expected": "登录失败，不泄露账号是否存在",
    },
    "AuthTest.test_session": {
        "module": "账号", "pre": "登录成功",
        "steps": "创建 session → 查询 → 删除 → 再查询",
        "expected": "删除前可查到用户，删除后为空",
    },

    # ------------------------------------------------------------ 方案
    "PlanTest.test_generate_three_meals": {
        "module": "方案生成", "pre": "已保存体质档案",
        "steps": "generate 楠苑/减脂/12 元",
        "expected": "三餐均可用，每餐 11 项自检全部达标",
    },
    "PlanTest.test_requirement_text": {
        "module": "方案生成", "pre": "档案含忌口香菜、预算 12",
        "steps": "生成约束文本",
        "expected": "文本包含食堂、餐次、预算、不要辣、不吃香菜",
    },
    "PlanTest.test_soldout_excluded": {
        "module": "方案生成", "pre": "把清蒸鲈鱼下架",
        "steps": "重新生成方案",
        "expected": "方案中不出现已下架菜品",
    },
    "PlanTest.test_rotate_meal": {
        "module": "方案生成", "pre": "方案已生成",
        "steps": "对午餐执行 rotate_meal",
        "expected": "返回另一套组合，或明确提示只有一个可行方案",
    },
    "PlanTest.test_update_items": {
        "module": "方案生成", "pre": "方案已生成",
        "steps": "移除午餐中的一道菜并重算",
        "expected": "菜品数量减少，热量/蛋白同步重算",
    },

    # ------------------------------------------------------------ 订单
    "OrderTest.test_create_and_duplicate": {
        "module": "订单", "pre": "方案已生成",
        "steps": "填写宿舍楼/房间号下单 → 重复下单 → 不填地址 → 房间号非法",
        "expected": "首次成功并含配送费；重复、缺地址、非法房间号均被拒绝",
    },
    "OrderTest.test_student_cannot_advance": {
        "module": "订单", "pre": "学生已下单",
        "steps": "学生调用 advance(next)",
        "expected": "被拒绝：只有商家可以推进订单",
    },
    "OrderTest.test_merchant_full_flow": {
        "module": "订单", "pre": "待接单订单（已填宿舍楼与房间号）",
        "steps": "商家推进 3 次出餐 → 骑手接单/取餐/送达 → 第二骑手重复抢单",
        "expected": "ready 后商家止步；骑手 ready→rider_taken→picked→done，时间线 7 条；重复抢单被拒绝",
    },
    "OrderTest.test_cross_shop_forbidden": {
        "module": "订单", "pre": "楠苑订单",
        "steps": "湖苑商家尝试接单",
        "expected": "被拒绝：无权操作其他食堂订单",
    },
    "OrderTest.test_cancel_rules": {
        "module": "订单", "pre": "待接单、已接单、已出餐三种订单",
        "steps": "学生取消已接单订单 → 商家取消已出餐订单",
        "expected": "学生提示联系食堂；商家提示已交给骑手，均不可取消",
    },

    # ------------------------------------------------------------ AI / BYOK
    "AiFallbackTest.test_fallbacks": {
        "module": "AI 与 BYOK", "pre": "未配置 API Key",
        "steps": "调用解析/点评/教练/报告解读",
        "expected": "全部返回 source=rule，不报错、不阻断演示",
    },
    "AiFallbackTest.test_config_masking": {
        "module": "AI 与 BYOK", "pre": "已保存 Key",
        "steps": "读取 public 配置",
        "expected": "只返回掩码，不返回明文 Key",
    },
    "AiFallbackTest.test_invalid_base_url": {
        "module": "AI 与 BYOK", "pre": "输入非法 BaseURL",
        "steps": "保存配置",
        "expected": "拒绝并提示必须以 http(s) 开头",
    },
    "ApiTest.test_login_and_me": {
        "module": "接口", "pre": "服务已启动",
        "steps": "POST /api/auth/login → GET /api/me",
        "expected": "登录成功，me 返回用户与档案",
    },
    "ApiTest.test_unauthorized": {
        "module": "接口", "pre": "未登录",
        "steps": "GET /api/me",
        "expected": "返回 401",
    },
    "ApiTest.test_profile_plan_order": {
        "module": "接口", "pre": "学生已登录",
        "steps": "提交档案 → 生成方案 → 带宿舍楼下单 → 商家出餐 → 骑手接单/取餐/送达",
        "expected": "订单含地址与配送费；出餐后商家 403；骑手三接口成功，状态 done",
    },
    "ApiTest.test_byok_end_to_end": {
        "module": "接口", "pre": "本地 mock OpenAI 兼容服务",
        "steps": "保存 BaseURL/Key → 测试连接 → AI 解析",
        "expected": "连接成功，解析 source=llm",
    },
}
