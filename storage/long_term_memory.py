# -*- coding: utf-8 -*-
"""LongTermMemory：用户长期画像（客户/维度使用频率 + 最后使用时间）。

计数口径：
- 单客户多意图 → customer 只 +1
- compare 多客户 → 各客户各 +1
- 每次 touch 更新 last_used_at（调整 10）
- 新客户写入 customer_name 从 ENTITIES 取实体名
"""

import json
import sqlite3
from datetime import datetime, timezone
from config import DB_PATH
from data.customer_registry import get_allowed_customer_ids, ENTITIES


class LongTermMemory:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_table()

    def _init_table(self):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS long_term_memory "
                         "(user_id TEXT PRIMARY KEY, profile_json TEXT NOT NULL)")
            conn.commit()
        finally:
            conn.close()

    def _get_conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def seed_default(self, user_id: str = "U1001") -> dict:
        profile = {
            "frequent_customers": [
                {"customer_id": "C007", "customer_name": "格力电器珠海", "count": 8,
                 "last_used_at": "2026-08-01T00:00:00+00:00"}],
            "frequent_dimensions": [
                {"intent_code": "customer_insight.deposit", "count": 6,
                 "last_used_at": "2026-08-01T00:00:00+00:00"},
                {"intent_code": "customer_insight.cooperation", "count": 5,
                 "last_used_at": "2026-08-01T00:00:00+00:00"}],
        }
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT OR IGNORE INTO long_term_memory (user_id, profile_json) VALUES (?, ?)",
                (user_id, json.dumps(profile, ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()
        return profile

    def get_profile(self, user_id: str) -> dict | None:
        conn = self._get_conn()
        try:
            row = conn.execute(
                "SELECT profile_json FROM long_term_memory WHERE user_id = ?",
                (user_id,)).fetchone()
            return json.loads(row["profile_json"]) if row else None
        finally:
            conn.close()

    def touch(self, user_id: str, customer_ids: list[str], intent_codes: list[str]) -> None:
        profile = self.get_profile(user_id) or {"frequent_customers": [], "frequent_dimensions": []}
        now = datetime.now(timezone.utc).isoformat()
        for cid in set(customer_ids):
            cust = next((c for c in profile["frequent_customers"] if c["customer_id"] == cid), None)
            if cust:
                cust["count"] += 1
                cust["last_used_at"] = now                 # 调整 10：touch 更新 last_used_at
            else:
                entity = ENTITIES.get(cid)
                profile["frequent_customers"].append({
                    "customer_id": cid,
                    "customer_name": entity.name if entity else cid,   # 真实实体名，不是 "C001"
                    "count": 1, "last_used_at": now,
                })
        for code in set(intent_codes):
            dim = next((d for d in profile["frequent_dimensions"] if d["intent_code"] == code), None)
            if dim:
                dim["count"] += 1
                dim["last_used_at"] = now                  # 调整 10：维度同样更新
            else:
                profile["frequent_dimensions"].append({"intent_code": code, "count": 1, "last_used_at": now})
        conn = self._get_conn()
        try:
            conn.execute(
                "INSERT OR REPLACE INTO long_term_memory (user_id, profile_json) VALUES (?, ?)",
                (user_id, json.dumps(profile, ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()

    def rank_candidates(self, user_id: str, entity_ids: list[str]) -> list[str]:
        """候选弱排序：按 frequent_customers.count 降序；与当前权限求交集防泄漏。"""
        allowed = get_allowed_customer_ids(user_id)
        profile = self.get_profile(user_id) or {}
        counts = {c["customer_id"]: c["count"] for c in profile.get("frequent_customers", [])}
        visible = [c for c in entity_ids if c in allowed]
        return sorted(visible, key=lambda c: counts.get(c, 0), reverse=True)