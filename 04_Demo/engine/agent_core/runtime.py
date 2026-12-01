# -*- coding: utf-8 -*-
"""Agent 运行时（对标 @earendil-works/pi-agent-core）。

pi-agent-core 提供的是「带工具调用与事件流的状态化 agent 运行时」。
这里实现同一层次的东西，只是把"终端界面"换成"网页界面"：

    EventBus       事件总线，界面订阅它就能实时看到 agent 在干什么
    AgentSession   一个有名字、有职责、能发事件的 agent 实例
    TOOL_SPECS     工具清单与调用条件（架构文档与界面都用它，避免两处口径）

事件协议（与 pi 的事件命名保持一致，便于对照阅读）：
    run_start / run_end
    agent_start / agent_end
    turn_start
    tool_execution_start / tool_execution_update / tool_execution_end
    message_end
    result            本系统特有：一次运行的最终结构化结果

设计原则：
    1. 事件必须能独立渲染，界面不需要懂业务逻辑；
    2. 任何订阅者抛异常都不能中断主链路（界面挂了不影响出方案）；
    3. 事件顺序与 trace 顺序一致，两边可交叉复核。
"""

import time
from contextlib import contextmanager
from dataclasses import dataclass, field

EVENT_TYPES = (
    "run_start", "run_end",
    "message_start", "message_delta", "message_end",
    "agent_start", "agent_end", "turn_start",
    "tool_execution_start", "tool_execution_update", "tool_execution_end",
    "message_end", "result",
)

# 工具清单：名称、显示名、归属 Agent、调用条件、参数说明
# 调用条件写清楚是有目的的 —— 作业要求「工具清单与调用条件」，这是文档，也是界面展示的数据源。
TOOL_SPECS = {
    "parse_constraints": {
        "label": "约束解析", "agent": "编排器",
        "condition": "每次请求都执行",
        "desc": "把自然语言解析为 10 个可计算字段，缺失项记入 missing 用默认值兜底",
    },
    "nutrition_target": {
        "label": "营养目标查表", "agent": "编排器",
        "condition": "约束解析完成后",
        "desc": "按目标档（均衡/减脂/增肌/控糖）与餐次查热量带、蛋白、蔬菜目标",
    },
    "guard_out_of_scope": {
        "label": "超范围拦截", "agent": "编排器",
        "condition": "识别到外卖/代取/药品/经营类请求时短路",
        "desc": "明确拒绝并说明能力边界，不臆造答案",
    },
    "search_dishes": {
        "label": "菜品检索", "agent": "检索 Agent",
        "condition": "非超范围请求",
        "desc": "按食堂、辣度、忌口、素食等级过滤菜品库",
    },
    "build_candidates": {
        "label": "候选分类", "agent": "检索 Agent",
        "condition": "检索结果非空",
        "desc": "拆成 主食 / 蛋白 / 蔬菜 / 汤 四个候选桶",
    },
    "solve_combo": {
        "label": "组合求解", "agent": "搭配 Agent",
        "condition": "候选桶中至少存在主食与蔬菜",
        "desc": "枚举组合并逐组校验硬约束，按营养目标打分取最优",
    },
    "relax_and_retry": {
        "label": "放宽重解", "agent": "搭配 Agent",
        "condition": "原约束无可行解时，最多两级",
        "desc": "分级放宽热量带与蛋白目标，且必须回归原始目标，达不到就判无解",
    },
    "check_plan": {
        "label": "11 项自检", "agent": "评析 Agent",
        "condition": "方案生成后",
        "desc": "热量/蛋白/蔬菜/预算/辣度/忌口/素食/油炸/荤素结构/主料多样性",
    },
    "nutrition_note": {
        "label": "知识库解释", "agent": "评析 Agent",
        "condition": "方案定稿前",
        "desc": "从营养常识库检索解释性语句，命中即返回",
    },
}

# 工具 → 归属 Agent，供 trace 自动打标签
AGENT_OF_TOOL = {k: v["agent"] for k, v in TOOL_SPECS.items()}


