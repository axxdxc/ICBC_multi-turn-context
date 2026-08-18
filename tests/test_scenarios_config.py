# -*- coding: utf-8 -*-
"""Test scenarios.py configuration integrity."""

from scenarios import SCENARIOS


def test_selection_scenario_configured():
    assert SCENARIOS["S14 客户点选"] == ["格力，合作金额", "A"]
    assert SCENARIOS["S15 权限拒绝"] == ["中车的存款"]


def test_s9_scenario_uses_accessible_customer():
    # 客户切换目标必须是有权限客户（中车 C003 属 U1002，U1001 查会命中 ACCESS_DENIED）
    assert SCENARIOS["S9 客户切换"] == ["华为的存款多少", "换比亚迪看看"]


def test_all_scenarios_have_valid_queries():
    for label, queries in SCENARIOS.items():
        assert len(queries) >= 1, f"{label} has no queries"
        for q in queries:
            assert isinstance(q, str) and len(q) > 0, f"{label} has empty query"