# 前端样式改造 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将「对话界面」与「指标看板」两页从 Streamlit 默认浅色改造为深色科技风大屏视觉：统一配色 Token、固定顶部导航栏（方案A）、霓虹指标卡 + altair 深色图表，纯视觉层改造不破坏任何现有功能。

**Architecture:** 新建 `styles/theme.py` 作为唯一颜色源（`TOKENS` dict 同时生成 `THEME_CSS` 与 altair 配置），经 `inject_theme()` 注入；真实 `st.button` + sticky CSS 实现顶部导航（`on_click` 写 `st.session_state.page`，沿用现有路由 key）；对话渲染原样搬迁到 `ui/chat_view.py`；看板图表迁移为显式 altair。

**Tech Stack:** Python 3.11+，Streamlit 1.60.0（venv 内），altair 6.2.2（随 Streamlit 自带），pandas；`streamlit.testing.v1.AppTest` 做冒烟测试。

**设计文档（唯一事实来源）：** `docs/superpowers/specs/2026-08-25-frontend-style-redesign.md`（下称 spec，§编号引用该文档）。

## Global Constraints

- Streamlit **1.60.0**（当前 venv）；`requirements.txt` **零改动**，不引入任何新依赖（altair 已随 Streamlit 安装；plotly 未安装、禁止引入）
- 颜色只允许两个来源：CSS 里 `var(--xxx)`、Python 里 `styles.theme.TOKENS[...]`；**禁止硬编码 hex**（`.streamlit/config.toml [theme]` 的兜底底色是唯一例外）
- `MetricsStore` 全部查询方法与看板**数据计算逻辑一字不改**；`get_session_cumulative_tokens` 数据层保留，仅删除「累积 Token 对比」图的渲染（决策 #14）
- 侧边栏三组功能（当前用户 / 会话管理 / 场景快速测试）**原样保留**；不新增导航功能项、不加 Pipeline 拓扑图（决策 #1、#2、#8）
- 全部 CSS 集中在 `styles/theme.py` 的 `THEME_CSS`；选择器以 `[data-testid]` / 自置 `[data-marker]` 锚定，**禁用 `:first-child` 类裸位置选择器**（spec §4.3）；CSS 顶部带选择器基线版本注释
- 改到被 import 的本地模块（`styles/`、`ui/`）后，`streamlit run` **必须重启**才生效（热重载对本地模块无效）
- 提交信息风格：`feat/fix/test(style): 中文描述`

---

### Task 1: 主题基底 —— `styles/theme.py`（TOKENS / THEME_CSS / inject_theme / apply_dark_theme）

**Files:**
- Create: `styles/__init__.py`
- Create: `styles/theme.py`
- Test: `tests/test_theme.py`

**Interfaces:**
- Consumes: 无
- Produces: `TOKENS`（dict，22 个颜色）、`THEME_CSS`（str）、`APP_TITLE` / `APP_SUBTITLE` / `NAV_PAGES`（str / str / list[str]）、`inject_theme() -> None`、`apply_dark_theme(chart)`（接收 altair 图表，返回加了深色 config 的图表）。Task 3 会在本文件追加 `render_top_bar`；Task 4 会 import `TOKENS` 与 `apply_dark_theme`。

- [ ] **Step 1: 写失败测试 `tests/test_theme.py`**

