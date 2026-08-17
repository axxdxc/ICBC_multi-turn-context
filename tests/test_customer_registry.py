import pytest
from data.customer_registry import (
    ENTITIES, ALIAS_TO_CANDIDATES, CUSTOMER_TO_ID,
    resolve_alias, extract_candidates_from_text, get_allowed_customer_ids,
    extract_customer_mentions,
)

def test_entities_and_ids():
    assert set(ENTITIES) >= {"C001", "C002", "C003", "C004", "C005", "C006", "C007", "C008"}
    assert ENTITIES["C003"].name == "中国中车股份有限公司"
    assert ENTITIES["C006"].name == "中国第一汽车集团有限公司"

def test_resolve_single_alias():
    assert resolve_alias("华为") == ["C001"]
    assert resolve_alias("华为技术有限公司") == ["C001"]

def test_resolve_ambiguous_gree():
    assert set(resolve_alias("格力")) == {"C007", "C008"}

def test_resolve_unknown_and_empty():
    assert resolve_alias("华宇集团") == []
    assert resolve_alias("") == []

def test_derived_customer_to_id_excludes_ambiguous():
    assert CUSTOMER_TO_ID["中车"] == "C003"
    assert CUSTOMER_TO_ID["一汽"] == "C006"
    assert "格力" not in CUSTOMER_TO_ID      # 歧义别名不进单值映射

def test_permissions_only_ids():
    assert get_allowed_customer_ids("U1001") == {"C001", "C002", "C005", "C006", "C007", "C008"}
    assert get_allowed_customer_ids("U1002") == {"C003", "C004"}
    assert get_allowed_customer_ids("U9999") == set()

def test_extract_candidates_from_text():
    # 整句扫描：格力 可多命中 → 歧义；一汽 唯一命中 → 单候选；无已知别名 → 空
    assert set(extract_candidates_from_text("帮我查下格力，合作金额")) == {"C007", "C008"}
    assert extract_candidates_from_text("帮我查下一汽的存款") == ["C006"]
    assert extract_candidates_from_text("查一下存款的情况") == []

def test_extract_customer_mentions_separate():
    """提及级：华为、比亚迪各成独立 mention，不合并为一个候选集合。"""
    ms = extract_customer_mentions("比较华为和比亚迪的存款")
    assert ms == [
        {"mention": "华为", "candidate_ids": ["C001"]},
        {"mention": "比亚迪", "candidate_ids": ["C002"]},
    ]

def test_extract_customer_mentions_ambiguous_and_longest():
    """格力(歧义) + 武汉格力(唯一) 各自成 mention；最长别名优先不重复计数。"""
    ms = extract_customer_mentions("比较格力，武汉格力")
    assert ms[0]["mention"] == "格力" and set(ms[0]["candidate_ids"]) == {"C007", "C008"}
    assert ms[1]["mention"] == "武汉格力" and ms[1]["candidate_ids"] == ["C008"]

def test_extract_customer_mentions_empty():
    assert extract_customer_mentions("查一下存款的情况") == []
    assert extract_customer_mentions("") == []
