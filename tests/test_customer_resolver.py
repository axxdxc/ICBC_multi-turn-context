# tests/test_customer_resolver.py
from pipeline.customer_resolver import CustomerResolver

def _r():
    return CustomerResolver()

def test_resolved():
    res = _r().resolve(["华为"], "U1001")
    assert res[0].status == "RESOLVED" and res[0].customer_id == "C001"

def test_ambiguous_gree_two_candidates():
    res = _r().resolve(["格力"], "U1001")
    assert res[0].status == "AMBIGUOUS"
    assert {c["customer_id"] for c in res[0].candidates} == {"C007", "C008"}

def test_missing_empty_name():
    res = _r().resolve([], "U1001")
    assert res == []

def test_not_found():
    res = _r().resolve(["华宇集团"], "U1001")
    assert res[0].status == "NOT_FOUND"

def test_access_denied_unique_but_no_permission():
    res = _r().resolve(["中车"], "U1001")          # C003 不在 U1001 权限
    assert res[0].status == "ACCESS_DENIED"
    assert res[0].customer_id == "C003"

def test_ambiguous_all_denied_degrades_to_denied():
    res = _r().resolve(["格力"], "U1002")          # U1002 无权 C007/C008
    assert res[0].status == "ACCESS_DENIED"
    assert res[0].candidates == []

def test_resolve_query_text_single_hit():
    """整句原话（重写器漏提场景的兜底）：'一汽' 唯一命中。"""
    res = _r().resolve_query_text("帮我查下一汽的存款", "U1001")
    assert res[0].status == "RESOLVED" and res[0].customer_id == "C006"

def test_resolve_query_text_ambiguous_gree():
    """整句原话里的 '格力' 同时命中 C007/C008 → AMBIGUOUS。"""
    res = _r().resolve_query_text("格力，合作金额", "U1001")
    assert res[0].status == "AMBIGUOUS"
    assert {c["customer_id"] for c in res[0].candidates} == {"C007", "C008"}

def test_resolve_query_text_multi_mentions_separate_slots():
    """调整 3：多客户原话兜底 → 各自独立 slot，不合并成一个 AMBIGUOUS。"""
    res = _r().resolve_query_text("比较华为和比亚迪的存款", "U1001")
    assert [r.slot_id for r in res] == ["slot_1", "slot_2"]
    assert res[0].status == "RESOLVED" and res[0].customer_id == "C001"
    assert res[1].status == "RESOLVED" and res[1].customer_id == "C002"

def test_resolve_query_text_mixed_ambiguous_and_unique():
    """格力(歧义) + 武汉格力(唯一) → slot_1 AMBIGUOUS、slot_2 RESOLVED。"""
    res = _r().resolve_query_text("比较格力，武汉格力", "U1001")
    assert res[0].slot_id == "slot_1" and res[0].status == "AMBIGUOUS"
    assert {c["customer_id"] for c in res[0].candidates} == {"C007", "C008"}
    assert res[1].slot_id == "slot_2" and res[1].status == "RESOLVED"
    assert res[1].customer_id == "C008"
