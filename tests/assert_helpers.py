# -*- coding: utf-8 -*-
"""测试断言辅助：公司名归一化匹配（全称/简称视为同一客户）。

真实 LLM 的 rewriter 输出有波动（如"建行" vs "建设银行"），死板字符串断言会闪断。
这里按 CUSTOMER_TO_ID 把简称/全称映射到客户 ID 再判等，稳定且贴近业务语义。
"""
from data.mock_data import CUSTOMER_TO_ID


def customer_ids(name: str) -> set[str]:
    """把公司名（全称/简称）映射到客户 ID 集合；无匹配时为空集。"""
    ids = set()
    if not name:
        return ids
    for key, cid in CUSTOMER_TO_ID.items():
        if key == name or key in name or name in key:
            ids.add(cid)
    return ids


def assert_company_in(result, expected_name: str) -> None:
    """断言 company_names 或 rewritten_query 中提到期望公司。

    先做字面/子串匹配；失败时按客户 ID 归一化再判（建行↔建设银行）。
    """
    names = result.debug_info.get("company_names", [])
    rewritten = result.debug_info.get("rewritten_query", "")
    pool = [n for n in names if n] + ([rewritten] if rewritten else [])
    if any(expected_name in str(n) or str(n) in expected_name for n in pool):
        return
    exp_ids = customer_ids(expected_name)
    if exp_ids and any(customer_ids(str(n)) & exp_ids for n in pool):
        return
    raise AssertionError(
        f"Expected '{expected_name}' in company_names {names} or rewritten_query '{rewritten}'"
    )
