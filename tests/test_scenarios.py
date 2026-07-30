import tempfile, os
import pytest
from pipeline.orchestrator import Pipeline, CHAT_FALLBACK


@pytest.fixture
def pipeline():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    yield p
    p.global_state.delete("sess")
    os.unlink(db)


def _assert_company_in(result, expected_name):
    """检查 company_names 或 rewritten_query 中是否包含期望的公司名"""
    names = result.debug_info.get("company_names", [])
    rewritten = result.debug_info.get("rewritten_query", "")
    found = expected_name in names or expected_name in rewritten
    assert found, f"Expected '{expected_name}' in company_names {names} or rewritten_query '{rewritten}'"


class TestScenarioS1:
    """省略主语追问"""
    def test_s1(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款情况")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "贷款呢？")
        _assert_company_in(r2, "华为")
        assert r2.debug_info["intent_code"] == "customer_insight.loan"


class TestScenarioS2:
    """省略意图追问"""
    def test_s2(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "腾讯的呢？")
        _assert_company_in(r2, "腾讯")
        # 意图应该继承存款
        assert "deposit" in r2.debug_info["intent_code"]


class TestScenarioS3:
    """代词指代"""
    def test_s3(self, pipeline):
        r1 = pipeline.process("sess", "华为的合作情况")
        assert r1.debug_info["intent_code"] == "customer_insight.cooperation"

        r2 = pipeline.process("sess", "这个客户的信用评级怎么样？")
        _assert_company_in(r2, "华为")
        assert r2.debug_info["intent_code"] == "customer_insight.risk"


class TestScenarioS4:
    """条件追加/修正"""
    def test_s4_append(self, pipeline):
        r1 = pipeline.process("sess", "华为的贷款情况")
        assert r1.debug_info["intent_code"] == "customer_insight.loan"

        r2 = pipeline.process("sess", "只看今年的")
        _assert_company_in(r2, "华为")

    def test_s4_correct(self, pipeline):
        r1 = pipeline.process("sess", "帮我查下农行的存款")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "不是农行，是农商行")
        # 修正后应为农商行，不是农行
        names = r2.debug_info.get("company_names", [])
        rewritten = r2.debug_info.get("rewritten_query", "")
        assert "农行" not in names and "农行" not in rewritten


class TestScenarioS5:
    """引导提问循环"""
    def test_s5(self, pipeline):
        r1 = pipeline.process("sess", "那个东西怎么样了")
        # 应返回澄清问题
        assert len(r1.answer_text) > 0

        r2 = pipeline.process("sess", "就是上次说的那个合作的事")
        # 第二轮可能仍引导或明确
        assert len(r2.answer_text) > 0

        r3 = pipeline.process("sess", "合作金额")
        assert "cooperation" in r3.debug_info["intent_code"]


class TestScenarioS8:
    """意图切换"""
    def test_s8(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "算了，帮我查下管控指标")
        # 管控指标超出客户洞察范围，应变成 unclear 或引导
        assert r2.debug_info["intent_code"] in ("unclear", "chat") or r2.debug_info["confidence"] < 0.6


class TestScenarioS9:
    """客户切换"""
    def test_s9(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款多少")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "换建行看看")
        _assert_company_in(r2, "建设银行")


class TestScenarioS11:
    """引导中断"""
    def test_s11(self, pipeline):
        r1 = pipeline.process("sess", "那个东西怎么样")
        assert len(r1.answer_text) > 0  # 引导

        r2 = pipeline.process("sess", "算了，帮我查下华为的存款")
        # 应直接进入正常业务
        _assert_company_in(r2, "华为")
        assert r2.debug_info["intent_code"] == "customer_insight.deposit"


class TestScenarioS12:
    """中断后回溯"""
    def test_s12(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款情况")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "今天有什么通知吗？")
        # 跑题，应为 chat
        assert r2.debug_info["intent_code"] == "chat"

        r3 = pipeline.process("sess", "刚才那个华为的，贷款也帮我查下")
        _assert_company_in(r3, "华为")
