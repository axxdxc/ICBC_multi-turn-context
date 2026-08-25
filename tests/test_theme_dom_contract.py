"""THEME_CSS DOM 契约回归测试。

提取 THEME_CSS 引用的每个 data-testid，断言其存在于已安装 streamlit 包的前端
bundle（grep 子串技术，与选择器锚点一一对应）。Streamlit 升级造成 DOM 漂移时，
本测试先行失败，避免选择器静默失效 —— 本次评审的 C-1（卡片 BorderWrapper 不存在）
与 I-2（baseweb tabs/selectbox/popover 已移除）两类死选择器均可被拦截。

说明：
- .st-key-* 类锚点是我们自有 container key 发出的类，不是 testid，不在覆盖范围；
- bundle 布局不合预期（如未来大版本调整目录结构）时 skip，不做硬性路径假设。
"""

import re
from pathlib import Path

import pytest
import streamlit

from styles.theme import THEME_CSS


def _bundle_js_files() -> list[Path] | None:
    """已安装 streamlit 的前端 js 文件列表；布局不合预期返回 None。"""
    js_dir = Path(streamlit.__file__).resolve().parent / "static" / "static" / "js"
    if not js_dir.is_dir():
        return None
    files = sorted(js_dir.rglob("*.js"))
    return files or None


def _active_css() -> str:
    """THEME_CSS 去掉块注释，避免把注释里提及的 testid 当作锚点。"""
    return re.sub(r"/\*.*?\*/", "", THEME_CSS, flags=re.S)


def _referenced_testids() -> list[str]:
    """从生效 CSS 中提取全部 data-testid 锚点。"""
    return sorted(set(re.findall(r'data-testid="([^"]+)"', _active_css())))


@pytest.fixture(scope="module")
def bundle_text() -> str:
    files = _bundle_js_files()
    if files is None:
        pytest.skip("streamlit 前端 bundle 布局不合预期，无法校验 DOM 契约")
    return "\n".join(f.read_text(encoding="utf-8", errors="ignore") for f in files)


def test_theme_css_anchors_on_testids():
    assert _referenced_testids(), "THEME_CSS 应包含 data-testid 锚点"


def test_every_referenced_testid_exists_in_bundle(bundle_text):
    missing = []
    for tid in _referenced_testids():
        # 词边界防误判：stTab 不得借 stTabPanel 通过，stHeader 不得借 RequestHeader 通过
        if not re.search(rf"(?<![A-Za-z0-9_-]){re.escape(tid)}(?![A-Za-z0-9_-])", bundle_text):
            missing.append(tid)
    assert not missing, (
        f"以下 testid 在 streamlit {streamlit.__version__} 前端 bundle 中不存在"
        f"（DOM 漂移，对应选择器已失效，需重新锚定）: {missing}"
    )


def test_dead_160_anchors_are_not_referenced():
    """负向断言：1.60.0 已移除的锚点不得再出现在生效 CSS 中。"""
    css = _active_css()
    for dead in ("stVerticalBlockBorderWrapper", "stSidebarCollapsedControl"):
        assert dead not in css, f"{dead} 在 1.60.0 不存在，选择器必须改锚"
    assert "data-baseweb" not in css, "1.60.0 tabs/selectbox 无 baseweb 属性，选择器必须改锚"
