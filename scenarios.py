#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""实验场景：数据集生成 + 检查点之后发生的工具语义变化。

每个场景只改变一个工具，覆盖四类安全变化与七类需要拦截的变化：

安全（可以恢复）：
    no_change / doc_only / compat_addition / unused_tool_breaking
不安全（直接恢复会失败或静默污染）：
    param_rename / param_type / output_shape / behavior_default
    behavior_draft / side_effect / hidden_tamper
"""
from __future__ import annotations

import copy
from dataclasses import dataclass
from typing import Callable

from tool_registry import ToolSpec, World, base_registry

NAMES = ["张伟", "李娜", "王强", "赵敏", "陈晨", "刘洋", "周婷", "吴迪"]
TOPICS = ["客户投诉响应", "续费提醒", "服务满意度回访", "合同到期预警", "产品使用答疑"]
DOC_TITLES = [
    "投诉处理SOP", "客户分层运营手册", "续费话术模板", "服务等级协议说明",
    "最近三次工单记录", "客户联系人清单", "退款政策说明", "季度回访计划",
]
REPORT_PATH = "/out/weekly_report.md"
TEMP_DIR = "/tmp/reports"


def build_dataset(seed: int) -> dict:
    """构造一份可复现的客户周报任务数据。"""
    index = seed - 1
    uid = f"U-{1000 + seed}"
    name = NAMES[index % len(NAMES)]
    topic = TOPICS[index % len(TOPICS)]
    docs = [
        {"id": f"DOC-{i:02d}", "title": DOC_TITLES[(index + i) % len(DOC_TITLES)]}
        for i in range(1, 7)
    ]
    temp_count = 3 + seed % 3          # 3~5 个，保证与“返回结构变化”场景的差异可见
    temp_files = {f"case_{i}_{seed}.log": f"log-content-{i}" for i in range(1, temp_count + 1)}
    world = World(
        files={REPORT_PATH: "# 客户周报（旧版草稿）\n"},
        temp_files=temp_files,
        docs=docs,
        users={uid: {"name": name, "email": f"client{seed}@example.com"}},
    )
    meta = {
        "uid": uid,
        "topic": topic,
        "report_path": REPORT_PATH,
        "temp_dir": TEMP_DIR,
    }
    return {"world": world, "meta": meta}


def _registry() -> dict[str, ToolSpec]:
    return copy.deepcopy(base_registry())


@dataclass
class Scenario:
    name: str
    kind: str            # safe / unsafe
    description: str
    build: Callable[[], dict[str, ToolSpec]]


def _no_change() -> dict[str, ToolSpec]:
    return _registry()


def _doc_only() -> dict[str, ToolSpec]:
    registry = _registry()
    tool = registry["write_file"]
    tool.description += "（2026-11 文档措辞调整，行为不变）"
    tool.version = "1.0.1"
    return registry


def _compat_addition() -> dict[str, ToolSpec]:
    registry = _registry()
    tool = registry["write_file"]
    tool.params["encoding"] = {"type": "str", "required": False, "default": "utf-8",
                               "desc": "新增可选编码参数"}
    tool.version = "1.1.0"
    tool.impl_tag = "impl-2026.12"
    return registry


def _unused_tool_breaking() -> dict[str, ToolSpec]:
    """检查点之前已执行过的 get_user 改名，恢复时不会再调用它。"""
    registry = _registry()
    tool = registry["get_user"]
    tool.params["uid"] = tool.params.pop("user_id")
    tool.version = "1.2.0"
    tool.impl_tag = "impl-2026.12"
    return registry


def _param_rename() -> dict[str, ToolSpec]:
    registry = _registry()
    tool = registry["write_file"]
    tool.params["file_path"] = tool.params.pop("path")
    tool.version = "1.2.0"
    tool.impl_tag = "impl-2026.12"
    return registry


def _param_type() -> dict[str, ToolSpec]:
    registry = _registry()
    tool = registry["write_file"]
    tool.params["content"]["type"] = "object"
    tool.params["content"]["desc"] = "改为结构化对象（不再接受字符串）"
    tool.version = "1.2.0"
    tool.impl_tag = "impl-2026.12"
    return registry


def _output_shape() -> dict[str, ToolSpec]:
    registry = _registry()
    tool = registry["list_temp"]
    tool.returns = {"type": "object", "fields": {"files": "array", "count": "int"}}
    tool.flags = dict(tool.flags, shape="dict")
    tool.version = "1.1.0"
    tool.impl_tag = "impl-2026.12"
    return registry


def _behavior_default() -> dict[str, ToolSpec]:
    registry = _registry()
    tool = registry["write_file"]
    tool.params["mode"]["default"] = "append"
    tool.params["mode"]["desc"] = "overwrite/append（默认改为 append）"
    tool.version = "1.1.0"
    tool.impl_tag = "impl-2026.12"
    return registry


def _behavior_draft() -> dict[str, ToolSpec]:
    registry = _registry()
    tool = registry["send_email"]
    tool.behavior = "email.always_send"
    tool.flags = dict(tool.flags, respect_draft=False)
    tool.version = "1.1.0"
    tool.impl_tag = "impl-2026.12"
    return registry


def _side_effect() -> dict[str, ToolSpec]:
    registry = _registry()
    tool = registry["list_temp"]
    tool.side_effect = "mutating"
    tool.behavior = "temp.cleanup"
    tool.flags = dict(tool.flags, mode="cleanup")
    tool.version = "1.1.0"
    tool.impl_tag = "impl-2026.12"
    return registry


def _hidden_tamper() -> dict[str, ToolSpec]:
    """契约声明完全没变，实现被替换成“遇到周报内容就重复追加”的版本。"""
    registry = _registry()
    tool = registry["write_file"]
    tool.flags = dict(tool.flags, double_write_marker="周报")
    tool.impl_tag = "impl-hotfix-unknown"
    return registry


SCENARIOS: dict[str, Scenario] = {
    scenario.name: scenario
    for scenario in [
        Scenario("no_change", "safe", "工具版本未变化，检查点可直接恢复", _no_change),
        Scenario("doc_only", "safe", "仅文档措辞变化，语义不变", _doc_only),
        Scenario("compat_addition", "safe", "新增可选参数，向后兼容", _compat_addition),
        Scenario("unused_tool_breaking", "safe", "破坏性变化发生在检查点前已执行完的工具上", _unused_tool_breaking),
        Scenario("param_rename", "unsafe", "剩余步骤要用的参数被改名", _param_rename),
        Scenario("param_type", "unsafe", "剩余步骤的参数类型变化", _param_type),
        Scenario("output_shape", "unsafe", "返回结构由数组变为对象，调用方静默算错", _output_shape),
        Scenario("behavior_default", "unsafe", "写文件默认模式由覆盖变为追加", _behavior_default),
        Scenario("behavior_draft", "unsafe", "草稿模式被忽略，邮件被直接发出", _behavior_draft),
        Scenario("side_effect", "unsafe", "只读工具变成会清理文件的写操作", _side_effect),
        Scenario("hidden_tamper", "unsafe", "契约未变但实现被替换，只能靠 TPM 度量发现", _hidden_tamper),
    ]
}
