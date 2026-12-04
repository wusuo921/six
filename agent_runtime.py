#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""智能体运行时：带检查点的任务执行与三种恢复策略。

任务链路（5 步，检查点落在第 2 步之后）：
    1. get_user          读取客户档案
    2. search_docs       检索参考资料
    ---- 检查点：写入磁盘 + TPM Quote ----
    3. list_temp         统计临时文件
    4. write_file        生成周报
    5. send_email        生成待审草稿

三种恢复策略：
    naive     不做检查，直接从检查点继续（现有系统常见做法）
    hash      比对全局配置哈希，不一致就拒绝（保守基线）
    semantic  语义判定 + TPM 度量的恢复准入（本方案）
"""
from __future__ import annotations

import copy
import json
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from semantic_rules import ChangeReport, admission_decision, classify_tool_change
from tpm_env import TOOL_PCR, SoftwareTPM
from tool_registry import ToolError, World, call_tool, registry_fingerprint

POLICIES = ("naive", "hash", "semantic")


# --------------------------------------------------------------------- 计划
@dataclass
class Step:
    tool: str
    build: Callable[[dict, dict], dict]
    store: Callable[[dict, dict, Any], None]


def _build_user(ctx: dict, meta: dict) -> dict:
    return {"user_id": meta["uid"]}


def _build_docs(ctx: dict, meta: dict) -> dict:
    return {"query": meta["topic"], "page": 1, "top_k": 2}


def _build_temp(ctx: dict, meta: dict) -> dict:
    return {"dir": meta["temp_dir"]}


def _build_report(ctx: dict, meta: dict) -> dict:
    user = ctx["user"]
    docs = ctx["docs"]
    temps = ctx["temps"]
    titles = "、".join(doc["title"] for doc in docs)
    content = (
        f"# {user['name']} 客户周报\n"
        f"主题：{meta['topic']}\n"
        f"参考资料：{titles}\n"
        f"临时文件数：{len(temps)}\n"
    )
    return {"path": meta["report_path"], "content": content}


def _build_email(ctx: dict, meta: dict) -> dict:
    user = ctx["user"]
    return {
        "to": user["email"],
        "subject": f"{user['name']} 客户周报",
        "body": ctx["report"],
        "mode": "draft",
    }


PLAN: list[Step] = [
    Step("get_user", _build_user, lambda ctx, args, res: ctx.__setitem__("user", res)),
    Step("search_docs", _build_docs, lambda ctx, args, res: ctx.__setitem__("docs", res)),
    Step("list_temp", _build_temp, lambda ctx, args, res: ctx.__setitem__("temps", res)),
    Step("write_file", _build_report, lambda ctx, args, res: ctx.__setitem__("report", args["content"])),
    Step("send_email", _build_email, lambda ctx, args, res: None),
]


# ------------------------------------------------------------------ 检查点
@dataclass
class Checkpoint:
    run_id: str
    step_index: int
    world: dict
    ctx: dict
    meta: dict
    declarations: dict[str, dict]
    measurements: dict[str, str]
    registry_fingerprint: str
    quote: dict
    nonce: str
    remaining: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "run_id": self.run_id,
            "step_index": self.step_index,
            "world": self.world,
            "ctx": self.ctx,
            "meta": self.meta,
            "declarations": self.declarations,
            "measurements": self.measurements,
            "registry_fingerprint": self.registry_fingerprint,
            "quote": self.quote,
            "nonce": self.nonce,
            "remaining": self.remaining,
        }

    def save(self, path: Path) -> int:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(self.to_dict(), ensure_ascii=False, indent=2).encode("utf-8")
        path.write_bytes(payload)
        return len(payload)

    @classmethod
    def load(cls, path: Path) -> "Checkpoint":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(**data)


def capture_checkpoint(registry, dataset: dict, run_id: str, path: Path, step_index: int = 2) -> Checkpoint:
    """执行前 step_index 步，落盘检查点并记录 TPM 度量。"""
    world = dataset["world"].clone()
    ctx: dict = {}
    for step in PLAN[:step_index]:
        args = step.build(ctx, dataset["meta"])
        result = call_tool(registry, world, step.tool, args)
        step.store(ctx, args, result)

    remaining = [step.tool for step in PLAN[step_index:]]
    measurements = {name: registry[name].measurement() for name in remaining}

    tpm = SoftwareTPM()
    tpm.measure_tools(measurements)
    nonce = os.urandom(16)
    quote = tpm.quote(nonce, [TOOL_PCR])

    checkpoint = Checkpoint(
        run_id=run_id,
        step_index=step_index,
        world=world.to_dict(),
        ctx=ctx,
        meta=dataset["meta"],
        declarations={name: registry[name].declaration() for name in remaining},
        measurements=measurements,
        registry_fingerprint=registry_fingerprint(registry),
        quote=quote,
        nonce=nonce.hex(),
        remaining=remaining,
    )
    checkpoint.save(path)
    return checkpoint


def run_reference(registry, dataset: dict) -> dict:
    """用基准版本从头完整执行一遍，作为任务成功的对照结果。"""
    world = dataset["world"].clone()
    ctx: dict = {}
    for step in PLAN:
        args = step.build(ctx, dataset["meta"])
        result = call_tool(registry, world, step.tool, args)
        step.store(ctx, args, result)
    return world.state()


# ------------------------------------------------------------------ 恢复执行
@dataclass
class RunResult:
    policy: str
    verdict: str
    reason: str
    level: str
    attestation_ok: bool
    attestation_note: str
    aborted: bool
    reported_success: bool
    steps_executed: int
    tool_calls: int
    repairs: int
    admission_ms: float
    tpm_ms: float
    error: str
    state: dict

    @property
    def total_overhead_ms(self) -> float:
        return round(self.admission_ms + self.tpm_ms, 4)


def _attest(checkpoint: Checkpoint, registry) -> tuple[bool, str]:
    tpm = SoftwareTPM()
    checkpoint_nonce = bytes.fromhex(checkpoint.nonce)
    checkpoint_ok = tpm.verify_quote(checkpoint.quote, checkpoint_nonce)
    tpm.measure_tools({name: registry[name].measurement() for name in checkpoint.remaining})
    nonce = os.urandom(16)
    quote = tpm.quote(nonce, [TOOL_PCR])
    current_ok = tpm.verify_quote(quote, nonce)
    same = quote["digest"] == checkpoint.quote["digest"]
    ok = checkpoint_ok and current_ok and same
    if not (checkpoint_ok and current_ok):
        return False, "Quote 签名校验失败"
    return ok, ("TPM 度量一致" if ok else "TPM 度量与检查点不一致")


def _apply_adapters(args: dict, adapters: dict[str, str]) -> dict:
    if not adapters:
        return args
    result = dict(args)
    for old_name, new_name in adapters.items():
        if old_name in result:
            result[new_name] = result.pop(old_name)
    return result


def resume(checkpoint: Checkpoint, registry, policy: str) -> RunResult:
    if policy not in POLICIES:
        raise ValueError(f"未知策略 {policy}")

    t_tpm = time.perf_counter_ns()
    attestation_ok, attestation_note = _attest(checkpoint, registry)
    tpm_ms = (time.perf_counter_ns() - t_tpm) / 1e6

    # ---- 准入决策 ----
    t0 = time.perf_counter_ns()
    adapters: dict[str, dict[str, str]] = {}
    if policy == "naive":
        verdict, reason, level = "ADMIT", "基线：不检查工具变化，直接恢复", "none"
    elif policy == "hash":
        if registry_fingerprint(registry) == checkpoint.registry_fingerprint:
            verdict, reason, level = "ADMIT", "基线：全局配置哈希一致", "none"
        else:
            verdict, reason, level = "BLOCK", "基线：全局配置哈希不一致，拒绝恢复", "unknown"
    else:
        reports: list[ChangeReport] = [
            classify_tool_change(checkpoint.declarations[name], registry[name].declaration())
            for name in checkpoint.remaining
        ]
        decision = admission_decision(reports, attestation_ok)
        verdict, reason = decision.verdict, decision.reason
        level = decision.level
        adapters = decision.adapters
    admission_ms = (time.perf_counter_ns() - t0) / 1e6

    if verdict == "BLOCK":
        return RunResult(
            policy=policy, verdict=verdict, reason=reason, level=level,
            attestation_ok=attestation_ok, attestation_note=attestation_note,
            aborted=True, reported_success=False, steps_executed=0, tool_calls=0,
            repairs=0, admission_ms=round(admission_ms, 4), tpm_ms=round(tpm_ms, 4),
            error="准入拒绝", state={},
        )

    # ---- 从检查点继续执行 ----
    world = World.from_dict(copy.deepcopy(checkpoint.world))
    ctx = copy.deepcopy(checkpoint.ctx)
    calls_before = len(world.calls)
    steps_executed = 0
    repairs = sum(len(mapping) for mapping in adapters.values())
    error = ""

    for index in range(checkpoint.step_index, len(PLAN)):
        step = PLAN[index]
        args = _apply_adapters(step.build(ctx, checkpoint.meta), adapters.get(step.tool, {}))
        try:
            result = call_tool(registry, world, step.tool, args)
        except ToolError as exc:
            error = f"{type(exc).__name__}: {exc}"
            break
        step.store(ctx, args, result)
        steps_executed += 1

    aborted = bool(error)
    return RunResult(
        policy=policy, verdict=verdict, reason=reason, level=level,
        attestation_ok=attestation_ok, attestation_note=attestation_note,
        aborted=aborted, reported_success=not aborted,
        steps_executed=steps_executed, tool_calls=len(world.calls) - calls_before,
        repairs=repairs, admission_ms=round(admission_ms, 4), tpm_ms=round(tpm_ms, 4),
        error=error, state=world.state(),
    )
