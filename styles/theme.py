"""全局主题：TOKENS 为唯一颜色源，THEME_CSS 由 TOKENS 拼接生成。

导出：
- TOKENS      dict，22 个颜色 Token（唯一颜色源，审计 P2）
- THEME_CSS   str，注入页面的全部覆盖 CSS（选择器基线：Streamlit 1.60.0）
- APP_TITLE / APP_SUBTITLE / NAV_PAGES  顶栏文案常量
- inject_theme()            注入 THEME_CSS（set_page_config 之后、内容之前调用）
- apply_dark_theme(chart)   altair 六层深色配置
"""

import streamlit as st

APP_TITLE = "岗位智能体多轮上下文模块设计"
APP_SUBTITLE = "验证问题重构 + 全局状态 + 记忆模块在多轮对话中的可行性"
NAV_PAGES = ["对话界面", "指标看板"]

TOKENS = {
    # 背景层
    "bg-page": "#060d1a",
    "bg-card": "#0c1a2e",
    "bg-card-hover": "#112240",
    "bg-input": "#0a1628",
    # 边框与分割
    "border-card": "#1e3a5f",
    "border-accent": "#00d4ff",
    "border-glow": "rgba(0, 212, 255, 0.3)",
    # 文字
    "text-primary": "#e8f4ff",
    "text-secondary": "#8ba3c7",
    "text-muted": "#6d8db3",   # 审计 P1 提亮（原 #5a7a9e 仅 3.9:1）
    # 强调色
    "accent-cyan": "#00d4ff",
    "accent-green": "#00e676",
    "accent-yellow": "#ffd600",
    "accent-red": "#ff5252",
    "accent-purple": "#b388ff",
    "accent-orange": "#ff9100",
    # 图表色板（按顺序循环）
    "chart-1": "#00d4ff",
    "chart-2": "#00e676",
    "chart-3": "#ffd600",
    "chart-4": "#ff5252",
    "chart-5": "#b388ff",
    "chart-6": "#ff9100",
}


def _tokens_css() -> str:
    """由 TOKENS 生成 :root 变量块，保证与 Python 侧永远一致。"""
    lines = "\n".join(f"  --{name}: {value};" for name, value in TOKENS.items())
    return f":root {{\n{lines}\n}}"


