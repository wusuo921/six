# 检查点组件语义元数据规范
每个检查点由多个独立组件构成，每个组件绑定一套语义契约。
单组件元数据：
comp_id: str                # 组件唯一标识
tool_bind: str              # 绑定工具名称
tool_semantic: set[str]     # 工具语义谓词集合（能力、约束、前置条件）
id_mapping: dict[str,str]   # 该组件使用的对象身份映射表 {旧对象ID:实体}
dep_comp: list[str]         # 依赖的其他组件ID列表
cap_intersect: set[str]     # 快照时刻生效的能力交集集合
snapshot_hash: str          # 快照哈希（TPM侧完整性校验，不校验哈希，只读取）

环境迁移变更契约（输入判定模块）：
migrate_contract = {
    "change_type": ["tool_sem_change" / "id_map_change"],
    "target_tool": str,
    "old_sem": set[str],
    "new_sem": set[str],
    "old_idmap": dict,
    "new_idmap": dict
}

判定输出结构体（模块返回，给恢复程序）：
per_comp_result: dict[comp_id, {
    "tag": "reuse_direct" / "need_recheck" / "forbid",
    "reason": str
}]
global_strategy: "local_verify" / "full_restart"
metric: {valid_keep: int, invalid: int}
