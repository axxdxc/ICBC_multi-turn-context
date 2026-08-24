"""指标采集持久化层：每轮对话记录一条指标，按 session 查询汇总。"""

import json
import sqlite3
from datetime import datetime, timezone, timedelta
from config import DB_PATH


class MetricsStore:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_table()

    def _init_table(self):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS metrics_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    session_id TEXT NOT NULL,
                    turn_id INTEGER NOT NULL,
                    response_time_ms REAL,
                    total_tokens INTEGER,
                    prompt_tokens INTEGER,
                    completion_tokens INTEGER,
                    llm_call_count INTEGER,
                    interaction_state TEXT,
                    intent_code TEXT,
                    is_guidance INTEGER DEFAULT 0,
                    guidance_resolved INTEGER DEFAULT 0,
                    stage_rewriter_ms REAL,
                    stage_intent_ms REAL,
                    stage_insight_ms REAL,
                    stage_persist_ms REAL,
                    user_id TEXT,
                    created_at TEXT
                )
            """)
            conn.commit()
        finally:
            conn.close()

    def _get_conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def record(self, session_id: str, turn_id: int, **kwargs) -> None:
        """写入一条指标记录。"""
        now = datetime.now(timezone.utc).isoformat()
        defaults = {
            "response_time_ms": None, "total_tokens": 0, "prompt_tokens": 0,
            "completion_tokens": 0, "llm_call_count": 0,
            "interaction_state": None, "intent_code": None,
            "is_guidance": 0, "guidance_resolved": 0,
            "stage_rewriter_ms": None, "stage_intent_ms": None,
            "stage_insight_ms": None, "stage_persist_ms": None,
            "user_id": "U1001", "created_at": now,
        }
        defaults.update(kwargs)
        conn = self._get_conn()
        try:
            conn.execute(
                """INSERT INTO metrics_log
                   (session_id, turn_id, response_time_ms, total_tokens,
                    prompt_tokens, completion_tokens, llm_call_count,
                    interaction_state, intent_code, is_guidance,
                    guidance_resolved, stage_rewriter_ms, stage_intent_ms,
                    stage_insight_ms, stage_persist_ms, user_id, created_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (session_id, turn_id,
                 defaults["response_time_ms"], defaults["total_tokens"],
                 defaults["prompt_tokens"], defaults["completion_tokens"],
                 defaults["llm_call_count"],
                 defaults["interaction_state"], defaults["intent_code"],
                 defaults["is_guidance"],
                 defaults["guidance_resolved"],
                 defaults["stage_rewriter_ms"], defaults["stage_intent_ms"],
                 defaults["stage_insight_ms"], defaults["stage_persist_ms"],
                 defaults["user_id"], defaults["created_at"]))
            conn.commit()
        finally:
            conn.close()

    def mark_guidance_resolved(self, session_id: str, turn_id: int) -> None:
        """将上一引导轮的 guidance_resolved 标记为 1。"""
        conn = self._get_conn()
        try:
            conn.execute(
                "UPDATE metrics_log SET guidance_resolved = 1 "
                "WHERE session_id = ? AND turn_id = ?",
                (session_id, turn_id))
            conn.commit()
        finally:
            conn.close()

    def get_session_summary(self, session_id: str) -> dict:
        """返回当前会话的汇总统计。"""
        conn = self._get_conn()
        try:
            row = conn.execute("""
                SELECT
                    COUNT(*) as total_turns,
                    AVG(response_time_ms) as avg_response_time_ms,
                    AVG(total_tokens) as avg_tokens,
                    SUM(is_guidance) as guidance_count,
                    SUM(guidance_resolved) as guidance_resolved_count,
                    SUM(CASE WHEN interaction_state = 'EXHAUSTED' THEN 1 ELSE 0 END) as exhausted_count
                FROM metrics_log WHERE session_id = ?
            """, (session_id,)).fetchone()
            return dict(row) if row else {}
        finally:
            conn.close()

    def get_session_recent(self, session_id: str, limit: int = 20) -> list[dict]:
        """当前会话近 N 条记录。"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT * FROM metrics_log WHERE session_id = ? ORDER BY turn_id ASC",
                (session_id,)).fetchall()
            return [dict(r) for r in rows[-limit:]]
        finally:
            conn.close()

    def get_session_cumulative_tokens(self, session_id: str) -> list[dict]:
        """当前会话累积 token（累积对比图用）。"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT turn_id, total_tokens FROM metrics_log "
                "WHERE session_id = ? ORDER BY turn_id ASC",
                (session_id,)).fetchall()
            result = []
            cum = 0
            for r in rows:
                cum += r["total_tokens"] or 0
                result.append({"turn_id": r["turn_id"], "cumulative_tokens": cum})
            return result
        finally:
            conn.close()

    def get_session_intent_distribution(self, session_id: str) -> list[dict]:
        """当前会话意图分布（饼图用）。"""
        conn = self._get_conn()
        try:
            rows = conn.execute(
                "SELECT intent_code, COUNT(*) as count FROM metrics_log "
                "WHERE session_id = ? AND intent_code IS NOT NULL "
                "GROUP BY intent_code ORDER BY count DESC",
                (session_id,)).fetchall()
            return [dict(r) for r in rows]
        finally:
            conn.close()

    def get_session_stage_timing(self, session_id: str, limit: int = 20) -> list[dict]:
        """当前会话各阶段耗时（堆叠柱状图用）。"""
        return self.get_session_recent(session_id, limit)

    def cleanup(self, max_age_days: int = 7, max_rows: int = 10000) -> None:
        """删除超过 max_age_days 的记录，并限制总行数不超过 max_rows。"""
        conn = self._get_conn()
        try:
            cutoff = (datetime.now(timezone.utc) - timedelta(days=max_age_days)).isoformat()
            conn.execute("DELETE FROM metrics_log WHERE created_at < ?", (cutoff,))
            conn.execute("""
                DELETE FROM metrics_log WHERE id NOT IN (
                    SELECT id FROM metrics_log ORDER BY id DESC LIMIT ?
                )
            """, (max_rows,))
            conn.commit()
        finally:
            conn.close()