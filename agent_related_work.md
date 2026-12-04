# 智能体与恢复程序：相关工作摘要

## AgentRewind: Recoverable Execution for Long-Horizon LLM Agents

Zhuang等人提出AgentRewind，针对长时程智能体早期错误会污染上下文与环境、后续动作难以纠正的问题，设计运行时恢复框架。系统在模型决策边界记录对齐的上下文和环境检查点，并关联工具调用、返回结果及工作区变化；当智能体停滞时，可选择历史检查点，生成总结失败假设和替代策略的 rewind memory，随后恢复上下文与工作区，从日志重建已完成前缀而不重复执行工具，再生成新的执行后缀。作者构建含82项工程任务的MettleBench，以任务完成率和验收项进度评估恢复效果，并将其与继续执行、重启并携带经验等策略比较，实验显示AgentRewind提升任务成功率和平均进度。该研究表明，检查点恢复可保留已验证进度并替换错误后缀；但环境恢复主要覆盖工作区文件树，不能撤销外部服务调用等副作用。我们的工作进一步关注工具语义变更后，对旧检查点组件逐项判断是否仍可安全恢复。

## 参考文献

Yu Zhuang, Kefei Chen, Yitong Duan, Shuxin Zheng, Jian Li, and Xu-Yao Zhang. *AgentRewind: Recoverable Execution for Long-Horizon LLM Agents*. arXiv:2608.14380, 2026. https://arxiv.org/abs/2608.14380
