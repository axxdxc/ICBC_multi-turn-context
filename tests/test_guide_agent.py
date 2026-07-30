from pipeline.guide_agent import GuideAgent


def test_guide_first_round():
    agent = GuideAgent()
    guide_state = {"status": "IDLE", "round": 0, "history": [], "supplements": []}
    result = agent.guide("那个东西怎么样了", guide_state)
    assert len(result) > 0
    # 首轮引导一般会问客户名或业务维度
    assert any(kw in result for kw in ["客户", "什么", "哪", "请问"])


def test_guide_second_round():
    agent = GuideAgent()
    guide_state = {
        "status": "GUIDING",
        "round": 1,
        "history": [{"round": 1, "agent_question": "请问您想了解哪位客户的什么信息？", "user_supplement": "合作的事"}],
        "supplements": ["合作"],
    }
    result = agent.guide("合作的事", guide_state)
    assert len(result) > 0
    # 第2轮应该给出具体选项
    assert any(kw in result for kw in ["产品", "金额", "还是", "选择"])
