import streamlit as st
import json
from pipeline.orchestrator import Pipeline

st.set_page_config(page_title="多轮上下文 Demo", layout="wide")

st.title("多轮上下文对话 Demo")
st.caption("验证问题重构 + 全局状态 + 记忆模块在多轮对话中的可行性")

# ── 初始化 ──
if "pipeline" not in st.session_state:
    st.session_state.pipeline = Pipeline()
if "session_id" not in st.session_state:
    st.session_state.session_id = f"sess_{st.session_state.get('_counter', 0)}"
if "messages" not in st.session_state:
    st.session_state.messages = []
if "debug_history" not in st.session_state:
    st.session_state.debug_history = []

pipeline = st.session_state.pipeline
session_id = st.session_state.session_id

# ── Layout ──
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

    # 输入框
    if user_input := st.chat_input("请输入您的问题..."):
        st.session_state.messages.append({"role": "user", "content": user_input})

        # 调用 Pipeline
        response = pipeline.process(session_id, user_input)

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

        # 推荐问题
        if response.recommend_questions:
            st.session_state.messages.append({
                "role": "assistant",
                "content": "💡 " + " | ".join(
                    f"*{q}*" for q in response.recommend_questions
                ),
            })

        st.rerun()

with col_right:
    st.subheader("调试面板")

    tab1, tab2, tab3 = st.tabs(["全局状态", "记忆模块", "处理历史"])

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

# ── 侧边栏: 会话管理 ──
with st.sidebar:
    st.header("会话管理")
    st.code(f"Session ID: {session_id}")

    if st.button("新建会话"):
        st.session_state.session_id = f"sess_{hash(str(st.session_state.get('_counter', 0)))}"
        st.session_state.messages = []
        st.session_state.debug_history = []
        st.session_state._counter = st.session_state.get("_counter", 0) + 1
        st.rerun()

    # 场景快速测试
    st.header("场景快速测试")
    scenarios = {
        "S1 省略主语": ["华为的存款情况", "贷款呢？"],
        "S3 代词指代": ["华为的合作情况", "这个客户的信用评级怎么样？"],
        "S5 引导循环": ["那个东西怎么样了", "就是上次说的合作的事", "合作金额"],
        "S8 意图切换": ["华为的存款", "算了，帮我查下管控指标"],
        "S9 客户切换": ["华为的存款多少", "换建行看看"],
    }
    for label, queries in scenarios.items():
        if st.button(label):
            for q in queries:
                st.session_state.messages.append({"role": "user", "content": q})
                response = pipeline.process(session_id, q)
                debug_info = response.debug_info
                st.session_state.debug_history.append(debug_info)
                st.session_state.messages.append({
                    "role": "assistant",
                    "content": response.answer_text,
                    "debug": {
                        "rewritten_query": debug_info.get("rewritten_query"),
                        "intent_code": debug_info.get("intent_code"),
                        "confidence": debug_info.get("confidence"),
                        "need_history": debug_info.get("need_history_response"),
                        "referenced_turn": debug_info.get("referenced_turn_id"),
                    },
                })
            st.rerun()
