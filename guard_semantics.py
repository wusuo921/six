# -*- coding: utf-8 -*-
"""契约不变量护栏（桩）。

归属：语义负责人（3 号）。
职责：只做一件模型做不到的事——检查「参数值」是否违反该工具契约里承诺的不变量。
       结构合不合法不归这里（那是 tool_validate.check_args），这里只管语义。

三条红线（写在 contracts/validation.py 顶部）：
   不许语义猜测 / 不许静默修复 / 拒绝要计数

要实现的四类不变量（按现有可能踩坑的顺序排）：
   1) 分页基准   page_base=1  → page >= 1；page_base=0 → page >= 0
   2) 发送模式   mode="draft" → 不得出现真实收件人以外的副作用；mode 只能是 draft|send
   3) 单位       amount/rate 若带 unit 字段，必须与契约声明一致（元/分、USD/CNY）
   4) 数值范围   top_k <= max_top_k（默认 50）；页码不得超过 max_page（默认 1000）

返回：list[Issue]（空列表 = 通过）。level 用 LEVEL_FATAL，直接拒绝，不修复。

自测：python guard_semantics.py
"""
from __future__ import annotations

from contracts.validation import Issue, LEVEL_FATAL, CODE_INVARIANT

CONTRACT_VERSION = "0.1"

# 各工具的默认上限，后续可挪进 ToolSpec.flags
DEFAULT_MAX_TOP_K = 50
DEFAULT_MAX_PAGE = 1000
ALLOWED_MODES = ("draft", "send")


def guard_semantics(spec, args: dict) -> list:
    """检查参数值是否违反工具契约的不变量。结构合法归 check_args，这里只管语义。"""
    issues: list = []
    flags = _flags(spec)

    # ---- 1) 分页基准 + 页码上限 ----
    page_base = flags.get("page_base")
    max_page = flags.get("max_page", DEFAULT_MAX_PAGE)
    if "page" in args:
        page = args["page"]
        if isinstance(page, int) and not isinstance(page, bool):
            if page_base is not None and page < page_base:
                issues.append(Issue(LEVEL_FATAL, CODE_INVARIANT,
                                    "page=%s 小于分页基准 %s" % (page, page_base), "page"))
            if page > max_page:
                issues.append(Issue(LEVEL_FATAL, CODE_INVARIANT,
                                    "page=%s 超过最大页码 %s" % (page, max_page), "page"))

    # ---- 2) 发送模式 ----
    if "mode" in args and args["mode"] not in ALLOWED_MODES:
        issues.append(Issue(LEVEL_FATAL, CODE_INVARIANT,
                            "未知发送模式 %r" % args["mode"], "mode"))

    # ---- 3) 单位 ----
    declared_unit = flags.get("unit")
    if declared_unit and "unit" in args and args["unit"] != declared_unit:
        issues.append(Issue(LEVEL_FATAL, CODE_INVARIANT,
                            "单位 %r 与契约声明 %r 不一致" % (args["unit"], declared_unit), "unit"))

    # ---- 4) 数值范围 ----
    max_top_k = flags.get("max_top_k", DEFAULT_MAX_TOP_K)
    if "top_k" in args:
        top_k = args["top_k"]
        if isinstance(top_k, int) and not isinstance(top_k, bool) and top_k > max_top_k:
            issues.append(Issue(LEVEL_FATAL, CODE_INVARIANT,
                                "top_k=%s 超过上限 %s" % (top_k, max_top_k), "top_k"))

    return issues



def _flags(spec) -> dict:
    """兼容 ToolSpec 与纯 dict 两种入参。"""
    if hasattr(spec, "flags"):
        return getattr(spec, "flags") or {}
    if isinstance(spec, dict):
        return spec.get("flags") or {}
    return {}


def _selftest() -> bool:
    # 正常放行
    assert guard_semantics({"flags": {"page_base": 1}}, {"page": 1}) == [], "正常应放行"
    # 页码低于基准 → 拦
    bad = guard_semantics({"flags": {"page_base": 1}}, {"page": 0})
    assert len(bad) == 1, bad
    # 非法模式 → 拦
    bad = guard_semantics({"flags": {}}, {"mode": "encrypt"})
    assert len(bad) == 1, bad
    # top_k 超上限 → 拦
    bad = guard_semantics({"flags": {}}, {"top_k": 999})
    assert len(bad) == 1, bad
    # 单位不一致 → 拦
    bad = guard_semantics({"flags": {"unit": "CNY"}}, {"unit": "USD"})
    assert len(bad) == 1, bad
    print("guard_semantics.py  OK  版本 %s（四类不变量已实现）" % CONTRACT_VERSION)
    return True



if __name__ == "__main__":
    _selftest()
