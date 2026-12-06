# -*- coding: utf-8 -*-
"""K3 契约 —— 工具调用校验层的返回结构。

归属：语义负责人（3 号）定义 Issue 的 code 取值；结构本身冻结。
使用：Agent（2 号）在 tool_validate 里产出；数据（4 号）统计 repaired / rejected。
规则：code 只加不改（后面统计要靠它分组）。

自测：python contracts/validation.py
"""
from __future__ import annotations

from dataclasses import dataclass, field

CONTRACT_VERSION = "0.1"

# 三条红线写在这里，实现时必须遵守：
#   1 不许语义猜测（模型说“发出去”不能自动补 mode=draft，反之也不行）
#   2 不许静默修复（修过必须 repaired=True）
#   3 拒绝要计数（reject 不是异常，是数据）

LEVEL_FATAL = "fatal"        # 直接拒绝
LEVEL_REPAIR = "repairable"  # 可以修一次
LEVEL_WARN = "warning"       # 记录但不拦

# Issue.code 取值表（只加不改）
CODE_NOT_FOUND = "PARSE_NOT_FOUND"
CODE_BAD_JSON = "PARSE_BAD_JSON"
CODE_NO_TOOL = "PARSE_NO_TOOL"
CODE_UNKNOWN_TOOL = "PARSE_UNKNOWN_TOOL"
CODE_TOOL_NOT_ALLOWED = "PARSE_TOOL_NOT_ALLOWED"
CODE_MISSING_ARG = "ARG_MISSING"
CODE_BAD_TYPE = "ARG_BAD_TYPE"
CODE_BAD_ENUM = "ARG_BAD_ENUM"
CODE_OUT_OF_RANGE = "ARG_OUT_OF_RANGE"
CODE_INVARIANT = "SEM_INVARIANT"      # 契约不变量被违反（语义层负责给出）


@dataclass
class Issue:
    level: str
    code: str
    detail: str = ""
    field: str = ""

    def __str__(self) -> str:
        return "[%s/%s] %s%s" % (self.level, self.code, self.detail,
                                 (" @%s" % self.field) if self.field else "")


@dataclass
class ParseResult:
    ok: bool = False
    tool: str = ""
    args: dict = field(default_factory=dict)
    mode: str = "none"           # native | fenced | bare | repaired | none
    issues: list = field(default_factory=list)


@dataclass
class ValidationResult:
    ok: bool = False
    tool: str = ""
    args: dict = field(default_factory=dict)
    mode: str = "none"
    attempts: int = 1
    repaired: bool = False
    rejected: bool = False
    issues: list = field(default_factory=list)

    def fatal(self) -> list:
        return [i for i in self.issues if i.level == LEVEL_FATAL]


def _selftest() -> bool:
    i = Issue(LEVEL_FATAL, CODE_BAD_TYPE, "page 应为 int", "page")
    assert "ARG_BAD_TYPE" in str(i)
    r = ValidationResult(ok=True, tool="search_docs", mode="native")
    assert r.fatal() == []
    r2 = ValidationResult(ok=False, rejected=True,
                          issues=[Issue(LEVEL_FATAL, CODE_INVARIANT, "draft 模式不得发送")])
    assert len(r2.fatal()) == 1
    print("contracts/validation.py  OK  版本 %s" % CONTRACT_VERSION)
    return True


if __name__ == "__main__":
    _selftest()
