# -*- coding: utf-8 -*-
"""工具调用校验层：把模型的自然语言输出变成「可执行的合法调用」。

归属：Agent 负责人（2 号）做解析与结构；语义负责人（3 号）做不变量护栏，
      护栏通过 guard_semantics.py 注入，缺失时自动退化为放行（不阻塞任何人）。

六步：提取 → 解析 → 结构 → 参数 → 语义护栏 → 记账

自测：python tool_validate.py
"""
from __future__ import annotations

import json
import re

from contracts.validation import (
    Issue, ParseResult, ValidationResult,
    LEVEL_FATAL, LEVEL_REPAIR, LEVEL_WARN,
    CODE_NOT_FOUND, CODE_BAD_JSON, CODE_NO_TOOL, CODE_UNKNOWN_TOOL,
    CODE_TOOL_NOT_ALLOWED, CODE_MISSING_ARG, CODE_BAD_TYPE,
    CODE_BAD_ENUM, CODE_OUT_OF_RANGE,
)

try:                                    # 3 号的实现；没有就用桩
    from guard_semantics import guard_semantics as _guard
except Exception:                       # pragma: no cover
    def _guard(spec, args):
        return []

CONTRACT_VERSION = "0.1"

_FENCE = re.compile(r"```(?:json)?\s*(\{.*?\})\s*```", re.S)
_TYPE_MAP = {"str": str, "int": int, "float": (int, float), "bool": bool,
             "list": list, "dict": dict}


# ------------------------------------------------------------------ 提取
def _first_balanced(text: str) -> str:
    start = text.find("{")
    while start != -1:
        depth = 0
        for i in range(start, len(text)):
            ch = text[i]
            if ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
        start = text.find("{", start + 1)
    return ""


def extract_json(text: str) -> tuple[str, str]:
    """返回 (json 片段, 提取方式 fenced|bare|none)。"""
    if not text:
        return "", "none"
    m = _FENCE.search(text)
    if m:
        return m.group(1), "fenced"
    frag = _first_balanced(text)
    if frag:
        return frag, "bare"
    return "", "none"


# ------------------------------------------------------------------ 结构
def _params_of(spec) -> dict:
    if hasattr(spec, "declaration"):
        return decl_params(spec.declaration())
    if isinstance(spec, dict):
        return decl_params(spec)
    return {}


def decl_params(decl: dict) -> dict:
    return (decl or {}).get("params") or (decl or {}).get("parameters") or {}


def _tool_names(registry) -> set:
    return set(registry.keys()) if hasattr(registry, "keys") else {t.name for t in registry}


def _lookup(registry, name):
    try:
        return registry[name]
    except Exception:
        for t in registry:
            if getattr(t, "name", None) == name:
                return t
    return None


# ------------------------------------------------------------------ 参数
def check_args(spec, args: dict) -> list:
    issues: list = []
    params = _params_of(spec)
    for name, rule in params.items():
        if rule.get("required") and name not in args:
            issues.append(Issue(LEVEL_REPAIR, CODE_MISSING_ARG,
                                "缺少必填参数 %s" % name, name))
    for name, val in args.items():
        rule = params.get(name)
        if not rule:
            issues.append(Issue(LEVEL_WARN, CODE_BAD_TYPE,
                                "未知参数 %s（放行，但记账）" % name, name))
            continue
        t = rule.get("type")
        py = _TYPE_MAP.get(t)
        if py is not None and not isinstance(val, py):
            issues.append(Issue(LEVEL_FATAL, CODE_BAD_TYPE,
                                "%s 应为 %s，实际 %s" % (name, t, type(val).__name__), name))
            continue
        enum = rule.get("enum")
        if enum and val not in enum:
            issues.append(Issue(LEVEL_FATAL, CODE_BAD_ENUM,
                                "%s 取值 %r 不在 %s 内" % (name, val, enum), name))
            continue
        lo, hi = rule.get("min"), rule.get("max")
        if isinstance(val, (int, float)):
            if lo is not None and val < lo:
                issues.append(Issue(LEVEL_FATAL, CODE_OUT_OF_RANGE,
                                    "%s=%s 小于下限 %s" % (name, val, lo), name))
            if hi is not None and val > hi:
                issues.append(Issue(LEVEL_FATAL, CODE_OUT_OF_RANGE,
                                    "%s=%s 超过上限 %s" % (name, val, hi), name))
    return issues


