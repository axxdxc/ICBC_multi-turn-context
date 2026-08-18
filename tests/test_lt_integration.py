# -*- coding: utf-8 -*-
"""LongTermMemory 集成测试：弱排序 + persist 成功时 touch。"""

import os
import tempfile
from pipeline.orchestrator import Pipeline
from utils.schemas import RewriteResult, IntentResult, InsightResult


def _new_pipeline():
    return Pipeline(tempfile.mktemp(suffix=".db"))


def test_lt_ranks_gree_candidates(monkeypatch):
    p = _new_pipeline()
    try:
        # 预置画像：珠海(C007) 常看
        p.long_term_memory.seed_default("U1001")
        monkeypatch.setattr(p.rewriter, "rewrite",
                            lambda raw, state: RewriteResult("查询格力合作金额", ["格力"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        resp = p.process("s", "格力，合作金额")
        assert resp.interaction_state.name == "AWAITING_CUSTOMER_SELECTION"
        assert resp.selection.candidates[0]["customer_id"] == "C007"   # 珠海排前
    finally:
        os.unlink(p.db_path)


def test_lt_touched_only_on_success(monkeypatch):
    p = _new_pipeline()
    try:
        p.long_term_memory.seed_default("U1001")
        monkeypatch.setattr(p.rewriter, "rewrite",
                            lambda raw, state: RewriteResult("查询华为的存款", ["华为"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        monkeypatch.setattr(p.customer_insight, "execute",
                            lambda ctx: InsightResult("华为存款"))
        p.process("s", "华为的存款")
        prof = p.long_term_memory.get_profile("U1001")
        c = next(x for x in prof["frequent_customers"] if x["customer_id"] == "C001")
        assert c["count"] == 1
        # 越权轮（中车 C003）不 touch
        monkeypatch.setattr(p.rewriter, "rewrite",
                            lambda raw, state: RewriteResult("查询中车的存款", ["中车"]))
        denied = p.process("s", "中车的存款")
        assert denied.interaction_state.name == "ACCESS_DENIED"
        prof2 = p.long_term_memory.get_profile("U1001")
        assert all(x["customer_id"] != "C003" for x in prof2["frequent_customers"])
    finally:
        os.unlink(p.db_path)


def test_lt_not_touched_when_insight_fails(monkeypatch):
    """调整 11：Insight 显式失败（success=False）→ 不污染画像。"""
    p = _new_pipeline()
    try:
        p.long_term_memory.seed_default("U1001")
        monkeypatch.setattr(p.rewriter, "rewrite",
                            lambda raw, state: RewriteResult("查询华为的存款", ["华为"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        # 数据层失败：success=False, error_code="NO_DATA"
        monkeypatch.setattr(p.customer_insight, "execute",
                            lambda ctx: InsightResult("暂无该客户数据", success=False, error_code="NO_DATA"))
        resp = p.process("s", "华为的存款")
        assert resp.interaction_state.name == "NOT_FOUND"
        prof = p.long_term_memory.get_profile("U1001")
        assert all(x["customer_id"] != "C001" for x in prof["frequent_customers"])
    finally:
        os.unlink(p.db_path)