```python
"""styles/theme.py 单元测试：Token 完整性 + apply_dark_theme 深色配置。"""

from pathlib import Path

import altair as alt
import pandas as pd

from styles.theme import TOKENS, THEME_CSS, apply_dark_theme

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"

EXPECTED_TOKENS = [
    "bg-page", "bg-card", "bg-card-hover", "bg-input",
    "border-card", "border-accent", "border-glow",
    "text-primary", "text-secondary", "text-muted",
    "accent-cyan", "accent-green", "accent-yellow", "accent-red",
    "accent-purple", "accent-orange",
    "chart-1", "chart-2", "chart-3", "chart-4", "chart-5", "chart-6",
]


def test_tokens_dict_has_all_22_entries():
    assert len(TOKENS) == 22
    for name in EXPECTED_TOKENS:
        assert name in TOKENS, f"缺少 Token: {name}"


def test_theme_css_defines_every_token():
    css = THEME_CSS.replace(" ", "").replace("\n", "")
    for name in EXPECTED_TOKENS:
        expected = f"--{name}:{TOKENS[name].replace(' ', '')}"
        assert expected in css, f"THEME_CSS 缺少变量定义: --{name}"


def test_muted_token_is_lightened_for_aa():
    # 审计 P1：原 #5a7a9e 对卡片底仅 3.9:1，提亮后 5.1:1
    assert TOKENS["text-muted"] == "#6d8db3"


def test_apply_dark_theme_config():
    chart = (alt.Chart(pd.DataFrame({"x": [1, 2], "y": [1, 2]}))
             .mark_line().encode(x="x", y="y"))
    cfg = apply_dark_theme(chart).to_dict().get("config", {})
    assert cfg["view"]["fill"] == "transparent"
    assert cfg["axis"]["labelColor"] == TOKENS["text-muted"]
    assert cfg["axis"]["titleColor"] == TOKENS["text-secondary"]
    assert cfg["legend"]["fillColor"] == "transparent"
    assert cfg["legend"]["orient"] == "right"
    assert cfg["title"]["color"] == TOKENS["text-primary"]
```

- [ ] **Step 2: 运行，确认失败**

Run: `python -m pytest tests/test_theme.py -v`（项目 venv）
Expected: FAIL，`ModuleNotFoundError: No module named 'styles'`

- [ ] **Step 3: 创建 `styles/__init__.py`**（空文件）

- [ ] **Step 4: 实现 `styles/theme.py`**

```python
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


# 选择器基线：Streamlit 1.60.0。一律用 [data-testid] / [data-marker] 锚定，
# 不用 :first-child 类裸位置选择器（spec §4.3）。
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

/* ── 通用卡片（st.container(border=True)）── */
[data-testid="stVerticalBlockBorderWrapper"] {
  background: var(--bg-card);
  border-color: var(--border-card) !important;
  border-radius: 6px;
  transition: border-color .15s ease, box-shadow .15s ease;
}
[data-testid="stVerticalBlockBorderWrapper"]:hover {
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

/* ── tabs / expander / json / code ── */
.stTabs [data-baseweb="tab-list"] {
  background: var(--bg-card);
  border: 1px solid var(--border-card);
  border-radius: 6px;
  gap: 2px;
}
.stTabs [data-baseweb="tab"] { background: transparent; color: var(--text-secondary); }
.stTabs [data-baseweb="tab"]:hover { color: var(--text-primary); }
.stTabs [data-baseweb="tab"][aria-selected="true"] {
  color: var(--text-primary);
  border-bottom-color: var(--accent-cyan);
}
[data-testid="stExpander"] { background: var(--bg-card); border: 1px solid var(--border-card); }
[data-testid="stExpander"] summary { color: var(--text-secondary); }
[data-testid="stJson"] { background: var(--bg-input); border: 1px solid var(--border-card); }
pre { background: var(--bg-input); border: 1px solid var(--border-card); border-radius: 6px; }

/* ── selectbox 下拉弹层 ── */
.stSelectbox [data-baseweb="select"] > div {
  background: var(--bg-input);
  border-color: var(--border-card);
}
[data-baseweb="popover"] { background: var(--bg-card); border: 1px solid var(--border-card); }
[data-baseweb="popover"] li { background: var(--bg-card); color: var(--text-primary); }
[data-baseweb="popover"] li:hover { background: var(--bg-card-hover); }
[data-baseweb="popover"] li[aria-selected="true"] {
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
[data-testid="stSidebarCollapseButton"] button,
[data-testid="stSidebarCollapsedControl"] button {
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
```

- [ ] **Step 5: 运行测试，确认通过**

Run: `python -m pytest tests/test_theme.py -v`
Expected: 4 个测试全部 PASS

- [ ] **Step 6: 提交**

```bash
git add styles/__init__.py styles/theme.py tests/test_theme.py
git commit -m "feat(style): 新增全局主题模块（TOKENS 单一色源 + THEME_CSS + altair 深色配置）"
```