# 选择器基线：Streamlit 1.60.0。一律用 [data-testid] / [data-marker] / .st-key-*
# 锚定，不用 :first-child 类裸位置选择器（spec §4.3）。
THEME_CSS = _tokens_css() + """
/* ═════ 全局主题 · 选择器基线 Streamlit 1.60.0 ═════ */

/* ── 基础底色与字体 ── */
.stApp { background-color: var(--bg-page); }
html, body, [class*="css"] { color: var(--text-primary); }
.stApp, body, html { font-family: system-ui, -apple-system, "Segoe UI", sans-serif; }

/* ── 隐藏默认 header / 菜单 / 页脚，主区顶部留白收紧 ── */
header[data-testid="stHeader"] { display: none; }
#MainMenu { visibility: hidden; }
footer { visibility: hidden; }
[data-testid="stMainBlockContainer"] { padding-top: 1rem; }

/* ── 可访问性：焦点可见 + 动效敏感 ── */
:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 2px; }
@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { transition: none !important; animation: none !important; }
}

/* ── 滚动条 ── */
::-webkit-scrollbar { width: 8px; height: 8px; }
::-webkit-scrollbar-track { background: transparent; }
::-webkit-scrollbar-thumb { background: var(--border-card); border-radius: 4px; }
::-webkit-scrollbar-thumb:hover { background: var(--border-accent); }

/* ── 通用卡片（st.container(border=True, key=...)）──
   1.60.0 无 stVerticalBlockBorderWrapper：border 经 emotion prop 直接画在
   stVerticalBlock 同名 div 上。锚定受控 .st-key-* 类；禁用
   [data-testid="stVerticalBlock"]:has()（会命中列/页面根等祖先块）。 */
.st-key-metric-card-0, .st-key-metric-card-1, .st-key-metric-card-2, .st-key-metric-card-3,
.st-key-chart-resp, .st-key-chart-intent, .st-key-chart-stage {
  background: var(--bg-card);
  border-color: var(--border-card) !important;
  border-radius: 6px;
  transition: border-color .15s ease, box-shadow .15s ease;
}
/* 图表卡片 hover：外发光（指标卡有独立 hover，见下方霓虹规则） */
.st-key-chart-resp:hover, .st-key-chart-intent:hover, .st-key-chart-stage:hover {
  border-color: var(--border-accent) !important;
  box-shadow: 0 0 12px var(--border-glow);
}

/* ── 按钮：默认=描边次按钮；type="primary"=青蓝实心主按钮 ── */
.stButton > button, .stFormSubmitButton > button {
  background: transparent;
  border: 1px solid var(--border-card);
  color: var(--text-secondary);
  border-radius: 6px;
  transition: all .15s ease;
}
.stButton > button:hover, .stFormSubmitButton > button:hover {
  background: transparent;
  border-color: var(--border-accent);
  color: var(--text-primary);
}
.stButton > button[kind="primary"], .stFormSubmitButton > button[kind="primary"] {
  background: var(--accent-cyan);
  border-color: var(--accent-cyan);
  color: var(--bg-page);
  font-weight: 600;
}
.stButton > button[kind="primary"]:hover { filter: brightness(1.15); }

/* ── 输入框 ── */
.stTextInput input, .stTextArea textarea, .stNumberInput input {
  background: var(--bg-input);
  border: 1px solid var(--border-card);
  color: var(--text-primary);
}
.stTextInput input::placeholder, .stTextArea textarea::placeholder { color: var(--text-muted); }
.stTextInput input:focus, .stTextArea textarea:focus, .stNumberInput input:focus {
  border-color: var(--border-accent);
  box-shadow: 0 0 8px var(--border-glow);
}

/* ── chat_input 三层覆盖（容器 / textarea / 发送按钮，spec §3.4）── */
[data-testid="stChatInput"] { background: transparent; border: none; }
[data-testid="stChatInput"] textarea {
  background: var(--bg-input);
  border: 1px solid var(--border-card);
  color: var(--text-primary);
}
[data-testid="stChatInput"] textarea::placeholder { color: var(--text-muted); }
[data-testid="stChatInput"] textarea:focus {
  border-color: var(--border-accent);
  box-shadow: 0 0 8px var(--border-glow);
}
[data-testid="stChatInput"] button {
  background: var(--bg-card);
  border: 1px solid var(--border-card);
}
[data-testid="stChatInput"] button:hover { border-color: var(--border-accent); }
[data-testid="stChatInput"] button svg { color: var(--text-secondary); }

/* ── 聊天气泡（用户=悬浮色，助手=卡片色；头像 testid 若版本不符在验收时调整）── */
[data-testid="stChatMessage"] {
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  border-radius: 6px;
}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background: var(--bg-card-hover);
}

/* ── tabs / expander / json / code ──
   1.60.0 为 react-aria tabs，无 data-baseweb：tab-list 以 role 锚定，
   选中下划线是 tab 内的 .react-aria-SelectionIndicator 条（非 border）。 */
[data-testid="stTabs"] [role="tablist"] {
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  border-radius: 6px;
  gap: 2px;
}
[data-testid="stTab"] { background: transparent; color: var(--text-secondary); }
[data-testid="stTab"][data-hovered] { color: var(--text-primary); }
[data-testid="stTab"][data-selected] { color: var(--text-primary); }
[data-testid="stTab"][data-selected] .react-aria-SelectionIndicator {
  background-color: var(--accent-cyan);
}
[data-testid="stExpander"] { background: var(--bg-card); border: 1px solid var(--border-card); }
[data-testid="stExpander"] summary { color: var(--text-secondary); }
[data-testid="stJson"] { background: var(--bg-input); border: 1px solid var(--border-card); }
pre { background: var(--bg-input); border: 1px solid var(--border-card); border-radius: 6px; }

/* ── selectbox 控件与下拉弹层 ──
   1.60.0 为 react-aria 浮层，无 baseweb select/popover：弹层锚定
   stSelectboxVirtualDropdown，选项为 [role="option"]（data-hovered 悬停态）。
   控件外框无独立 testid，用 :has(> input) 在 testid 作用域内精确命中
   唯一直接包裹 input 的框（无 :has 时仅退化回原生深色，弹层样式不受影响）。 */
[data-testid="stSelectbox"] div:has(> input) {
  background: var(--bg-input);
  border-color: var(--border-card);
}
[data-testid="stSelectbox"] div:has(> input):focus-within {
  border-color: var(--border-accent);
}
[data-testid="stSelectboxVirtualDropdown"] {
  background: var(--bg-card);
  border: 1px solid var(--border-card);
}
[data-testid="stSelectboxVirtualDropdown"] [role="option"] {
  background: var(--bg-card);
  color: var(--text-primary);
}
[data-testid="stSelectboxVirtualDropdown"] [role="option"][data-hovered],
[data-testid="stSelectboxVirtualDropdown"] [role="option"][data-focused] {
  background: var(--bg-card-hover);
}
[data-testid="stSelectboxVirtualDropdown"] [role="option"][aria-selected="true"] {
  background: var(--accent-cyan);
  color: var(--bg-page);
}

/* ── 侧边栏（含折叠按钮与收起态控件深色化，验收时确认遮罩无白色残块）── */
[data-testid="stSidebar"] {
  background: var(--bg-card);
  border-right: 1px solid var(--border-card);
}
[data-testid="stSidebar"] :is(h2, h3) {
  font-size: 11px;
  color: var(--text-muted);
  letter-spacing: 1px;
  text-transform: none;
}
/* 1.60.0 无 stSidebarCollapsedControl：收起态展开按钮为 stExpandSidebarButton
   （testid 直接在 button 上）；折叠按钮 testid 仍在外层包裹元素上。 */
[data-testid="stSidebarCollapseButton"] button,
[data-testid="stExpandSidebarButton"] {
  background: var(--bg-card);
  color: var(--text-secondary);
}

/* ── altair tooltip（Vega-Lite 无 config 入口，走 CSS）── */
.vg-tooltip {
  background: var(--bg-card) !important;
  color: var(--text-primary) !important;
  border: 1px solid var(--border-card) !important;
  border-radius: 6px;
  box-shadow: 0 0 12px var(--border-glow);
}

/* ── 顶部导航栏（锚点：st.container(key="topbar") 发出的 .st-key-topbar，
      单一元素；旧 :has() 锚点会命中块/元素容器/markdown 容器三层嵌套）── */
div.st-key-topbar {
  position: sticky;
  top: 0;
  z-index: 999990;
  min-height: 56px;                          /* 审计 P2：允许放大字体时撑高 */
  background: var(--bg-card);                /* 必须不透明，滚动不透出内容 */
  border-bottom: 1px solid var(--border-card);
  margin: 0 -1rem;                           /* 抵消主区左右 padding，视觉全宽 */
  width: calc(100% + 2rem);
  padding: 8px 24px;
}
[data-marker="topbar-title"] {
  font-size: 16px; font-weight: 700; color: var(--text-primary); line-height: 1.3;
}
[data-marker="topbar-subtitle"] { font-size: 12px; color: var(--text-muted); }
[data-marker="topbar-chip"] {
  border: 1px solid var(--accent-cyan);
  color: var(--text-secondary);
  font-size: 12px; line-height: 20px; padding: 0 10px; border-radius: 999px;
  text-align: center; white-space: nowrap;
}

/* ── 指标看板 ── */
[data-marker="dashboard-heading"] {
  font-size: 24px; text-align: center; color: var(--accent-cyan);
  text-shadow: 0 0 10px var(--border-glow); margin: 4px 0;
}
[data-marker="dashboard-heading"]::before,
[data-marker="dashboard-heading"]::after {
  content: ""; display: inline-block; width: 80px; height: 1px;
  vertical-align: middle; margin: 0 16px;
}
[data-marker="dashboard-heading"]::before { background: linear-gradient(90deg, transparent, var(--accent-cyan)); }
[data-marker="dashboard-heading"]::after { background: linear-gradient(90deg, var(--accent-cyan), transparent); }
[data-marker="dashboard-meta"] { text-align: right; font-size: 12px; color: var(--text-muted); }
[data-marker="dashboard-empty"] { text-align: center; color: var(--text-muted); padding: 48px 0; }

/* 霓虹指标卡：青蓝边框 + 内发光 + 四角 L 装饰（8 段渐变，零额外 DOM）。
   锚定卡片容器的受控 key（metric-card-0..3），不用 :has() 上溯祖先块。 */
.st-key-metric-card-0, .st-key-metric-card-1, .st-key-metric-card-2, .st-key-metric-card-3 {
  border-color: var(--border-accent) !important;
  box-shadow: inset 0 0 20px color-mix(in srgb, var(--accent-cyan) 5%, transparent), 0 0 8px var(--border-glow);
  background-image:
    linear-gradient(var(--accent-cyan), var(--accent-cyan)),
    linear-gradient(var(--accent-cyan), var(--accent-cyan)),
    linear-gradient(var(--accent-cyan), var(--accent-cyan)),
    linear-gradient(var(--accent-cyan), var(--accent-cyan)),
    linear-gradient(var(--accent-cyan), var(--accent-cyan)),
    linear-gradient(var(--accent-cyan), var(--accent-cyan)),
    linear-gradient(var(--accent-cyan), var(--accent-cyan)),
    linear-gradient(var(--accent-cyan), var(--accent-cyan));
  background-repeat: no-repeat;
  background-size: 14px 2px, 2px 14px, 14px 2px, 2px 14px,
                   14px 2px, 2px 14px, 14px 2px, 2px 14px;
  background-position: top left, top left, top right, top right,
                       bottom left, bottom left, bottom right, bottom right;
}
/* 指标卡 hover：保留内发光、仅加强外发光（阴影叠加而非整体替换） */
.st-key-metric-card-0:hover, .st-key-metric-card-1:hover,
.st-key-metric-card-2:hover, .st-key-metric-card-3:hover {
  box-shadow: inset 0 0 20px color-mix(in srgb, var(--accent-cyan) 5%, transparent), 0 0 12px var(--border-glow);
}
[data-marker="metric-label"] { font-size: 13px; color: var(--text-secondary); }
[data-marker="metric-value"] {
  font-size: 32px; font-weight: 700; color: var(--accent-cyan);
  font-family: "JetBrains Mono", "Consolas", "Menlo", monospace;
  white-space: nowrap;                     /* spec §3.6：1280px 不折行 */
  line-height: 1.2;
}
[data-marker="metric-delta"] { font-size: 12px; }
[data-marker="chart-title"] {
  font-size: 14px; color: var(--text-secondary);
  border-left: 3px solid var(--accent-cyan); padding-left: 8px; margin-bottom: 8px;
}

/* ── 对话页列标题装饰（对话窗口 / 调试面板，左青蓝竖条）── */
[data-testid="stColumn"] :is(h3, h4) {
  color: var(--text-secondary);
  border-left: 3px solid var(--accent-cyan);
  padding-left: 8px;
}
"""


