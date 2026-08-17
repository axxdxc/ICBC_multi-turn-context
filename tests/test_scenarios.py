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


# 公司名断言统一用归一化匹配（全称/简称视为同一客户），避免 LLM 输出
# 波动（"中车" vs "中国中车"）导致的闪断。见 assert_helpers.py。
from tests.assert_helpers import assert_company_in as _assert_company_in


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
    """合作概览：泛词先引导 → 答"所有"出全量概览 → 代词指代"""
    def test_s3(self, pipeline):
        r1 = pipeline.process("sess", "华为的合作情况")
        # 泛"合作情况"不算具体维度 → 首轮引导（问是某项还是所有）
        assert r1.debug_info["intent_code"] == "unclear"

        r2 = pipeline.process("sess", "所有")
        # 答"所有" → 放行合作概览（全量）
        _assert_company_in(r2, "华为")
        assert r2.debug_info["intent_code"] == "customer_insight.cooperation"

        r3 = pipeline.process("sess", "这个客户的信用评级怎么样？")
        _assert_company_in(r3, "华为")
        assert r3.debug_info["intent_code"] == "customer_insight.risk"


class TestScenarioS4:
    """条件追加/修正"""
    def test_s4_append(self, pipeline):
        r1 = pipeline.process("sess", "华为的贷款情况")
        assert r1.debug_info["intent_code"] == "customer_insight.loan"

        r2 = pipeline.process("sess", "只看今年的")
        _assert_company_in(r2, "华为")

    def test_s4_correct(self, pipeline):
        # P2（T8）起接入行级权限：中车/中远海运（C003/C004）仅对 U1002 开放，
        # U1001 会被 ACCESS_DENIED 拦截。本场景是"修正客户"链路，改用 U1002
        # 保持对话原样，仍验证"修正后不再出现中车"。
        r1 = pipeline.process("sess", "帮我查下中车的存款", user_id="U1002")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "不是中车，是中远海运", user_id="U1002")
        # 修正后应为中远海运，不是中车
        names = r2.debug_info.get("company_names", [])
        rewritten = r2.debug_info.get("rewritten_query", "")
        assert "中车" not in names and "中车" not in rewritten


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
        # 维度已明确但客户仍没落地 → 引导补客户，不得编造“该客户”回答
        assert len(r3.answer_text) > 0
        assert r3.debug_info["intent_code"] == "unclear"

        r4 = pipeline.process("sess", "华为，合作金额")
        assert "cooperation" in r4.debug_info["intent_code"]


class TestScenarioS8:
    """意图切换"""
    def test_s8(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "算了，帮我查下授信额度")
        # 意图切换：存款 → 授信额度，客户华为继承
        _assert_company_in(r2, "华为")
        assert r2.debug_info["intent_code"] == "customer_insight.credit"


class TestScenarioS9:
    """客户切换"""
    def test_s9(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款多少")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "换比亚迪看看")
        _assert_company_in(r2, "比亚迪")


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


class TestScenarioS13:
    """合作下钻 + 代词指代：泛词引导 → 答具体合作项（票据贴现）→ 代词"这个客户"续问信用评级。
    宽松断言（只断 intent 序列 + 华为在上下文），真实 rewriter/意图 LLM 措辞波动不闪断；
    确定性版本见 test_orchestrator.TestCooperationDetailThenPronoun。"""
    def test_s13(self, pipeline):
        r1 = pipeline.process("sess", "华为的合作情况")
        # 泛"合作情况"不算具体维度 → 首轮引导（问是某项还是所有）
        assert r1.debug_info["intent_code"] == "unclear"

        r2 = pipeline.process("sess", "票据贴现")
        # 答具体合作项 → 放行下钻，不再重复问"单项还是所有"
        assert r2.debug_info["intent_code"] == "customer_insight.cooperation"
        assert "某一项" not in r2.answer_text

        r3 = pipeline.process("sess", "这个客户的信用评级怎么样？")
        # 代词指代：上下文锚定华为 → risk 执行
        _assert_company_in(r3, "华为")
        assert r3.debug_info["intent_code"] == "customer_insight.risk"
