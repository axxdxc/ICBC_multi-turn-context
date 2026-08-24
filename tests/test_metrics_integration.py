"""Tests that metrics are recorded through the Pipeline."""

import tempfile
import os
from pipeline.orchestrator import Pipeline
from metrics.metrics_store import MetricsStore


def test_pipeline_records_metrics():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    try:
        sess = "sess_m1"
        resp = p.process(sess, "查一下华为的基本信息")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["total_turns"] == 1
        assert summary["avg_response_time_ms"] is not None
        assert summary["avg_response_time_ms"] > 0
    finally:
        os.unlink(db)


def test_pipeline_records_metrics_multiple_turns():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    try:
        sess = "sess_m2"
        p.process(sess, "华为的存款情况")
        p.process(sess, "贷款呢？")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["total_turns"] == 2
    finally:
        os.unlink(db)


def test_pipeline_records_chat_metrics():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    try:
        sess = "sess_m3"
        p.process(sess, "今天天气怎么样")
        store = MetricsStore(db)
        summary = store.get_session_summary(sess)
        assert summary["total_turns"] == 1
    finally:
        os.unlink(db)