def inject_theme() -> None:
    """注入 THEME_CSS。在 set_page_config 之后、任何内容渲染之前调用。"""
    st.markdown(f"<style>{THEME_CSS}</style>", unsafe_allow_html=True)


def apply_dark_theme(chart):
    """六层覆盖：view / axis / legend / title / mark / tooltip(见 CSS 层)。色值全部取自 TOKENS 单一源。"""
    T = TOKENS
    return (
        chart.configure_view(stroke="transparent", fill="transparent")  # 背景透明，透出卡片底
             .configure_axis(labelColor=T["text-muted"], titleColor=T["text-secondary"],
                             domainColor=T["border-card"], tickColor=T["border-card"],
                             gridColor="rgba(255,255,255,0.05)")
             .configure_legend(labelColor=T["text-secondary"], titleColor=T["text-secondary"],
                               fillColor="transparent", strokeColor="transparent",  # 环形图图例无白底
                               orient="right")
             .configure_title(color=T["text-primary"])
             .configure_mark(color=T["accent-cyan"])  # 默认色；各图实际颜色由 encode 指定
    )


def _goto(page: str) -> None:
    st.session_state.page = page


def render_top_bar(current_page: str) -> None:
    """渲染全宽粘性顶栏：左标题区，右「处理中…」chip + 两个导航按钮。"""
    with st.container(key="topbar"):
        st.markdown('<div data-marker="topbar"></div>', unsafe_allow_html=True)
        left, right = st.columns([3, 2])
        with left:
            st.markdown(
                f'<div data-marker="topbar-title">◈ {APP_TITLE}</div>'
                f'<div data-marker="topbar-subtitle">{APP_SUBTITLE}</div>',
                unsafe_allow_html=True)
        with right:
            cols = st.columns(3)
            if st.session_state.get("processing"):
                with cols[0]:
                    st.markdown('<div data-marker="topbar-chip">处理中…</div>',
                                unsafe_allow_html=True)
            for i, page in enumerate(NAV_PAGES):
                with cols[i + 1]:
                    st.button(page,
                              key=f"nav_{page}",
                              on_click=_goto, args=(page,),
                              type="primary" if page == current_page else "secondary",
                              use_container_width=True)
