"""Tests for MetricsStore CRUD and summary queries."""

import tempfile
import os
import pytest
from datetime import datetime, timezone
from metrics.metrics_store import MetricsStore


def _new_store():
    db = tempfile.mktemp(suffix=".db")
    return MetricsStore(db), db


def test_record_and_summary():
    store, path = _new_store()
    try:
        store.record("sess_1", 1, response_time_ms=150.0, total_tokens=500,
                     interaction_state="NORMAL", intent_code="customer_insight.deposit")
        store.record("sess_1", 2, response_time_ms=200.0, total_tokens=600,
                     interaction_state="NORMAL", intent_code="customer_insight.loan")
        store.record("sess_1", 3, response_time_ms=300.0, total_tokens=700,
                     interaction_state="AWAITING_GUIDANCE", intent_code="unclear",
                     is_guidance=1)
        summary = store.get_session_summary("sess_1")
        assert summary["total_turns"] == 3
        assert summary["avg_response_time_ms"] == pytest.approx(216.67, rel=0.1)
        assert summary["avg_tokens"] == 600
        assert summary["guidance_count"] == 1
        assert summary["guidance_resolved_count"] == 0
        assert summary["exhausted_count"] == 0
    finally:
        os.unlink(path)


def test_mark_guidance_resolved():
    store, path = _new_store()
    try:
        store.record("sess_1", 1, is_guidance=1, interaction_state="AWAITING_GUIDANCE")
        store.record("sess_1", 2, interaction_state="NORMAL")
        store.mark_guidance_resolved("sess_1", 1)
        summary = store.get_session_summary("sess_1")
        assert summary["guidance_resolved_count"] == 1
    finally:
        os.unlink(path)


def test_session_isolation():
    store, path = _new_store()
    try:
        store.record("sess_a", 1, response_time_ms=100.0)
        store.record("sess_b", 1, response_time_ms=200.0)
        summary_a = store.get_session_summary("sess_a")
        summary_b = store.get_session_summary("sess_b")
        assert summary_a["total_turns"] == 1
        assert summary_b["total_turns"] == 1
        assert summary_a["avg_response_time_ms"] == 100.0
        assert summary_b["avg_response_time_ms"] == 200.0
    finally:
        os.unlink(path)


def test_cumulative_tokens():
    store, path = _new_store()
    try:
        store.record("sess_1", 1, total_tokens=100)
        store.record("sess_1", 2, total_tokens=200)
        store.record("sess_1", 3, total_tokens=300)
        cum = store.get_session_cumulative_tokens("sess_1")
        assert len(cum) == 3
        assert cum[-1]["cumulative_tokens"] == 600
    finally:
        os.unlink(path)


def test_intent_distribution():
    store, path = _new_store()
    try:
        store.record("sess_1", 1, intent_code="deposit")
        store.record("sess_1", 2, intent_code="loan")
        store.record("sess_1", 3, intent_code="deposit")
        dist = store.get_session_intent_distribution("sess_1")
        assert len(dist) == 2
        assert dist[0]["intent_code"] == "deposit"
        assert dist[0]["count"] == 2
    finally:
        os.unlink(path)


def test_cleanup():
    store, path = _new_store()
    try:
        store.record("sess_1", 1, total_tokens=100)
        store.record("sess_1", 2, total_tokens=200)
        store.cleanup(max_age_days=365, max_rows=1)
        recent = store.get_session_recent("sess_1")
        assert len(recent) == 1
        assert recent[0]["turn_id"] == 2
    finally:
        os.unlink(path)


def test_empty_session():
    store, path = _new_store()
    try:
        summary = store.get_session_summary("nonexistent")
        assert summary["total_turns"] == 0
        assert store.get_session_recent("nonexistent") == []
        assert store.get_session_cumulative_tokens("nonexistent") == []
        assert store.get_session_intent_distribution("nonexistent") == []
    finally:
        os.unlink(path)