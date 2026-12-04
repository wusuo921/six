#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""软件 TPM 2.0 模拟器（期末大作业：工具语义变化后智能体检查点的恢复准入研究）。

本模块只实现实验用到的 TPM 子集，接口语义与 tpm2-pytss 保持一致：

    - PCR 读取 / 扩展（sha256 bank）
    - 基于 AK 的 Quote 与验签（带 nonce，防重放）
    - 与 PCR 绑定的 Seal / Unseal（PCR 变化后无法解封）

没有 TPM 硬件时使用本模拟器即可完整复现实验；若在装有 TPM 的机器上演示，
可以把同样的调用替换为 tpm2-pytss 的 ESAPI（参考 TPM2_Remote_Attestation/prover_http.py）。

自检：
    python tpm_env.py selftest
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import sys

PCR_BANK = "sha256"
PCR_SIZE = 32
TOOL_PCR = 16          # 存放“工具运行时度量”的 PCR 寄存器
AK_NAME = "sim-ak-0x81020001"


def _canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


class TPMError(RuntimeError):
    """TPM 操作失败（对应 TPM2_RC_POLICY_FAIL 等错误码）。"""


class SoftwareTPM:
    """TPM 2.0 的软件实现，密钥与 PCR 状态都由固定种子派生。"""

    def __init__(self, seed: bytes = b"agent-checkpoint-admission-v1"):
        self._seed = seed
        self._ak_key = hashlib.sha256(seed + b"/ak").digest()
        self._seal_secret = hashlib.sha256(seed + b"/seal").digest()
        self._pcrs = {i: bytes(PCR_SIZE) for i in range(24)}
        self.operations = 0

    # ------------------------------------------------------------------ PCR
    def pcr_read(self, index: int) -> bytes:
        if index not in self._pcrs:
            raise TPMError(f"PCR index out of range: {index}")
        return self._pcrs[index]

    def pcr_extend(self, index: int, data: bytes) -> bytes:
        """PCR_new = SHA256(PCR_old || data)，与 TPM2_PCR_Extend 行为一致。"""
        self.operations += 1
        self._pcrs[index] = hashlib.sha256(self._pcrs[index] + data).digest()
        return self._pcrs[index]

    def measure_tools(self, measurements: dict) -> bytes:
        """模拟启动时对工具运行时做度量：PCR16 清零后按名字排序逐项扩展。"""
        self._pcrs[TOOL_PCR] = bytes(PCR_SIZE)
        for name in sorted(measurements):
            self.pcr_extend(TOOL_PCR, f"{name}:{measurements[name]}".encode("utf-8"))
        return self.pcr_read(TOOL_PCR)

    # ---------------------------------------------------------------- Quote
    def quote(self, nonce: bytes, indexes=(TOOL_PCR,)) -> dict:
        """生成 Quote：对选中的 PCR 摘要用 AK 签名，并绑定调用方随机数。"""
        idx = sorted(set(indexes))
        pcrs = {str(i): self._pcrs[i].hex() for i in idx}
        digest = hashlib.sha256(b"".join(self._pcrs[i] for i in idx)).hexdigest()
        body = {
            "ak": AK_NAME,
            "bank": PCR_BANK,
            "nonce": nonce.hex(),
            "indexes": idx,
            "digest": digest,
            "pcrs": pcrs,
        }
        signature = hmac.new(self._ak_key, _canonical(body), hashlib.sha256).hexdigest()
        body["signature"] = signature
        self.operations += 1
        return body

    def verify_quote(self, quote: dict, nonce: bytes) -> bool:
        """验证 AK 签名与 nonce 新鲜性。"""
        try:
            body = {k: quote[k] for k in ("ak", "bank", "nonce", "indexes", "digest", "pcrs")}
            expected = hmac.new(self._ak_key, _canonical(body), hashlib.sha256).hexdigest()
            return hmac.compare_digest(expected, quote.get("signature", "")) and quote.get("nonce") == nonce.hex()
        except (KeyError, TypeError, ValueError):
            return False

    # ----------------------------------------------------------------- Seal
    def seal(self, data: bytes) -> dict:
        """把数据封存到当前 PCR16 状态上（对称密钥由 PCR 值派生）。"""
        self.operations += 1
        pcr = self.pcr_read(TOOL_PCR)
        stream = hashlib.shake_256(self._seal_secret + pcr).digest(len(data) + 32)
        cipher = bytes(a ^ b for a, b in zip(data, stream[: len(data)]))
        return {
            "pcr": TOOL_PCR,
            "pcr_value": pcr.hex(),
            "blob": base64.b64encode(cipher).decode("ascii"),
            "mac": stream[len(data):].hex(),
        }

    def unseal(self, sealed: dict) -> bytes:
        """只有 PCR 状态与封存时一致才允许解封，否则模拟 TPM 策略校验失败。"""
        self.operations += 1
        blob = base64.b64decode(sealed["blob"])
        stream = hashlib.shake_256(self._seal_secret + self.pcr_read(sealed["pcr"])).digest(len(blob) + 32)
        if not hmac.compare_digest(stream[len(blob):].hex(), sealed["mac"]):
            raise TPMError("sealed blob 的 PCR 策略不满足（环境已变化）")
        return bytes(a ^ b for a, b in zip(blob, stream[: len(blob)]))


