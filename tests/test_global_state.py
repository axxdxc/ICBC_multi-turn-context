import tempfile
import os
from storage.global_state import GlobalState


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
