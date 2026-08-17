# tests/test_resolution_routing.py
import tempfile, os
from pipeline.orchestrator import Pipeline
from utils.schemas import RewriteResult, IntentResult, InsightResult, CustomerSlot


def _new_pipeline():
    return Pipeline(tempfile.mktemp(suffix=".db"))


def test_access_denied_routes_prompt(monkeypatch):
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询中车的存款", ["中车"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        monkeypatch.setattr(p.customer_insight, "execute",
                            lambda ctx: (_ for _ in ()).throw(AssertionError("越权不应执行")))
        resp = p.process("s", "中车的存款")
        assert resp.interaction_state.name == "ACCESS_DENIED"
        assert "无权限" in resp.answer_text
        st = p.global_state.get("s")
        assert st["anchor_customer"] is None and st["answered_intents"] == []
    finally:
        os.unlink(p.db_path)


def test_not_found_routes_guidance(monkeypatch):
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询华宇集团的存款", ["华宇集团"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请提供有效客户名称")
        resp = p.process("s", "华宇集团的存款")
        assert resp.interaction_state.name == "AWAITING_GUIDANCE"
    finally:
        os.unlink(p.db_path)


def test_grounded_logic_slots():
    """新闸门纯函数（调整 4/6）：anchor / RESOLVED / 已知客户 supplement（真实 user_id）→ 落地；
    AMBIGUOUS / 空槽位 / 无 anchor / 幻觉 supplement → 不落地。"""
    p = _new_pipeline()
    try:
        assert p._is_grounded({"anchor_customer": {"customer_name": "华为"}}, [], "U1001") is True
        assert p._is_grounded({}, [CustomerSlot("slot_1", "RESOLVED", "C001", "华为", "explicit")], "U1001") is True
        assert p._is_grounded({}, [CustomerSlot("slot_1", "AMBIGUOUS")], "U1001") is False   # P2 不放行
        assert p._is_grounded({}, [], "U1001") is False
        assert p._is_grounded({"guide_state": {"supplements": ["华为"]}}, [], "U1001") is True       # 已知客户
        assert p._is_grounded({"guide_state": {"supplements": ["华宇集团"]}}, [], "U1001") is False  # 幻觉/未知
        # 权限语义：U1002 无权华为，supplement "华为" 对 U1002 不算已落地
        assert p._is_grounded({"guide_state": {"supplements": ["华为"]}}, [], "U1002") is False
    finally:
        os.unlink(p.db_path)
