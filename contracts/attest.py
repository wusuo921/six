# -*- coding: utf-8 -*-
"""K4 契约 —— 被度量的对象与度量接口。

归属：TPM 负责人（1 号）。
要点：度量对象不只工具，还要包含 model_id 与 prompt_version——
      否则「换模型 / 换 prompt」这种变化逃出了可信根，论文里 Q3 就站不住。

自测：python contracts/attest.py
"""
from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass, field, asdict

CONTRACT_VERSION = "0.1"


@dataclass
class MeasurePayload:
    """一次恢复时刻，要进 PCR 的全部东西。"""
    model_id: str = "mock"
    prompt_version: str = "agent/step-v0"
    tools: dict = field(default_factory=dict)        # {tool_name: measurement}
    registry_fingerprint: str = ""

    def canonical(self) -> bytes:
        return json.dumps(asdict(self), sort_keys=True,
                          ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    def describe(self) -> str:
        return "model=%s prompt=%s tools=%d" % (
            self.model_id, self.prompt_version, len(self.tools))


def measure_runtime(payload: MeasurePayload) -> str:
    """桩实现：返回 payload 的 sha256。

    1 号要做的：把这里换成调用 TPM 的 PCR 扩展 + quote，
    但**入参与返回值不要变**，否则下游全要改。
    """
    return hashlib.sha256(payload.canonical()).hexdigest()


def verify_measurement(expected: str, actual: str) -> bool:
    """桩实现：常量时间比较。真 TPM 下应换成验签 + 比对 PCR 值。"""
    if not expected or not actual:
        return False
    return hmac.compare_digest(expected, actual)


def _selftest() -> bool:
    p1 = MeasurePayload(model_id="qwen2.5-7b", prompt_version="agent/step-v1",
                        tools={"search_docs": "aa", "write_file": "bb"},
                        registry_fingerprint="fp1")
    p2 = MeasurePayload(model_id="qwen2.5-7b", prompt_version="agent/step-v2",
                        tools={"search_docs": "aa", "write_file": "bb"},
                        registry_fingerprint="fp1")
    d1, d2 = measure_runtime(p1), measure_runtime(p2)
    assert d1 != d2, "只换 prompt 版本，度量必须变"
    assert verify_measurement(d1, d1) is True
    assert verify_measurement(d1, d2) is False
    print("contracts/attest.py  OK  版本 %s（桩：换 prompt 版本 → 摘要变）" % CONTRACT_VERSION)
    return True


if __name__ == "__main__":
    _selftest()
