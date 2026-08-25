# -*- coding: utf-8 -*-
"""Test SlotResolver：三层 Memory Integration 置信度门控。"""

from pipeline.slot_resolver import SlotResolver
from utils.schemas import CustomerSlot


def _make_state(anchor=None) -> dict:
    return {"anchor_customer": anchor}


def _make_lt_profile(count: int) -> dict:
    return {
        "frequent_customers": [
            {"customer_id": "C001", "customer_name": "华为技术有限公司", "count": count},
        ],
        "frequent_dimensions": [],
    }


LT_SEED = _make_lt_profile(8)


class TestExplicitWins:
    """Layer 1: Current Turn 已有显式客户 → LT 不介入。"""

    def test_explicit_resolved_slot_no_injection(self):
        slots = [CustomerSlot(slot_id="slot_1", status="RESOLVED",
                              customer_id="C001", customer_name="华为",
                              source="explicit")]
        resolved, suggested = SlotResolver().resolve(slots, {}, LT_SEED, "U1001")
        assert len(resolved) == 1
        assert resolved[0].source == "explicit"
        assert suggested is None

    def test_explicit_ambiguous_does_not_autofill(self):
        """AMBIGUOUS 不算 RESOLVED，但若有显式槽位（即使 AMBIGUOUS）也不应 LT 注入。"""
        slots = [CustomerSlot(slot_id="slot_1", status="AMBIGUOUS",
                              customer_id=None, customer_name=None,
                              source="explicit")]
        resolved, suggested = SlotResolver().resolve(slots, {}, LT_SEED, "U1001")
        # 没有 RESOLVED → 可能走 LT，但 AMBIGUOUS 意味着有显式提及
        # 实际行为取决于 resolve 逻辑——这里因 slots 无 RESOLVED 且无 anchor，
        # 会进入 LT 分支。但 AMBIGUOUS 表示用户已提及客户名只是有歧义，
        # 不应 LT 填充。这个测试验证当前行为是否符合预期。
        assert len(resolved) == 1
        # AMBIGUOUS 不应被覆盖
        assert resolved[0].status == "AMBIGUOUS"


class TestSessionWins:
    """Layer 2: Session Context 有锚定客户 → LT 不介入。"""

    def test_anchor_no_injection(self):
        slots = []
        state = _make_state(anchor={"customer_name": "格力电器珠海", "confirmed_at_turn": 3})
        resolved, suggested = SlotResolver().resolve(slots, state, LT_SEED, "U1001")
        assert len(resolved) == 0
        assert suggested is None


class TestAutoFill:
    """Layer 3a: Long-Term Memory AUTO_FILL（≥5 次）→ 自动填入槽位。"""

    def test_autofill_high_frequency(self):
        slots = []
        state = _make_state(anchor=None)
        lt = _make_lt_profile(8)  # ≥5 → AUTO_FILL
        resolved, suggested = SlotResolver().resolve(slots, state, lt, "U1001")
        assert len(resolved) == 1
        assert resolved[0].status == "RESOLVED"
        assert resolved[0].customer_id == "C001"
        assert resolved[0].customer_name == "华为技术有限公司"
        assert resolved[0].source == "lt_autofill"
        assert suggested is None

    def test_autofill_exactly_five(self):
        slots = []
        state = _make_state(anchor=None)
        lt = _make_lt_profile(5)  # ==5 → AUTO_FILL
        resolved, suggested = SlotResolver().resolve(slots, state, lt, "U1001")
        assert len(resolved) == 1
        assert resolved[0].source == "lt_autofill"
        assert suggested is None


class TestSuggest:
    """Layer 3b: Long-Term Memory SUGGEST（≥2 次）→ 返回建议客户名。"""

    def test_suggest_medium_frequency(self):
        slots = []
        state = _make_state(anchor=None)
        lt = _make_lt_profile(3)  # ≥2, <5 → SUGGEST
        resolved, suggested = SlotResolver().resolve(slots, state, lt, "U1001")
        assert len(resolved) == 0
        assert suggested == "华为技术有限公司"

    def test_suggest_exactly_two(self):
        slots = []
        state = _make_state(anchor=None)
        lt = _make_lt_profile(2)  # ==2 → SUGGEST
        resolved, suggested = SlotResolver().resolve(slots, state, lt, "U1001")
        assert len(resolved) == 0
        assert suggested == "华为技术有限公司"


class TestIgnore:
    """Layer 3c: Long-Term Memory IGNORE（<2 次）→ 不介入。"""

    def test_ignore_low_frequency(self):
        slots = []
        state = _make_state(anchor=None)
        lt = _make_lt_profile(1)  # <2 → IGNORE
        resolved, suggested = SlotResolver().resolve(slots, state, lt, "U1001")
        assert len(resolved) == 0
        assert suggested is None

    def test_ignore_zero_frequency(self):
        slots = []
        state = _make_state(anchor=None)
        lt = _make_lt_profile(0)  # <2 → IGNORE
        resolved, suggested = SlotResolver().resolve(slots, state, lt, "U1001")
        assert len(resolved) == 0
        assert suggested is None


class TestEdgeCases:
    """边界情况。"""

    def test_no_lt_profile(self):
        slots = []
        state = _make_state(anchor=None)
        resolved, suggested = SlotResolver().resolve(slots, state, None, "U1001")
        assert len(resolved) == 0
        assert suggested is None

    def test_empty_frequent_customers(self):
        slots = []
        state = _make_state(anchor=None)
        lt = {"frequent_customers": [], "frequent_dimensions": []}
        resolved, suggested = SlotResolver().resolve(slots, state, lt, "U1001")
        assert len(resolved) == 0
        assert suggested is None

    def test_lt_profile_missing_frequent_customers_key(self):
        slots = []
        state = _make_state(anchor=None)
        lt = {"frequent_dimensions": []}
        resolved, suggested = SlotResolver().resolve(slots, state, lt, "U1001")
        assert len(resolved) == 0
        assert suggested is None