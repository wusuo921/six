# Agent 与检查点恢复程序

这部分负责把仓库中的 `semantic_check.semantic_checker.semantic_judge` 接入智能体检查点恢复链路。程序会校验检查点结构与组件快照哈希，调用语义判定器，并只把通过准入的组件状态装回智能体。`need_recheck` 组件默认隔离；只有迁移契约中的 `recheck_results[组件ID]` 明确为 `true` 才恢复。整体策略为 `full_restart` 时不会加载任何旧状态。

## 模块作用与函数

它解决的问题是：工具语义或对象身份映射发生变化后，不能把旧检查点一概恢复。程序先核对检查点，再依据语义判定结果决定逐组件恢复、隔离等待核验，或整体重启。

| 函数/类 | 作用 |
|---|---|
| `component_digest`、`verify_checkpoint` | 对组件快照做 SHA-256 一致性核验；发现损坏或依赖缺失时拒绝恢复。 |
| `evaluate_admission` | 调用仓库现有语义判定器，将组件分为直接复用、待核验、禁止复用，并生成恢复准入结果。 |
| `Agent.checkpoint` | 把各组件当前状态和元数据封装成检查点文件。 |
| `Agent.restore` | 清空旧运行态后，只装入获准组件；其他组件保持隔离。 |
| `demo`、`main` | 提供固定演示场景和命令行入口，便于运行演示或处理 JSON 检查点与迁移契约。 |

简单来说，语义判定器负责“判断组件是否兼容”，本模块负责“按判定安全地恢复智能体状态”。

## 环境与运行

Python 3.10 或更高版本，无第三方依赖。将 `agent_restore.py` 放在仓库根目录，并从仓库根目录运行：

```powershell
python agent_restore.py demo C01
python agent_restore.py demo C02
python agent_restore.py demo C03
```

`C01` 演示语义不相交时整体重启；`C02` 演示语义重叠且显式核验通过后恢复；`C03` 演示待核验状态没有核验证据时隔离、阻止局部恢复。演示数据只说明程序行为，不是实验统计结果。

使用自己的 JSON 文件：

```powershell
python agent_restore.py restore checkpoint.json migration_contract.json --threshold 0.5 --output recovery_result.json
```

## 检查点格式

顶层包含 `schema_version: 1` 和 `components` 数组。每个组件沿用 `semantic_check/metadata_spec.md` 字段，并增加 `state` 对象保存该组件的智能体执行状态。`snapshot_hash` 为除自身字段以外组件内容的 SHA-256，程序在恢复前重新计算；任一组件校验失败即拒绝整个检查点。

恢复结果的 `restored_components` 是实际装入状态的组件。`quarantined_components` 不会被载入；调用方应从新环境重新执行或让语义规则负责人进行后续核验。这个模块不会替数据与演示负责人修改 `data/runs.csv` 或 `results/`。

## 集成边界

- 语义判断沿用 `semantic_check/semantic_checker.py`，程序不复制或覆盖语义规则。
- 本地 SHA-256 是程序侧快照一致性检查；正式 TPM 完整性证明仍由 TPM 环境模块提供。
- `recheck_results` 是上游核验结果的输入，不代表本程序自行执行了外部工具语义验证。
