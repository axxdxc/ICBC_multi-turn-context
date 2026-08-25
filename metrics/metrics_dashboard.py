"""指标看板渲染：发光标题栏 + 4 霓虹指标卡（Sparkline）+ 兜底横幅 + 3 张 altair 深色图表。

数据计算逻辑与原版一致；图表迁移为 altair（决策 #4），「累积 Token 对比」图已移除（决策 #14），
其数据层 get_session_cumulative_tokens 保留。
"""

from datetime import datetime

import altair as alt
import pandas as pd
import streamlit as st

from metrics.metrics_store import MetricsStore
from styles.theme import TOKENS, apply_dark_theme

# 传统方案基线（用于卡片上的对比标注）
_BASELINE = {
    "response_time": 6000,   # 传统方案 ~6s
    "tokens_per_turn": 2000, # 传统方案 ~2000 tokens/轮
}

_STAGE_LABELS = {
    "stage_rewriter_ms": "Rewriter",
    "stage_intent_ms": "Intent",
    "stage_insight_ms": "Insight",
    "stage_persist_ms": "Persist",
}

_CHART_HEIGHT = 260  # spec §6.4 目标 ~260px


def _format_ms(ms: float | None) -> str:
    if ms is None:
        return "—"
    if ms < 1000:
        return f"{ms:.0f}ms"
    return f"{ms / 1000:.1f}s"


def _rgba(hex_color: str, alpha: float) -> str:
    """'#00d4ff' + 0.08 -> 'rgba(0, 212, 255, 0.08)'。色值仍来自 TOKENS，不引入新颜色。"""
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return f"rgba({r}, {g}, {b}, {alpha})"


def _sparkline_svg(values: list, color: str, width: int = 120, height: int = 24) -> str | None:
    """内联 SVG 折线（零依赖）。数据点 <2 时返回 None（单点不成线，spec §6.2）。"""
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return None
    lo, hi = min(vals), max(vals)
    span = (hi - lo) or 1.0
    step = width / (len(vals) - 1)
    pts = " ".join(
        f"{i * step:.1f},{height - 2 - (v - lo) / span * (height - 4):.1f}"
        for i, v in enumerate(vals))
    return (f'<svg width="{width}" height="{height}" aria-hidden="true">'
            f'<polyline points="{pts}" fill="none" stroke="{color}" stroke-width="1.5"/></svg>')


def _turn_series(recent: list, field: str) -> list:
    """近 N 轮某字段的逐轮序列（同 turn_id 取最后一条），供 Sparkline 用。"""
    if not recent:
        return []
    df = pd.DataFrame(recent).groupby("turn_id", as_index=False).last()
    return [v for v in df[field].tolist() if v is not None]


def _render_title_bar(session_id: str, user_id: str) -> None:
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    st.markdown('<h2 data-marker="dashboard-heading">指标看板</h2>', unsafe_allow_html=True)
    st.markdown(f'<div data-marker="dashboard-meta">{stamp} ｜ Session: {session_id[-6:]}'
                f' ｜ 用户: {user_id}</div>', unsafe_allow_html=True)


def _metric_card(col, idx, label, value, delta_text, delta_color=None, spark_values=None):
    """渲染单个霓虹指标卡片。key 发出 .st-key-metric-card-{idx}，CSS 由此锚定（1.60.0 无 BorderWrapper testid）。"""
    with col:
        with st.container(border=True, key=f"metric-card-{idx}"):
            st.markdown('<div data-marker="metric-card"></div>', unsafe_allow_html=True)
            st.markdown(f'<div data-marker="metric-label">▎{label}</div>', unsafe_allow_html=True)
            st.markdown(f'<div data-marker="metric-value">{value}</div>', unsafe_allow_html=True)
            svg = _sparkline_svg(spark_values or [], TOKENS["chart-1"])
            if svg:
                st.markdown(svg, unsafe_allow_html=True)
            if delta_text:
                color = delta_color or TOKENS["text-muted"]
                st.markdown(f'<div data-marker="metric-delta" style="color:{color}">'
                            f'{delta_text}</div>', unsafe_allow_html=True)


def _render_exhausted_banner(exhausted_rate: float, exhausted: int, total_turns: int) -> None:
    """兜底率横幅：红绿灯三态（阈值与原逻辑一致），背景/边框/文字同色。"""
    if exhausted_rate < 0.05:
        color, label = TOKENS["accent-green"], "极低，系统能有效处理大多数请求"
    elif exhausted_rate < 0.15:
        color, label = TOKENS["accent-yellow"], "在合理范围内"
    else:
        color, label = TOKENS["accent-red"], "偏高，可能需要进一步优化"
    st.markdown(
        f'<div style="border:1px solid {color}; background:{_rgba(color, 0.08)};'
        f' color:{color}; padding:10px 16px; border-radius:6px;">'
        f'🛡️ 兜底回答率：{exhausted_rate * 100:.1f}% ({exhausted}/{total_turns} 轮)'
        f' — {label}</div>',
        unsafe_allow_html=True)


