import os

from pipeline.guide_agent import GuideAgent, SAFE_GUIDE_FALLBACK
from utils.referent_check import has_referent_escape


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


class _FakeLLM:
    """固定输出的假 LLM，让 guide() 的运行时兜底可确定性测试。"""
    def __init__(self, answer: str):
        self.answer = answer

    def call(self, prompt: str, response_format: str | None = None) -> tuple[str, dict]:
        return self.answer, {"total_tokens": 50, "prompt_tokens": 25, "completion_tokens": 25}


class TestReferentEscape:
    """代指逃逸检测：核心 bug 模式固化。"""

    def test_customer_escape_when_no_context(self):
        # 无客户上下文却用“该客户” → 逃逸
        esc = has_referent_escape("请问您是想了解该客户的贷款审批进度吗？", {})
        assert any(e["category"] == "customer" for e in esc)

    def test_customer_reference_grounded_by_supplement(self):
        # supplements 已有客户 → “该客户”可绑定，不算逃逸
        esc = has_referent_escape("请问您是想了解该客户的哪方面情况？", {"supplements": ["华为"]})
        assert not any(e["category"] == "customer" for e in esc)

    def test_customer_reference_grounded_by_text(self):
        # 问题自身点到已知客户名 → 不算逃逸（第3轮猜测场景）
        esc = has_referent_escape("您是否想问华为的存款情况？", {})
        assert not any(e["category"] == "customer" for e in esc)

    def test_zhewei_customer_also_escape(self):
        # “这位客户”同样是无落地代称
        esc = has_referent_escape("请问您关注的是这位客户的存款余额吗？", {})
        assert any(e["category"] == "customer" for e in esc)

    def test_asking_form_no_escape(self):
        # 询问式表述，无代指逃逸
        esc = has_referent_escape("请问您想了解哪位客户的情况？方便提供一下客户名称吗？", {})
        assert esc == []

    def test_other_word_is_not_escape(self):
        # “其他”里的“他”不构成客户代指
        esc = has_referent_escape("您想了解其他特定产品的合作进展吗？", {})
        assert not any(e["category"] == "customer" for e in esc)

    def test_quoted_user_phrase_not_escape(self):
        # 引述用户原话（“那个东西”）不构成逃逸
        esc = has_referent_escape("您提到的“那个东西”是指合作方案吗？", {})
        assert not any(e["category"] == "customer" for e in esc)

    def test_org_escape(self):
        esc = has_referent_escape("该分行近期经营情况如何？", {})
        assert any(e["category"] == "org" for e in esc)

    def test_org_reference_grounded_by_org_names(self):
        # 上下文已落地机构名 → “该分行”可绑定，不算逃逸（S6 点选确认后场景）
        esc = has_referent_escape("请问您是想了解该分行的经营情况吗？", {"org_names": ["上海分行"]})
        assert not any(e["category"] == "org" for e in esc)

    def test_org_names_alone_do_not_ground_customer(self):
        # 机构落地≠客户落地：只有 org_names、无客户时，客户代称仍是逃逸
        esc = has_referent_escape("该客户的存款余额是多少？", {"org_names": ["上海分行"]})
        assert any(e["category"] == "customer" for e in esc)

    def test_business_item_escape(self):
        # “那个合作”无业务落地词 → 逃逸
        esc = has_referent_escape("那个合作现在到什么程度了？", {})
        assert any(e["category"] == "business" for e in esc)

    def test_business_item_grounded_by_term(self):
        # “那笔贷款/余额”已在文本落地 → 不算逃逸
        esc = has_referent_escape("那笔贷款现在的余额是多少？", {})
        assert not any(e["category"] == "business" for e in esc)


class TestGuideRuntimeGuard:
    """guide() 运行时兜底：模型输出违反代指铁律时，用安全问句替换。"""

    def test_escape_output_replaced_by_fallback(self):
        agent = GuideAgent(llm_client=_FakeLLM("请问您是想了解该客户的贷款情况吗？"))
        result = agent.guide("那个东西怎么样了", {"status": "IDLE", "round": 0, "history": [], "supplements": []})
        assert result == SAFE_GUIDE_FALLBACK

    def test_clean_output_passed_through(self):
        agent = GuideAgent(llm_client=_FakeLLM("请问您想了解哪位客户的情况？"))
        result = agent.guide("那个东西怎么样了", {"status": "IDLE", "round": 0, "history": [], "supplements": []})
        assert result == "请问您想了解哪位客户的情况？"

    def test_org_grounded_output_passed_through(self):
        # 机构已落地 → “该分行”可绑定，不触发兜底
        agent = GuideAgent(llm_client=_FakeLLM("请问您是想了解该分行的经营情况吗？"))
        result = agent.guide("上海分行的情况怎么样",
                             {"status": "IDLE", "round": 0, "history": [], "supplements": []},
                             org_names=["上海分行"])
        assert result == "请问您是想了解该分行的经营情况吗？"

    def test_org_not_grounded_output_replaced(self):
        # 机构未落地 → “该分行”触发兜底
        agent = GuideAgent(llm_client=_FakeLLM("请问您是想了解该分行的经营情况吗？"))
        result = agent.guide("那个分行的情况怎么样",
                             {"status": "IDLE", "round": 0, "history": [], "supplements": []})
        assert result == SAFE_GUIDE_FALLBACK


class TestGuidePromptTemplate:
    """prompt 模板必须包含防代指逃逸的规则（防未来改 prompt 时被删掉）。"""

    def test_template_has_anti_referent_rule(self):
        path = os.path.join(os.path.dirname(__file__), "..", "prompts", "guide_agent.md")
        with open(path, encoding="utf-8") as f:
            content = f.read()
        assert "代指铁律" in content
        assert "该客户" in content  # 规则文本中明确点名禁用的代称
        assert "supplements 为空" in content  # 第2轮空 supplements 兜底