# --------------------------------------------------------------------- 自检
def selftest(verbose: bool = True) -> bool:
    """逐项验证 PCR / Quote / Seal 的行为，供 D1 环境验收使用。"""
    tpm = SoftwareTPM()
    checks = []

    # 1. PCR 扩展是单向、可复现的
    before = tpm.pcr_read(TOOL_PCR)
    after = tpm.pcr_extend(TOOL_PCR, b"tool-runtime")
    checks.append(("PCR 扩展改变度量值", before != after))
    tpm2 = SoftwareTPM()
    tpm2.pcr_extend(TOOL_PCR, b"tool-runtime")
    checks.append(("PCR 扩展结果可复现", tpm2.pcr_read(TOOL_PCR) == after))

    # 2. Quote 签名与 nonce 校验
    nonce = os.urandom(16)
    quote = tpm.quote(nonce)
    checks.append(("Quote 验签通过", tpm.verify_quote(quote, nonce)))
    checks.append(("错误 nonce 验签失败", not tpm.verify_quote(quote, os.urandom(16))))
    tampered = dict(quote)
    tampered["digest"] = "00" * 32
    checks.append(("篡改 Quote 内容验签失败", not tpm.verify_quote(tampered, nonce)))

    # 3. 度量漂移可被检测
    tpm.measure_tools({"write_file": "v1", "send_email": "v1"})
    baseline = tpm.quote(os.urandom(16))
    tpm.measure_tools({"write_file": "v2", "send_email": "v1"})
    drifted = tpm.quote(os.urandom(16))
    checks.append(("工具度量变化触发 PCR 不一致", baseline["digest"] != drifted["digest"]))

    # 4. Seal 绑定 PCR，环境变化后拒绝解封
    secret = b"checkpoint-key"
    sealed = tpm.seal(secret)
    checks.append(("同一环境解封成功", tpm.unseal(sealed) == secret))
    tpm.measure_tools({"write_file": "v3", "send_email": "v1"})
    try:
        tpm.unseal(sealed)
        checks.append(("环境变化后拒绝解封", False))
    except TPMError:
        checks.append(("环境变化后拒绝解封", True))

    ok = True
    for name, passed in checks:
        ok = ok and passed
        if verbose:
            print(f"[{'PASS' if passed else 'FAIL'}] {name}")
    if verbose:
        print(f"\nTPM 自检：{'全部通过' if ok else '存在失败项'}（{len(checks)} 项）")
    return ok


def _main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else "selftest"
    if command != "selftest":
        print("用法: python tpm_env.py selftest")
        return 2
    return 0 if selftest() else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    sys.exit(_main())
