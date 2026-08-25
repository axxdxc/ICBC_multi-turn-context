"""顶栏「处理中…」chip 两段式生命周期回归测试（评审 I-1）。

契约：
1. 提交轮只记账并置 processing=True 后 rerun；下一轮 render_top_bar 读到 True，
   chip 随增量送达前端，Pipeline 在该轮执行；
2. Pipeline 正常结束后 processing 清 False 并 rerun（chip 消失）；
3. Pipeline 抛异常时 finally 清位，不残留僵尸 chip 状态。
"""

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"


def test_chip_lifecycle_happy_path():
    at = AppTest.from_file(str(APP_PATH), default_timeout=120)
    at.run()
    assert not at.exception

    at.chat_input[0].set_value("华为的存款情况").run()
    assert not at.exception
    # 处理完成：标志已清、暂存输入已消费
    assert at.session_state["processing"] is False
    # 历史完整：用户消息 + 助手回复（含调试信息）
    msgs = at.session_state["messages"]
    roles = [m["role"] for m in msgs]
    assert "user" in roles and "assistant" in roles
    assert any(m.get("debug") for m in msgs if m["role"] == "assistant")

    # processing=True 的 run，顶栏必须渲染 chip（:has 锚点修正后的可见性契约）
    at.session_state["processing"] = True
    at.run()
    assert not at.exception
    assert any(
        'data-marker="topbar-chip">' in (m.value or "") and "<style>" not in (m.value or "")
        for m in at.markdown
    ), "processing=True 时顶栏未渲染「处理中…」chip"


def test_pipeline_exception_clears_processing():
    at = AppTest.from_file(str(APP_PATH), default_timeout=120)
    at.run()
    assert not at.exception

    def _boom(*args, **kwargs):
        raise RuntimeError("simulated pipeline failure")

    at.session_state.pipeline.process = _boom
    at.chat_input[0].set_value("随便").run()

    assert at.exception, "Pipeline 异常应上抛给 Streamlit"
    assert at.session_state["processing"] is False, \
        "异常后 processing 未清位，会残留永久「处理中…」chip"
