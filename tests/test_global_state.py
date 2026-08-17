import tempfile
import os
import json
import sqlite3
from datetime import datetime, timezone, timedelta
from storage.global_state import GlobalState


def _db():
    return tempfile.mktemp(suffix=".db")


def test_user_session_isolated():
    db = _db(); g = GlobalState(db)
    try:
        g.create("sess_1", user_id="U1001")
        g.create("sess_1", user_id="U1002")          # 同名 session 不同 user 各自独立
        g.update("sess_1", {"anchor_customer": {"customer_name": "华为", "confirmed_at_turn": 1}}, user_id="U1001")
        assert g.get("sess_1", user_id="U1001")["anchor_customer"]["customer_name"] == "华为"
        assert g.get("sess_1", user_id="U1002")["anchor_customer"] is None
    finally:
        os.unlink(db)


def test_new_default_has_customer_slots():
    db = _db(); g = GlobalState(db)
    try:
        s = g.get("sess_new", user_id="U1001")
        assert s["customer_slots"] == []
        assert s["pending_selection"] is None
    finally:
        os.unlink(db)


def test_create_and_get():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        state = gs.create("sess_test")
        assert state["session_id"] == "sess_test"
        assert state["current_turn_id"] == 0
        assert state["guide_state"]["status"] == "IDLE"

        fetched = gs.get("sess_test")
        assert fetched["session_id"] == "sess_test"
    finally:
        os.unlink(db)


def test_update_and_get():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_test")
        gs.update("sess_test", {"current_turn_id": 3})
        assert gs.get("sess_test")["current_turn_id"] == 3
    finally:
        os.unlink(db)


def test_update_nested_dotted_key():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_test")
        gs.update("sess_test", {"guide_state.status": "GUIDING"})
        assert gs.get("sess_test")["guide_state"]["status"] == "GUIDING"
    finally:
        os.unlink(db)


def test_update_deep_nested():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_test")
        gs.update("sess_test", {
            "need_history_response": True,
            "referenced_turn_id": 2,
            "guide_state.round": 1,
        })
        state = gs.get("sess_test")
        assert state["need_history_response"] is True
        assert state["referenced_turn_id"] == 2
        assert state["guide_state"]["round"] == 1
    finally:
        os.unlink(db)


def test_get_auto_create():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        # Call get() without calling create() first -- should auto-create
        state = gs.get("sess_auto")
        assert state["session_id"] == "sess_auto"
        assert state["current_turn_id"] == 0
        assert state["guide_state"]["status"] == "IDLE"
        assert state["user_id"] == "U1001"
    finally:
        os.unlink(db)


def test_delete_and_recreate():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_del")
        gs.update("sess_del", {"current_turn_id": 5})
        assert gs.get("sess_del")["current_turn_id"] == 5

        gs.delete("sess_del")
        # get() on a deleted session should auto-create a fresh one
        state = gs.get("sess_del")
        assert state["session_id"] == "sess_del"
        assert state["current_turn_id"] == 0
        assert state["guide_state"]["status"] == "IDLE"
    finally:
        os.unlink(db)


def _set_created_at(db: str, session_id: str, dt: datetime):
    """直接改写某会话的 created_at（模拟历史数据 / 老化会话）。"""
    conn = sqlite3.connect(db)
    try:
        row = conn.execute(
            "SELECT state_json FROM global_state WHERE session_id = ?",
            (session_id,),
        ).fetchone()
        state = json.loads(row[0])
        state["created_at"] = dt.isoformat()
        conn.execute(
            "UPDATE global_state SET state_json = ? WHERE session_id = ?",
            (json.dumps(state, ensure_ascii=False), session_id),
        )
        conn.commit()
    finally:
        conn.close()


def test_cleanup_deletes_only_expired():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_old")
        gs.create("sess_fresh")
        _set_created_at(db, "sess_old", datetime.now(timezone.utc) - timedelta(hours=25))

        expired = gs.cleanup(max_age_hours=24)

        assert expired == ["sess_old"]
        conn = sqlite3.connect(db)
        try:
            assert conn.execute(
                "SELECT session_id FROM global_state WHERE session_id = 'sess_old'"
            ).fetchone() is None
            assert conn.execute(
                "SELECT session_id FROM global_state WHERE session_id = 'sess_fresh'"
            ).fetchone() is not None
        finally:
            conn.close()
    finally:
        os.unlink(db)


def test_cleanup_treats_unparseable_as_expired():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_bad_ts")
        # 把 created_at 改成无法解析的内容
        conn = sqlite3.connect(db)
        try:
            row = conn.execute(
                "SELECT state_json FROM global_state WHERE session_id = 'sess_bad_ts'"
            ).fetchone()
            state = json.loads(row[0])
            state["created_at"] = "not-a-timestamp"
            conn.execute(
                "UPDATE global_state SET state_json = ? WHERE session_id = 'sess_bad_ts'",
                (json.dumps(state, ensure_ascii=False),),
            )
            conn.commit()
        finally:
            conn.close()

        expired = gs.cleanup(max_age_hours=24)
        assert "sess_bad_ts" in expired
    finally:
        os.unlink(db)
