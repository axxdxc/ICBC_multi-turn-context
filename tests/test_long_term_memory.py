# -*- coding: utf-8 -*-
"""LongTermMemory 存储 + 计数口径测试。"""

import os
import tempfile
from storage.long_term_memory import LongTermMemory


def _db():
    return tempfile.mktemp(suffix=".db")


def test_seed_and_profile():
    db = _db()
    m = LongTermMemory(db)
    try:
        prof = m.seed_default("U1001")
        assert prof["frequent_customers"][0]["customer_id"] == "C007"
        assert prof["frequent_customers"][0]["count"] == 8
    finally:
        os.unlink(db)


def test_single_customer_multi_intent_counts_customer_once():
    db = _db()
    m = LongTermMemory(db)
    m.seed_default("U1001")
    try:
        m.touch("U1001", ["C001"], ["customer_insight.deposit", "customer_insight.loan"])
        prof = m.get_profile("U1001")
        c = next(x for x in prof["frequent_customers"] if x["customer_id"] == "C001")
        assert c["count"] == 1                              # 只 +1
        dims = {d["intent_code"]: d["count"] for d in prof["frequent_dimensions"]}
        assert dims["customer_insight.deposit"] == 7        # 6 预置 + 1
        assert dims["customer_insight.loan"] == 1
    finally:
        os.unlink(db)


def test_compare_multiple_customers_each_once():
    db = _db()
    m = LongTermMemory(db)
    m.seed_default("U1001")
    try:
        m.touch("U1001", ["C001", "C005"], ["customer_insight.deposit"])
        prof = m.get_profile("U1001")
        counts = {x["customer_id"]: x["count"] for x in prof["frequent_customers"]}
        assert counts["C001"] == 1 and counts["C005"] == 1
    finally:
        os.unlink(db)


def test_touch_maintains_name_and_last_used_at():
    """调整 10：新客户写入 customer_name（实体名）；每次 touch 更新 last_used_at。"""
    db = _db()
    m = LongTermMemory(db)
    m.seed_default("U1001")
    try:
        m.touch("U1001", ["C002"], ["customer_insight.loan"])   # C002 预置无 → 新写入
        prof = m.get_profile("U1001")
        c = next(x for x in prof["frequent_customers"] if x["customer_id"] == "C002")
        assert c["customer_name"] == "比亚迪股份有限公司"      # 来自 ENTITIES，不是 "C002"
        assert isinstance(c["last_used_at"], str) and c["last_used_at"]
        # 已有客户 touch：count +1 且 last_used_at 更新为本次时间戳
        before = next(x for x in prof["frequent_customers"] if x["customer_id"] == "C007")["last_used_at"]
        m.touch("U1001", ["C007"], ["customer_insight.deposit"])
        prof2 = m.get_profile("U1001")
        c7 = next(x for x in prof2["frequent_customers"] if x["customer_id"] == "C007")
        assert c7["count"] == 9
        assert c7["last_used_at"] >= before
        dim = next(x for x in prof2["frequent_dimensions"] if x["intent_code"] == "customer_insight.deposit")
        assert isinstance(dim["last_used_at"], str) and dim["last_used_at"]
    finally:
        os.unlink(db)


def test_rank_candidates_intersects_allowed():
    db = _db()
    m = LongTermMemory(db)
    m.seed_default("U1001")
    try:
        m.touch("U1001", ["C007"], ["customer_insight.deposit"])   # 珠海格力 +1
        ranked = m.rank_candidates("U1001", ["C007", "C008"])
        assert ranked[0] == "C007"                     # 常看珠海排前
        assert m.rank_candidates("U1002", ["C007", "C008"]) == []  # 全越权 → 空
    finally:
        os.unlink(db)