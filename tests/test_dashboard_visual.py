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
