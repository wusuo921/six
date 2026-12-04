# 工具语义变化后智能体检查点的恢复准入研究

## 项目状态
D5（2026-12-04）第一版数据与结果表。从今晚起数据与演示负责人不再跑新实验，只出图、盯演示。

## 数据唯一入口
- 所有实验数据只写在 `data/runs.csv`
- 论文和PPT取数只从 `results/` 下的结果表拿
- 任何人不得自己编数；要新数字先找数据与演示负责人从 runs.csv 重算

## 结果表
| 文件 | 内容 |
|---|---|
| results/results_main.csv | 主结果表：基线/本文方法/消融 |
| results/results_by_type.csv | 分语义变化类型结果 |
| results/results_sensitive.csv | 参数敏感结果（有则填） |

每个数字的筛选条件见 `data/README_data.md` 的“取数规则”。

## 演示
- 3分钟录屏：未上传GitHub，网盘链接见 `demo/demo_script.md`
- 演示脚本、检查清单、固定用例见 `demo/`

## 分工
- 实验组3人：TPM环境、agent与恢复程序、语义判定规则
- 数据与演示1人：runs.csv管理、结果表、出图、演示环境与录屏
- 论文1人、PPT1人
