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
