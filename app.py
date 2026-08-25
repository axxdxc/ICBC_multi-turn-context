import streamlit as st
import json
from pipeline.orchestrator import Pipeline
from scenarios import SCENARIOS
from styles.theme import APP_TITLE, inject_theme, render_top_bar   # 合并原 import
from ui.chat_view import render_chat_page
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

# ── 页面路由 ──
if st.session_state.page == "指标看板":
    # 全屏渲染指标看板
    render_dashboard(st.session_state.session_id, pipeline.metrics_store,
                     st.session_state.sim_user)
else:
    # 对话界面
    render_chat_page(pipeline, session_id)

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
