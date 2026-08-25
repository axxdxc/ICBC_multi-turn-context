import streamlit as st
import json
from pipeline.orchestrator import Pipeline
from scenarios import SCENARIOS
from styles.theme import APP_TITLE, inject_theme, render_top_bar   # 合并原 import
from utils.session_id import new_session_id
from utils.schemas import InteractionState
from metrics.metrics_dashboard import render_dashboard

# page 初始化必须在 set_page_config 之前（page_title 要带当前页，审计 P2 AT 播报）
if "page" not in st.session_state:
    st.session_state.page = "对话界面"

st.set_page_config(page_title=f"{APP_TITLE} · {st.session_state.page}", layout="wide")

inject_theme()

# ── 初始化 ──
if "pipeline" not in st.session_state:
    st.session_state.pipeline = Pipeline()
if "session_id" not in st.session_state:
    st.session_state.session_id = new_session_id()
if "messages" not in st.session_state:
    st.session_state.messages = []
if "debug_history" not in st.session_state:
    st.session_state.debug_history = []
if "pending_resp" not in st.session_state:
    st.session_state.pending_resp = None
if "processing" not in st.session_state:
    st.session_state.processing = False

pipeline = st.session_state.pipeline
session_id = st.session_state.session_id
render_top_bar(st.session_state.page)
st.sidebar.selectbox("当前用户", ["U1001", "U1002"], key="sim_user")

# ── 点选按钮渲染（模块级函数，P3: 避免每次 rerun 重定义）──
def _render_selection(response):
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


# ── 页面路由 ──
if st.session_state.page == "指标看板":
    # 全屏渲染指标看板
    render_dashboard(st.session_state.session_id, pipeline.metrics_store,
                     st.session_state.sim_user)
else:
    # ── 对话界面 ──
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
            _render_selection(st.session_state.pending_resp)

        # 输入框
        if user_input := st.chat_input("请输入您的问题..."):
            st.session_state.processing = True
            st.session_state.messages.append({"role": "user", "content": user_input})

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

# ── 侧边栏: 会话管理 ──
# P1: 用户切换时清空对话历史（selectbox 的 key="sim_user" 确保每次 rerun 读取最新值）
_prev_user = st.session_state.get("_prev_user")
_current_user = st.session_state.sim_user
if _prev_user is not None and _prev_user != _current_user:
    st.session_state.messages = []
    st.session_state.debug_history = []
    st.session_state.pending_resp = None
    st.session_state.messages.append({
        "role": "assistant",
        "content": f"已切换至用户 {_current_user}"
    })
st.session_state._prev_user = _current_user

with st.sidebar:
    st.header("会话管理")
    st.code(f"Session ID: {session_id}")

    if st.button("新建会话"):
        pipeline.cleanup_expired_sessions()
        st.session_state.session_id = new_session_id()
        st.session_state.messages = []
        st.session_state.debug_history = []
        st.session_state.pending_resp = None
        st.rerun()

    # 场景快速测试
    st.header("场景快速测试")
    for label, queries in SCENARIOS.items():
        if st.button(label):
            st.session_state.pending_resp = None
            for q in queries:
                st.session_state.messages.append({"role": "user", "content": q})
                response = pipeline.process(session_id, q,
                                            user_id=st.session_state.sim_user)
                # 遇到点选状态时停下，让前端渲染按钮，不再继续下一轮
                if response.interaction_state == InteractionState.AWAITING_CUSTOMER_SELECTION:
                    st.session_state.pending_resp = response
                    st.session_state.messages.append({
                        "role": "assistant",
                        "content": response.answer_text,
                        "debug": {"intent_code": "selection"},
                    })
                    break
                debug_info = response.debug_info
                st.session_state.debug_history.append(debug_info)
                st.session_state.messages.append({
                    "role": "assistant",
                    "content": response.answer_text,
                    "debug": {
                        "rewritten_query": debug_info.get("rewritten_query"),
                        "intent_code": debug_info.get("intent_code"),
                        "intent_codes": debug_info.get("intent_codes"),
                        "confidence": debug_info.get("confidence"),
                        "need_history": debug_info.get("need_history_response"),
                        "referenced_turn": debug_info.get("referenced_turn_id"),
                    },
                })
            st.rerun()
