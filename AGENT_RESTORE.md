# Agent 与检查点恢复程序

本部分负责执行智能体任务、保存检查点，并在工具发生变化后决定能否从检查点继续。当前实验主线由 `agent_runtime.py`、`tool_registry.py`、`semantic_rules.py` 和 `tpm_env.py` 组成；`run_experiments.py` 调用这条主线批量比较 `naive`、`hash`、`semantic` 三种恢复策略。

仓库还保留 `agent_restore.py`。它提供组件级 JSON 检查点和迁移契约的命令行入口，供 `demo_ui.py` 调用；这一入口沿用 `semantic_check/semantic_checker.py` 的组件元数据格式。它与实验主线的工具注册表检查点格式不同，不能把两类检查点文件混用。

## 实验主线职责

| 模块 | 作用 |
|---|---|
| `agent_runtime.py` | 执行固定智能体任务、在任务中段创建检查点，并按策略准入后恢复剩余步骤。 |
| `tool_registry.py` | 提供工具契约、工具实现度量、沙箱世界状态及工具调用接口。 |
| `semantic_rules.py` | 比较旧、新工具契约，识别语义变化并给出准入、修复或阻断决策。 |
| `tpm_env.py` | 用软件 TPM 模拟工具实现度量、PCR Quote 和验签。 |
| `run_experiments.py` | 组合场景、策略和随机种子，生成实验记录与汇总。 |

检查点保存任务世界状态、智能体上下文、任务元数据、剩余工具声明和实现度量。恢复时先验证检查点内容的 SHA-256 摘要，并要求 TPM Quote 的 nonce 与该摘要绑定；完整性或验签失败会在读取旧状态执行任务前阻断恢复。之后，语义策略比较检查点记录的工具声明与当前声明，并结合 TPM 度量判断实现是否漂移。参数改名可按规则适配；不兼容的参数、行为、副作用或授权变化会阻断恢复。

完整性校验适用于三种策略，作为恢复前置条件。`naive` 仍不检查工具语义变化，`hash` 仍使用全局契约指纹，`semantic` 使用逐工具语义判定与 TPM 度量。软件 TPM 是实验模拟器，固定模拟密钥不等同于真实硬件 TPM 的密钥保护能力。

## 运行方式

在仓库根目录执行：

```bash
python run_experiments.py --quick
```

该命令会运行快速实验并更新仓库中的实验输出文件。按项目约定，正式数据及论文结果表由数据与演示负责人统一管理；实验组成员不要自行覆盖 `data/` 或 `results/` 中的正式结果。

单独使用组件级演示入口：

```bash
python agent_restore.py demo C01
python agent_restore.py demo C02
python agent_restore.py demo C03
```

组件级 JSON 输入格式及迁移契约说明见 [`semantic_check/metadata_spec.md`](semantic_check/metadata_spec.md)。检查点组件快照哈希不匹配、语义判定输入无效或缺少待核验组件的显式通过证据时，程序会拒绝恢复相应状态。

## 检查点完整性边界

实验主线的检查点包含 `payload_digest` 与 `nonce_salt`。摘要覆盖恢复所需状态、上下文、工具声明和度量；生成 Quote 时由摘要和随机盐派生 nonce。恢复前重算摘要、派生 nonce 并验签，从而检测检查点字段被改动的情况。缺少新完整性字段的旧版检查点会被拒绝，需要用当前版本重新生成。

Quote 证明的是软件 TPM 模拟环境中的工具度量与检查点摘要绑定关系。它不证明真实机器启动链或硬件 TPM 身份，也不能替代真实部署中的访问控制、密钥管理和外部副作用补偿。组件级 `agent_restore.py` 使用独立的组件快照哈希流程，不提供上述 TPM Quote 绑定。
