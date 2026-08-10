from config import SESSION_TTL_HOURS
from utils.schemas import (
    RewriteResult, IntentResult, ExecutionContext, InsightResult, PipelineResponse,
)
from utils.llm_client import LLMClient
from storage.global_state import GlobalState
from storage.memory_store import MemoryStore
from pipeline.rewriter import Rewriter
from pipeline.intent_recognizer import IntentRecognizer
from pipeline.guide_agent import GuideAgent
from pipeline.context_bridge import ContextBridge
from pipeline.customer_insight import CustomerInsight


CHAT_FALLBACK = "很抱歉无法回答您，请您询问和业务相关的问题。"
GUIDE_EXHAUSTED = "抱歉，我仍无法确定您的需求，请尝试完整描述您想查询的客户和业务内容。"


class Pipeline:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path
        self.llm = LLMClient()
        self.global_state = GlobalState(db_path) if db_path else GlobalState()
        self.memory_store = MemoryStore(db_path) if db_path else MemoryStore()
        self.rewriter = Rewriter(self.llm)
        self.intent_recognizer = IntentRecognizer(self.llm)
        self.guide_agent = GuideAgent(self.llm)
        self.context_bridge = ContextBridge(self.memory_store, self.global_state)
        self.customer_insight = CustomerInsight(self.llm)

    def cleanup_expired_sessions(self, max_age_hours: int = SESSION_TTL_HOURS) -> None:
        """惰性清理过期会话及其残留记忆。"""
        self.global_state.cleanup(max_age_hours)
        self.memory_store.cleanup_orphans()

    def process(self, session_id: str, raw_query: str) -> PipelineResponse:
        # ① 惰性清理过期会话（创建超过 24h）
        self.cleanup_expired_sessions()

        # ② 读全局状态
        state = self.global_state.get(session_id)

        # ② Rewriter
        rewrite_result = self.rewriter.rewrite(raw_query, state)

        # ②.5 写拉取标志
        self.global_state.update(session_id, {
            "need_history_response": rewrite_result.need_history_response,
            "referenced_turn_id": rewrite_result.referenced_turn_id,
        })

        # ③ IntentRecognizer
        intent_result = self.intent_recognizer.recognize(
            rewrite_result.restructured_query
        )

        # ── 闲聊 ──
        if intent_result.intent_code == "chat":
            return self._handle_chat(session_id, raw_query, rewrite_result)

        # ── 引导 ──
        if intent_result.intent_code == "unclear" or intent_result.confidence < 0.6:
            return self._handle_guidance(session_id, raw_query, rewrite_result)

        # ── 正常业务 ──
        # ⑧ ContextBridge
        exec_ctx = self.context_bridge.build_context(
            rewrite_result=rewrite_result,
            raw_query=raw_query,
            session_id=session_id,
            intent_result=intent_result,
        )

        # ⑨ CustomerInsight
        insight_result = self.customer_insight.execute(exec_ctx)

        # ⑩ 写回
        self._writeback(session_id, raw_query, rewrite_result, intent_result, insight_result)

        return PipelineResponse(
            answer_text=insight_result.answer_text,
            action_menu=insight_result.action_menu,
            recommend_questions=self._recommend(intent_result.intent_code, state),
            debug_info=self._build_debug(state, rewrite_result, intent_result, exec_ctx),
        )

    def _handle_chat(self, session_id: str, raw_query: str,
                     rewrite_result: RewriteResult) -> PipelineResponse:
        state = self.global_state.get(session_id)
        new_turn_id = state["current_turn_id"] + 1

        self.memory_store.save(session_id, new_turn_id, {
            "query_info": {
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent_code": "chat",
            },
            "response_content": {"model_response_text": CHAT_FALLBACK},
        })

        self._writeback_chat(session_id, raw_query, rewrite_result, new_turn_id)

        return PipelineResponse(
            answer_text=CHAT_FALLBACK,
            debug_info={
                "session_id": state.get("session_id"),
                "turn_id": new_turn_id,
                "rewritten_query": rewrite_result.restructured_query,
                "company_names": rewrite_result.company_names,
                "intent_code": "chat",
                "confidence": 0.95,
                "need_history_response": False,
                "referenced_turn_id": None,
                "history_text": None,
                "guide_state": state.get("guide_state"),
            },
        )

    def _handle_guidance(self, session_id: str, raw_query: str,
                         rewrite_result: RewriteResult) -> PipelineResponse:
        state = self.global_state.get(session_id)
        guide_state = state.get("guide_state", {})
        current_round = guide_state.get("round", 0)

        # 超限检查
        if current_round >= 2:
            new_turn_id = state["current_turn_id"] + 1
            self.global_state.update(session_id, {
                "current_turn_id": new_turn_id,
                "guide_state.status": "EXHAUSTED",
            })
            self.memory_store.save(session_id, new_turn_id, {
                "query_info": {
                    "raw_query": raw_query,
                    "rewritten_query": rewrite_result.restructured_query,
                    "intent_code": "unclear",
                },
                "response_content": {"model_response_text": GUIDE_EXHAUSTED},
            })
            return PipelineResponse(
                answer_text=GUIDE_EXHAUSTED,
                debug_info={
                    "session_id": state.get("session_id"),
                    "turn_id": new_turn_id,
                    "rewritten_query": rewrite_result.restructured_query,
                    "company_names": rewrite_result.company_names,
                    "intent_code": "unclear",
                    "confidence": 0.0,
                    "need_history_response": False,
                    "referenced_turn_id": None,
                    "history_text": None,
                    "guide_state": {"status": "EXHAUSTED", "round": current_round},
                },
            )

        # 生成澄清问题（GuideAgent 纯函数）
        guide_question = self.guide_agent.guide(
            rewritten_query=rewrite_result.restructured_query,
            guide_state=guide_state,
        )

        new_round = current_round + 1
        new_turn_id = state["current_turn_id"] + 1

        # ① 先写 MemoryStore
        self.memory_store.save(session_id, new_turn_id, {
            "query_info": {
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent_code": "unclear",
            },
            "response_content": {"model_response_text": guide_question},
        })

        # ② 再更新 GlobalState
        new_supplements = list(guide_state.get("supplements", []))
        for name in rewrite_result.company_names:
            if name not in new_supplements:
                new_supplements.append(name)

        self.global_state.update(session_id, {
            "current_turn_id": new_turn_id,
            "guide_state.status": "GUIDING",
            "guide_state.round": new_round,
            "guide_state.history": guide_state.get("history", []) + [{
                "round": new_round,
                "agent_question": guide_question,
                "user_supplement": rewrite_result.restructured_query,
            }],
            "guide_state.supplements": new_supplements,
        })

        # ③ 返回澄清问题给用户
        return PipelineResponse(
            answer_text=guide_question,
            debug_info={
                "session_id": state.get("session_id"),
                "turn_id": new_turn_id,
                "rewritten_query": rewrite_result.restructured_query,
                "company_names": rewrite_result.company_names,
                "intent_code": "unclear",
                "confidence": 0.0,
                "need_history_response": False,
                "referenced_turn_id": None,
                "history_text": None,
                "guide_state": {
                    "status": "GUIDING",
                    "round": new_round,
                    "history": guide_state.get("history", []),
                    "supplements": new_supplements,
                },
            },
        )

    def _writeback(self, session_id: str, raw_query: str,
                   rewrite_result: RewriteResult, intent_result: IntentResult,
                   insight_result: InsightResult) -> None:
        state = self.global_state.get(session_id)
        new_turn_id = state["current_turn_id"] + 1

        # MemoryStore
        self.memory_store.save(session_id, new_turn_id, {
            "query_info": {
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent_code": intent_result.intent_code,
            },
            "response_content": {
                "model_response_text": insight_result.answer_text,
                "action_menu": insight_result.action_menu,
            },
            "raw_api_payloads": insight_result.raw_api_payloads,
            "metadata": {"model_version": self.llm.model},
        })

        # GlobalState
        recent = state.get("recent_turns", [])[-4:]
        recent.append({
            "turn_id": new_turn_id,
            "raw_query": raw_query,
            "rewritten_query": rewrite_result.restructured_query,
            "intent": intent_result.intent_code,
            "key_entity": rewrite_result.company_names[0] if rewrite_result.company_names else None,
        })

        answered = list(state.get("answered_intents", []))
        if intent_result.intent_code not in answered:
            answered.append(intent_result.intent_code)

        anchor = None
        if rewrite_result.company_names:
            anchor = {
                "customer_name": rewrite_result.company_names[0],
                "confirmed_at_turn": new_turn_id,
            }

        self.global_state.update(session_id, {
            "current_turn_id": new_turn_id,
            "anchor_customer": anchor,
            "last_turn": {
                "turn_id": new_turn_id,
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent": intent_result.intent_code,
                "customers": rewrite_result.company_names,
            },
            "recent_turns": recent,
            "answered_intents": answered,
        })
        self._reset_guide_state(session_id)

    def _writeback_chat(self, session_id: str, raw_query: str,
                        rewrite_result: RewriteResult, new_turn_id: int) -> None:
        state = self.global_state.get(session_id)
        recent = state.get("recent_turns", [])[-4:]
        recent.append({
            "turn_id": new_turn_id,
            "raw_query": raw_query,
            "rewritten_query": rewrite_result.restructured_query,
            "intent": "chat",
            "key_entity": None,
        })
        self.global_state.update(session_id, {
            "current_turn_id": new_turn_id,
            "last_turn": {
                "turn_id": new_turn_id,
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent": "chat",
            },
            "recent_turns": recent,
        })

    def _reset_guide_state(self, session_id: str) -> None:
        self.global_state.update(session_id, {
            "guide_state.status": "IDLE",
            "guide_state.round": 0,
            "guide_state.history": [],
            "guide_state.supplements": [],
        })

    def _recommend(self, intent_code: str, state: dict) -> list[str]:
        answered = set(state.get("answered_intents", []))
        candidates = [
            ("customer_insight.risk", "查看该客户的风险预警情况"),
            ("customer_insight.loan", "查看该客户的贷款情况"),
            ("customer_insight.credit", "查看该客户的授信额度"),
            ("customer_insight.cooperation", "查看该客户的合作产品明细"),
            ("customer_insight.deposit", "查看该客户的存款详情"),
            ("customer_insight.basic_info", "查看该客户的基本信息"),
        ]
        result = []
        for code, label in candidates:
            if code != intent_code and code not in answered and len(result) < 3:
                result.append(label)
        return result

    def _build_debug(self, state: dict, rewrite_result: RewriteResult,
                     intent_result: IntentResult, exec_ctx: ExecutionContext) -> dict:
        return {
            "session_id": state.get("session_id"),
            "turn_id": state.get("current_turn_id", 0) + 1,
            "rewritten_query": rewrite_result.restructured_query,
            "company_names": rewrite_result.company_names,
            "need_history_response": rewrite_result.need_history_response,
            "referenced_turn_id": rewrite_result.referenced_turn_id,
            "intent_code": intent_result.intent_code,
            "confidence": intent_result.confidence,
            "history_text": exec_ctx.history_text,
            "guide_state": state.get("guide_state"),
        }
