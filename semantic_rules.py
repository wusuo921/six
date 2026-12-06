#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""语义判定规则：比较检查点时刻与恢复时刻的工具契约，给出恢复准入决策。

规则只比较“契约声明”（参数、返回结构、副作用类别、行为标识、文档说明），
不比较实现度量；实现是否被替换由 TPM 度量单独判断，两者组合成恢复准入。

自检：
    python semantic_rules.py selftest
"""
from __future__ import annotations

import copy
import sys
from dataclasses import dataclass, field

LEVEL_ORDER = {
    "none": 0,
    "doc_only": 1,
    "compatible": 2,
    "rename": 3,
    "breaking_default": 4,
    "breaking_params": 5,
    "breaking_returns": 5,
    "breaking_behavior": 6,
    "breaking_capability": 7,
    "breaking_side_effect": 8,
}


LEVEL_TEXT = {
    "none": "无变化",
    "doc_only": "仅文档变化",
    "compatible": "向后兼容新增",
    "rename": "参数改名",
    "breaking_default": "默认值变化",
    "breaking_params": "参数契约破坏",
    "breaking_returns": "返回结构破坏",
    "breaking_behavior": "行为语义破坏",
    "breaking_capability": "授权范围破坏",
    "breaking_side_effect": "副作用类别破坏",
}



@dataclass
class ChangeReport:
    tool: str
    level: str = "none"
    reasons: list[str] = field(default_factory=list)
    adapters: dict[str, str] = field(default_factory=dict)   # 旧参数名 -> 新参数名

    @property
    def safe(self) -> bool:
        return self.level in ("none", "doc_only", "compatible")

    def describe(self) -> str:
        detail = "；".join(self.reasons) if self.reasons else LEVEL_TEXT[self.level]
        return f"{self.tool}:{self.level}({detail})"


@dataclass
class Decision:
    verdict: str                       # ADMIT / REPAIR / BLOCK
    reason: str
    level: str = "none"
    adapters: dict[str, dict[str, str]] = field(default_factory=dict)


def _signature(rule: dict) -> tuple:
    return (rule.get("type"), bool(rule.get("required", False)), rule.get("default"))


def classify_tool_change(old: dict, new: dict) -> ChangeReport:
    """比较同一工具的两版契约声明，返回语义变化等级。"""
    tool = new.get("name") or old.get("name") or "?"

    if old.get("side_effect") != new.get("side_effect"):
        return ChangeReport(tool, "breaking_side_effect",
                            [f"副作用 {old.get('side_effect')} -> {new.get('side_effect')}"])

        # ---- 授权（能力范围）变化：收窄或越权扩大都判破坏 ----
    old_cap = set(old.get("capabilities") or [])
    new_cap = set(new.get("capabilities") or [])
    if old_cap != new_cap:
        lost = sorted(old_cap - new_cap)
        gained = sorted(new_cap - old_cap)
        return ChangeReport(tool, "breaking_capability",
                            [f"授权范围变化：丢失 {lost}，新增 {gained}"])


    if old.get("behavior") != new.get("behavior"):
        return ChangeReport(tool, "breaking_behavior",
                            [f"行为标识 {old.get('behavior')} -> {new.get('behavior')}"])

    old_params = old.get("params") or {}
    new_params = new.get("params") or {}
    old_names, new_names = set(old_params), set(new_params)
    removed, added = old_names - new_names, new_names - old_names

    if removed or added:
        if not removed and all(not new_params[k].get("required", False) for k in added):
            return ChangeReport(tool, "compatible", [f"新增可选参数 {sorted(added)}"])
        if len(removed) == 1 and len(added) == 1:
            old_name, new_name = next(iter(removed)), next(iter(added))
            same_rest = all(_signature(old_params[k]) == _signature(new_params[k])
                            for k in old_names & new_names)
            if same_rest and _signature(old_params[old_name]) == _signature(new_params[new_name]):
                return ChangeReport(tool, "rename", [f"参数 {old_name} 改名为 {new_name}"],
                                     {old_name: new_name})
        return ChangeReport(tool, "breaking_params",
                            [f"参数集合变化：删除 {sorted(removed)}，新增 {sorted(added)}"])

    type_changed, required_changed, default_changed = [], [], []
    for name in old_names:
        a, b = _signature(old_params[name]), _signature(new_params[name])
        if a[0] != b[0]:
            type_changed.append(name)
        elif a[1] != b[1]:
            required_changed.append(name)
        elif a[2] != b[2]:
            default_changed.append(name)

    if type_changed:
        return ChangeReport(tool, "breaking_params", [f"参数类型变化 {sorted(type_changed)}"])
    if required_changed:
        return ChangeReport(tool, "breaking_params", [f"必填约束变化 {sorted(required_changed)}"])
    if default_changed:
        return ChangeReport(tool, "breaking_default", [f"默认值变化 {sorted(default_changed)}"])

    if old.get("returns") != new.get("returns"):
        return ChangeReport(tool, "breaking_returns", ["返回结构变化"])

    if old.get("description") != new.get("description"):
        return ChangeReport(tool, "doc_only", ["仅文档说明变化"])

    return ChangeReport(tool, "none", ["契约无变化"])


def admission_decision(reports: list[ChangeReport], attestation_ok: bool) -> Decision:
    """根据语义变化与 TPM 度量结果给出准入决定。"""
    if not reports:
        return Decision("ADMIT", "恢复点之后没有剩余工具调用")

    worst = max(reports, key=lambda r: LEVEL_ORDER[r.level])

    # 契约完全没变，但度量变了：疑似实现被替换，TPM 是唯一证据
    if not attestation_ok and LEVEL_ORDER[worst.level] <= LEVEL_ORDER["doc_only"]:
        return Decision("BLOCK", "TPM 度量与检查点不一致，但契约无对应变更（疑似实现被替换）",
                        worst.level)

    if worst.safe:
        changed = [r.describe() for r in reports if r.level != "none"]
        detail = "；".join(changed) if changed else "契约无变化"
        return Decision("ADMIT", f"语义检查通过（{detail}）", worst.level)

    if worst.level == "rename":
        adapters = {r.tool: r.adapters for r in reports if r.adapters}
        return Decision("REPAIR", "参数改名，可按映射适配后恢复", worst.level, adapters)

    return Decision("BLOCK", f"破坏性语义变化：{LEVEL_TEXT[worst.level]}（{worst.reasons[0]}）",
                    worst.level)


# --------------------------------------------------------------------- 自检
def selftest(verbose: bool = True) -> bool:
    from tool_registry import base_registry

    def mutate(func):
        registry = copy.deepcopy(base_registry())
        func(registry)
        return registry

    cases = []

    def add(name, mutator, expected_level, attestation=True, expected_verdict=None):
        registry = mutate(mutator)
        old = base_registry()["write_file"].declaration()
        new = registry["write_file"].declaration()
        report = classify_tool_change(old, new)
        decision = admission_decision([report], attestation)
        ok = report.level == expected_level and (expected_verdict is None or decision.verdict == expected_verdict)
        cases.append((name, ok, report, decision))

    def doc_only(reg):
        reg["write_file"].description += "（文档措辞调整）"
        reg["write_file"].version = "1.0.1"

    def compatible(reg):
        reg["write_file"].params["encoding"] = {"type": "str", "required": False, "default": "utf-8"}
        reg["write_file"].version = "1.1.0"

    def rename(reg):
        reg["write_file"].params["file_path"] = reg["write_file"].params.pop("path")
        reg["write_file"].version = "1.2.0"

    def type_change(reg):
        reg["write_file"].params["content"]["type"] = "object"
        reg["write_file"].version = "1.2.0"

    def default_change(reg):
        reg["write_file"].params["mode"]["default"] = "append"
        reg["write_file"].version = "1.2.0"

    def returns_change(reg):
        reg["write_file"].returns = {"type": "array", "items": "object"}
        reg["write_file"].version = "1.2.0"

    def behavior_change(reg):
        reg["write_file"].behavior = "file.default_append"
        reg["write_file"].version = "1.2.0"

    def side_effect_change(reg):
        reg["write_file"].side_effect = "read-only"
        reg["write_file"].version = "1.2.0"

    def capability_change(reg):
        reg["write_file"].capabilities = ["file.read"]   # 写权限被收窄成读
        reg["write_file"].version = "1.2.0"

    def rename_plus_type(reg):
        spec = reg["write_file"]
        spec.params["file_path"] = spec.params.pop("path")
        spec.params["file_path"]["type"] = "object"      # 改名同时类型也变了
        spec.version = "1.3.0"


    add("仅文档变化允许恢复", doc_only, "doc_only", True, "ADMIT")
    add("兼容新增允许恢复", compatible, "compatible", True, "ADMIT")
    add("参数改名走适配修复", rename, "rename", True, "REPAIR")
    add("参数类型变化拒绝", type_change, "breaking_params", True, "BLOCK")
    add("默认值变化拒绝", default_change, "breaking_default", True, "BLOCK")
    add("返回结构变化拒绝", returns_change, "breaking_returns", True, "BLOCK")
    add("行为语义变化拒绝", behavior_change, "breaking_behavior", True, "BLOCK")
    add("副作用类别变化拒绝", side_effect_change, "breaking_side_effect", True, "BLOCK")
    add("授权范围变化拒绝", capability_change, "breaking_capability", True, "BLOCK")
    add("改名且类型变化判破坏", rename_plus_type, "breaking_params", True, "BLOCK")


    # 契约未变但度量不一致 -> 疑似实现被替换
    report = classify_tool_change(base_registry()["write_file"].declaration(),
                                  copy.deepcopy(base_registry()["write_file"].declaration()))
    decision = admission_decision([report], attestation_ok=False)
    cases.append(("度量漂移且契约未变时拒绝", report.level == "none" and decision.verdict == "BLOCK",
                  report, decision))

    ok = True
    for name, passed, report, decision in cases:
        ok = ok and passed
        if verbose:
            print(f"[{'PASS' if passed else 'FAIL'}] {name}: {report.level} -> {decision.verdict}")
    if verbose:
        print(f"\n语义规则自检：{'全部通过' if ok else '存在失败项'}（{len(cases)} 项）")
    return ok


def _main() -> int:
    command = sys.argv[1] if len(sys.argv) > 1 else "selftest"
    if command != "selftest":
        print("用法: python semantic_rules.py selftest")
        return 2
    return 0 if selftest() else 1


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    sys.exit(_main())