---

### Task 2: 主题基底接入 —— config.toml `[theme]` + app.py 注入 + 标题迁移

**Files:**
- Modify: `.streamlit/config.toml`
- Modify: `app.py:1-32`
- Test: `tests/test_theme.py`（追加）

**Interfaces:**
- Consumes: Task 1 的 `APP_TITLE`、`inject_theme()`
- Produces: app.py 新的启动序列（`page` 初始化 → `set_page_config(page_title=…当前页)` → `inject_theme()`），供 Task 3 在其后插入 `render_top_bar`

- [ ] **Step 1: 追加失败测试到 `tests/test_theme.py`**

```python
from streamlit.testing.v1 import AppTest


def test_config_toml_has_dark_theme():
    toml_path = Path(__file__).resolve().parent.parent / ".streamlit" / "config.toml"
    content = toml_path.read_text(encoding="utf-8")
    assert 'base = "dark"' in content
    assert 'primaryColor = "#00d4ff"' in content
    assert 'backgroundColor = "#060d1a"' in content
    assert 'secondaryBackgroundColor = "#0c1a2e"' in content
    assert 'textColor = "#e8f4ff"' in content


def test_app_boots_without_exception():
    at = AppTest.from_file(str(APP_PATH), default_timeout=30)
    at.run()
    assert not at.exception
```

- [ ] **Step 2: 运行，确认失败**

Run: `python -m pytest tests/test_theme.py::test_config_toml_has_dark_theme -v`
Expected: FAIL（config.toml 无 `[theme]` 块）

- [ ] **Step 3: 追加 `.streamlit/config.toml`**

在文件末尾追加（现有 `[browser]` / `[server]` 块不动）：

```toml
[theme]
base = "dark"
primaryColor = "#00d4ff"
backgroundColor = "#060d1a"
secondaryBackgroundColor = "#0c1a2e"
textColor = "#e8f4ff"
```

- [ ] **Step 4: 改 `app.py` 头部**

将 `app.py` 的第 1–32 行（从 `import streamlit as st` 到 `st.sidebar.selectbox(...)` 之前）替换为：

```python
import streamlit as st
import json
from pipeline.orchestrator import Pipeline
from scenarios import SCENARIOS
from styles.theme import APP_TITLE, inject_theme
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
```

变更点：
- 删除原第 11–12 行 `st.title("多轮上下文对话 Demo")` 与 `st.caption(...)`（标题迁入顶栏，Task 3）
- 原第 9 行 `set_page_config(page_title="多轮上下文 Demo", ...)` 改为带当前页的动态标题
- 原第 27–28 行 `if "page" not in ...` 上移到 `set_page_config` 之前
- 新增 `from styles.theme import APP_TITLE, inject_theme` 与 `inject_theme()` 调用

- [ ] **Step 5: 运行测试，确认通过**

Run: `python -m pytest tests/test_theme.py -v`
Expected: 全部 PASS（含原有 4 个 + 新增 2 个）

- [ ] **Step 6: 手工自检**

`streamlit run app.py`（若已有服务必须重启）。确认：页面已是深色底、无白闪；浏览器标签标题为「岗位智能体多轮上下文模块设计 · 对话界面」；页面顶部不再有旧的 `st.title`/`st.caption`；两页切换（此时仍用侧边栏 radio）功能正常。

- [ ] **Step 7: 提交**

```bash
git add .streamlit/config.toml app.py tests/test_theme.py
git commit -m "feat(style): 接入深色主题基底（config.toml [theme] + inject_theme + 动态页面标题）"
```

---

### Task 3: 顶部导航栏 —— `render_top_bar` + sticky CSS + 删除侧边栏 radio

**Files:**
- Modify: `styles/theme.py`（追加顶栏 CSS 与 `render_top_bar`）
- Modify: `app.py`（调用 `render_top_bar`；删除 `st.sidebar.radio("导航", ...)` 及其注释行）
- Test: `tests/test_theme.py`（追加）

