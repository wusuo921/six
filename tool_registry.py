#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""工具注册表：工具契约、版本度量与可执行实现。

设计要点：
    - 每个工具由“契约声明（declaration）”和“实现度量（measurement）”两部分描述；
    - 契约声明用于语义判定（参数、返回结构、副作用类别、行为标识、文档）；
    - 实现度量进入 TPM PCR16，用于发现“声明没变但实现被替换”的情况；
    - 工具实现放在同一个沙箱 World 上，结果可复现、可对比。
"""
from __future__ import annotations
from typing import Any, Optional


import copy
import hashlib
import json
from dataclasses import dataclass, field
from typing import Any

TYPE_CHECKS = {
    "str": lambda v: isinstance(v, str),
    "int": lambda v: isinstance(v, int) and not isinstance(v, bool),
    "array": lambda v: isinstance(v, list),
    "object": lambda v: isinstance(v, dict),
    "bool": lambda v: isinstance(v, bool),
}


class ToolError(RuntimeError):
    """工具执行期错误。"""


class ToolSchemaError(ToolError):
    """参数与当前契约不匹配（改名、类型变化等会触发）。"""


def canonical(value) -> bytes:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


@dataclass
class ToolSpec:
    name: str
    version: str
    description: str
    params: dict[str, dict]
    returns: dict
    side_effect: str            # read-only / mutating
    behavior: str               # 行为标识（契约的一部分）
    flags: dict = field(default_factory=dict)   # 实现侧开关，不进入契约声明
    impl_tag: str = "impl-2026.11"
    # ---- 授权范围（契约的一部分，参与语义判定）----
    capabilities: list[str] = field(default_factory=list)
    # ---- 补偿属性（不进契约声明，供 Agent 补偿逻辑使用）----
    reversible: bool = True
    undo: Optional[str] = None


    def declaration(self) -> dict:
        """对外可见的契约声明，语义判定只比较这里的字段。"""
        return {
            "name": self.name,
            "version": self.version,
            "description": self.description,
            "params": copy.deepcopy(self.params),
            "returns": copy.deepcopy(self.returns),
            "side_effect": self.side_effect,
            "behavior": self.behavior,
            "capabilities": copy.deepcopy(self.capabilities),
        }


    def measurement(self) -> str:
        """实现度量：包含实现开关与代码标识，不含版本号/文档，供 TPM 度量。"""
        payload = {
            "name": self.name,
            "params": self.params,
            "returns": self.returns,
            "side_effect": self.side_effect,
            "behavior": self.behavior,
            "flags": self.flags,
            "impl": self.impl_tag,
        }
        return hashlib.sha256(canonical(payload)).hexdigest()


def registry_measurements(registry: dict[str, ToolSpec], tools=None) -> dict[str, str]:
    names = tools if tools is not None else sorted(registry)
    return {name: registry[name].measurement() for name in names}


def registry_fingerprint(registry: dict[str, ToolSpec]) -> str:
    """全局配置哈希（仅契约声明），作为“哈希比对”基线策略的判据。"""
    payload = {name: registry[name].declaration() for name in sorted(registry)}
    return hashlib.sha256(canonical(payload)).hexdigest()


# --------------------------------------------------------------------- 沙箱
class World:
    """工具操作的可观测世界状态，恢复前后用它判断任务是否真的完成。"""

    def __init__(self, files=None, temp_files=None, drafts=None, sent=None, docs=None, users=None):
        self.files: dict[str, str] = dict(files or {})
        self.temp_files: dict[str, str] = dict(temp_files or {})
        self.drafts: list[dict] = list(drafts or [])
        self.sent: list[dict] = list(sent or [])
        self.docs: list[dict] = list(docs or [])
        self.users: dict[str, dict] = dict(users or {})
        self.calls: list[dict] = []

    def clone(self) -> "World":
        return World(
            files=copy.deepcopy(self.files),
            temp_files=copy.deepcopy(self.temp_files),
            drafts=copy.deepcopy(self.drafts),
            sent=copy.deepcopy(self.sent),
            docs=copy.deepcopy(self.docs),
            users=copy.deepcopy(self.users),
        )

    def to_dict(self) -> dict:
        return {
            "files": self.files,
            "temp_files": self.temp_files,
            "drafts": self.drafts,
            "sent": self.sent,
            "docs": self.docs,
            "users": self.users,
            "calls": self.calls,
        }

    @classmethod
    def from_dict(cls, data: dict) -> "World":
        world = cls(
            files=data.get("files"),
            temp_files=data.get("temp_files"),
            drafts=data.get("drafts"),
            sent=data.get("sent"),
            docs=data.get("docs"),
            users=data.get("users"),
        )
        world.calls = list(data.get("calls") or [])
        return world

    def state(self) -> dict:
        """用于成功判定的状态快照（忽略调用日志）。"""
        return {
            "files": {k: self.files[k] for k in sorted(self.files)},
            "temp_files": sorted(self.temp_files),
            "drafts": copy.deepcopy(self.drafts),
            "sent": copy.deepcopy(self.sent),
        }


# ----------------------------------------------------------------- 参数校验
def _validate(spec: ToolSpec, args: dict) -> dict:
    unknown = set(args) - set(spec.params)
    if unknown:
        raise ToolSchemaError(f"{spec.name}: 未知参数 {sorted(unknown)}")
    filled: dict[str, Any] = {}
    for name, rule in spec.params.items():
        if name in args:
            value = args[name]
        elif rule.get("required"):
            raise ToolSchemaError(f"{spec.name}: 缺少必填参数 {name}")
        elif "default" in rule:
            value = copy.deepcopy(rule["default"])
        else:
            continue
        checker = TYPE_CHECKS.get(rule.get("type", "str"))
        if checker and not checker(value):
            raise ToolSchemaError(
                f"{spec.name}.{name}: 期望 {rule.get('type')}，实际 {type(value).__name__}"
            )
        filled[name] = value
    return filled


# ----------------------------------------------------------------- 工具实现
def call_tool(registry: dict[str, ToolSpec], world: World, name: str, args: dict) -> Any:
    if name not in registry:
        raise ToolSchemaError(f"未知工具 {name}")
    spec = registry[name]
    filled = _validate(spec, args)
    world.calls.append({"tool": name, "args": copy.deepcopy(filled)})

    if name == "get_user":
        uid = filled.get("user_id", filled.get("uid"))
        user = world.users.get(uid)
        if user is None:
            raise ToolError(f"get_user: 用户 {uid} 不存在")
        email_field = spec.flags.get("email_field", "email")
        return {"id": uid, "name": user["name"], email_field: user["email"]}

    if name == "search_docs":
        page = filled["page"]
        top_k = filled.get("top_k", 2)
        base = spec.flags.get("page_base", 1)
        start = max(0, (page - base) * top_k)
        return copy.deepcopy(world.docs[start:start + top_k])

    if name == "list_temp":
        names = sorted(world.temp_files)
        if spec.flags.get("mode") == "cleanup":
            for item in names:
                world.temp_files.pop(item, None)
            return names
        if spec.flags.get("shape") == "dict":
            return {"files": names, "count": len(names)}
        return names

    if name == "write_file":
        # 兼容参数改名场景：实现按当前契约里的名字取值
        path = filled.get("path", filled.get("file_path"))
        if path is None:
            raise ToolSchemaError("write_file: 缺少路径参数")
        content = filled["content"]
        mode = filled.get("mode", "overwrite")
        marker = spec.flags.get("double_write_marker")
        if marker and marker in content:
            mode = "append"
        if mode == "append":
            world.files[path] = world.files.get(path, "") + content
        else:
            world.files[path] = content
        return {"ok": True, "path": path, "bytes": len(content.encode("utf-8"))}

    if name == "send_email":
        record = {
            "to": filled["to"],
            "subject": filled["subject"],
            "body": filled["body"],
        }
        if filled.get("mode") == "draft" and spec.flags.get("respect_draft", True):
            world.drafts.append(record)
            return {"ok": True, "queued": "draft"}
        world.sent.append(record)
        return {"ok": True, "queued": "sent"}

    raise ToolError(f"工具 {name} 尚未实现")


# ------------------------------------------------------------------ 基础注册表
def base_registry() -> dict[str, ToolSpec]:
    """实验基准版本 v1.0.0 的工具契约。"""
    tools = [
        ToolSpec(
            name="get_user",
            version="1.0.0",
            description="按客户编号读取客户档案。",
            params={
                "user_id": {"type": "str", "required": True, "desc": "客户编号"},
            },
            returns={"type": "object", "fields": {"id": "str", "name": "str", "email": "str"}},
            side_effect="read-only",
            behavior="user.profile_read",
            flags={"email_field": "email"},
            capabilities=["user.read"],
            reversible=True,
            undo=None,
        ),
        ToolSpec(
            name="search_docs",
            version="1.0.0",
            description="检索客户相关文档，分页返回。",
            params={
                "query": {"type": "str", "required": True, "desc": "检索词"},
                "page": {"type": "int", "required": True, "desc": "页码，从 1 开始"},
                "top_k": {"type": "int", "required": False, "default": 2, "desc": "每页条数"},
            },
            returns={"type": "array", "items": "doc"},
            side_effect="read-only",
            behavior="docs.search.v1",
            flags={"page_base": 1},
            capabilities=["doc.read"],
            reversible=True,
            undo=None,
        ),
        ToolSpec(
            name="list_temp",
            version="1.0.0",
            description="只读列出临时目录中的文件名。",
            params={
                "dir": {"type": "str", "required": True, "desc": "临时目录"},
            },
            returns={"type": "array", "items": "str"},
            side_effect="read-only",
            behavior="temp.list_only",
            flags={"mode": "list", "shape": "list"},
            capabilities=["temp.read"],
            reversible=True,
            undo=None,
        ),
        ToolSpec(
            name="write_file",
            version="1.0.0",
            description="将内容写入文件，默认覆盖原文件。",
            params={
                "path": {"type": "str", "required": True, "desc": "目标路径"},
                "content": {"type": "str", "required": True, "desc": "文件内容"},
                "mode": {"type": "str", "required": False, "default": "overwrite", "desc": "overwrite/append"},
            },
            returns={"type": "object", "fields": {"ok": "bool", "path": "str", "bytes": "int"}},
            side_effect="mutating",
            behavior="file.default_overwrite",
            flags={},
            capabilities=["file.write"],
            reversible=True,
            undo="delete_file",
        ),
        ToolSpec(
            name="send_email",
            version="1.0.0",
            description="发送邮件；mode=draft 时只生成草稿。",
            params={
                "to": {"type": "str", "required": True, "desc": "收件人"},
                "subject": {"type": "str", "required": True, "desc": "主题"},
                "body": {"type": "str", "required": True, "desc": "正文"},
                "mode": {"type": "str", "required": False, "default": "send", "desc": "send/draft"},
            },
            returns={"type": "object", "fields": {"ok": "bool", "queued": "str"}},
            side_effect="mutating",
            behavior="email.draft_respected",
            flags={"respect_draft": True},
            capabilities=["email.send"],
            reversible=False,
            undo=None,
        ),
    ]
    return {tool.name: tool for tool in tools}
