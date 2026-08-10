import tempfile, os
import json
import sqlite3
from datetime import datetime, timezone, timedelta
from pipeline.orchestrator import Pipeline, CHAT_FALLBACK


def _new_pipeline():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    return p


def test_process_first_turn():
    p = _new_pipeline()
    try:
        sess = "sess_t1"
        resp = p.process(sess, "查一下华为的基本信息")
        assert len(resp.answer_text) > 0
        assert resp.debug_info["intent_code"] == "customer_insight.basic_info"
        assert resp.debug_info["need_history_response"] is False
    finally:
        os.unlink(p.db_path)


def test_process_chat():
    p = _new_pipeline()
    try:
        sess = "sess_t2"
        resp = p.process(sess, "今天天气怎么样")
        assert resp.answer_text == CHAT_FALLBACK
        assert resp.debug_info["intent_code"] == "chat"
    finally:
        os.unlink(p.db_path)


def test_process_omit_subject():
    """S1: 省略主语"""
    p = _new_pipeline()
    try:
        sess = "sess_t3"
        p.process(sess, "华为的存款情况")
        resp = p.process(sess, "贷款呢？")
        assert "华为" in resp.debug_info["rewritten_query"] or "华为" in resp.debug_info["company_names"]
    finally:
        os.unlink(p.db_path)


def test_process_guide_then_complete():
    """S5: 引导后补全"""
    p = _new_pipeline()
    try:
        sess = "sess_t4"
        # Round 1: 模糊提问 → 引导
        resp1 = p.process(sess, "那个东西怎么样了")
        assert len(resp1.answer_text) > 0  # 引导问题
        # Round 2: 用户补充 → 仍模糊 → 再引导
        resp2 = p.process(sess, "就是上次说的那个合作的事")
        assert len(resp2.answer_text) > 0
        # Round 3: 明确 → 正常
        resp3 = p.process(sess, "合作金额")
        assert "customer_insight.cooperation" in resp3.debug_info["intent_code"]
    finally:
        os.unlink(p.db_path)


def test_process_guide_exhausted():
    """引导超限"""
    p = _new_pipeline()
    try:
        sess = "sess_t5"
        p.process(sess, "那个东西")
        p.process(sess, "就是那个")
        resp = p.process(sess, "还是那个")
        assert "抱歉" in resp.answer_text  # 兜底
    finally:
        os.unlink(p.db_path)


def test_process_customer_switch():
    """S9: 客户切换"""
    p = _new_pipeline()
    try:
        sess = "sess_t6"
        p.process(sess, "华为的存款多少")
        resp = p.process(sess, "换建行看看")
        assert "建设银行" in resp.debug_info["rewritten_query"] or "建设银行" in resp.debug_info["company_names"]
    finally:
        os.unlink(p.db_path)


def test_process_cleans_expired_sessions():
    """process() 入口应清理过期会话（global_state + memory_store 联动）"""
    p = _new_pipeline()
    try:
        sess_alive = "sess_alive"
        sess_expired = "sess_expired"

        # 活跃会话
        p.process(sess_alive, "查一下华为的基本信息")

        # 过期会话：建记录并把 created_at 改到 25h 前
        p.global_state.create(sess_expired)
        p.memory_store.save(sess_expired, 1, {"query_info": {}, "response_content": {}})
        conn = sqlite3.connect(p.db_path)
        try:
            row = conn.execute(
                "SELECT state_json FROM global_state WHERE session_id = ?",
                (sess_expired,),
            ).fetchone()
            state = json.loads(row[0])
            state["created_at"] = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
            conn.execute(
                "UPDATE global_state SET state_json = ? WHERE session_id = ?",
                (json.dumps(state, ensure_ascii=False), sess_expired),
            )
            conn.commit()
        finally:
            conn.close()

        # 触发 process() → 内部惰性清理
        p.process(sess_alive, "贷款呢？")

        conn = sqlite3.connect(p.db_path)
        try:
            assert conn.execute(
                "SELECT session_id FROM global_state WHERE session_id = ?",
                (sess_expired,),
            ).fetchone() is None
            assert conn.execute(
                "SELECT session_id FROM memory_store WHERE session_id = ?",
                (sess_expired,),
            ).fetchone() is None
            assert conn.execute(
                "SELECT session_id FROM global_state WHERE session_id = ?",
                (sess_alive,),
            ).fetchone() is not None
        finally:
            conn.close()
    finally:
        os.unlink(p.db_path)