@dataclass
class AgentEvent:
    """一条事件。type 取自 EVENT_TYPES，payload 由发布方约定。"""
    type: str
    agent: str = ""
    payload: dict = field(default_factory=dict)
    ts: float = 0.0

    def to_dict(self):
        return {"type": self.type, "agent": self.agent,
                "payload": self.payload, "ts": round(self.ts, 3)}


class EventBus:
    """同步事件总线。订阅者异常被吞掉，绝不影响主链路。"""

    def __init__(self):
        self._subs = []

    def subscribe(self, fn):
        self._subs.append(fn)
        return lambda: self._subs.remove(fn) if fn in self._subs else None

    def emit(self, type_, agent="", **payload):
        ev = AgentEvent(type=type_, agent=agent, payload=payload, ts=time.time())
        for fn in list(self._subs):
            try:
                fn(ev)
            except Exception:      # 界面/日志出问题不能让出方案失败
                pass
        return ev


class Speaker:
    """给 agent 一个"说话"的接口：把一段文字切成小片流式发出去。

    对应 pi 里 assistant message 的增量事件。界面据此做打字机效果，
    观众能看见 Agent 在想什么，而不是只看到一个最终结果。
    """

    def __init__(self, bus, delay=0.0):
        self.bus = bus
        self.delay = delay

    def say(self, agent, text, role="think"):
        if not self.bus or not text:
            return
        self.bus.emit("message_start", agent, role=role)
        size = 4 if self.delay else max(1, len(text))
        for i in range(0, len(text), size):
            self.bus.emit("message_delta", agent, role=role, text=text[i:i + size])
            if self.delay:
                time.sleep(min(self.delay * 0.09, 0.008))
        self.bus.emit("message_end", agent, role=role)


class Trace(list):
    """执行链路：既是一份可打印的列表，也是一个事件发布器。

    每次 append 都会自动：
        1. 按工具名补上归属 Agent；
        2. 向事件总线发一条 tool_execution_end；
        3. 在演示模式下 sleep 一下，让界面能看清"一步一步在走"。
    """

    def __init__(self, bus=None, delay=0.0):
        super().__init__()
        self.bus = bus
        self.delay = delay

    def append(self, item):
        item = dict(item)
        item.setdefault("agent", AGENT_OF_TOOL.get(item.get("工具", ""), "编排器"))
        super().append(item)
        if self.bus:
            self.bus.emit("tool_execution_end", item["agent"],
                          step=item.get("步", ""), tool=item.get("工具", ""),
                          desc=item.get("说明", ""), out=item.get("产出", ""))
            if self.delay:
                time.sleep(self.delay)


class AgentSession:
    """一个有名字与职责的 agent 实例。对标 pi-agent-core 里的 Agent。"""

    def __init__(self, name, role, bus=None, delay=0.0):
        self.name = name
        self.role = role
        self.bus = bus
        self.delay = delay

    @contextmanager
    def run(self, task=""):
        """包住一次 agent 执行，产出 agent_start / agent_end。"""
        if self.bus:
            self.bus.emit("agent_start", self.name, role=self.role, task=task)
        holder = {"ok": True, "summary": ""}
        try:
            yield holder
        except Exception as exc:
            holder["ok"] = False
            holder["summary"] = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            if self.bus:
                self.bus.emit("agent_end", self.name, ok=holder["ok"],
                              summary=holder["summary"] or self.role)
                if self.delay:
                    time.sleep(self.delay)

    @contextmanager
    def tool(self, name, **args):
        """包住一次工具调用，产出 tool_execution_start / tool_execution_end。"""
        holder = {"result": None}
        if self.bus:
            self.bus.emit("tool_execution_start", self.name, tool=name, args=args)
            if self.delay:
                time.sleep(self.delay / 2)
        t0 = time.time()
        try:
            yield holder
        finally:
            if self.bus:
                self.bus.emit("tool_execution_end", self.name, tool=name,
                              ok=True, result=holder["result"],
                              ms=int((time.time() - t0) * 1000))


def tool_manifest():
    """导出工具清单，供架构文档、界面与测试用例共用。"""
    return [{"name": k, **v} for k, v in TOOL_SPECS.items()]
