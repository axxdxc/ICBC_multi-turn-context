import time
from dataclasses import asdict
from config import DB_PATH, SESSION_TTL_HOURS, MAX_GUIDE_ROUNDS
from data.mock_data import CUSTOMER_TO_ID, COOP_ITEMS
from data.customer_registry import ENTITIES
from utils.schemas import (
    RewriteResult, IntentResult, ExecutionContext, InsightResult, PipelineResponse,
    InteractionState, CustomerSlot, ResolutionResult,
)
from utils.llm_client import LLMClient
from storage.global_state import GlobalState
from storage.memory_store import MemoryStore
from pipeline.rewriter import Rewriter
from pipeline.intent_recognizer import IntentRecognizer
from pipeline.guide_agent import GuideAgent
from pipeline.context_bridge import ContextBridge
from pipeline.customer_insight import CustomerInsight
from pipeline.customer_resolver import CustomerResolver
from pipeline.customer_selector import CustomerSelector
from storage.long_term_memory import LongTermMemory
from pipeline.scene_jump import SceneJump, LegacyActionMenuAdapter
from pipeline.slot_resolver import SlotResolver
from metrics.metrics_store import MetricsStore


CHAT_FALLBACK = "很抱歉无法回答您，请您询问和业务相关的问题。"
GUIDE_EXHAUSTED = "抱歉，我仍无法确定您的需求，请尝试完整描述您想查询的客户和业务内容。"

# 用户回答引导问题时表示"全量/所有"的常见说法（合作概览直连规则用）。
COOP_RANGE_WORDS = ("所有", "全部", "全都", "全量", "每一项", "各项")

