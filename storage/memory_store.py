import json
import sqlite3
from datetime import datetime, timezone
from config import DB_PATH


class MemoryStore:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_table()

    def _init_table(self):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memory_store (
                    user_id TEXT NOT NULL,
                    session_id TEXT NOT NULL,
                    turn_id INTEGER NOT NULL,
                    state_json TEXT NOT NULL,
                    PRIMARY KEY (user_id, session_id, turn_id)
                )
            """)
            conn.commit()
        finally:
            conn.close()

    def _get_conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def save(self, session_id: str, turn_id: int, record: dict, user_id: str = "U1001") -> None:
        now = datetime.now(timezone.utc).isoformat()
        if "timestamp" not in record:
            record["timestamp"] = now
        record["session_id"] = session_id
        record["turn_id"] = turn_id
        record["user_id"] = user_id
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO memory_store (user_id, session_id, turn_id, state_json) VALUES (?, ?, ?, ?)",
                (user_id, session_id, turn_id, json.dumps(record, ensure_ascii=False)),
            )
            conn.commit()
        finally:
            conn.close()

    def get_full_record(self, session_id: str, turn_id: int, user_id: str = "U1001") -> dict | None:
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT state_json FROM memory_store WHERE user_id = ? AND session_id = ? AND turn_id = ?",
                (user_id, session_id, turn_id),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["state_json"])
        finally:
            conn.close()

    def get_response_text(self, session_id: str, turn_id: int, user_id: str = "U1001") -> str | None:
        record = self.get_full_record(session_id, turn_id, user_id)
        if record is None:
            return None
        return record.get("response_content", {}).get("model_response_text", None)

    def cleanup_orphans(self) -> None:
        """删除已无 global_state 记录的残留记忆（孤儿行）。"""
        conn = self._get_conn()
        try:
            conn.execute(
                "DELETE FROM memory_store WHERE (user_id, session_id) NOT IN "
                "(SELECT user_id, session_id FROM global_state)"
            )
            conn.commit()
        finally:
            conn.close()
