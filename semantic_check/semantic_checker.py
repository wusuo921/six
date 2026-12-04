from typing import Dict, List, Set

# 输入类型
CompMeta = Dict
MigrateContract = Dict
CompResult = Dict

def semantic_judge(
    comp_meta_list: List[CompMeta],
    migrate_contract: MigrateContract,
    threshold: float = 0.5
) -> Dict:
    """
    语义准入判定主函数
    :param comp_meta_list: 所有组件元数据列表
    :param migrate_contract: 环境迁移变更契约
    :param threshold: forbid占比阈值，超过则整体重启
    :return: per_comp_result, global_strategy, metric
    """
    per_comp_result: Dict[str, CompResult] = {}
    comp_map: Dict[str, CompMeta] = {c["comp_id"]: c for c in comp_meta_list}
    comp_ids = set(comp_map.keys())

    # 1.第一轮：组件自校验
    for cid, meta in comp_map.items():
        bind_tool = meta["tool_bind"]
        change_target = migrate_contract.get("target_tool", "")
        if bind_tool != change_target:
            per_comp_result[cid] = {
                "tag": "reuse_direct",
                "reason": "该组件绑定工具未发生迁移变更"
            }
            continue
        ctype = migrate_contract["change_type"]
        if ctype == "tool_sem_change":
            old_sem: Set = migrate_contract["old_sem"]
            new_sem: Set = migrate_contract["new_sem"]
            inter = old_sem & new_sem
            if len(inter) == 0:
                per_comp_result[cid] = {"tag": "forbid", "reason": "工具语义无交集，完全不兼容"}
            else:
                per_comp_result[cid] = {"tag": "need_recheck", "reason": "语义存在交集，需要局部核验"}
        elif ctype == "id_map_change":
            old_idmap = migrate_contract["old_idmap"]
            new_idmap = migrate_contract["new_idmap"]
            all_ok = all(k in new_idmap for k in old_idmap.keys())
            if all_ok:
                per_comp_result[cid] = {"tag": "need_recheck", "reason": "身份映射更新，需要核验对象绑定合法性"}
            else:
                per_comp_result[cid] = {"tag": "forbid", "reason": "部分对象ID丢失，身份映射断裂"}

    # 2.第二轮：依赖传导校验（DAG传播失效）
    changed = True
    while changed:
        changed = False
        for cid, meta in comp_map.items():
            curr_tag = per_comp_result[cid]["tag"]
            deps = meta["dep_comp"]
            for dep_cid in deps:
                if dep_cid not in per_comp_result:
                    continue
                dep_tag = per_comp_result[dep_cid]["tag"]
                if dep_tag == "forbid" and curr_tag != "forbid":
                    per_comp_result[cid] = {"tag": "forbid", "reason": f"依赖组件{dep_cid}失效，传导失效"}
                    changed = True
                if dep_tag == "need_recheck" and curr_tag == "reuse_direct":
                    per_comp_result[cid] = {"tag": "need_recheck", "reason": f"依赖组件{dep_cid}待核验，降级为局部核验"}
                    changed = True

    # 3.全局策略判定
    total = len(comp_ids)
    forbid_cnt = sum(1 for v in per_comp_result.values() if v["tag"] == "forbid")
    need_cnt = sum(1 for v in per_comp_result.values() if v["tag"] == "need_recheck")
    direct_cnt = sum(1 for v in per_comp_result.values() if v["tag"] == "reuse_direct")
    metric = {"forbid": forbid_cnt, "need_recheck": need_cnt, "reuse_direct": direct_cnt}
    if total == 0:
        global_strategy = "full_restart"
    else:
        if forbid_cnt / total >= threshold:
            global_strategy = "full_restart"
        else:
            global_strategy = "local_verify"
    return {
        "per_comp_result": per_comp_result,
        "global_strategy": global_strategy,
        "metric": metric
    }

# 测试用例，后续可构造更多case
if __name__ == "__main__":
    test_meta = [
        {
            "comp_id": "C1",
            "tool_bind": "toolA",
            "tool_semantic": {"read","write"},
            "id_mapping": {"obj1":"file1"},
            "dep_comp": [],
            "cap_intersect": {"read","write"},
            "snapshot_hash": "xxxx"
        },
        {
            "comp_id": "C2",
            "tool_bind": "toolA",
            "tool_semantic": {"read"},
            "id_mapping": {"obj2":"net1"},
            "dep_comp": ["C1"],
            "cap_intersect": {"read"},
            "snapshot_hash": "yyyy"
        }
    ]
    test_contract = {
        "change_type": "tool_sem_change",
        "target_tool": "toolA",
        "old_sem": {"read","write"},
        "new_sem": {"read"},
        "old_idmap": {},
        "new_idmap": {}
    }
    res = semantic_judge(test_meta, test_contract, threshold=0.5)
    print(res)
