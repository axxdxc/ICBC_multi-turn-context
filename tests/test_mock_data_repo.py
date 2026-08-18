# -*- coding: utf-8 -*-
"""MockDataRepository 防御性二次校验测试"""

from data.mock_data_repo import MockDataRepository


def test_access_allowed_returns_data():
    repo = MockDataRepository()
    data = repo.get_data("C001", "customer_insight.deposit", "U1001")
    assert isinstance(data, dict) and len(data) > 0


def test_access_denied_returns_none():
    repo = MockDataRepository()
    assert repo.get_data("C003", "customer_insight.deposit", "U1001") is None   # 中车越权


def test_bypass_resolver_still_blocked():
    repo = MockDataRepository()
    assert repo.check_access("C003", "U1001") is False
    assert repo.check_access("C001", "U1001") is True


def test_per_customer_data_differs():
    # 调整 5：珠海格力 C007 与武汉格力 C008 数据真正不同
    repo = MockDataRepository()
    zhuhai = repo.get_data("C007", "customer_insight.cooperation", "U1001")
    wuhan = repo.get_data("C008", "customer_insight.cooperation", "U1001")
    assert zhuhai != wuhan and len(zhuhai) > 0 and len(wuhan) > 0


def test_no_data_empty_dict():
    # 未配置的意图/客户回退共享模板；MOCK_DATA_MAP 也缺失时为空 dict（→ NO_DATA 门控）
    repo = MockDataRepository()
    assert repo.get_data("C001", "customer_insight.unknown", "U1001") == {}