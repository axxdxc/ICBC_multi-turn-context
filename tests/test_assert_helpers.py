# -*- coding: utf-8 -*-
"""assert_helpers 归一化匹配的确定性测试（不调 LLM）。

验证核心诉求：rewriter 输出简称（建行/农行/工行）时，断言按客户 ID
归一化后仍能命中全称（建设银行/农业银行/工商银行），消除闪断。
"""
from types import SimpleNamespace

import pytest

from tests.assert_helpers import assert_company_in


def _result(company_names=None, rewritten=""):
    return SimpleNamespace(debug_info={
        "company_names": company_names or [],
        "rewritten_query": rewritten,
    })


def test_short_vs_full_bank_name():
    # 建行 ↔ 建设银行 视为同一客户
    assert_company_in(_result(company_names=["建行"]), "建设银行")
    assert_company_in(_result(rewritten="查询建行的存款情况"), "建设银行")


def test_full_vs_short_name():
    assert_company_in(_result(company_names=["中国建设银行"]), "建行")


def test_agricultural_bank_alias():
    assert_company_in(_result(rewritten="农行的存款"), "农业银行")


def test_industrial_bank_alias():
    assert_company_in(_result(company_names=["工行"]), "中国工商银行")


def test_exact_name():
    assert_company_in(_result(company_names=["华为"]), "华为")


def test_company_in_long_name():
    # 简称是长名的子串
    assert_company_in(_result(company_names=["华为技术有限公司"]), "华为")


def test_wrong_customer_raises():
    with pytest.raises(AssertionError):
        assert_company_in(_result(company_names=["建设银行"]), "华为")
