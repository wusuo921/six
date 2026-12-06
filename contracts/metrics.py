# -*- coding: utf-8 -*-
"""K2 契约 —— 一次实验记录的字段与计时。

归属：数据负责人（4 号）。所有人按 RunRecord 埋点，不各自拼 CSV。
规则：字段只加不改；前 20 个是原有字段，后面 13 个是接真实模型新增的。

口径（写论文时照这个说）：
  准入开销  = admission_ms + tpm_ms
  框架开销  = t_validate_ms + admission_ms + tpm_ms
  端到端    = t_model_ms + 框架开销 + t_exec_ms
  归因率    = 框架开销 / 端到端

自测：python contracts/metrics.py
"""
from __future__ import annotations

import time
from collections import defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict

CONTRACT_VERSION = "0.1"

# 原有 20 列（保持不动，历史数据还能用）
BASE_COLUMNS = [
    "run_id", "scenario", "kind", "policy", "seed",
    "verdict", "reason", "change_level", "attestation",
    "reported_success", "task_success", "corrupted", "aborted",
    "steps_executed", "tool_calls", "repairs",
    "admission_ms", "tpm_ms", "overhead_ms", "error",
]

# 接真实模型新增 13 列
LLM_COLUMNS = [
    "model", "prompt_version", "temperature", "llm_calls",
    "tokens_in", "tokens_out",
    "parse_mode", "validate_attempts", "repaired", "rejected",
    "t_model_ms", "t_validate_ms", "t_exec_ms",
]

COLUMNS = BASE_COLUMNS + LLM_COLUMNS


@dataclass
class RunRecord:
    # ---- 原有 ----
    run_id: str = ""
    scenario: str = ""
    kind: str = ""
    policy: str = ""
    seed: int = 0
    verdict: str = ""
    reason: str = ""
    change_level: str = ""
    attestation: str = ""
    reported_success: bool = False
    task_success: bool = False
    corrupted: bool = False
    aborted: bool = False
    steps_executed: int = 0
    tool_calls: int = 0
    repairs: int = 0
    admission_ms: float = 0.0
    tpm_ms: float = 0.0
    overhead_ms: float = 0.0
    error: str = ""
    # ---- 新增 ----
    model: str = "mock"
    prompt_version: str = "agent/step-v0"
    temperature: float = 0.0
    llm_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    parse_mode: str = "native"
    validate_attempts: int = 1
    repaired: bool = False
    rejected: bool = False
    t_model_ms: float = 0.0
    t_validate_ms: float = 0.0
    t_exec_ms: float = 0.0

    # ---- 派生 ----
    @property
    def admit_overhead(self) -> float:
        return round(self.admission_ms + self.tpm_ms, 3)

    @property
    def framework_overhead(self) -> float:
        return round(self.t_validate_ms + self.admission_ms + self.tpm_ms, 3)

    @property
    def end_to_end(self) -> float:
        return round(self.t_model_ms + self.framework_overhead + self.t_exec_ms, 3)

    @property
    def attribution(self) -> float:
        e2e = self.end_to_end
        return round(self.framework_overhead / e2e, 4) if e2e > 0 else 0.0

    def to_row(self) -> dict:
        """按 COLUMNS 顺序产出，缺的填空——保证 CSV 列不会错位。"""
        d = asdict(self)
        d["overhead_ms"] = d.get("overhead_ms") or self.admit_overhead
        return {c: d.get(c, "") for c in COLUMNS}


class Stopwatch:
    """五段计时。用法：
        sw = Stopwatch()
        with sw.phase("model"):
            ...
        rec.t_model_ms = sw.ms("model")
    """

    def __init__(self):
        self.total = defaultdict(float)
        self.calls = defaultdict(int)

    @contextmanager
    def phase(self, name: str):
        t0 = time.perf_counter()
        try:
            yield
        finally:
            self.total[name] += (time.perf_counter() - t0) * 1000.0
            self.calls[name] += 1

    def ms(self, name: str) -> float:
        return round(self.total.get(name, 0.0), 3)

    def count(self, name: str) -> int:
        return self.calls.get(name, 0)

    def apply(self, rec: RunRecord) -> RunRecord:
        rec.t_model_ms = self.ms("model")
        rec.t_validate_ms = self.ms("validate")
        rec.t_exec_ms = self.ms("exec")
        return rec


def _selftest() -> bool:
    sw = Stopwatch()
    with sw.phase("model"):
        time.sleep(0.01)
    with sw.phase("validate"):
        pass
    assert sw.ms("model") >= 9, "model 计时异常"
    assert sw.count("validate") == 1

    rec = RunRecord(run_id="t1", scenario="param_rename", policy="semantic")
    rec.admission_ms = 1.2
    rec.tpm_ms = 0.4
    sw.apply(rec)
    row = rec.to_row()
    assert list(row.keys()) == COLUMNS, "列顺序和契约不一致"
    assert len(COLUMNS) == 33, "列数变了：%d" % len(COLUMNS)
    assert rec.admit_overhead == 1.6
    assert rec.framework_overhead >= 1.6
    print("contracts/metrics.py  OK  版本 %s  共 %d 列" % (CONTRACT_VERSION, len(COLUMNS)))
    return True


if __name__ == "__main__":
    _selftest()