def _chart_response_time(store: MetricsStore, session_id: str) -> None:
    recent = store.get_session_recent(session_id, limit=20)
    if not recent:
        return
    df = pd.DataFrame(recent).groupby("turn_id", as_index=False).last()
    df = df[["turn_id", "response_time_ms"]].dropna()
    if df.empty:
        return
    x = alt.X("turn_id:O", title="轮次")
    y = alt.Y("response_time_ms:Q", title="响应时间 (ms)")
    line = alt.Chart(df).mark_line(color=TOKENS["chart-1"], strokeWidth=2).encode(
        x=x, y=y,
        tooltip=["turn_id", alt.Tooltip("response_time_ms:Q", title="响应时间(ms)", format=".0f")])
    area = alt.Chart(df).mark_area(color=TOKENS["chart-1"], opacity=0.12).encode(x=x, y=y)
    st.altair_chart(apply_dark_theme((area + line).properties(height=_CHART_HEIGHT)),
                    use_container_width=True, theme="streamlit")


def _chart_intent_distribution(store: MetricsStore, session_id: str) -> None:
    dist = store.get_session_intent_distribution(session_id)
    if not dist:
        return
    df = pd.DataFrame(dist)
    chart = alt.Chart(df).mark_arc(innerRadius=55, outerRadius=90).encode(
        theta=alt.Theta("count:Q", title=None),
        color=alt.Color("intent_code:N", title="意图",
                        scale=alt.Scale(range=[TOKENS[f"chart-{i}"] for i in range(1, 7)])),
        tooltip=["intent_code", alt.Tooltip("count:Q", title="轮次")],
    ).properties(height=_CHART_HEIGHT)
    st.altair_chart(apply_dark_theme(chart), use_container_width=True, theme="streamlit")


def _chart_stage_timing(store: MetricsStore, session_id: str) -> None:
    timing = store.get_session_stage_timing(session_id, limit=20)
    if not timing:
        return
    df = pd.DataFrame(timing).groupby("turn_id", as_index=False).last()
    stage_cols = list(_STAGE_LABELS)
    available = [c for c in stage_cols if c in df.columns and df[c].notna().any()]
    if not available:
        return
    long = (df[["turn_id"] + available].fillna(0)
            .melt(id_vars="turn_id", var_name="stage", value_name="耗时(ms)")
            .assign(stage=lambda d: d["stage"].map(_STAGE_LABELS)))
    chart = alt.Chart(long).mark_bar().encode(
        x=alt.X("turn_id:O", title="轮次"),
        y=alt.Y("耗时(ms):Q", title="耗时 (ms)"),
        color=alt.Color("stage:N", title="阶段",
                        scale=alt.Scale(domain=list(_STAGE_LABELS.values()),
                                        range=[TOKENS["chart-1"], TOKENS["chart-2"],
                                               TOKENS["chart-3"], TOKENS["chart-4"]])),
        tooltip=["turn_id", "stage", alt.Tooltip("耗时(ms):Q", format=".0f")],
    ).properties(height=_CHART_HEIGHT)
    st.altair_chart(apply_dark_theme(chart), use_container_width=True, theme="streamlit")


def render_dashboard(session_id: str, store: MetricsStore, user_id: str = "—") -> None:
    """全屏渲染指标看板。"""
    summary = store.get_session_summary(session_id)
    total_turns = summary.get("total_turns", 0)

    _render_title_bar(session_id, user_id)

    if total_turns == 0:
        st.markdown('<div data-marker="dashboard-empty">📊 暂无数据，请先进行对话</div>',
                    unsafe_allow_html=True)
        return

    # ── 计算指标值（与原逻辑一致）──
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

    # ── Sparkline 数据（近 ≤10 轮）──
    recent = store.get_session_recent(session_id, limit=20)
    resp_series = _turn_series(recent, "response_time_ms")[-10:]
    tok_series = _turn_series(recent, "total_tokens")[-10:]

    # ── 4 个霓虹指标卡片 ──
    cols = st.columns(4)
    _metric_card(cols[0], 0, "⏱ 响应时间", _format_ms(avg_response),
                 resp_delta, TOKENS["accent-green"], resp_series)
    _metric_card(cols[1], 1, "🔤 Token 消耗",
                 f"{avg_tokens:.0f}/轮" if avg_tokens else "—/轮",
                 tok_delta, TOKENS["accent-green"], tok_series)
    _metric_card(cols[2], 2, "❓ 引导率", f"{guidance_rate * 100:.1f}%",
                 f"{guidance_count}/{total_turns} 轮" if guidance_count else "无引导")
    _metric_card(cols[3], 3, "✅ 引导成功率",
                 f"{guidance_success * 100:.0f}%" if guidance_success is not None else "—",
                 f"{guidance_resolved}/{guidance_count}" if guidance_count else "—")

    # ── 兜底率横幅（红绿灯三态）──
    _render_exhausted_banner(exhausted_rate, exhausted, total_turns)

    # ── 3 图全宽纵向排列（决策 #14）；key 发出 .st-key-chart-*，CSS 由此锚定 ──
    with st.container(border=True, key="chart-resp"):
        st.markdown('<div data-marker="chart-title">📈 响应时间趋势</div>',
                    unsafe_allow_html=True)
        _chart_response_time(store, session_id)

    with st.container(border=True, key="chart-intent"):
        st.markdown('<div data-marker="chart-title">🍩 意图分布</div>',
                    unsafe_allow_html=True)
        _chart_intent_distribution(store, session_id)

    with st.container(border=True, key="chart-stage"):
        st.markdown('<div data-marker="chart-title">📊 各阶段耗时分解</div>',
                    unsafe_allow_html=True)
        _chart_stage_timing(store, session_id)
