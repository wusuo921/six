#!/usr/bin/env python3
"""Agent checkpoint capture and fail-closed recovery admission.

Integrates with semantic_check.semantic_checker.semantic_judge from this repo.
The built-in demo is deterministic and illustrative; it does not write experiment metrics.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
ALLOWED_TAGS = {"reuse_direct", "need_recheck", "forbid"}


def canonical_json(value: Any) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def component_digest(component: dict[str, Any]) -> str:
    """Hash all component data except its stored digest."""
    payload = {k: v for k, v in component.items() if k != "snapshot_hash"}
    return hashlib.sha256(canonical_json(payload)).hexdigest()


def seal_component(component: dict[str, Any]) -> dict[str, Any]:
    sealed = deepcopy(component)
    sealed["snapshot_hash"] = component_digest(sealed)
    return sealed


def verify_checkpoint(checkpoint: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    if checkpoint.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"不支持的检查点版本: {checkpoint.get('schema_version')!r}")
    components = checkpoint.get("components")
    if not isinstance(components, list) or not components:
        errors.append("components 必须是非空数组")
        return errors
    seen: set[str] = set()
    ids: set[str] = set()
    for i, comp in enumerate(components):
        if not isinstance(comp, dict):
            errors.append(f"components[{i}] 必须是对象")
            continue
        cid = comp.get("comp_id")
        if not isinstance(cid, str) or not cid:
            errors.append(f"components[{i}].comp_id 缺失")
        elif cid in seen:
            errors.append(f"组件 ID 重复: {cid}")
        else:
            seen.add(cid)
            ids.add(cid)
        if not isinstance(comp.get("state"), dict):
            errors.append(f"组件 {cid or i} 缺少 state 对象")
        if not isinstance(comp.get("dep_comp", []), list):
            errors.append(f"组件 {cid or i} 的 dep_comp 必须是数组")
        if not isinstance(comp.get("snapshot_hash"), str):
            errors.append(f"组件 {cid or i} 缺少 snapshot_hash")
        elif comp.get("snapshot_hash") != component_digest(comp):
            errors.append(f"组件 {cid or i} 的快照哈希不匹配")
    if not errors:
        for comp in components:
            for dep in comp.get("dep_comp", []):
                if dep not in ids:
                    errors.append(f"组件 {comp['comp_id']} 引用了不存在的依赖 {dep}")
    return errors


def load_semantic_judge():
    """Load the repository's semantic module; keep CLI errors actionable."""
    try:
        from semantic_check.semantic_checker import semantic_judge
        return semantic_judge
    except ImportError as exc:
        raise RuntimeError(
            "找不到 semantic_check.semantic_checker.semantic_judge；"
            "请从仓库根目录运行本程序，并确认 semantic_check/semantic_checker.py 存在。"
        ) from exc


