# tests/test_customer_selector.py
from pipeline.customer_selector import CustomerSelector

CAND = [{"label":"A","customer_id":"C007","customer_name":"格力电器珠海","display_name":"格力电器珠海"},
        {"label":"B","customer_id":"C008","customer_name":"格力电器武汉","display_name":"格力电器武汉"}]
SEL = CustomerSelector()

def test_parse_letter():
    assert SEL.parse_selection_answer("A", CAND) == "C007"
    assert SEL.parse_selection_answer("B", CAND) == "C008"

def test_parse_number_and_order():
    assert SEL.parse_selection_answer("2", CAND) == "C008"
    assert SEL.parse_selection_answer("第二个", CAND) == "C008"

def test_parse_name_and_zouxuan():
    assert SEL.parse_selection_answer("格力电器珠海", CAND) == "C007"
    assert SEL.parse_selection_answer("就选珠海格力", CAND) == "C007"
    assert SEL.parse_selection_answer("武汉格力", CAND) == "C008"

def test_parse_non_selection_returns_none():
    assert SEL.parse_selection_answer("帮我查下中车的存款", CAND) is None
    assert SEL.parse_selection_answer("这个呢", CAND) is None

def test_open_selection_prompt_has_abc_labels():
    prompt = SEL.open_selection("slot_1", CAND, "格力，合作金额", "查询格力合作金额",
                                "customer_insight.cooperation", ["customer_insight.cooperation"])
    assert [c["label"] for c in prompt.candidates] == ["A", "B"]
    assert prompt.slot_id == "slot_1"

def test_build_pending_carries_resolved_slots():
    """调整 2：PendingSelection 携带已确认槽位快照，供顺序消歧防丢失。"""
    p = SEL.build_pending("slot_2", CAND, "格力，合作金额", "查询格力合作金额",
                          "customer_insight.cooperation", ["customer_insight.cooperation"],
                          ["格力"], resolved_slots=[{"slot_id": "slot_1", "customer_id": "C008",
                                                     "customer_name": "格力电器武汉"}])
    assert p.target_slot_id == "slot_2"
    assert p.resolved_slots[0]["customer_id"] == "C008"
