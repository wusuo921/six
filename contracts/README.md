# contracts —— 五个人共用的交界（只读）

版本 `0.1`。**规则只有一条：字段只加不改。** 要改语义，bump 版本号并在这里记一行。

## 谁负责什么

| 文件 | 主人 | 内容 | 别人 |
|---|---|---|---|
| `model.py` | Agent（2） | `ModelReply` / `Plan` / `ToolCall` / `ModelAdapter` / `MockAdapter` | 只 import |
| `validation.py` | 语义（3） | `Issue` / `ParseResult` / `ValidationResult` + Issue.code 取值表 | 只 import |
| `metrics.py` | 数据（4） | `RunRecord` / `Stopwatch` / `COLUMNS` | 只 import `RunRecord` |
| `attest.py` | TPM（1） | `MeasurePayload` / `measure_runtime()` / `verify_measurement()` | 只 import |

配套的三个实现骨架（各自往自己的文件里填，别动别人的）：

| 文件 | 主人 | 现在是什么 |
|---|---|---|
| `model_adapter.py` | Agent（2） | 有 `get_adapter()`，默认 `mock`；`openai` 实现已可调 |
| `guard_semantics.py` | 语义（3） | 桩，全部放行；TODO 四类不变量写在文件里 |
| `tool_validate.py` | Agent（2） | 六步流水线已跑通，护栏走注入（找不到就放行） |

## 接口

```python
from contracts.model import ModelReply, Plan, ToolCall, MockAdapter
from contracts.validation import Issue, ValidationResult, LEVEL_FATAL
from contracts.metrics import RunRecord, Stopwatch, COLUMNS
from contracts.attest import MeasurePayload, measure_runtime, verify_measurement
from model_adapter import get_adapter
from tool_validate import validate
```

## 指标口径（论文里就按这个写）

| 口径 | 公式 | 回答什么 |
|---|---|---|
| 准入开销 | `admission_ms + tpm_ms` | 我们的判定本身多贵，与模型无关 |
| 框架开销 | `t_validate_ms + admission_ms + tpm_ms` | 这套系统引入的代价 |
| 端到端 | `t_model_ms + 框架开销 + t_exec_ms` | 用户感知 |
| 归因率 | `框架开销 ÷ 端到端` | 「你那点检查占多少」 |

## runs.csv 字段

`COLUMNS` 共 33 列，前 20 列是原有字段（历史数据不受影响），后 13 列是接真实模型新增：

```
model, prompt_version, temperature, llm_calls, tokens_in, tokens_out,
parse_mode, validate_attempts, repaired, rejected,
t_model_ms, t_validate_ms, t_exec_ms
```

> `admission_ms` 与 `tpm_ms` 沿用旧名，没有重复造 `t_admit_ms` / `t_tpm_ms`。

## 三条硬规矩

1. **只加不改**：新增字段往后加，缺省值必须有，别改已有字段的含义。
2. **新增优先**：需要新行为就新建文件，别顺手改别人的。
3. **交界只用 dataclass**：不共享拼 CSV / 拼日志 / 拼计时的代码，只共享 `RunRecord`。

## 自测（每条都能单独跑，不依赖别人）

```bash
python contracts/model.py        # 契约 + MockAdapter
python contracts/validation.py   # Issue / ValidationResult
python contracts/metrics.py      # RunRecord + 33 列 + 计时
python contracts/attest.py       # 换 prompt 版本 → 摘要必变
python model_adapter.py          # 默认适配器可用
python guard_semantics.py        # 桩放行
python tool_validate.py          # 六类用例
```

## 变更记录

| 日期 | 版本 | 改了什么 | 谁 |
|---|---|---|---|
| 2026-12-05 | 0.1 | 建立契约：四个模块 + 三个实现骨架 | — |