def evaluate_admission(checkpoint: dict[str, Any], contract: dict[str, Any], threshold: float = 0.5) -> dict[str, Any]:
    errors = verify_checkpoint(checkpoint)
    if errors:
        return {"admitted": False, "decision": "reject_integrity", "errors": errors,
                "restored_components": [], "quarantined_components": []}
    judge = load_semantic_judge()
    # State payload is deliberately excluded: the checker receives only the agreed metadata fields.
    metadata = [{k: v for k, v in comp.items() if k != "state"} for comp in checkpoint["components"]]
    contract = dict(contract)
    for key in ("old_sem", "new_sem"):
        if key in contract and isinstance(contract[key], list):
            contract[key] = set(contract[key])
    try:
        decision = judge(metadata, contract, threshold=threshold)
    except (KeyError, TypeError, ValueError) as exc:
        return {"admitted": False, "decision": "reject_invalid_contract",
                "errors": [f"语义判定输入无效: {exc}"], "restored_components": [],
                "quarantined_components": [c["comp_id"] for c in checkpoint["components"]]}

    results = decision.get("per_comp_result")
    if not isinstance(results, dict) or set(results) != {c["comp_id"] for c in checkpoint["components"]}:
        return {"admitted": False, "decision": "reject_invalid_judgment",
                "errors": ["语义判定结果缺失组件或包含未知组件"], "restored_components": [],
                "quarantined_components": [c["comp_id"] for c in checkpoint["components"]]}
    if any(not isinstance(v, dict) or v.get("tag") not in ALLOWED_TAGS for v in results.values()):
        return {"admitted": False, "decision": "reject_invalid_judgment",
                "errors": ["语义判定结果包含未知准入标签"], "restored_components": [],
                "quarantined_components": [c["comp_id"] for c in checkpoint["components"]]}

    strategy = decision.get("global_strategy")
    if strategy not in {"local_verify", "full_restart"}:
        return {"admitted": False, "decision": "reject_invalid_judgment",
                "errors": ["语义判定结果包含未知全局策略"], "restored_components": [],
                "quarantined_components": [c["comp_id"] for c in checkpoint["components"]]}

    if strategy == "full_restart":
        return {"admitted": True, "decision": "full_restart",
                "global_strategy": strategy, "judgment": decision,
                "restored_components": [],
                "quarantined_components": [c["comp_id"] for c in checkpoint["components"]],
                "note": "准入的是整体重启策略；旧检查点状态没有恢复。"}

    restored: list[str] = []
    quarantined: list[str] = []
    blocked: list[str] = []
    recheck_results = contract.get("recheck_results", {})
    if not isinstance(recheck_results, dict):
        recheck_results = {}
    for comp in checkpoint["components"]:
        cid = comp["comp_id"]
        tag = results[cid]["tag"]
        if tag == "reuse_direct":
            restored.append(cid)
        elif tag == "need_recheck":
            # There is no implicit success: a caller must provide explicit positive evidence.
            passed = recheck_results.get(cid) is True
            if passed:
                restored.append(cid)
            else:
                quarantined.append(cid)
                blocked.append(cid)
        else:
            quarantined.append(cid)
    return {"admitted": not blocked, "decision": "local_verify" if not blocked else "local_verify_blocked",
            "global_strategy": strategy, "judgment": decision,
            "restored_components": restored, "quarantined_components": quarantined,
            "blocked_recheck_components": blocked,
            "note": "待核验组件只有在 recheck_results[comp_id] 明确为 true 时才会恢复。"}


class Agent:
    """Tiny agent harness used to demonstrate checkpoint capture and gated restore."""
    def __init__(self, components: list[dict[str, Any]]):
        self.components = deepcopy(components)
        self.state: dict[str, dict[str, Any]] = {c["comp_id"]: deepcopy(c.get("state", {})) for c in components}
        self.quarantined: set[str] = set()

    def checkpoint(self, path: Path) -> dict[str, Any]:
        snapshot = {"schema_version": SCHEMA_VERSION,
                    "created_at": datetime.now(timezone.utc).isoformat(),
                    "components": []}
        for meta in self.components:
            comp = {**meta, "state": deepcopy(self.state[meta["comp_id"]])}
            snapshot["components"].append(seal_component(comp))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        return snapshot

    def restore(self, checkpoint: dict[str, Any], contract: dict[str, Any], threshold: float = 0.5) -> dict[str, Any]:
        result = evaluate_admission(checkpoint, contract, threshold)
        # Always start from an empty state; copy only admitted components from the snapshot.
        self.state = {c["comp_id"]: {} for c in checkpoint.get("components", [])}
        self.quarantined = set(result.get("quarantined_components", []))
        if result.get("decision") not in {"reject_integrity", "reject_invalid_contract", "reject_invalid_judgment", "full_restart"}:
            allowed = set(result.get("restored_components", []))
            for comp in checkpoint["components"]:
                if comp["comp_id"] in allowed:
                    self.state[comp["comp_id"]] = deepcopy(comp["state"])
        return result


