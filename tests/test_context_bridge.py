import tempfile
import os
from pipeline.context_bridge import ContextBridge
from storage.global_state import GlobalState
from storage.memory_store import MemoryStore
from utils.schemas import RewriteResult, IntentResult


def test_bridge_no_history_needed():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        ms = MemoryStore(db)
        gs.create("sess_x")

        bridge = ContextBridge(ms, gs)
        ctx = bridge.build_context(
            rewrite_result=RewriteResult(
                restructured_query="查询华为的存款",
                company_names=["华为"],
                need_history_response=False,
                referenced_turn_id=None,
            ),
            raw_query="存款多少",
            session_id="sess_x",
            intent_result=IntentResult(intent_code="customer_insight.deposit", confidence=0.9),
        )
        assert ctx.history_text is None
        assert ctx.intent_code == "customer_insight.deposit"
    finally:
        os.unlink(db)


def test_bridge_with_history():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        ms = MemoryStore(db)
        gs.create("sess_x")
        ms.save("sess_x", 1, {
            "query_info": {"raw_query": "华为合作情况", "rewritten_query": "查询华为的合作情况", "intent_code": "customer_insight.cooperation"},
            "response_content": {"model_response_text": "华为合作产品包括：流动资金贷款、票据贴现..."},
        })
        gs.update("sess_x", {"need_history_response": True, "referenced_turn_id": 1})

        bridge = ContextBridge(ms, gs)
        ctx = bridge.build_context(
            rewrite_result=RewriteResult(
                restructured_query="查询华为的信用评级",
                company_names=["华为"],
                need_history_response=True,
                referenced_turn_id=1,
            ),
            raw_query="这个客户的信用评级怎么样",
            session_id="sess_x",
            intent_result=IntentResult(intent_code="customer_insight.risk", confidence=0.85),
        )
        assert ctx.history_text == "华为合作产品包括：流动资金贷款、票据贴现..."
        # 验证标志已重置
        state_after = gs.get("sess_x")
        assert state_after["need_history_response"] is False
        assert state_after["referenced_turn_id"] is None
    finally:
        os.unlink(db)