# ------------------------------------------------------------------ 主流程
def parse_tool_call(raw_text: str, registry=None, native_calls=None) -> ParseResult:
    if native_calls:
        tc = native_calls[0]
        fn = tc.get("function", tc) if isinstance(tc, dict) else {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except Exception:
                args = {}
        return ParseResult(ok=True, tool=fn.get("name", ""), args=args or {}, mode="native")

    frag, mode = extract_json(raw_text)
    if mode == "none":
        return ParseResult(ok=False, mode="none",
                           issues=[Issue(LEVEL_FATAL, CODE_NOT_FOUND, "回复里找不到 JSON")])
    try:
        obj = json.loads(frag)
    except Exception as exc:
        return ParseResult(ok=False, mode=mode,
                           issues=[Issue(LEVEL_FATAL, CODE_BAD_JSON, str(exc))])
    if not isinstance(obj, dict) or not obj.get("tool"):
        return ParseResult(ok=False, mode=mode,
                           issues=[Issue(LEVEL_FATAL, CODE_NO_TOOL, "缺少 tool 字段")])
    args = obj.get("args") or obj.get("arguments") or {}
    return ParseResult(ok=True, tool=obj["tool"], args=args, mode=mode)


def validate(raw_text: str, registry, allow=None, max_repair: int = 1,
             native_calls=None, repair_fn=None) -> ValidationResult:
    """六步走完，产出可以直接执行的结果。"""
    pr = parse_tool_call(raw_text, registry, native_calls)
    res = ValidationResult(mode=pr.mode, attempts=1, issues=list(pr.issues))
    if not pr.ok:
        res.rejected = True
        return res

    names = _tool_names(registry)
    if names and pr.tool not in names:
        res.issues.append(Issue(LEVEL_FATAL, CODE_UNKNOWN_TOOL, "未知工具 %s" % pr.tool))
        res.rejected = True
        return res
    if allow is not None and pr.tool not in allow:
        res.issues.append(Issue(LEVEL_FATAL, CODE_TOOL_NOT_ALLOWED,
                                "工具 %s 不在允许清单内" % pr.tool))
        res.rejected = True
        return res

    spec = _lookup(registry, pr.tool)
    issues = check_args(spec, pr.args)

    # 只有「可修复」的问题才给一次机会；fatal 直接拒，不猜
    repairable = [i for i in issues if i.level == LEVEL_REPAIR]
    fatal = [i for i in issues if i.level == LEVEL_FATAL]
    if repairable and not fatal and repair_fn and max_repair > 0:
        res.attempts += 1
        fixed = repair_fn(repairable, pr) or pr
        pr.args = getattr(fixed, "args", pr.args)
        res.repaired = True
        issues = check_args(spec, pr.args)

    fatal = [i for i in issues if i.level == LEVEL_FATAL]
    if fatal:
        res.issues = issues
        res.rejected = True
        return res

    # 语义护栏：只这一层会「按契约不变量」拒绝，且不修复
    sem = _guard(spec, pr.args) if spec is not None else []
    issues += list(sem)

    res.ok = not [i for i in issues if i.level == LEVEL_FATAL]
    res.rejected = not res.ok
    res.tool = pr.tool
    res.args = pr.args
    res.issues = issues
    return res


# ------------------------------------------------------------------ 自测
_DEMO_PARAMS = {
    "query": {"type": "str", "required": True},
    "page": {"type": "int", "required": True},
    "top_k": {"type": "int", "required": False, "default": 2},
}


def _selftest() -> bool:
    reg = {"search_docs": {"params": _DEMO_PARAMS}}

    # 1 原生 tool_calls
    native = [{"function": {"name": "search_docs",
                            "arguments": {"query": "x", "page": 1, "top_k": 2}}}]
    r = validate("", reg, native_calls=native)
    assert r.ok and r.mode == "native", "原生调用应通过"

    # 2 代码块里的 JSON
    r = validate('好的，我来搜：\n```json\n{"tool":"search_docs","args":{"query":"x","page":1}}\n```',
                 reg)
    assert r.ok and r.mode == "fenced", "代码块应被提取"

    # 3 裸 JSON + 未知工具
    r = validate('{"tool":"rm_rf","args":{}}', reg)
    assert (not r.ok) and r.rejected, "未知工具必须拒绝"

    # 4 类型错
    r = validate('{"tool":"search_docs","args":{"query":"x","page":"一"}}', reg)
    assert (not r.ok) and any(i.code == CODE_BAD_TYPE for i in r.issues), "类型错必须拦"

    # 5 找不到 JSON
    r = validate("我不知道该怎么调用这个工具。", reg)
    assert (not r.ok) and r.issues[0].code == CODE_NOT_FOUND

    # 6 未知参数放行但记账
    r = validate('{"tool":"search_docs","args":{"query":"x","page":1,"weird":1}}', reg)
    assert r.ok and any(i.level == LEVEL_WARN for i in r.issues)

    print("tool_validate.py  OK  版本 %s  六类用例全过" % CONTRACT_VERSION)
    return True


if __name__ == "__main__":
    _selftest()