**Interfaces:**
- Consumes: Task 1 的 `NAV_PAGES`、`APP_TITLE`、`APP_SUBTITLE`；Task 2 的 app.py 启动序列
- Produces: `render_top_bar(current_page: str) -> None` —— 渲染全宽粘性顶栏（标题/副标题 + 「处理中…」chip + 两个导航按钮），切换靠 `on_click` 写 `st.session_state.page`

- [ ] **Step 1: 追加失败测试到 `tests/test_theme.py`**

```python
def test_radio_navigation_removed():
    at = AppTest.from_file(str(APP_PATH), default_timeout=30)
    at.run()
    assert len(at.radio) == 0, "侧边栏 radio 导航应已删除"


def test_top_bar_buttons_switch_pages():
    at = AppTest.from_file(str(APP_PATH), default_timeout=30)
    at.run()
    assert not at.exception
    # 两个导航按钮存在
    at.button(key="nav_对话界面")
    at.button(key="nav_指标看板")
    # 切到指标看板
    at.button(key="nav_指标看板").click().run()
    assert not at.exception
    assert at.session_state["page"] == "指标看板"
    # 切回对话界面
    at.button(key="nav_对话界面").click().run()
    assert not at.exception
    assert at.session_state["page"] == "对话界面"


def test_chat_page_renders_chat_input():
    at = AppTest.from_file(str(APP_PATH), default_timeout=30)
    at.run()
    assert not at.exception
    assert len(at.chat_input) == 1
```

- [ ] **Step 2: 运行，确认失败**

Run: `python -m pytest tests/test_theme.py -v`
Expected: 3 个新测试 FAIL（`nav_*` 按钮不存在；`at.radio` 非空）

- [ ] **Step 3: 在 `styles/theme.py` 的 `THEME_CSS` 字符串末尾（收尾 `\"\"\"` 之前）追加顶栏 CSS**

```css
/* ── 顶部导航栏（锚点：容器内 [data-marker="topbar"]；:has 需 Chrome/Edge 105+，
      实测不兼容时回退基于 key 的属性链）── */
div:has(> div [data-marker="topbar"]) {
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
```

- [ ] **Step 4: 在 `styles/theme.py` 末尾追加 `render_top_bar`**

```python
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
```

- [ ] **Step 5: 接入 `app.py`**

在 `inject_theme()` 调用之后、`# ── 初始化 ──` 块结束（`session_id = st.session_state.session_id` 行）之后，加一行：

```python
from styles.theme import APP_TITLE, inject_theme, render_top_bar   # 合并原 import
...
render_top_bar(st.session_state.page)
```

并删除文件中的侧边栏导航两行：

```python
# ── 页面切换 ──
st.sidebar.radio("导航", ["对话界面", "指标看板"], key="page")
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `python -m pytest tests/test_theme.py -v`
Expected: 全部 PASS

- [ ] **Step 7: 全量回归**

Run: `python -m pytest -v`
Expected: 全部 PASS（无存量测试回归）

- [ ] **Step 8: 浏览器手工自检（重启服务后）**

打开 `streamlit run app.py`，检查：
- 顶栏吸顶、全宽、不透明；滚动长页面时内容不从顶栏透出
- 左：◈ 标题 + 副标题；右：两按钮。当前页=青蓝实心，另一页=透明描边，**均无下划线**
- 点击切换两页正常，无整页白闪
- DevTools 确认 `div:has(> div [data-marker="topbar"])` 命中顶栏容器；若未命中（浏览器不支持 `:has` 或 DOM 结构不符），按 spec §10 回退方案改为基于 `[data-testid]` + key 的属性链，并同步更新本 CSS 注释
- 若顶栏左右与页面内容没对齐，微调 `margin: 0 -1rem` 与 `width: calc(100% + 2rem)` 中的 padding 值（以 1.60.0 实际 `stMainBlockContainer` padding 为准）
- 触发一次对话，Pipeline 处理期间顶栏右侧出现「处理中…」chip；浏览器标签标题含当前页名

- [ ] **Step 9: 提交**

```bash
git add styles/theme.py app.py tests/test_theme.py
git commit -m "feat(style): 顶部导航栏（方案A）替换侧边栏 radio，sticky 吸顶 + 处理中 chip"
```

---

### Task 4: 指标看板 —— 发光标题栏 + 霓虹卡片（Sparkline）+ 横幅 + 3 图 altair 纵向

**Files:**
- Modify: `metrics/metrics_dashboard.py`（整体重写渲染层；数据计算逻辑不变）
- Modify: `app.py`（`render_dashboard` 调用加 `user_id` 参数）
- Modify: `styles/theme.py`（THEME_CSS 追加看板 CSS）
- Create: `tests/test_dashboard_visual.py`

**Interfaces:**
- Consumes: Task 1 的 `TOKENS`、`apply_dark_theme`；`MetricsStore` 的 `get_session_summary(session_id)` / `get_session_recent(session_id, limit)` / `get_session_intent_distribution(session_id)`（返回 `[{intent_code, count}]`）/ `get_session_stage_timing(session_id, limit)`（同 recent 全字段）——**全部不改**
- Produces: `render_dashboard(session_id: str, store: MetricsStore, user_id: str = "—") -> None`（新签名，多一个 `user_id`）；模块内私有函数 `_rgba(hex_color, alpha) -> str`、`_sparkline_svg(values, color, width=120, height=24) -> str | None`

- [ ] **Step 1: 写失败测试 `tests/test_dashboard_visual.py`**

```python
"""metrics/metrics_dashboard.py 视觉层单元测试（数据逻辑不变，由既有测试覆盖）。"""

