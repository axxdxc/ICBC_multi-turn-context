import json
import sqlite3
from datetime import datetime, timezone
from config import DB_PATH


def _default_state(session_id: str, user_id: str = "U1001") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "session_id": session_id,
        "created_at": now,
        "current_turn_id": 0,
        "user_id": user_id,
        "region_code": "021",
        "branch_id": "B001",
        "anchor_customer": None,
        "need_history_response": False,
        "referenced_turn_id": None,
        "last_turn": {},
        "recent_turns": [],
        "guide_state": {
            "status": "IDLE",
            "round": 0,
            "history": [],
            "supplements": [],
        },
        "answered_intents": [],
    }


class GlobalState:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_table()

    def _init_table(self):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS global_state (
                    session_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL
                )
            """)
            conn.commit()
        finally:
            conn.close()

    def _get_conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def create(self, session_id: str, user_id: str = "U1001") -> dict:
        state = _default_state(session_id, user_id)
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO global_state (session_id, state_json) VALUES (?, ?)",
                (session_id, json.dumps(state, ensure_ascii=False)),
            )
            conn.commit()
        finally:
            conn.close()
        return state

    def get(self, session_id: str) -> dict:
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT state_json FROM global_state WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                conn.close()
                return self.create(session_id)
            return json.loads(row["state_json"])
        finally:
            conn.close()

    def update(self, session_id: str, updates: dict) -> None:
        current = self.get(session_id)

        def deep_merge(base, overrides):
            for key, value in overrides.items():
                if "." in key:
                    parts = key.split(".")
                    target = base
                    for p in parts[:-1]:
                        target = target.setdefault(p, {})
                    target[parts[-1]] = value
                else:
                    if isinstance(value, dict) and isinstance(base.get(key), dict):
                        base[key] = {**base[key], **value}
                    else:
                        base[key] = value

        deep_merge(current, updates)
        conn = self._get_conn()
        try:
            conn.execute(
                "UPDATE global_state SET state_json = ? WHERE session_id = ?",
                (json.dumps(current, ensure_ascii=False), session_id),
            )
            conn.commit()
        finally:
            conn.close()

    def delete(self, session_id: str) -> None:
        conn = self._get_conn()
        try:
            conn.execute("DELETE FROM global_state WHERE session_id = ?", (session_id,))
            conn.commit()
        finally:
            conn.close()
