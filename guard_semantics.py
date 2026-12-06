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
    """检查参数值是否违反工具契约的不变量。当前是桩：全部放行。"""
    issues: list = []

    # ---- 待实现：分页基准 ----
    # page_base = _flags(spec).get("page_base")
    # if page_base is not None and "page" in args:
    #     if args["page"] < page_base:
    #         issues.append(Issue(LEVEL_FATAL, CODE_INVARIANT,
    #                             "page=%s 小于分页基准 %s" % (args["page"], page_base), "page"))

    # ---- 待实现：发送模式 ----
    # if "mode" in args and args["mode"] not in ALLOWED_MODES:
    #     issues.append(Issue(LEVEL_FATAL, CODE_INVARIANT, "未知发送模式 %r" % args["mode"], "mode"))

    # ---- 待实现：单位 ----
    # ---- 待实现：数值范围 ----

    return issues


def _flags(spec) -> dict:
    """兼容 ToolSpec 与纯 dict 两种入参。"""
    if hasattr(spec, "flags"):
        return getattr(spec, "flags") or {}
    if isinstance(spec, dict):
        return spec.get("flags") or {}
    return {}


def _selftest() -> bool:
    assert guard_semantics({"flags": {}}, {"page": 1}) == [], "桩应放行"
    print("guard_semantics.py  OK  版本 %s（桩：全部放行，3 号填实现）" % CONTRACT_VERSION)
    return True


if __name__ == "__main__":
    _selftest()
