from utils.schemas import RewriteResult, IntentResult, ExecutionContext
from storage.global_state import GlobalState
from storage.memory_store import MemoryStore


class ContextBridge:
    def __init__(self, memory_store: MemoryStore, global_state: GlobalState):
        self.memory_store = memory_store
        self.global_state = global_state

    def build_context(
        self,
        rewrite_result: RewriteResult,
        raw_query: str,
        session_id: str,
        intent_result: IntentResult,
        user_id: str = "U1001",
    ) -> ExecutionContext:
        # 1. 读取拉取标志
        state = self.global_state.get(session_id, user_id)
        need_history = state.get("need_history_response", False)
        referenced_turn_id = state.get("referenced_turn_id")

        # 2. 按需拉取历史文本
        history_text = None
        if need_history and referenced_turn_id is not None:
            history_text = self.memory_store.get_response_text(
                session_id=session_id,
                turn_id=referenced_turn_id,
                user_id=user_id,
            )

        # 3. 重置标志
        self.global_state.update(session_id, {
            "need_history_response": False,
            "referenced_turn_id": None,
        }, user_id=user_id)

        # 4. 组装执行上下文
        return ExecutionContext(
            raw_query=raw_query,
            rewritten_query=rewrite_result.restructured_query,
            intent_code=intent_result.intent_code,
            intent_codes=intent_result.intent_codes or [],
            target_customers=rewrite_result.company_names,
            history_text=history_text,
        )
