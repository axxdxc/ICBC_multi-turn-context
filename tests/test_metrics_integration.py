"""Tests that metrics are recorded through the Pipeline."""

import tempfile
import os
from pipeline.orchestrator import Pipeline
from metrics.metrics_store import MetricsStore


def _pipeline(db=None):
    db = db or tempfile.mktemp(suffix=".db")
    return Pipeline(db), db


def test_pipeline_records_metrics():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    try:
        sess = "sess_m1"
        resp = p.process(sess, "查一下华为的基本信息")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["total_turns"] == 1
        assert summary["avg_response_time_ms"] is not None
        assert summary["avg_response_time_ms"] > 0
    finally:
        os.unlink(db)


def test_pipeline_records_metrics_multiple_turns():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    try:
        sess = "sess_m2"
        p.process(sess, "华为的存款情况")
        p.process(sess, "贷款呢？")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["total_turns"] == 2
    finally:
        os.unlink(db)


def test_pipeline_records_chat_metrics():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    try:
        sess = "sess_m3"
        p.process(sess, "今天天气怎么样")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["total_turns"] == 1
    finally:
        os.unlink(db)


# ── Stage timing 验证 ──

def test_stage_timing_populated():
    """各阶段计时字段都有值且为正数（stage_intent_ms 暂未单独计时，不验证）。"""
    p, db = _pipeline()
    try:
        p.process("sess_t1", "华为的存款情况")
        store = MetricsStore(db)
        recent = store.get_session_recent("sess_t1")
        assert len(recent) == 1
        rec = recent[0]
        assert rec["response_time_ms"] > 0
        assert rec["stage_rewriter_ms"] is not None and rec["stage_rewriter_ms"] > 0
        assert rec["stage_insight_ms"] is not None and rec["stage_insight_ms"] > 0
        assert rec["stage_persist_ms"] is not None and rec["stage_persist_ms"] > 0
    finally:
        os.unlink(db)


# ── 引导成功率 ──

def test_guidance_success_rate():
    """引导轮成功后下一轮正常执行 → guidance_resolved 置位。"""
    p, db = _pipeline()
    try:
        sess = "sess_gs"
        # 第一轮：模糊查询触发引导（is_guidance=1）
        p.process(sess, "那个东西怎么样了")
        # 第二轮：补充信息后正常执行
        p.process(sess, "华为的存款")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["guidance_count"] == 1
        assert summary["guidance_resolved_count"] == 1
        assert summary["total_turns"] == 2
    finally:
        os.unlink(db)


def test_guidance_not_resolved_on_second_guidance():
    """连续两轮引导 → 引导未被解决（第二轮不是正常执行）。"""
    p, db = _pipeline()
    try:
        sess = "sess_gnr"
        # 连续两轮模糊查询，都触发引导
        p.process(sess, "那个东西怎么样了")
        p.process(sess, "那个项目")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["guidance_count"] >= 1
        assert summary["guidance_resolved_count"] == 0
    finally:
        os.unlink(db)


# ── 引导超限兜底 ──

def test_guidance_exhausted_recorded():
    """连续 MAX_GUIDE_ROUNDS 轮引导后超限 → exhausted 指标正确记录。"""
    from config import MAX_GUIDE_ROUNDS
    p, db = _pipeline()
    try:
        sess = "sess_exh"
        # 发送 MAX_GUIDE_ROUNDS 次模糊查询触发引导
        for _ in range(MAX_GUIDE_ROUNDS + 1):
            p.process(sess, "那个东西怎么样了")

        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["exhausted_count"] == 1
        assert summary["total_turns"] == MAX_GUIDE_ROUNDS + 1
    finally:
        os.unlink(db)


# ── 越权查询 ──

def test_access_denied_recorded():
    """无权限查询 → ACCESS_DENIED 状态记录。"""
    p, db = _pipeline()
    try:
        sess = "sess_ad"
        # U1001 无权查询"中车"
        p.process(sess, "中车的存款情况", user_id="U1001")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["total_turns"] == 1
        # 验证最近一条记录的 interaction_state
        recent = store.get_session_recent(sess, limit=1)
        assert recent[0]["interaction_state"] == "ACCESS_DENIED"
    finally:
        os.unlink(db)


# ── 多会话隔离 ──

def test_metrics_session_isolation():
    """两个不同会话的指标互不影响。"""
    p, db = _pipeline()
    try:
        p.process("sess_a", "华为的存款情况")
        p.process("sess_a", "华为的贷款情况")
        p.process("sess_a", "华为的授信情况")
        p.process("sess_b", "腾讯的存款情况")
        p.process("sess_b", "腾讯的贷款情况")

        store = MetricsStore(db)
        sa = store.get_session_summary("sess_a")
        sb = store.get_session_summary("sess_b")
        assert sa["total_turns"] == 3
        assert sb["total_turns"] == 2
    finally:
        os.unlink(db)