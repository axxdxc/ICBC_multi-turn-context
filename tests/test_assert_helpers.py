# -*- coding: utf-8 -*-
"""assert_helpers 归一化匹配的确定性测试（不调 LLM）。

验证核心诉求：rewriter 输出简称（中车/一汽/中远海运）时，断言按客户 ID
归一化后仍能命中全称（中国中车/中国第一汽车/中国远洋海运），消除闪断。
"""
from types import SimpleNamespace

import pytest

from tests.assert_helpers import assert_company_in


def _result(company_names=None, rewritten=""):
    return SimpleNamespace(debug_info={
        "company_names": company_names or [],
        "rewritten_query": rewritten,
    })


def test_short_vs_full_enterprise_name():
    # 中车 ↔ 中国中车 视为同一客户
    assert_company_in(_result(company_names=["中车"]), "中国中车")
    assert_company_in(_result(rewritten="查询中车的存款情况"), "中国中车")


def test_full_vs_short_name():
    assert_company_in(_result(company_names=["中国中车"]), "中车")


def test_first_auto_alias():
    # 农行(农业银行) → 一汽(中国第一汽车)
    assert_company_in(_result(rewritten="一汽的存款"), "中国第一汽车")


def test_shipping_alias():
    # 工行(工商银行) → 中远海运(中国远洋海运)
    assert_company_in(_result(company_names=["中远海运"]), "中国远洋海运")


def test_exact_name():
    assert_company_in(_result(company_names=["华为"]), "华为")


def test_company_in_long_name():
    # 简称是长名的子串
    assert_company_in(_result(company_names=["华为技术有限公司"]), "华为")


def test_wrong_customer_raises():
    with pytest.raises(AssertionError):
        assert_company_in(_result(company_names=["中国中车"]), "华为")