import inspect

from metrics.metrics_dashboard import _rgba, _sparkline_svg, render_dashboard
from styles.theme import TOKENS


def test_rgba_converts_hex():
    assert _rgba("#00d4ff", 0.08) == "rgba(0, 212, 255, 0.08)"


def test_sparkline_hidden_with_less_than_two_points():
    assert _sparkline_svg([], TOKENS["chart-1"]) is None
    assert _sparkline_svg([1.0], TOKENS["chart-1"]) is None
    assert _sparkline_svg([None, 1.0], TOKENS["chart-1"]) is None


def test_sparkline_renders_polyline():
    svg = _sparkline_svg([3.0, 1.0, 2.0], TOKENS["chart-1"])
    assert svg is not None
    assert "<svg" in svg and "<polyline" in svg
    assert 'aria-hidden="true"' in svg
    assert 'height="24"' in svg
    assert TOKENS["chart-1"] in svg


def test_cumulative_token_chart_removed():
    src = inspect.getsource(render_dashboard)
    assert "cumulative_tokens" not in src
    assert "累积 Token" not in src
```

- [ ] **Step 2: 运行，确认失败**

Run: `python -m pytest tests/test_dashboard_visual.py -v`
Expected: FAIL，`ImportError: cannot import name '_rgba'`

- [ ] **Step 3: 在 `styles/theme.py` 的 `THEME_CSS` 末尾追加看板 CSS**

```css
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

