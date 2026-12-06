# -*- coding: utf-8 -*-
"""模型适配层实现（骨架）。

归属：Agent 负责人（2 号）。
对外只有一个入口：get_adapter()。别人不要直接 new 具体类。

用法：
    from model_adapter import get_adapter
    ad = get_adapter()                 # 默认 mock，不联网
    ad = get_adapter("openai")         # 读环境变量，接真实模型
    ad = get_adapter("replay", path="traces/run1.jsonl")

环境变量（接真模型时设）：
    AGENT_MODEL_BASE_URL   如 http://127.0.0.1:8000/v1
    AGENT_MODEL_API_KEY    可空
    AGENT_MODEL_NAME       如 qwen2.5-7b-instruct
    AGENT_TEMPERATURE      默认 0.0
    AGENT_PROMPT_VERSION   默认 agent/step-v0
"""
from __future__ import annotations

import json
import os
import time
import urllib.request

from contracts.model import (MockAdapter, ModelReply, Plan, StepPlan, ToolCall)

CONTRACT_VERSION = "0.1"
PROMPT_VERSION = os.environ.get("AGENT_PROMPT_VERSION", "agent/step-v0")


class OpenAICompatAdapter:
    """兼容 /chat/completions 的服务：vLLM、DeepSeek、Qwen、Ollama 等。"""

    name = "openai"

    def __init__(self, base_url=None, api_key=None, model=None,
                 temperature=None, prompt_version=None, timeout=60):
        self.base_url = (base_url or os.environ.get("AGENT_MODEL_BASE_URL", "")).rstrip("/")
        self.api_key = api_key or os.environ.get("AGENT_MODEL_API_KEY", "")
        self.model = model or os.environ.get("AGENT_MODEL_NAME", "")
        self.temperature = float(temperature if temperature is not None
                                 else os.environ.get("AGENT_TEMPERATURE", "0"))
        self.prompt_version = prompt_version or PROMPT_VERSION
        self.timeout = timeout
        self.seed = int(os.environ.get("AGENT_SEED", "0")) or None

    def capabilities(self):
        return {"native_tool_calls": True, "json_mode": True,
                "seed": self.seed is not None, "model": self.model}

    def _chat(self, messages, tools=None):
        if not self.base_url or not self.model:
            raise RuntimeError(
                "未配置模型：请设置 AGENT_MODEL_BASE_URL 与 AGENT_MODEL_NAME，"
                "或改用 get_adapter('mock')。")
        body = {"model": self.model, "messages": messages,
                "temperature": self.temperature, "max_tokens": 512}
        if tools:
            body["tools"] = [{"type": "function", "function": t} for t in tools]
        if self.seed is not None:
            body["seed"] = self.seed
        req = urllib.request.Request(
            self.base_url + "/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     **({"Authorization": "Bearer " + self.api_key} if self.api_key else {})},
        )
        t0 = time.perf_counter()
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        latency = (time.perf_counter() - t0) * 1000.0
        msg = (data.get("choices") or [{}])[0].get("message", {})
        usage = data.get("usage", {}) or {}
        return ModelReply(
            raw_text=msg.get("content") or "",
            tool_calls=msg.get("tool_calls") or [],
            usage={"in": usage.get("prompt_tokens", 0),
                   "out": usage.get("completion_tokens", 0)},
            latency_ms=round(latency, 3),
            model_id=self.model,
            prompt_version=self.prompt_version,
            temperature=self.temperature,
            seed=self.seed,
            finish_reason=(data.get("choices") or [{}])[0].get("finish_reason", "stop"),
        )

    def plan(self, task, tools):
        """让模型给出计划；失败一律退回到空计划，由上层判为不可恢复。"""
        msg = [{"role": "system", "content": "你是任务规划器，只输出 JSON。"},
               {"role": "user", "content": json.dumps(
                   {"task": task, "tools": [t.get("name") for t in tools]},
                   ensure_ascii=False)}]
        reply = self._chat(msg)
        steps = []
        try:
            obj = json.loads(reply.raw_text.strip().strip("`"))
            for s in obj.get("steps", []):
                steps.append(StepPlan(s.get("tool", ""), s.get("args", {}) or {}))
        except Exception:
            pass
        return Plan(steps=steps, model_id=self.model, prompt_version=self.prompt_version)

    def step(self, ctx, plan, tools):
        msg = [{"role": "system", "content": "按计划调用工具，一次只调一个。"},
               {"role": "user", "content": json.dumps(
                   {"context": ctx, "plan": plan.to_dict()}, ensure_ascii=False)}]
        return self._chat(msg, tools=tools)


class ReplayAdapter(MockAdapter):
    """从 jsonl 回放历史回复。用于消融与答辩兜底（不联网也能演示）。"""

    name = "replay"

    def __init__(self, path=None, records=None):
        super().__init__(script=[])
        self.records = records or []
        if path:
            with open(path, "r", encoding="utf-8") as fh:
                self.records = [json.loads(line) for line in fh if line.strip()]

    def step(self, ctx, plan, tools):
        if self._i >= len(self.records):
            return ModelReply(raw_text="", finish_reason="stop", model_id="replay")
        r = self.records[self._i]
        self._i += 1
        return ModelReply(raw_text=r.get("raw_text", ""),
                          tool_calls=r.get("tool_calls", []),
                          usage=r.get("usage", {"in": 0, "out": 0}),
                          latency_ms=r.get("latency_ms", 0.0),
                          model_id=r.get("model_id", "replay"),
                          finish_reason="stop")


def get_adapter(name="mock", **kw):
    """唯一入口。默认 mock，保证任何人 import 后都能跑。"""
    key = (name or "mock").lower()
    if key in ("mock", ""):
        return MockAdapter(**kw) if kw else MockAdapter()
    if key in ("openai", "vllm", "deepseek", "qwen", "ollama", "local"):
        return OpenAICompatAdapter(**kw)
    if key == "replay":
        return ReplayAdapter(**kw)
    raise ValueError("未知适配器：%s（可用 mock / openai / replay）" % name)


if __name__ == "__main__":
    ad = get_adapter()
    p = ad.plan({"task": "weekly"}, [])
    r = ad.step({}, p, [])
    assert len(p.steps) == 5 and r.as_tool_calls()[0].tool == "get_user"
    print("model_adapter.py  OK  默认适配器 = %s  契约 %s" % (ad.name, CONTRACT_VERSION))
