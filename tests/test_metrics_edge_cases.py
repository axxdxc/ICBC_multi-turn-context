"""边界场景测试：大数值、空数据、重复记录、同轮次、多会话清理。"""

import tempfile
import os
from metrics.metrics_store import MetricsStore


def _store():
    db = tempfile.mktemp(suffix=".db")
    return MetricsStore(db), db


def test_large_response_time():
    """超大响应时间 → 汇总正常。"""
    s, path = _store()
    try:
        s.record("sess", 1, response_time_ms=12345.0, total_tokens=500)
        summary = s.get_session_summary("sess")
        assert summary["avg_response_time_ms"] == 12345.0
        assert summary["total_turns"] == 1
    finally:
        os.unlink(path)


def test_multiple_guidance_and_resolved():
    """多轮引导中部分解决、部分未解决。"""
    s, path = _store()
    try:
        s.record("sess", 1, is_guidance=1, interaction_state="AWAITING_GUIDANCE")  # 引导1
        s.record("sess", 2, is_guidance=1, interaction_state="AWAITING_GUIDANCE")  # 引导2
        s.record("sess", 3, interaction_state="NORMAL")                             # 解决引导2
        s.mark_guidance_resolved("sess", 2)
        s.record("sess", 4, is_guidance=1, interaction_state="AWAITING_GUIDANCE")  # 引导3
        s.record("sess", 5, interaction_state="NORMAL")                             # 解决引导3
        s.mark_guidance_resolved("sess", 4)

        summary = s.get_session_summary("sess")
        assert summary["guidance_count"] == 3
        assert summary["guidance_resolved_count"] == 2
        assert summary["total_turns"] == 5
    finally:
        os.unlink(path)


def test_stage_timing_partial_none():
    """部分阶段计时为 None → 汇总不报错，stage_timing 查询跳过 None 列。"""
    s, path = _store()
    try:
        # 只填部分 stage 计时字段
        s.record("sess", 1, response_time_ms=100.0, stage_rewriter_ms=30.0)
        s.record("sess", 2, response_time_ms=200.0, stage_rewriter_ms=40.0,
                 stage_intent_ms=20.0, stage_insight_ms=50.0)
        timing = s.get_session_stage_timing("sess")
        assert len(timing) == 2
        # 只含 stage_rewriter_ms 的轮次不报错
        assert timing[0]["turn_id"] == 1
        assert timing[0]["stage_rewriter_ms"] == 30.0
        assert timing[1]["stage_rewriter_ms"] == 40.0
    finally:
        os.unlink(path)


def test_duplicate_turn_id():
    """同轮次重复记录 → 不报错，两条都保留。"""
    s, path = _store()
    try:
        s.record("sess", 1, response_time_ms=100.0, total_tokens=500)
        s.record("sess", 1, response_time_ms=200.0, total_tokens=600)  # 同 turn_id
        summary = s.get_session_summary("sess")
        # 两条都保留，汇总时取平均值
        assert summary["total_turns"] == 2
        assert summary["avg_response_time_ms"] == 150.0
    finally:
        os.unlink(path)


def test_cleanup_removes_old_sessions():
    """清理只保留最近 N 行，跨会话。"""
    s, path = _store()
    try:
        s.record("sess_a", 1, total_tokens=100)
        s.record("sess_a", 2, total_tokens=200)
        s.record("sess_b", 1, total_tokens=300)
        s.record("sess_b", 2, total_tokens=400)
        s.record("sess_b", 3, total_tokens=500)
        # 只保留最近 3 行
        s.cleanup(max_age_days=365, max_rows=3)
        # sess_a 的 2 条应被删除，sess_b 保留最近 3 条
        assert s.get_session_summary("sess_a")["total_turns"] == 0
        assert s.get_session_summary("sess_b")["total_turns"] == 3
    finally:
        os.unlink(path)


def test_all_stage_timing_none():
    """所有 stage 计时为 None → stage_timing 查询返回空可用列。"""
    s, path = _store()
    try:
        s.record("sess", 1, response_time_ms=100.0)
        s.record("sess", 2, response_time_ms=200.0)
        timing = s.get_session_stage_timing("sess")
        assert len(timing) == 2
        # 所有 stage 列为 None
        assert timing[0].get("stage_rewriter_ms") is None
        assert timing[1].get("stage_rewriter_ms") is None
    finally:
        os.unlink(path)


def test_exhausted_rate_calculation():
    """exhausted_count 在汇总中正确累加。"""
    s, path = _store()
    try:
        s.record("sess", 1, interaction_state="NORMAL")
        s.record("sess", 2, interaction_state="NORMAL")
        s.record("sess", 3, interaction_state="EXHAUSTED")
        s.record("sess", 4, interaction_state="NORMAL")
        summary = s.get_session_summary("sess")
        assert summary["exhausted_count"] == 1
        assert summary["total_turns"] == 4
    finally:
        os.unlink(path)