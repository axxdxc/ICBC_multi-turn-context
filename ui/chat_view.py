"""对话页面渲染：3:2 双列（左聊天窗口 / 右调试面板）。

由 app.py 原样搬迁而来，业务逻辑零改动。
"""

import streamlit as st

from utils.schemas import InteractionState


def _render_selection(response, pipeline) -> None:
    """渲染待点选候选按钮。"""
    sel = response.selection
    if not sel:
        return
    # P1: 空候选检查
    if not sel.candidates:
        st.warning("未找到可选的客户，请重新描述您的问题")
        return
    labels = [chr(65 + i) for i in range(len(sel.candidates))]
    st.caption(sel.message)
    for label, c in zip(labels, sel.candidates):
        name = c.get("display_name") or c.get("customer_name", "")
        disabled = st.session_state.get("processing", False)
        if st.button(f"{label}. {name}",
                     key=f"sel_{sel.selection_id}_{c['customer_id']}",
                     disabled=disabled):
            st.session_state.processing = True
            st.session_state.messages.append({"role": "user", "content": name})
            try:
                resp = pipeline.process(st.session_state.session_id, name,
                                        user_id=st.session_state.sim_user,
                                        selection=c["customer_id"])
            finally:
                st.session_state.processing = False
            st.session_state.pending_resp = (
                resp if resp.interaction_state == InteractionState.AWAITING_CUSTOMER_SELECTION
                else None)
            st.session_state.messages.append({"role": "assistant", "content": resp.answer_text})
            st.rerun()


def render_chat_page(pipeline, session_id: str) -> None:
    """渲染对话页面：左聊天窗口 / 右调试面板。"""
    col_left, col_right = st.columns([3, 2])

    with col_left:
        st.subheader("对话窗口")

        # 渲染历史消息
        for msg in st.session_state.messages:
            with st.chat_message(msg["role"]):
                st.markdown(msg["content"])
                if msg.get("debug"):
                    with st.expander("调试详情", expanded=False):
                        st.json(msg["debug"])

        # P0: 待点选按钮渲染（在输入框上方，有 pending_resp 时显示）
        if st.session_state.pending_resp:
            _render_selection(st.session_state.pending_resp, pipeline)

        # 输入框
        # chip 两段式：processing 必须整段覆盖一次 run 才能被顶栏渲染出来。
        # 提交当轮只记账（用户消息入历史 + 置位 + rerun），不触发 Pipeline；
        # 下一轮 render_top_bar 先读到 processing=True（chip 送达前端），
        # 随后在下方执行 Pipeline，try/finally 保证异常也能清位，不残留僵尸 chip。
        if user_input := st.chat_input("请输入您的问题..."):
            st.session_state.pending_input = user_input
            st.session_state.processing = True
            st.session_state.messages.append({"role": "user", "content": user_input})
            st.rerun()

        if st.session_state.get("pending_input") is not None:
            user_input = st.session_state.pending_input
            st.session_state.pending_input = None
            try:
                # 调用 Pipeline（P1: 传 user_id）
                response = pipeline.process(session_id, user_input,
                                            user_id=st.session_state.sim_user)

                # 调试信息
                debug_info = response.debug_info
                st.session_state.debug_history.append(debug_info)

                st.session_state.messages.append({
                    "role": "assistant",
                    "content": response.answer_text,
                    "debug": {
                        "rewritten_query": debug_info.get("rewritten_query"),
                        "company_names": debug_info.get("company_names"),
                        "intent_code": debug_info.get("intent_code"),
                        "intent_codes": debug_info.get("intent_codes"),
                        "confidence": debug_info.get("confidence"),
                        "need_history": debug_info.get("need_history_response"),
                        "referenced_turn": debug_info.get("referenced_turn_id"),
                        "history_text_snippet": (
                            debug_info.get("history_text", "")[:200] + "..."
                            if debug_info.get("history_text")
                            else None
                        ),
                        "action_menu": response.action_menu,
                        "recommend_questions": response.recommend_questions,
                    },
                })

                # P0: 缓存待点选响应，其余状态清除
                st.session_state.pending_resp = (
                    response if response.interaction_state == InteractionState.AWAITING_CUSTOMER_SELECTION
                    else None)

                # 推荐问题
                if response.recommend_questions and response.interaction_state != InteractionState.AWAITING_CUSTOMER_SELECTION:
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": "💡 " + " | ".join(
                            f"*{q}*" for q in response.recommend_questions
                        ),
                    })
            finally:
                st.session_state.processing = False
            st.rerun()

    with col_right:
        st.subheader("调试面板")

        tab1, tab2, tab3, tab4 = st.tabs(["全局状态", "记忆模块", "处理历史", "长期记忆"])

        with tab1:
            try:
                state = pipeline.global_state.get(session_id)
                st.json({
                    "session_id": state.get("session_id"),
                    "current_turn_id": state.get("current_turn_id"),
                    "anchor_customer": state.get("anchor_customer"),
                    "need_history_response": state.get("need_history_response"),
                    "referenced_turn_id": state.get("referenced_turn_id"),
                    "last_turn": state.get("last_turn"),
                    "recent_turns": state.get("recent_turns"),
                    "guide_state": state.get("guide_state"),
                    "answered_intents": state.get("answered_intents"),
                })
            except Exception as e:
                st.error(f"读取失败: {e}")

        with tab2:
            turn_id = st.number_input("查询轮次", min_value=1, value=1, step=1)
            if st.button("查询"):
                record = pipeline.memory_store.get_full_record(session_id, int(turn_id))
                if record:
                    st.json(record)
                else:
                    st.info("该轮次无记录")

        with tab3:
            st.write(f"共 {len(st.session_state.debug_history)} 轮")
            for i, d in enumerate(reversed(st.session_state.debug_history)):
                with st.expander(f"第 {len(st.session_state.debug_history) - i} 轮: {d.get('intent_code', 'N/A')}"):
                    st.json(d)

        with tab4:
            lt = pipeline.long_term_memory.get_profile(st.session_state.sim_user) or {}
            st.json(lt)
