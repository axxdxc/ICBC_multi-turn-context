import tempfile
import os
from storage.memory_store import MemoryStore
from storage.global_state import GlobalState


def _cleanup_db(db_path: str):
    """Delete a temp db file; ignore if already gone."""
    try:
        os.unlink(db_path)
    except FileNotFoundError:
        pass


def test_save_and_get():
    db = tempfile.mktemp(suffix=".db")
    try:
        ms = MemoryStore(db)
        record = {
            "query_info": {"raw_query": "贷款呢？", "rewritten_query": "查询华为的贷款情况", "intent_code": "customer_insight.loan"},
            "response_content": {"model_response_text": "华为贷款余额15亿..."},
            "raw_api_payloads": {"loan_api": {"balance": 1500000000}},
        }
        ms.save("sess_1", 1, record)

        full = ms.get_full_record("sess_1", 1)
        assert full is not None
        assert full["query_info"]["intent_code"] == "customer_insight.loan"

        text = ms.get_response_text("sess_1", 1)
        assert text == "华为贷款余额15亿..."
    finally:
        _cleanup_db(db)


def test_get_nonexistent():
    db = tempfile.mktemp(suffix=".db")
    try:
        ms = MemoryStore(db)
        assert ms.get_full_record("no_session", 999) is None
        assert ms.get_response_text("no_session", 999) is None
    finally:
        _cleanup_db(db)


def test_save_without_timestamp_adds_one():
    db = tempfile.mktemp(suffix=".db")
    try:
        ms = MemoryStore(db)
        ms.save("sess_1", 1, {"query_info": {}, "response_content": {}})
        full = ms.get_full_record("sess_1", 1)
        assert "timestamp" in full
    finally:
        _cleanup_db(db)


def test_cleanup_orphans():
    db = tempfile.mktemp(suffix=".db")
    try:
        ms = MemoryStore(db)
        gs = GlobalState(db)
        # 有 global_state 行的 memory 记录 → 保留
        gs.create("sess_alive")
        ms.save("sess_alive", 1, {"query_info": {}, "response_content": {}})
        # 无 global_state 行的孤儿 memory 记录 → 删除
        ms.save("sess_orphan", 1, {"query_info": {}, "response_content": {}})

        ms.cleanup_orphans()

        assert ms.get_full_record("sess_alive", 1) is not None
        assert ms.get_full_record("sess_orphan", 1) is None
    finally:
        _cleanup_db(db)


def test_memory_user_isolated():
    db = tempfile.mktemp(suffix=".db"); m = MemoryStore(db)
    try:
        m.save("s1", 1, {"query_info": {"raw_query": "华为存款"}, "response_content": {"model_response_text": "A"}}, user_id="U1001")
        m.save("s1", 1, {"query_info": {"raw_query": "中车存款"}, "response_content": {"model_response_text": "B"}}, user_id="U1002")
        assert m.get_full_record("s1", 1, user_id="U1001")["response_content"]["model_response_text"] == "A"
        assert m.get_full_record("s1", 1, user_id="U1002")["response_content"]["model_response_text"] == "B"
    finally:
        os.unlink(db)