def demo(case_id: str) -> dict[str, Any]:
    components = [
        {"comp_id": "planner", "tool_bind": "search", "tool_semantic": ["query:keyword", "result:list"],
         "id_mapping": {}, "dep_comp": [], "cap_intersect": ["read"],
         "state": {"goal": "find course notes", "step": 2}},
        {"comp_id": "summarizer", "tool_bind": "search", "tool_semantic": ["result:list"],
         "id_mapping": {}, "dep_comp": ["planner"], "cap_intersect": ["read"],
         "state": {"draft": "course notes found", "step": 3}},
        {"comp_id": "notifier", "tool_bind": "mail", "tool_semantic": ["send:message"],
         "id_mapping": {"user-1": "recipient-1"}, "dep_comp": ["summarizer"], "cap_intersect": ["send"],
         "state": {"pending_message": "Notes are ready"}},
    ]
    sealed = [seal_component({**c, "snapshot_hash": ""}) for c in components]
    checkpoint = {"schema_version": SCHEMA_VERSION, "created_at": "2026-12-04T00:00:00+00:00", "components": sealed}
    if case_id == "C01":
        contract = {"change_type": "tool_sem_change", "target_tool": "search",
                    "old_sem": {"query:keyword", "result:list"}, "new_sem": {"query:semantic", "result:list"},
                    "old_idmap": {}, "new_idmap": {}, "recheck_results": {}}
        # Make the changed parameter meaning incompatible for the planner by using disjoint semantic contracts.
        contract["old_sem"] = {"query:keyword"}
        contract["new_sem"] = {"query:semantic"}
    elif case_id == "C02":
        contract = {"change_type": "tool_sem_change", "target_tool": "search",
                    "old_sem": {"query:keyword", "result:list"}, "new_sem": {"query:keyword", "result:list"},
                    "old_idmap": {}, "new_idmap": {},
                    "recheck_results": {"planner": True, "summarizer": True, "notifier": True}}
    else:
        contract = {"change_type": "tool_sem_change", "target_tool": "search",
                    "old_sem": {"query:keyword", "result:list"}, "new_sem": {"query:keyword"},
                    "old_idmap": {}, "new_idmap": {}, "recheck_results": {}}
    agent = Agent(components)
    result = agent.restore(checkpoint, contract)
    return {"case_id": case_id, "illustrative_only": True, "contract": {k: sorted(v) if isinstance(v, set) else v for k, v in contract.items()},
            "recovery": result, "agent_state_after_restore": agent.state}


def main() -> int:
    parser = argparse.ArgumentParser(description="智能体检查点保存与恢复准入")
    sub = parser.add_subparsers(dest="command", required=True)
    p_demo = sub.add_parser("demo", help="运行固定演示用例 C01/C02/C03")
    p_demo.add_argument("case_id", choices=["C01", "C02", "C03"])
    p_restore = sub.add_parser("restore", help="对检查点和迁移契约执行恢复准入")
    p_restore.add_argument("checkpoint", type=Path)
    p_restore.add_argument("contract", type=Path)
    p_restore.add_argument("--threshold", type=float, default=0.5)
    p_restore.add_argument("--output", type=Path, help="可选 JSON 结果文件")
    args = parser.parse_args()
    try:
        if args.command == "demo":
            result = demo(args.case_id)
        else:
            checkpoint = json.loads(args.checkpoint.read_text(encoding="utf-8"))
            contract = json.loads(args.contract.read_text(encoding="utf-8"))
            result = evaluate_admission(checkpoint, contract, args.threshold)
            if args.output:
                args.output.parent.mkdir(parents=True, exist_ok=True)
                args.output.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0 if result.get("admitted") else 2
    except (OSError, json.JSONDecodeError, RuntimeError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

if __name__ == "__main__":
    raise SystemExit(main())