# 合作维度引导的确定性问句（绕过 LLM：模型会在用户已点名客户时仍问"哪位客户"）。
COOP_NEED_CUSTOMER_QUESTION = "好的，您想查看合作情况，请提供客户名称方便我为您查询。"
COOP_SINGLE_VS_ALL_QUESTION = (
    "请问您具体想了解某一项合作的详细情况，还是所有合作的整体情况？"
    "可回复某项合作名称（如票据贴现、代发工资、流动资金贷款、企业网银、现金管理），"
    "或直接回复『所有』查看全部合作情况。"
)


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
        self.customer_resolver = CustomerResolver()
        self.customer_selector = CustomerSelector()
        self.long_term_memory = LongTermMemory(db_path or DB_PATH)
        self.scene_jump = SceneJump()
        self.slot_resolver = SlotResolver()
        self.metrics_store = MetricsStore(db_path or DB_PATH)

    def cleanup_expired_sessions(self, max_age_hours: int = SESSION_TTL_HOURS) -> None:
        """惰性清理过期会话及其残留记忆。"""
        self.global_state.cleanup(max_age_hours)
        self.memory_store.cleanup_orphans()

    def _record_metrics(self, session_id: str, turn_id: int,
                        interaction_state: str, intent_code: str,
                        user_id: str = "U1001",
                        response_time_ms: float | None = None,
                        total_tokens: int = 0,
                        prompt_tokens: int = 0,
                        completion_tokens: int = 0,
                        llm_call_count: int = 0,
                        is_guidance: int = 0,
                        stage_rewriter_ms: float | None = None,
                        stage_intent_ms: float | None = None,
                        stage_insight_ms: float | None = None,
                        stage_persist_ms: float | None = None) -> None:
        self.metrics_store.record(
            session_id=session_id,
            turn_id=turn_id,
            response_time_ms=response_time_ms,
            total_tokens=total_tokens,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            llm_call_count=llm_call_count,
            interaction_state=interaction_state,
            intent_code=intent_code,
            is_guidance=is_guidance,
            stage_rewriter_ms=stage_rewriter_ms,
            stage_intent_ms=stage_intent_ms,
            stage_insight_ms=stage_insight_ms,
            stage_persist_ms=stage_persist_ms,
            user_id=user_id,
        )

    def process(self, session_id: str, raw_query: str,
                user_id: str = "U1001", selection=None) -> PipelineResponse:
        t0 = time.perf_counter()
        timing = {}

        # ① 惰性清理过期会话（创建超过 24h）
        self.cleanup_expired_sessions()
        # also cleanup old metrics
        self.metrics_store.cleanup()

        # ② 读全局状态（按 user 隔离）
        state = self._load_context(user_id, session_id)
        # ②.1 读长期记忆画像（Layer 1：Memory Context Loading）
        lt_profile = self.long_term_memory.get_profile(user_id)

        early = self._pending_interaction(user_id, session_id, raw_query, selection)
        if early is not None:
            return early

        # ③ Rewriter + 写拉取标志 + ④ IntentRecognizer
        tr0 = time.perf_counter()
        rewrite_result, intent_result = self._nlu(raw_query, state, session_id, user_id,
                                                   timing=timing)
        timing["rewriter_ms"] = (time.perf_counter() - tr0) * 1000

        # ── 闲聊 ──
        if intent_result.intent_code == "chat":
            return self._handle_chat(session_id, raw_query, rewrite_result, user_id=user_id,
                                     _t0=t0, _timing=timing)

        # ── 客户解析（P2 前恒空）──
        resolution = self._customer_resolution(user_id, session_id, raw_query, rewrite_result)

        # ⑤.1 Slot Resolution（Layer 2：Memory-aware Resolution — LT 三层注入）
        slots, results = resolution
        slots, suggested_customer = self._slot_resolve(state, slots, lt_profile, user_id)
        resolution = (slots, results)

        routed, intent_result = self._route(
            user_id, session_id, raw_query, rewrite_result,
            intent_result, resolution, state,
            suggested_customer=suggested_customer,
            _t0=t0, _timing=timing)
        if routed is not None:
            return routed

        # 统一业务尾链：_execute → _persist → _post_process → 构造响应
        return self._complete_business_execution(
            user_id, session_id, raw_query, rewrite_result, intent_result, resolution, state,
            lt_profile=lt_profile, _t0=t0, _timing=timing)

    # ─────────────────────────── 阶段方法（行为不变） ───────────────────────────

    def _load_context(self, user_id: str, session_id: str) -> dict:
        """读全局状态（按 user 隔离）。"""
        return self.global_state.get(session_id, user_id)

    def _pending_interaction(self, user_id: str, session_id: str, raw_query: str,
                             selection) -> PipelineResponse | None:
        """待定选择门：有挂起的 pending_selection 时优先处理本轮输入。

        按钮直达（selection 携带已选 customer_id）或文本命中候选 → 恢复执行；
        输入含新业务维度词 / 换成另一个已解析客户 → 放弃点选走完整 Pipeline；
        其余模糊输入 → 保留 pending，重新追问候选。
        """
        state = self.global_state.get(session_id, user_id)
        pending = state.get("pending_selection")
        if pending is None:
            return None
        sel = self.customer_selector
        # 1) 按钮直达（selection 携带已选 customer_id）或文本命中候选
        target = selection if (selection and any(
            c["customer_id"] == selection for c in pending["candidates"])) else None
        if target is None:
            target = sel.parse_selection_answer(raw_query, pending["candidates"])
        if target:
            return self._resume_from_selection(user_id, session_id, pending, target)
        # 2) 新问题判定：输入含业务维度词 → 放弃点选，走完整 Pipeline
        if (self.intent_recognizer.has_specific_business_dimension(raw_query, [])
                or self.intent_recognizer.detect_multi_intents(raw_query)):
            self.global_state.update(session_id, {"pending_selection": None}, user_id=user_id)
            return None
        # 3) 换成查询另一个已解析客户（如"换比亚迪看看"）→ 放弃点选
        #    （调整 3：用 mention 级整句解析，避免整句无命中被误判为已解析客户）
        res = self.customer_resolver.resolve_query_text(raw_query, user_id)
        if res and res[0].status == "RESOLVED":
            self.global_state.update(session_id, {"pending_selection": None}, user_id=user_id)
            return None
        # 4) 模糊 → 保留 pending，追问
        return PipelineResponse(
            interaction_state=InteractionState.AWAITING_CUSTOMER_SELECTION,
            answer_text="请选择上面的候选客户，或直接输入新的查询问题。",
            selection=sel.open_selection(pending["target_slot_id"], pending["candidates"],
                                         pending["original_query"], pending["rewritten_query"],
                                         pending["intent_code"], pending["intent_codes"]),
            debug_info={"intent_code": "selection"},
        )

    def _open_selection(self, user_id: str, session_id: str, raw_query: str,
                        rewrite_result: RewriteResult, results,
                        intent_result: IntentResult) -> PipelineResponse:
        """打开点选（AWAITING_CUSTOMER_SELECTION）：目标 AMBIGUOUS 槽位展示候选，
        并存 pending_selection（含已 RESOLVED 槽位快照，顺序消歧防重解析丢失）。"""
        target = next(r for r in results if r.status == "AMBIGUOUS")
        sel = self.customer_selector
        candidates = sel.rank_candidates(target.candidates, user_id, self.long_term_memory)
        prompt = sel.open_selection(target.slot_id, candidates, raw_query,
                                    rewrite_result.restructured_query,
                                    intent_result.intent_code,
                                    intent_result.intent_codes or [intent_result.intent_code])
        names = [n for n in rewrite_result.company_names if n and n in raw_query]
        # 调整 2：把当前已 RESOLVED 的槽位快照存入 pending，顺序消歧时防重解析丢失
        state = self.global_state.get(session_id, user_id)
        resolved_slots = [
            {"slot_id": s.get("slot_id"), "customer_id": s.get("customer_id"),
             "customer_name": s.get("customer_name")}
            for s in (state.get("customer_slots") or [])
            if s.get("status") == "RESOLVED" and s.get("customer_id")
        ]
        pending = sel.build_pending(target.slot_id, candidates, raw_query,
                                    rewrite_result.restructured_query,
                                    intent_result.intent_code,
                                    intent_result.intent_codes or [intent_result.intent_code],
                                    customer_names=names or [raw_query],
                                    resolved_slots=resolved_slots)
        # global_state 是 JSON 落库，pending 需转成 dict 再存
        self.global_state.update(session_id, {"pending_selection": asdict(pending)}, user_id=user_id)
        return PipelineResponse(
            interaction_state=InteractionState.AWAITING_CUSTOMER_SELECTION,
            answer_text=prompt.message,
            selection=prompt,
            debug_info={"intent_code": intent_result.intent_code,
                        "turn_id": state["current_turn_id"],
                        "customer_slots": state.get("customer_slots")},
        )

    def _resume_from_selection(self, user_id: str, session_id: str, pending: dict,
                               target_cid: str) -> PipelineResponse:
        """恢复执行（不走 Rewriter/IntentRecognizer）：确定性重解析补齐槽位 →
        合并已确认槽位快照并强制目标槽位为已选实体 → 仍有 AMBIGUOUS 则顺序消歧
        继续点选 → 全部 RESOLVED 才经 _complete_business_execution 执行（调整 1/2）。"""
        state = self.global_state.get(session_id, user_id)
        lt_profile = self.long_term_memory.get_profile(user_id)
        sel = self.customer_selector
        # ① 确定性重解析 pending.customer_names 补齐槽位（不过 rewriter/intent）
        results = self.customer_resolver.resolve(pending["customer_names"], user_id)
        # ② 合并已确认槽位（调整 2）：先应用 resolved_slots 快照，再强制本轮目标槽位
        resolved_map = {s["slot_id"]: s for s in pending.get("resolved_slots", [])}
        for r in results:
            if r.slot_id in resolved_map:
                prev = resolved_map[r.slot_id]
                r.status, r.customer_id, r.customer_name = "RESOLVED", prev["customer_id"], prev["customer_name"]
            if r.slot_id == pending["target_slot_id"]:
                r.status, r.customer_id, r.customer_name = "RESOLVED", target_cid, ENTITIES[target_cid].name
        slots = [CustomerSlot(slot_id=r.slot_id, status=r.status, customer_id=r.customer_id,
                              customer_name=r.customer_name, source="selection") for r in results]
        # ③ 检查下一个 AMBIGUOUS slot → 有则继续点选（顺序消歧）
        next_r = next((r for r in results if r.status == "AMBIGUOUS"), None)
        if next_r:
            next_prompt = sel.open_selection(next_r.slot_id, next_r.candidates,
                                             pending["original_query"], pending["rewritten_query"],
                                             pending["intent_code"], pending["intent_codes"])
            pending["target_slot_id"] = next_r.slot_id
            pending["candidates"] = next_r.candidates
            pending["resolved_slots"] = [
                {"slot_id": s.slot_id, "customer_id": s.customer_id, "customer_name": s.customer_name}
                for s in slots if s.status == "RESOLVED" and s.customer_id
            ]
            # global_state 是 JSON 落库，slots 需转 dict（与 _customer_resolution 存储格式一致）
            slots_dicts = [
                {"slot_id": s.slot_id, "status": s.status, "customer_id": s.customer_id,
                 "customer_name": s.customer_name, "source": s.source}
                for s in slots
            ]
            self.global_state.update(session_id, {"pending_selection": pending,
                                                  "customer_slots": slots_dicts},
                                     user_id=user_id)
            return PipelineResponse(
                interaction_state=InteractionState.AWAITING_CUSTOMER_SELECTION,
                answer_text=next_prompt.message,
                selection=next_prompt,
                debug_info={"intent_code": pending["intent_code"],
                            "turn_id": state["current_turn_id"]},
            )
        # ④ 全部 RESOLVED → 走统一业务尾链（调整 1：_execute → _persist → _post_process）
        slots_dicts = [
            {"slot_id": s.slot_id, "status": s.status, "customer_id": s.customer_id,
             "customer_name": s.customer_name, "source": s.source}
            for s in slots
        ]
        self.global_state.update(session_id, {"pending_selection": None, "customer_slots": slots_dicts},
                                 user_id=user_id)
        intent_result = IntentResult(pending["intent_code"], 0.9, pending["intent_codes"])
        resolved_names = [r.customer_name for r in results if r.status == "RESOLVED"]
        rr = RewriteResult(pending["rewritten_query"], resolved_names)
        exec_ctx = self.context_bridge.build_context(rewrite_result=rr,
                                                     raw_query=pending["original_query"],
                                                     session_id=session_id, intent_result=intent_result,
                                                     user_id=user_id)
        exec_ctx.user_id = user_id
        exec_ctx.customer_ids = [r.customer_id for r in results if r.status == "RESOLVED"]
        return self._complete_business_execution(
            user_id, session_id, pending["original_query"], rr, intent_result,
            (slots, results), state, exec_ctx=exec_ctx, lt_profile=lt_profile)

    def _nlu(self, raw_query: str, state: dict, session_id: str,
             user_id: str = "U1001",
             timing: dict | None = None) -> tuple[RewriteResult, IntentResult]:
        """Rewriter + 写拉取标志 + IntentRecognizer。
        若 timing 字典传入，填充 intent_ms 计时。"""
        # Rewriter
        rewrite_result = self.rewriter.rewrite(raw_query, state)

        # 写拉取标志
        self.global_state.update(session_id, {
            "need_history_response": rewrite_result.need_history_response,
            "referenced_turn_id": rewrite_result.referenced_turn_id,
        }, user_id=user_id)

        # IntentRecognizer
        # raw_query 一并传入：多意图规则层用用户原话兜底补维度，防 rewriter 重构时丢词
        ti0 = time.perf_counter()
        intent_result = self.intent_recognizer.recognize(
            rewrite_result.restructured_query, raw_query
        )
        if timing is not None:
            timing["intent_ms"] = (time.perf_counter() - ti0) * 1000
        return rewrite_result, intent_result

    def _customer_resolution(self, user_id: str, session_id: str, raw_query: str,
                             rewrite_result: RewriteResult) -> tuple[list[CustomerSlot], list[ResolutionResult]]:
        """反幻觉解析：只解析出现在用户原话里的公司名；重写器漏提时按 mention 级整句兜底（调整 3）。"""
        names = [n for n in rewrite_result.company_names if n and n in raw_query]
        if names:
            results = self.customer_resolver.resolve(names, user_id)
        else:
            results = self.customer_resolver.resolve_query_text(raw_query, user_id)
        slots = [
            CustomerSlot(slot_id=r.slot_id, status=r.status, customer_id=r.customer_id,
                         customer_name=r.customer_name,
                         source="explicit" if r.status == "RESOLVED" else None)
            for r in results
        ]
        slots = self._merge_guide_supplements(user_id, slots,
                                              self.global_state.get(session_id, user_id))
        # global_state 是 JSON 落库，存 dict 形式（与 guide_state.history 等一致）
        self.global_state.update(session_id, {
            "customer_slots": [
                {"slot_id": s.slot_id, "status": s.status,
                 "customer_id": s.customer_id, "customer_name": s.customer_name,
                 "source": s.source}
                for s in slots
            ],
        }, user_id=user_id)
        return slots, results

    def _slot_resolve(self, state: dict, slots: list, lt_profile: dict | None, user_id: str) -> tuple[list, str | None]:
        """Slot Resolution（Layer 2）：三层 LT 注入 + 置信度门控。
        Current Turn > Session Context > Long-Term Memory > Default"""
        return self.slot_resolver.resolve(slots, state, lt_profile, user_id)

    def _merge_guide_supplements(self, user_id: str, slots: list[CustomerSlot],
                                 state: dict) -> list[CustomerSlot]:
        """引导补全轮收集到的已知客户 supplements → 结构化 customer_slots（调整 4 更理想版）。

        只并入"当前 user 有权限且能解析到实体"的名字；按 customer_id 去重、不覆盖已有槽位。
        grounding 此后主要依据 anchor + RESOLVED slot，不再依赖模糊 supplements 判断。
        """
        guide = state.get("guide_state") or {}
        supplements = guide.get("supplements") or []
        if not supplements:
            return slots
        merged = list(slots)
        seen = {s.customer_id for s in merged if s.customer_id}
        next_idx = len(merged) + 1
        for sup in supplements:
            res = self.customer_resolver.resolve([sup], user_id)
            if not res:
                continue
            r = res[0]
            if r.status in ("RESOLVED", "AMBIGUOUS") and r.customer_id not in seen:
                merged.append(CustomerSlot(slot_id=f"slot_{next_idx}", status=r.status,
                                           customer_id=r.customer_id,
                                           customer_name=r.customer_name, source="guide"))
                if r.customer_id:
                    seen.add(r.customer_id)
                next_idx += 1
        return merged

    def _is_grounded(self, state: dict, slots: list[CustomerSlot], user_id: str) -> bool:
        """客户落地判定（调整 4/6）：anchor 或 RESOLVED 槽位；AMBIGUOUS 不算 grounded
        （P2 不进业务执行，P3 由 _route 引向点选）。引导补全轮兜底：按**真实 user_id**
        解析 supplements，只认有权限的已知实体（防幻觉 + 不破坏权限语义）。"""
        if state.get("anchor_customer"):
            return True
        if any(s.status == "RESOLVED" for s in slots):
            return True
        guide = state.get("guide_state") or {}
        if guide.get("supplements"):
            for sup in guide.get("supplements", []):
                res = self.customer_resolver.resolve([sup], user_id)
                # 只认 RESOLVED：AMBIGUOUS 兜底不算 grounded（调整 6）——歧义 supplement
                # 已并入 customer_slots 槽位，P2 进引导，P3 由 _route 引向点选。
                if res and res[0].status == "RESOLVED":
                    return True
        return False

    def _route(self, user_id: str, session_id: str, raw_query: str,
               rewrite_result: RewriteResult, intent_result: IntentResult,
               resolution, state: dict,
               suggested_customer: str | None = None,
               _t0: float | None = None, _timing: dict | None = None) -> tuple[PipelineResponse | None, IntentResult]:
        """引导 / 正常业务路由。

        保留原 process() 的 coop 判定 → 引导分支 → _is_grounded 闸门逻辑。
        返回 (response, intent_result)：response 非 None 表示应返回该引导响应；
        response 为 None 表示应进入统一业务尾链执行（用返回的 intent_result 执行）。

        注意：引导逻辑可能改写 intent_result（resolve_sufficient 或合作确定性意图），
        改写后的意图必须到达执行尾链（_build_debug / _recommend / Insight 分发均依赖），
        因此把最终 intent_result 一并返回，避免拆方法后丢失改写（行为不变）。
        """
        slots, results = resolution

        # ── 越权优先：任一槽位 ACCESS_DENIED → 整体拒绝（不展示越权数据，不做部分回答）
        denied = next((r for r in results if r.status == "ACCESS_DENIED"), None)
        if denied:
            return (self._handle_access_denied(session_id, raw_query, rewrite_result,
                                               denied.customer_name, user_id=user_id,
                                               _t0=_t0, _timing=_timing),
                    intent_result)

        # ── 引导(信息不足才引导)──
        # 合作答案先判定目标：overview/detail 直接放行（答范围词→概览；答具体项→下钻）
        # / need_customer 确定性索要客户 / None 走常规引导。防止"合作情况→引导→
        # 答所有/答某项"在 rewriter 偏航或客户缺失时退回重复引导死循环。
        coop_target = self._cooperation_answer_target(raw_query, state)
        # 合作维度引导问句确定性兜底：客户已落地→问单项还是所有；未落地→要客户名。
        # 非合作引导返回 None，走 LLM。
        coop_guide_question = self._cooperation_guide_question(
            raw_query, rewrite_result.restructured_query,
            state.get("guide_state", {}), rewrite_result.company_names)
        if intent_result.intent_code == "unclear" or intent_result.confidence < 0.6:
            # 若已收集到 客户名+业务维度，信息足够则跳过引导直接执行
            resolved = self.intent_recognizer.resolve_sufficient(
                rewrite_result.restructured_query,
                state.get("guide_state", {}).get("supplements", []),
                rewrite_result.company_names,
            )
            if resolved is not None:
                intent_result = resolved
            elif coop_target in ("overview", "detail"):
                intent_result = self._cooperation_intent()
            elif coop_target == "need_customer":
                return (self._handle_guidance(
                    session_id, raw_query, rewrite_result,
                    force_question=COOP_NEED_CUSTOMER_QUESTION, user_id=user_id,
                    _t0=_t0, _timing=_timing), intent_result)
            else:
                return (self._handle_guidance(
                    session_id, raw_query, rewrite_result,
                    force_question=coop_guide_question, user_id=user_id,
                    _t0=_t0, _timing=_timing), intent_result)
        elif (intent_result.intent_code != "customer_insight.compare"
              and not self.intent_recognizer.has_specific_business_dimension(
                  rewrite_result.restructured_query,
                  state.get("guide_state", {}).get("supplements", []),
              )):
            # 业务意图但业务维度仍泛化(如仅"合作"未说明具体事项)→ 继续引导
            # （compare 例外：比较本身就是具体诉求，无词表维度词也交给 AMBIGUOUS 点选，
            #   不再做维度引导）
            if coop_target in ("overview", "detail"):
                intent_result = self._cooperation_intent()
            elif coop_target == "need_customer":
                return (self._handle_guidance(
                    session_id, raw_query, rewrite_result,
                    force_question=COOP_NEED_CUSTOMER_QUESTION, user_id=user_id,
                    _t0=_t0, _timing=_timing), intent_result)
            else:
                return (self._handle_guidance(
                    session_id, raw_query, rewrite_result,
                    force_question=coop_guide_question, user_id=user_id,
                    _t0=_t0, _timing=_timing), intent_result)

        # ── 正常业务 ──
        # AMBIGUOUS 槽位 + 维度已具体（维度模糊的 AMBIGUOUS 已在引导分支拦截）→ 打开点选
        ambiguous = next((r for r in results if r.status == "AMBIGUOUS"), None)
        if ambiguous:
            return (self._open_selection(user_id, session_id, raw_query, rewrite_result,
                                         results, intent_result), intent_result)
        # 闸门：业务回答必须锚定到具体客户。客户未落地（本句未点名、上轮未锚定、
        # 歧义未消解）时一律回到引导补客户，禁止生成"该客户"式代指回答或采信
        # 模型幻觉补出的客户名。AMBIGUOUS 不算 grounded（调整 6，P2 进引导澄清）。
        if not self._is_grounded(state, slots, user_id):
            if suggested_customer:
                return (self._handle_guidance(
                    session_id, raw_query, rewrite_result,
                    force_question=f"您是否在查询「{suggested_customer}」的情况？",
                    user_id=user_id,
                    _t0=_t0, _timing=_timing), intent_result)
            return (self._handle_guidance(session_id, raw_query, rewrite_result, user_id=user_id,
                                          _t0=_t0, _timing=_timing),
                    intent_result)
        # 返回 None 表示应执行
        return None, intent_result

    def _execute(self, user_id: str, session_id: str, raw_query: str,
                 rewrite_result: RewriteResult, intent_result: IntentResult,
                 resolution) -> tuple[InsightResult, ExecutionContext]:
        """构建执行上下文（内部填 user_id / customer_ids 后跑 Insight）。"""
        exec_ctx = self.context_bridge.build_context(
            rewrite_result=rewrite_result, raw_query=raw_query,
            session_id=session_id, intent_result=intent_result, user_id=user_id)
        slots, _ = resolution
        exec_ctx.user_id = user_id
        exec_ctx.customer_ids = [s.customer_id for s in slots
                                 if s.status == "RESOLVED" and s.customer_id]
        insight_result = self._run_insight(exec_ctx, intent_result)
        return insight_result, exec_ctx

    def _run_insight(self, exec_ctx: ExecutionContext,
                     intent_result: IntentResult) -> InsightResult:
        """CustomerInsight（多意图合成回答；单意图走原路径）。"""
        if len(intent_result.intent_codes or []) >= 2:
            return self.customer_insight.execute_multi(exec_ctx)
        return self.customer_insight.execute(exec_ctx)

    def _complete_business_execution(self, user_id, session_id, raw_query, rewrite_result,
                                     intent_result, resolution, state,
                                     exec_ctx=None, lt_profile=None,
                                     _t0=None, _timing=None) -> PipelineResponse:
        """统一业务尾链（调整 1）：普通查询与点选恢复共用同一出口，
        不绕过 _persist（LT.touch）与 _post_process（SceneJump/actions）。"""
        if exec_ctx is None:
            te0 = time.perf_counter()
            insight_result, exec_ctx = self._execute(
                user_id, session_id, raw_query, rewrite_result, intent_result, resolution)
            ti_ms = (time.perf_counter() - te0) * 1000 if _t0 else None
        else:
            # 点选恢复路径：exec_ctx 已构建且 customer_ids 已填，直接跑 Insight
            insight_result = self._run_insight(exec_ctx, intent_result)
            ti_ms = None

        tp0 = time.perf_counter()
        self._persist(user_id, session_id, raw_query, rewrite_result,
                      intent_result, insight_result, resolution, lt_profile=lt_profile)
        tp_ms = (time.perf_counter() - tp0) * 1000

        actions, menu = self._post_process(intent_result, insight_result,
                                           resolution, state, raw_query)
        # 状态推导：Insight 显式失败时如实上报（调整 11）
        if insight_result.success:
            interaction_state = InteractionState.NORMAL
        elif insight_result.error_code == "ACCESS_DENIED":
            interaction_state = InteractionState.ACCESS_DENIED
        elif insight_result.error_code == "NO_DATA":
            interaction_state = InteractionState.NOT_FOUND
        else:
            interaction_state = InteractionState.ERROR

        # Guidance success tracking: if previous turn was guidance, mark it resolved
        if interaction_state == InteractionState.NORMAL:
            prev_record = self.metrics_store.get_session_recent(session_id, limit=1)
            if prev_record and prev_record[0].get("is_guidance"):
                self.metrics_store.mark_guidance_resolved(session_id, prev_record[0]["turn_id"])

        # Record metrics
        tt = (time.perf_counter() - _t0) * 1000 if _t0 else None
        total_tokens = (insight_result.raw_api_payloads or {}).get("total_tokens", 0)
        self._record_metrics(session_id, state["current_turn_id"] + 1,
                             interaction_state=interaction_state.value,
                             intent_code=intent_result.intent_code,
                             user_id=user_id,
                             response_time_ms=tt,
                             total_tokens=total_tokens,
                             stage_rewriter_ms=(_timing or {}).get("rewriter_ms"),
                             stage_intent_ms=(_timing or {}).get("intent_ms"),
                             stage_insight_ms=ti_ms,
                             stage_persist_ms=tp_ms)

        return PipelineResponse(
            answer_text=insight_result.answer_text,
            interaction_state=interaction_state,
            actions=actions,
            action_menu=menu,
            recommended_questions=self._recommend(intent_result.intent_code, state, lt_profile=lt_profile),
            debug_info=self._build_debug(state, rewrite_result, intent_result, exec_ctx),
        )

    def _post_process(self, intent_result: IntentResult, insight_result: InsightResult,
                      resolution, state: dict, query: str) -> tuple[list, dict]:
        """响应后处理：SceneJump 构建结构化 actions，LegacyAdapter 转旧 action_menu。"""
        slots, _ = resolution
        primary = intent_result.intent_code
        cids = [s.customer_id for s in slots if s.status == "RESOLVED" and s.customer_id]
        actions = self.scene_jump.build_actions(intent_result.intent_codes or [primary], cids, query)
        menu = LegacyActionMenuAdapter.to_action_menu(actions[0]) if actions else {}
        return actions, menu

    def _persist(self, user_id: str, session_id: str, raw_query: str,
                 rewrite_result: RewriteResult, intent_result: IntentResult,
                 insight_result: InsightResult, resolution,
                 lt_profile=None) -> None:
        """写回（P4 起追加 LT touch）。"""
        self._writeback(session_id, raw_query, rewrite_result, intent_result, insight_result,
                        user_id=user_id)
        # 成功执行后追加 LT touch（调整 11：以 insight_result.success 为写入条件）
        slots, _ = resolution
        resolved_ids = [s.customer_id for s in slots if s.status == "RESOLVED" and s.customer_id and s.source != "lt_autofill"]
        if (resolved_ids and intent_result.intent_code not in ("chat", "unclear", "access_denied")
                and insight_result.success):
            self.long_term_memory.touch(user_id, resolved_ids,
                                        intent_result.intent_codes or [intent_result.intent_code])

    def _handle_chat(self, session_id: str, raw_query: str,
                     rewrite_result: RewriteResult,
                     user_id: str = "U1001",
                     _t0: float | None = None, _timing: dict | None = None) -> PipelineResponse:
        state = self.global_state.get(session_id, user_id)
        new_turn_id = state["current_turn_id"] + 1

        self.memory_store.save(session_id, new_turn_id, {
            "query_info": {
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent_code": "chat",
            },
            "response_content": {"model_response_text": CHAT_FALLBACK},
        }, user_id=user_id)

        self._writeback_chat(session_id, raw_query, rewrite_result, new_turn_id, user_id=user_id)

        # Record metrics
        tt = (time.perf_counter() - _t0) * 1000 if _t0 else None
        self._record_metrics(session_id, new_turn_id,
                             interaction_state="CHAT", intent_code="chat",
                             user_id=user_id,
                             response_time_ms=tt,
                             stage_rewriter_ms=(_timing or {}).get("rewriter_ms"))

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
                         rewrite_result: RewriteResult,
                         force_question: str | None = None,
                         user_id: str = "U1001",
                         _t0: float | None = None, _timing: dict | None = None) -> PipelineResponse:
        state = self.global_state.get(session_id, user_id)
        guide_state = state.get("guide_state", {})
        current_round = guide_state.get("round", 0)

        # 超限检查（最多 MAX_GUIDE_ROUNDS 轮引导）
        if current_round >= MAX_GUIDE_ROUNDS:
            new_turn_id = state["current_turn_id"] + 1
            self.global_state.update(session_id, {
                "current_turn_id": new_turn_id,
                "guide_state.status": "EXHAUSTED",
            }, user_id=user_id)
            self.memory_store.save(session_id, new_turn_id, {
                "query_info": {
                    "raw_query": raw_query,
                    "rewritten_query": rewrite_result.restructured_query,
                    "intent_code": "unclear",
                },
                "response_content": {"model_response_text": GUIDE_EXHAUSTED},
            }, user_id=user_id)
            tt = (time.perf_counter() - _t0) * 1000 if _t0 else None
            self._record_metrics(session_id, new_turn_id,
                                 interaction_state="EXHAUSTED", intent_code="unclear",
                                 user_id=user_id,
                                 response_time_ms=tt,
                                 stage_rewriter_ms=(_timing or {}).get("rewriter_ms"))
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

        if force_question is not None:
            # 确定性澄清问题（如合作概览但客户未落地 → 直接索要客户名），
            # 绕过 LLM 引导，避免模型重复问"单项还是所有"造成死循环。
            guide_question = force_question
        else:
            # 生成澄清问题（GuideAgent 纯函数）
            # org_names 传给运行时兜底：引导问题提到"该分行"等机构代称时，
            # 若上下文已落地机构则可绑定（不算逃逸），否则照常拦截。
            guide_question = self.guide_agent.guide(
                rewritten_query=rewrite_result.restructured_query,
                guide_state=guide_state,
                org_names=guide_state.get("org_names", []),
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
        }, user_id=user_id)

        # ② 再更新 GlobalState
        new_supplements = list(guide_state.get("supplements", []))
        for name in rewrite_result.company_names:
            if name not in new_supplements:
                new_supplements.append(name)

        # 机构名同样只采信"出现在用户原话里"的，防 rewriter 幻觉补出机构名
        #（与 _customer_resolution 的反幻觉思路一致）
        new_org_names = list(guide_state.get("org_names", []))
        for name in rewrite_result.org_names:
            if name and name in raw_query and name not in new_org_names:
                new_org_names.append(name)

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
            "guide_state.org_names": new_org_names,
        }, user_id=user_id)

        # ③ 返回澄清问题给用户
        tt = (time.perf_counter() - _t0) * 1000 if _t0 else None
        self._record_metrics(session_id, new_turn_id,
                             interaction_state="AWAITING_GUIDANCE", intent_code="unclear",
                             user_id=user_id,
                             response_time_ms=tt,
                             is_guidance=1,
                             stage_rewriter_ms=(_timing or {}).get("rewriter_ms"))
        return PipelineResponse(
            answer_text=guide_question,
            interaction_state=InteractionState.AWAITING_GUIDANCE,
            debug_info={
                "session_id": state.get("session_id"),
                "turn_id": new_turn_id,
                "rewritten_query": rewrite_result.restructured_query,
                "company_names": rewrite_result.company_names,
                "org_names": rewrite_result.org_names,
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
                    "org_names": new_org_names,
                },
            },
        )

    def _handle_access_denied(self, session_id: str, raw_query: str,
                              rewrite_result: RewriteResult, customer_name: str,
                              user_id: str = "U1001",
                              _t0: float | None = None, _timing: dict | None = None) -> PipelineResponse:
        """越权拦截：不写 anchor / answered_intents / LT（不推进对话业务状态），
        仅记记忆 + 推进轮次，整体拒绝并提示联系管理员。"""
        state = self.global_state.get(session_id, user_id)
        new_turn_id = state["current_turn_id"] + 1
        name = customer_name or "该客户"
        text = f"您无权限查看「{name}」的客户数据，请联系管理员开通访问权限。"
        self.memory_store.save(session_id, new_turn_id, {
            "query_info": {"raw_query": raw_query,
                           "rewritten_query": rewrite_result.restructured_query,
                           "intent_code": "access_denied"},
            "response_content": {"model_response_text": text},
        }, user_id=user_id)
        self.global_state.update(session_id, {"current_turn_id": new_turn_id}, user_id=user_id)
        tt = (time.perf_counter() - _t0) * 1000 if _t0 else None
        self._record_metrics(session_id, new_turn_id,
                             interaction_state="ACCESS_DENIED", intent_code="access_denied",
                             user_id=user_id,
                             response_time_ms=tt,
                             stage_rewriter_ms=(_timing or {}).get("rewriter_ms"))
        return PipelineResponse(
            interaction_state=InteractionState.ACCESS_DENIED,
            answer_text=text,
            debug_info={"intent_code": "access_denied", "turn_id": new_turn_id,
                        "customer_slots": self.global_state.get(session_id, user_id).get("customer_slots")},
        )

    def _writeback(self, session_id: str, raw_query: str,
                   rewrite_result: RewriteResult, intent_result: IntentResult,
                   insight_result: InsightResult,
                   user_id: str = "U1001") -> None:
        state = self.global_state.get(session_id, user_id)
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
        }, user_id=user_id)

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
        }, user_id=user_id)
        self._reset_guide_state(session_id, user_id)

    def _writeback_chat(self, session_id: str, raw_query: str,
                        rewrite_result: RewriteResult, new_turn_id: int,
                        user_id: str = "U1001") -> None:
        state = self.global_state.get(session_id, user_id)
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
        }, user_id=user_id)

    @staticmethod
    def _cooperation_answer_target(raw_query: str, state: dict) -> str | None:
        """合作引导答案的目标判定：
        - "overview": 上一轮是合作引导、本轮答范围词、客户已落地 → 放行全量概览；
        - "detail": 上一轮是合作引导、本轮答具体合作项名（如"企业网银"）→ 放行下钻明细；
        - "need_customer": 合作引导答案但客户未落地 → 需先补客户名（确定性索要，
          避免 LLM 引导重复问"单项还是所有"造成死循环）；
        - None: 不是合作回答，走常规引导。

        话题是否"合作"以上一引导轮 user_supplement（触发引导那轮的重构原文）判定，
        比 LLM 生成的引导问题措辞可靠得多；raw_query 判定是否答了范围词或具体合作项。
        具体合作项判定与 _cooperation_mock 保持一致：以 COOP_ITEMS 键名做子串匹配
        （raw_query 是用户原话，是最忠实的信息源）。即使 rewriter 归一化偏航
        （把"所有"重构成了"合作的所有情况"之类）、引导问题措辞没含"所有"，
        客户落地时也直接放行，避免退回无休止引导。
        """
        guide_state = state.get("guide_state") or {}
        history = guide_state.get("history") or []
        if not history:
            return None
        last_supplement = history[-1].get("user_supplement", "") or ""
        if "合作" not in last_supplement:
            return None
        if any(item and item in raw_query for item in COOP_ITEMS):
            if guide_state.get("supplements"):
                return "detail"
            if any(alias and alias in raw_query for alias in CUSTOMER_TO_ID):
                return "detail"
            return "need_customer"
        if not any(w in raw_query for w in COOP_RANGE_WORDS):
            return None
        if guide_state.get("supplements"):
            return "overview"
        if any(alias and alias in raw_query for alias in CUSTOMER_TO_ID):
            return "overview"
        return "need_customer"

    @staticmethod
    def _cooperation_guide_question(raw_query: str, rewritten_query: str,
                                    guide_state: dict, company_names: list[str]) -> str | None:
        """合作维度引导的确定性问句；非合作引导返回 None（走 LLM）。

        LLM 引导问句不可靠：用户已点名客户（如"介绍一下跟格力的合作情况"）时
        仍可能生成"请问您想了解哪位客户的合作情况？"。这里只要主题是泛"合作"
        就用确定性问句（客户已落地→问单项还是所有；未落地→先要客户名），
        与 _cooperation_answer_target 路由配合，让合作链路完全摆脱 LLM 措辞波动。

        作答轮判定：上一引导轮若已问过"单项还是所有"（本函数的确定性问句），
        本轮即视为它的作答轮，不再重复发同一问句——答具体合作项（COOP_ITEMS
        命中）由 _cooperation_answer_target 的 detail 分支放行执行；其余作答交给
        LLM 引导给出更具体追问，避免"问→答→又问同一句"死循环。

        客户是否落地只采信用户原话里明确点名的（supplements 或 company_names 或
        已知客户别名出现在 raw_query），不采信重构器幻觉补出的客户名。
        """
        if "合作" not in rewritten_query:
            return None
        customer_known = bool(guide_state.get("supplements")) or any(
            n and n in raw_query for n in company_names
        ) or any(a and a in raw_query for a in CUSTOMER_TO_ID)
        history = guide_state.get("history") or []
        prev_question = (history[-1].get("agent_question") if history else "") or ""
        if "某一项" in prev_question:
            return None
        if customer_known:
            return COOP_SINGLE_VS_ALL_QUESTION
        return COOP_NEED_CUSTOMER_QUESTION

    @staticmethod
    def _cooperation_intent() -> IntentResult:
        """合作意图（概览与下钻共用）：执行层由 _cooperation_mock 依据 query 是否命中
        具体合作项名决定输出全量概览还是单项明细。"""
        return IntentResult(
            intent_code="customer_insight.cooperation",
            confidence=0.8,
            intent_codes=["customer_insight.cooperation"],
        )

    def _reset_guide_state(self, session_id: str, user_id: str = "U1001") -> None:
        self.global_state.update(session_id, {
            "guide_state.status": "IDLE",
            "guide_state.round": 0,
            "guide_state.history": [],
            "guide_state.supplements": [],
            "guide_state.org_names": [],
        }, user_id=user_id)

    def _recommend(self, intent_code: str, state: dict, lt_profile: dict | None = None) -> list[str]:
        answered = set(state.get("answered_intents", []))
        candidates = [
            ("customer_insight.risk", "查看该客户的风险预警情况"),
            ("customer_insight.loan", "查看该客户的贷款情况"),
            ("customer_insight.credit", "查看该客户的授信额度"),
            ("customer_insight.cooperation", "查看该客户的合作产品明细"),
            ("customer_insight.deposit", "查看该客户的存款详情"),
            ("customer_insight.basic_info", "查看该客户的基本信息"),
        ]
        # 场景相关性：同一客户相关维度优先（如存款→贷款→风险）
        related = {
            "customer_insight.deposit": ["customer_insight.loan", "customer_insight.credit", "customer_insight.basic_info"],
            "customer_insight.loan": ["customer_insight.deposit", "customer_insight.risk", "customer_insight.credit"],
            "customer_insight.credit": ["customer_insight.deposit", "customer_insight.loan", "customer_insight.risk"],
            "customer_insight.risk": ["customer_insight.loan", "customer_insight.credit", "customer_insight.basic_info"],
            "customer_insight.cooperation": ["customer_insight.deposit", "customer_insight.basic_info"],
            "customer_insight.basic_info": ["customer_insight.deposit", "customer_insight.loan", "customer_insight.credit"],
        }
        # LT 频率排序
        freq_dims = {}
        if lt_profile:
            freq_dims = {d["intent_code"]: d["count"] for d in lt_profile.get("frequent_dimensions", [])}
        # 综合打分：场景相关得 2 分，LT 高频每访问一次得 1 分
        scored = []
        for code, label in candidates:
            if code == intent_code or code in answered:
                continue
            score = 0
            if code in related.get(intent_code, []):
                score += 2
            score += freq_dims.get(code, 0)
            scored.append((score, label))
        scored.sort(key=lambda x: -x[0])
        return [label for _, label in scored[:3]]

    def _build_debug(self, state: dict, rewrite_result: RewriteResult,
                     intent_result: IntentResult, exec_ctx: ExecutionContext) -> dict:
        return {
            "session_id": state.get("session_id"),
            "turn_id": state.get("current_turn_id", 0) + 1,
            "rewritten_query": rewrite_result.restructured_query,
            "company_names": rewrite_result.company_names,
            "org_names": rewrite_result.org_names,
            "need_history_response": rewrite_result.need_history_response,
            "referenced_turn_id": rewrite_result.referenced_turn_id,
            "intent_code": intent_result.intent_code,
            "intent_codes": intent_result.intent_codes or [],
            "confidence": intent_result.confidence,
            "history_text": exec_ctx.history_text,
            "guide_state": state.get("guide_state"),
        }
