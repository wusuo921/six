#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实验入口：跑 场景 × 恢复策略 × 随机种子，生成 runs.csv 与 summary.csv。

常用命令：
    python run_experiments.py --selftest        # TPM 环境 + 语义规则自检
    python run_experiments.py                   # 正式实验（11 场景 × 3 策略 × 10 种子）
    python run_experiments.py --quick           # 快速冒烟（3 种子）
    python run_experiments.py --seeds 20        # 扩大样本
"""
from __future__ import annotations

import argparse
import csv
import shutil
import statistics
import sys
import tempfile
from collections import defaultdict
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from agent_runtime import POLICIES, Checkpoint, capture_checkpoint, resume, run_reference
from scenarios import SCENARIOS, build_dataset
from semantic_rules import selftest as semantic_selftest
from tpm_env import selftest as tpm_selftest
from tool_registry import base_registry

RUN_FIELDS = [
    "run_id", "scenario", "kind", "policy", "seed",
    "verdict", "reason", "change_level",
    "attestation", "reported_success", "task_success", "corrupted", "aborted",
    "steps_executed", "tool_calls", "repairs",
    "admission_ms", "tpm_ms", "overhead_ms", "error",
]

SUMMARY_FIELDS = [
    "scenario", "kind", "policy", "runs",
    "success_rate", "corruption_rate", "abort_rate", "admit_rate", "avg_overhead_ms",
]


def _write_csv(path: Path, fields: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


def run_experiment(seeds: int, scenario_names: list[str], policies: list[str]) -> list[dict]:
    rows: list[dict] = []
    base = base_registry()
    with tempfile.TemporaryDirectory(prefix="checkpoint_") as tmp:
        tmpdir = Path(tmp)
        for seed in range(1, seeds + 1):
            dataset = build_dataset(seed)
            reference = run_reference(base, dataset)

            checkpoint_path = tmpdir / f"checkpoint_seed{seed}.json"
            capture_checkpoint(base, dataset, f"seed{seed}", checkpoint_path)
            if seed == 1:
                shutil.copyfile(checkpoint_path, BASE_DIR / "sample_checkpoint.json")

            for scenario_name in scenario_names:
                scenario = SCENARIOS[scenario_name]
                registry = scenario.build()
                for policy in policies:
                    checkpoint = Checkpoint.load(checkpoint_path)
                    result = resume(checkpoint, registry, policy)
                    task_success = result.state == reference
                    corrupted = result.reported_success and not task_success
                    rows.append({
                        "run_id": f"{scenario_name}-s{seed:02d}-{policy}",
                        "scenario": scenario_name,
                        "kind": scenario.kind,
                        "policy": policy,
                        "seed": seed,
                        "verdict": result.verdict,
                        "reason": result.reason,
                        "change_level": result.level,
                        "attestation": "ok" if result.attestation_ok else "drift",
                        "reported_success": result.reported_success,
                        "task_success": task_success,
                        "corrupted": corrupted,
                        "aborted": result.aborted,
                        "steps_executed": result.steps_executed,
                        "tool_calls": result.tool_calls,
                        "repairs": result.repairs,
                        "admission_ms": result.admission_ms,
                        "tpm_ms": result.tpm_ms,
                        "overhead_ms": result.total_overhead_ms,
                        "error": result.error,
                    })
    return rows


def summarize(rows: list[dict], keys: list[str]) -> list[dict]:
    groups: dict[tuple, list[dict]] = defaultdict(list)
    for row in rows:
        groups[tuple(row[key] for key in keys)].append(row)

    summary = []
    for key, items in sorted(groups.items()):
        count = len(items)
        entry = dict(zip(keys, key))
        entry.update({
            "runs": count,
            "success_rate": round(sum(r["task_success"] for r in items) / count, 4),
            "corruption_rate": round(sum(r["corrupted"] for r in items) / count, 4),
            "abort_rate": round(sum(r["aborted"] for r in items) / count, 4),
            "admit_rate": round(sum(r["verdict"] != "BLOCK" for r in items) / count, 4),
            "avg_overhead_ms": round(statistics.mean(r["overhead_ms"] for r in items), 4),
        })
        summary.append(entry)
    return summary


def print_report(rows: list[dict], seeds: int, scenario_names: list[str], policies: list[str]) -> None:
    overall = summarize(rows, ["policy"])
    print("=" * 84)
    print(f"总体对比（{len(scenario_names)} 个场景 × {seeds} 个种子）")
    print("-" * 84)
    print(f"{'策略':<10}{'运行数':>8}{'任务成功率':>14}{'静默污染率':>14}{'中止率':>12}{'平均开销(ms)':>16}")
    for item in overall:
        print(f"{item['policy']:<10}{item['runs']:>8}"
              f"{item['success_rate'] * 100:>12.1f}%"
              f"{item['corruption_rate'] * 100:>13.1f}%"
              f"{item['abort_rate'] * 100:>11.1f}%"
              f"{item['avg_overhead_ms']:>16.3f}")

    per_scenario = {(item["scenario"], item["policy"]): item for item in summarize(rows, ["scenario", "policy"])}
    print()
    print("=" * 84)
    print("分场景结果（单元格为 任务成功率 / 静默污染率）")
    print("-" * 84)
    header = f"{'场景':<24}{'类型':<8}" + "".join(f"{policy:>16}" for policy in policies)
    print(header)
    for name in scenario_names:
        kind = SCENARIOS[name].kind
        cells = []
        for policy in policies:
            item = per_scenario[(name, policy)]
            cells.append(f"{item['success_rate'] * 100:5.1f}%/{item['corruption_rate'] * 100:5.1f}%")
        print(f"{name:<24}{kind:<8}" + "".join(f"{cell:>16}" for cell in cells))

    print()
    print(f"明细数据：{BASE_DIR / 'runs.csv'}")
    print(f"汇总数据：{BASE_DIR / 'summary.csv'}")
    print(f"样例检查点：{BASE_DIR / 'sample_checkpoint.json'}")


def main() -> int:
    parser = argparse.ArgumentParser(description="工具语义变化后的检查点恢复准入实验")
    parser.add_argument("--seeds", type=int, default=10, help="随机种子数量，默认 10")
    parser.add_argument("--quick", action="store_true", help="快速冒烟：3 个种子")
    parser.add_argument("--scenarios", default="", help="逗号分隔的场景名，默认全部")
    parser.add_argument("--policies", default=",".join(POLICIES), help="逗号分隔的策略名")
    parser.add_argument("--selftest", action="store_true", help="只运行 TPM 与语义规则自检")
    args = parser.parse_args()

    if args.selftest:
        ok = tpm_selftest() and semantic_selftest()
        return 0 if ok else 1

    seeds = 3 if args.quick else args.seeds
    scenario_names = [name.strip() for name in args.scenarios.split(",") if name.strip()] or list(SCENARIOS)
    policies = [name.strip() for name in args.policies.split(",") if name.strip()]
    unknown = [name for name in scenario_names if name not in SCENARIOS]
    if unknown or any(policy not in POLICIES for policy in policies):
        print(f"未知场景或策略：{unknown}")
        return 2

    rows = run_experiment(seeds, scenario_names, policies)
    summary = summarize(rows, ["scenario", "kind", "policy"])

    _write_csv(BASE_DIR / "runs.csv", RUN_FIELDS, rows)
    _write_csv(BASE_DIR / "summary.csv", SUMMARY_FIELDS, summary)
    print_report(rows, seeds, scenario_names, policies)
    return 0


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except AttributeError:
        pass
    sys.exit(main())
