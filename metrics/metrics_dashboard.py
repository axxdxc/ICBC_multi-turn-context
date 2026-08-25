"""指标看板渲染函数：4 个指标卡片 + 兜底率 + 4 张趋势图。"""

import streamlit as st
import pandas as pd
from metrics.metrics_store import MetricsStore

# 传统方案基线（用于卡片上的对比标注）
_BASELINE = {
    "response_time": 6000,   # 传统方案 ~6s
    "tokens_per_turn": 2000, # 传统方案 ~2000 tokens/轮
}


def _format_ms(ms: float | None) -> str:
    if ms is None:
        return "—"
    if ms < 1000:
        return f"{ms:.0f}ms"
    return f"{ms / 1000:.1f}s"


def _metric_card(col, label, value, delta_text):
    """渲染单个指标卡片（带边框容器）。"""
    with col:
        with st.container(border=True):
            st.markdown(f"**{label}**")
            st.markdown(f"<h2 style='margin:0; line-height:1.3'>{value}</h2>", unsafe_allow_html=True)
            if delta_text:
                st.caption(delta_text)


def render_dashboard(session_id: str, store: MetricsStore) -> None:
    """全屏渲染指标看板。"""
    summary = store.get_session_summary(session_id)
    total_turns = summary.get("total_turns", 0)

    if total_turns == 0:
        st.info("📊 暂无数据，请先进行对话")
        return

    # ── 计算指标值 ──
    avg_response = summary.get("avg_response_time_ms")
    avg_tokens = summary.get("avg_tokens")
    guidance_count = summary.get("guidance_count", 0) or 0
    guidance_rate = guidance_count / total_turns if total_turns > 0 else 0.0
    guidance_resolved = summary.get("guidance_resolved_count", 0) or 0
    guidance_success = guidance_resolved / guidance_count if guidance_count > 0 else None
    exhausted = summary.get("exhausted_count", 0) or 0
    exhausted_rate = exhausted / total_turns if total_turns > 0 else 0.0

    # ── 对比标注 ──
    resp_delta = None
    if avg_response and _BASELINE["response_time"]:
        pct = (1 - avg_response / _BASELINE["response_time"]) * 100
        resp_delta = f"↓{pct:.0f}% vs 传统方案" if pct > 0 else None

    tok_delta = None
    if avg_tokens and _BASELINE["tokens_per_turn"]:
        pct = (1 - avg_tokens / _BASELINE["tokens_per_turn"]) * 100
        tok_delta = f"↓{pct:.0f}% vs 传统方案" if pct > 0 else None

    # ── 4 个指标卡片 ──
    cols = st.columns(4)
    _metric_card(cols[0], "⏱ 响应时间",
                 _format_ms(avg_response), resp_delta)
    _metric_card(cols[1], "🔤 Token 消耗",
                 f"{avg_tokens:.0f}/轮" if avg_tokens else "—/轮", tok_delta)
    _metric_card(cols[2], "❓ 引导率",
                 f"{guidance_rate * 100:.1f}%",
                 f"{guidance_count}/{total_turns} 轮" if guidance_count else "无引导")
    _metric_card(cols[3], "✅ 引导成功率",
                 f"{guidance_success * 100:.0f}%" if guidance_success is not None else "—",
                 f"{guidance_resolved}/{guidance_count}" if guidance_count else "—")

    # ── 分割线 ──
    st.markdown("---")

    # ── 兜底率 ──
    with st.container(border=True):
        st.markdown("##### 🛡️ 兜底回答率")
        exhausted_color = "🟢" if exhausted_rate < 0.05 else ("🟡" if exhausted_rate < 0.15 else "🔴")
        exhausted_label = (
            " — 极低，系统能有效处理大多数请求" if exhausted_rate < 0.05
            else " — 偏高，可能需要进一步优化" if exhausted_rate > 0.15
            else " — 在合理范围内"
        )
        st.markdown(f"{exhausted_color} **兜底回答率：** {exhausted_rate * 100:.1f}% "
                    f"({exhausted}/{total_turns} 轮){exhausted_label}")

    # ── 分割线 ──
    st.markdown("---")

    # ── 4 张图 ──
    st.markdown("##### 📊 数据趋势分析")
    col1, col2 = st.columns(2)

    with col1:
        with st.container(border=True):
            st.subheader("📈 响应时间趋势")
            recent = store.get_session_recent(session_id, limit=20)
            if recent:
                df = (pd.DataFrame(recent)
                      .groupby("turn_id", as_index=False)
                      .last())
                df = df[["turn_id", "response_time_ms"]].dropna()
                if not df.empty:
                    st.line_chart(df.set_index("turn_id"), height=200)

    with col2:
        with st.container(border=True):
            st.subheader("📈 累积 Token 消耗对比")
            cum = store.get_session_cumulative_tokens(session_id)
            if cum:
                # 去重：同 turn_id 保留最后一条（避免重复标签错误）
                df_actual = (pd.DataFrame(cum)
                             .groupby("turn_id", as_index=False)
                             .last()
                             .set_index("turn_id"))
                turns = len(cum)
                baseline_data = [{"turn_id": i + 1, "cumulative_tokens": (i + 1) * 2000}
                                for i in range(turns)]
                df_baseline = pd.DataFrame(baseline_data).set_index("turn_id")
                df_combined = pd.DataFrame({
                    "本方案": df_actual["cumulative_tokens"],
                    "传统方案(估算)": df_baseline["cumulative_tokens"],
                })
                st.line_chart(df_combined, height=200)

    col3, col4 = st.columns(2)

    with col3:
        with st.container(border=True):
            st.subheader("📊 意图分布")
            dist = store.get_session_intent_distribution(session_id)
            if dist:
                df = pd.DataFrame(dist)
                df = df[df["intent_code"].notna()]
                if not df.empty:
                    df.set_index("intent_code", inplace=True)
                    st.bar_chart(df, height=200)

    with col4:
        with st.container(border=True):
            st.subheader("📊 各阶段耗时分解")
            timing = store.get_session_stage_timing(session_id, limit=20)
            if timing:
                df = (pd.DataFrame(timing)
                      .groupby("turn_id", as_index=False)
                      .last())
                stage_cols = ["stage_rewriter_ms", "stage_intent_ms",
                             "stage_insight_ms", "stage_persist_ms"]
                available = [c for c in stage_cols if c in df.columns and df[c].notna().any()]
                if available:
                    df_stages = df[["turn_id"] + available].fillna(0)
                    df_stages.set_index("turn_id", inplace=True)
                    st.bar_chart(df_stages, height=200)