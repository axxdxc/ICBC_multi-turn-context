import pytest
from pipeline.rewriter import Rewriter


# 用空 history 的 global_state 做首轮测试
def _empty_state():
    return {
        "session_id": "sess_test",
        "recent_turns": [],
        "guide_state": {"status": "IDLE", "round": 0, "history": [], "supplements": []},
    }


def test_rewriter_first_turn():
    """首轮提问：直接提取实体，不需要历史"""
    rewriter = Rewriter()
    state = _empty_state()
    result = rewriter.rewrite("查一下华为的基本信息", state)
    assert "华为" in result.restructured_query or "华为" in result.company_names
    assert result.need_history_response is False


def test_rewriter_omit_subject():
    """S1 省略主语：从 recent_turns 补全客户名"""
    rewriter = Rewriter()
    state = _empty_state()
    state["recent_turns"] = [{
        "turn_id": 1,
        "raw_query": "华为存款多少",
        "rewritten_query": "查询华为的存款情况",
        "key_entity": "华为",
    }]
    result = rewriter.rewrite("贷款呢？", state)
    assert "华为" in result.restructured_query.lower() or "华为" in result.company_names


def test_rewriter_chat():
    """闲聊：直接保留原始 query"""
    rewriter = Rewriter()
    state = _empty_state()
    result = rewriter.rewrite("今天天气怎么样", state)
    # 非业务提问，need_history 应为 false
    assert result.need_history_response is False
