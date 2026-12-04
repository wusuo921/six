# runs.csv 字段说明与指标口径

## 锁字段规矩
D2已锁字段，之后只加行不改列。要加列必须在群里说一声，并同步论文和PPT负责人。

## 字段表
| 字段 | 含义 | 填法 |
|---|---|---|
| run_id | 运行唯一编号 | R0001起 |
| case_id | 用例编号 | C01起 |
| tool_semantic_change | 工具语义变化类型 | 参数含义变更/返回格式变更/权限范围变更 |
| checkpoint_state | 检查点状态 | 有效/失效/部分失效 |
| recovery_admission | 恢复是否准入 | 准入/拒绝/待定 |
| is_correct | 判定是否正确 | 1/0 |
| latency_ms | 时延（毫秒） | 数字 |
| storage_kb | 存储开销（KB） | 数字 |
| success | 主链路是否成功 | 1/0 |
| error_type | 失败类型 | 误准入/漏准入/超时/环境错误，成功留空 |
| env_ver | 环境版本 | 如tpm2.0+swtpm+agent-v1 |
| operator | 操作人 | 姓名缩写 |
| timestamp | 时间戳 | 2026-12-02T20:15 |
| notes | 备注 | 边界情况写这里 |

## 指标口径
- 误准入率 = 误准入数 / 应拒绝总数
- 漏准入率 = 漏准入数 / 应准入总数
- 成功率 = success=1 的行数 / 总行数
- 时延：latency_ms 均值、P95
- 存储：storage_kb 均值、最大值

## 取数规则
- 主结果表：按配置分组（基线/本文方法/消融-去掉语义判定/消融-去掉检查点校验），在 runs.csv 用 env_ver 或 notes 标记配置，按配置筛行后算上述指标
- 分类型结果表：按 tool_semantic_change 分组，筛对应行后算指标
- 参数敏感表：按 notes 里记录的参数取值分组
- 每个结果表数字必须能说清筛选条件；新增配置在 notes 里加统一标记
