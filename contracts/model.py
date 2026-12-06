# -*- coding: utf-8 -*-
"""K1 契约 —— 模型适配层。

归属：Agent 负责人（2 号）。别人只 import，不改这里。
使用：语义（3 号）从 ToolCall 取参数；数据（4 号）从 usage/latency_ms 取指标；
      论文（5 号）用「模型只参与规划、不参与判定」这个论点。
规则：字段只加不改；要改语义先 bump CONTRACT_VERSION，并在 contracts/README.md 记一行。

自测：python contracts/model.py
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field, asdict
from typing import Any, Protocol, runtime_checkable

CONTRACT_VERSION = "0.1"


@dataclass
class ToolCall:
    """一次工具调用。source 记录它是怎么被解析出来的。"""
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    raw: str = ""
    source: str = "unknown"          # native | fenced | bare | repaired | plan


@dataclass
class ModelReply:
    """模型一次回复的统一形态，所有适配器都必须返回它。"""
    raw_text: str = ""
    tool_calls: list = field(default_factory=list)      # 原生 tool_calls 结构
    usage: dict = field(default_factory=lambda: {"in": 0, "out": 0})
    latency_ms: float = 0.0
    model_id: str = "mock"
    prompt_version: str = "agent/step-v0"
    temperature: float = 0.0
    seed: int | None = None
    finish_reason: str = "stop"      # stop | length | error

    def as_tool_calls(self) -> list:
        """把原生 tool_calls 统一成 ToolCall 列表（arguments 可能是 JSON 字符串）。"""
        out = []
        for tc in self.tool_calls:
            fn = tc.get("function", tc) if isinstance(tc, dict) else {}
            name = fn.get("name") or ""
            args = fn.get("arguments")
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except Exception:
                    args = {}
            out.append(ToolCall(tool=name, args=args or {}, raw=self.raw_text, source="native"))
        return out


@dataclass
class StepPlan:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    note: str = ""


@dataclass
class Plan:
    """检查点里要持久化的「已决策计划」。

    恢复时按它执行，不再问模型——否则同一个检查点两次恢复会走出两条路，
    实验测到的就不是「语义变化导致的失败」，而是「模型自己换了主意」。
    """
    steps: list = field(default_factory=list)
    model_id: str = "mock"
    prompt_version: str = "agent/step-v0"

    def to_dict(self) -> dict:
        return {"steps": [asdict(s) for s in self.steps],
                "model_id": self.model_id,
                "prompt_version": self.prompt_version}

    @classmethod
    def from_dict(cls, data: dict) -> "Plan":
        return cls(steps=[StepPlan(**s) for s in data.get("steps", [])],
                   model_id=data.get("model_id", "mock"),
                   prompt_version=data.get("prompt_version", "agent/step-v0"))


@runtime_checkable
class ModelAdapter(Protocol):
    """三件套：规划、单步、能力声明。"""
    name: str

    def plan(self, task: dict, tools: list) -> Plan: ...
    def step(self, ctx: dict, plan: Plan, tools: list) -> ModelReply: ...
    def capabilities(self) -> dict: ...


class MockAdapter:
    """桩适配器：不联网、可复现。任何人 import 它就能把全链跑通。"""

    name = "mock"

    def __init__(self, script=None):
        self.script = script or [
            ToolCall("get_user", {"user_id": "u-1"}),
            ToolCall("search_docs", {"query": "course notes", "page": 1, "top_k": 2}),
            ToolCall("list_temp", {"dir": "temp/"}),
            ToolCall("write_file", {"path": "report.md", "content": "# 周报"}),
            ToolCall("send_email", {"to": "a@b.c", "subject": "周报",
                                    "body": "...", "mode": "draft"}),
        ]
        self._i = 0

    def plan(self, task, tools):
        return Plan(steps=[StepPlan(c.tool, dict(c.args)) for c in self.script],
                    model_id="mock", prompt_version="agent/step-v0")

    def step(self, ctx, plan, tools):
        if self._i >= len(self.script):
            return ModelReply(raw_text="", finish_reason="stop", model_id="mock")
        c = self.script[self._i]
        self._i += 1
        return ModelReply(
            raw_text='{"tool": "%s"}' % c.tool,
            tool_calls=[{"function": {"name": c.tool, "arguments": c.args}}],
            usage={"in": 12, "out": 8},
            latency_ms=0.4,
            model_id="mock",
            finish_reason="stop",
        )

    def capabilities(self):
        return {"native_tool_calls": True, "json_mode": True, "seed": False}


def _selftest() -> bool:
    ad = MockAdapter()
    assert isinstance(ad, ModelAdapter), "MockAdapter 没满足 ModelAdapter 协议"
    p = ad.plan({"task": "weekly"}, [{"name": "get_user"}])
    assert len(p.steps) == 5, "计划应该是 5 步"
    assert p.to_dict()["steps"][0]["tool"] == "get_user"
    p2 = Plan.from_dict(p.to_dict())
    assert len(p2.steps) == len(p.steps), "Plan 序列化往返失败"

    r = ad.step({}, p, [])
    calls = r.as_tool_calls()
    assert len(calls) == 1 and calls[0].tool == "get_user"
    assert calls[0].args["user_id"] == "u-1"
    print("contracts/model.py  OK  版本 %s" % CONTRACT_VERSION)
    return True


if __name__ == "__main__":
    _selftest()