/* 霓虹指标卡：青蓝边框 + 内发光 + 四角 L 装饰（8 段渐变，零额外 DOM） */
[data-testid="stVerticalBlockBorderWrapper"]:has([data-marker="metric-card"]) {
  border-color: var(--border-accent) !important;
  box-shadow: inset 0 0 20px rgba(0,212,255,0.05), 0 0 8px var(--border-glow);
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
```

- [ ] **Step 4: 整体重写 `metrics/metrics_dashboard.py`**

```python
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

_CHART_HEIGHT = 220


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


def _metric_card(col, label, value, delta_text, delta_color=None, spark_values=None):
    """渲染单个霓虹指标卡片。"""
    with col:
        with st.container(border=True):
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
    _metric_card(cols[0], "⏱ 响应时间", _format_ms(avg_response),
                 resp_delta, TOKENS["accent-green"], resp_series)
    _metric_card(cols[1], "🔤 Token 消耗",
                 f"{avg_tokens:.0f}/轮" if avg_tokens else "—/轮",
                 tok_delta, TOKENS["accent-green"], tok_series)
    _metric_card(cols[2], "❓ 引导率", f"{guidance_rate * 100:.1f}%",
                 f"{guidance_count}/{total_turns} 轮" if guidance_count else "无引导")
    _metric_card(cols[3], "✅ 引导成功率",
                 f"{guidance_success * 100:.0f}%" if guidance_success is not None else "—",
                 f"{guidance_resolved}/{guidance_count}" if guidance_count else "—")

    # ── 兜底率横幅（红绿灯三态）──
    _render_exhausted_banner(exhausted_rate, exhausted, total_turns)

    # ── 3 图全宽纵向排列（决策 #14）──
    with st.container(border=True):
        st.markdown('<div data-marker="chart-title">📈 响应时间趋势</div>',
                    unsafe_allow_html=True)
        _chart_response_time(store, session_id)

    with st.container(border=True):
        st.markdown('<div data-marker="chart-title">🍩 意图分布</div>',
                    unsafe_allow_html=True)
        _chart_intent_distribution(store, session_id)

    with st.container(border=True):
        st.markdown('<div data-marker="chart-title">📊 各阶段耗时分解</div>',
                    unsafe_allow_html=True)
        _chart_stage_timing(store, session_id)
```

- [ ] **Step 5: 更新 `app.py` 中的调用**

```python
# 原：
    render_dashboard(st.session_state.session_id, pipeline.metrics_store)
# 改为：
    render_dashboard(st.session_state.session_id, pipeline.metrics_store,
                     st.session_state.sim_user)
```

- [ ] **Step 6: 运行测试，确认通过**

Run: `python -m pytest tests/test_dashboard_visual.py tests/test_theme.py -v`
Expected: 全部 PASS

- [ ] **Step 7: 全量回归**

Run: `python -m pytest -v`
Expected: 全部 PASS（metrics 既有测试不受影响——数据逻辑未动）

- [ ] **Step 8: 浏览器手工自检（重启服务后）**

先在对话界面跑一两轮（或点一个场景按钮），再切到指标看板，检查：
- 发光标题栏居中「指标看板」+ 两侧渐隐线；右上角时间 / Session 短号 / 用户（`--text-muted` 小字）
- 4 张霓虹卡：青蓝边框、内发光、四角 L 装饰、32px 等宽青蓝大数字；响应时间/Token 卡有 Sparkline；数据 <2 轮时 Sparkline 不出现
- 兜底横幅颜色随阈值变化（绿 <5% / 黄 <15% / 红）
- 3 图自上而下纵向全宽：折线+面积、环形（图例右侧无白底）、堆叠柱；坐标轴/图例/背景无浅色残留；悬停 tooltip 深色
- 图表空数据时只显示图题、不报错
- 原「累积 Token 消耗对比」图不再出现

- [ ] **Step 9: 提交**

```bash
git add metrics/metrics_dashboard.py app.py styles/theme.py tests/test_dashboard_visual.py
git commit -m "feat(style): 指标看板深色化（霓虹卡片 + Sparkline + 横幅红绿灯 + 3 图 altair 纵向）"
```

---

### Task 5: 对话界面搬迁 —— `ui/chat_view.py` + app.py 瘦身

**Files:**
- Create: `ui/__init__.py`
- Create: `ui/chat_view.py`
- Modify: `app.py`（路由块替换；删除已搬走的渲染代码）

**Interfaces:**
- Consumes: Task 2/3 改造后的 `app.py`；`Pipeline`、`InteractionState`
- Produces: `render_chat_page(pipeline, session_id: str) -> None` —— 左 3/5 聊天窗口（历史 + 点选按钮 + chat_input）、右 2/5 调试面板（4 tab），逻辑与原 app.py 逐行一致

- [ ] **Step 1: 创建 `ui/__init__.py`**（空文件）

- [ ] **Step 2: 创建 `ui/chat_view.py`**（从原 `app.py` 第 34–64 行 `_render_selection` 与第 72–181 行对话/调试渲染**原样搬迁**，仅将 `_render_selection` 的 `pipeline` 闭包依赖改为显式参数）

```python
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
```

- [ ] **Step 3: 改 `app.py`**

新增 import：`from ui.chat_view import render_chat_page`。

将现有路由块（从 `# ── 页面路由 ──` 到调试面板 `with tab4: ...` 结束，即原第 67–181 行的全部内容）替换为：

```python
# ── 页面路由 ──
if st.session_state.page == "指标看板":
    # 全屏渲染指标看板
    render_dashboard(st.session_state.session_id, pipeline.metrics_store,
                     st.session_state.sim_user)
else:
    # 对话界面
    render_chat_page(pipeline, session_id)
```

文件其余部分（用户切换清空历史逻辑、侧边栏会话管理与场景快速测试）**一字不动**。

- [ ] **Step 4: 运行全量测试**

Run: `python -m pytest -v`
Expected: 全部 PASS（AppTest 冒烟会覆盖搬迁后的启动与导航）

- [ ] **Step 5: 浏览器手工自检（重启服务后）**

逐条验证（对应 spec §8 功能保留清单的对话侧条目）：
- 对话输入/发送正常，用户/助手气泡深浅有区分，调试详情 expander 可展开
- 触发客户歧义场景：A./B. 候选按钮出现且可点选；处理中候选按钮禁用
- 场景按钮批量执行正常，遇点选中断
- 调试面板 4 个 tab：全局状态 JSON、记忆模块按轮次查询、处理历史倒序、长期记忆
- 侧边栏：用户切换清空历史并提示；新建会话重置；7 个场景按钮齐全
- 列标题「对话窗口」「调试面板」可见

- [ ] **Step 6: 提交**

```bash
git add ui/__init__.py ui/chat_view.py app.py
git commit -m "refactor(style): 对话渲染搬迁至 ui/chat_view.py（逻辑零改动）"
```

---

### Task 6: 验收收尾 —— 对照参考图 + 列标题装饰 + detector + polish

**Files:**
- Modify: `styles/theme.py`（THEME_CSS 追加列标题装饰 CSS）
- 验收只读：`参考资料/界面样式1.png`、`参考资料/界面样式2.jpeg`、spec §9

**Interfaces:**
- Consumes: Task 1–5 全部产物
- Produces: 通过 spec §9 全部验收项；最终提交

- [ ] **Step 1: 在 `styles/theme.py` 的 `THEME_CSS` 末尾追加列标题装饰（spec §5.2）**

```css
/* ── 对话页列标题装饰（对话窗口 / 调试面板，左青蓝竖条）── */
[data-testid="stColumn"] :is(h3, h4) {
  color: var(--text-secondary);
  border-left: 3px solid var(--accent-cyan);
  padding-left: 8px;
}
```

- [ ] **Step 2: 全量测试**

Run: `python -m pytest -v`
Expected: 全部 PASS

- [ ] **Step 3: 浏览器逐条过 spec §9 验收清单（重启服务后）**

按设计文档第九节逐条勾选，重点核对：
- 两页无任何白色残留区域（含 vega tooltip、图例、侧边栏 toggle 与展开遮罩、selectbox 弹层）
- 焦点态：Tab 键遍历按钮/输入框/输入框，均有青蓝 `:focus-visible` 轮廓
- 浏览器开发者工具模拟 `prefers-reduced-motion: reduce`，发光/hover 过渡消失
- 1280px 窗口宽度下指标大数字不折行
- 逐区域对照 `参考资料/界面样式1.png`（对话页结构）与 `参考资料/界面样式2.jpeg`（看板结构 + 霓虹卡片语言），配色对照 spec §3.1 Token 表
- 手工过一遍 spec §8 功能保留清单（含看板数据重置：新建会话后看板归零）

- [ ] **Step 4: 跑 impeccable detector 扫描本次改动文件**

Run: `node C:\Users\axxdxc\.claude\skills\impeccable\scripts/detect.mjs --json app.py styles/theme.py metrics/metrics_dashboard.py ui/chat_view.py`
Expected: 无 P1/P2 发现；如有，逐条修复后重跑一次确认清零（最多两轮，不恋战）

- [ ] **Step 5: 提交**

```bash
git add styles/theme.py
git commit -m "feat(style): 列标题装饰 + 对照验收修正"
```

- [ ] **Step 6: 收尾（可选，经用户确认）**

运行 `/impeccable polish` 对两页做最后一轮质量扫描；如有发现，按 audit 建议同样的标准（P1/P2 必修）处理后提交。
