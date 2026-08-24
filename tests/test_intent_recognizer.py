from pipeline.intent_recognizer import IntentRecognizer


def test_recognize_deposit():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("查询华为的存款情况")
    assert result.intent_code == "customer_insight.deposit"
    assert result.confidence > 0.6


def test_recognize_chat():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("今天几点下班")
    assert result.intent_code == "chat"


def test_recognize_unclear():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("那个东西怎么样了")
    assert result.intent_code == "unclear" or result.confidence < 0.6


def test_recognize_compare():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("对比华为和腾讯的存款")
    assert result.intent_code == "customer_insight.compare"


# ── resolve_sufficient:引导信息足够时提前放行 ──

def test_resolve_sufficient_customer_and_business():
    recognizer = IntentRecognizer()
    result = recognizer.resolve_sufficient("华为的贷款情况", [], ["华为"])
    assert result is not None
    assert result.intent_code == "customer_insight.loan"


def test_resolve_sufficient_supplements_cover_business():
    """业务维度词可能出现在已收集的 supplements 里。"""
    recognizer = IntentRecognizer()
    result = recognizer.resolve_sufficient("还是那个", ["华为的贷款"], ["华为"])
    assert result is not None
    assert result.intent_code == "customer_insight.loan"


def test_resolve_sufficient_missing_business_returns_none():
    """只有客户名、没有业务维度 → 仍应继续引导。"""
    recognizer = IntentRecognizer()
    result = recognizer.resolve_sufficient("华为", [], ["华为"])
    assert result is None


def test_resolve_sufficient_missing_customer_returns_none():
    """没有客户名 → 仍应继续引导。"""
    recognizer = IntentRecognizer()
    result = recognizer.resolve_sufficient("贷款情况", [], [])
    assert result is None


def test_resolve_sufficient_vague_cooperation_returns_none():
    """泛词“合作”不算具体业务维度 → 仍应引导（需明确具体合作事项）。"""
    recognizer = IntentRecognizer()
    result = recognizer.resolve_sufficient("格力，和它家合作的事", [], ["格力"])
    assert result is None


def test_resolve_sufficient_specific_cooperation():
    """具体到“合作金额”才算业务维度充分 → 放行。"""
    recognizer = IntentRecognizer()
    result = recognizer.resolve_sufficient("格力，合作金额", [], ["格力"])
    assert result is not None
    assert result.intent_code == "customer_insight.cooperation"


def test_has_specific_business_dimension_vague_false():
    """业务意图下，仅泛词“合作” → 维度不具体。"""
    recognizer = IntentRecognizer()
    assert recognizer.has_specific_business_dimension("查询格力与合作相关的情况", []) is False


def test_has_specific_business_dimension_specific_true():
    """业务意图下，具体到“合作金额” → 维度充分。"""
    recognizer = IntentRecognizer()
    assert recognizer.has_specific_business_dimension("查询格力合作金额", []) is True


def test_cooperation_overview_keyword_passes_gate():
    """归一化后的"所有合作情况/全部合作"应放行 → 执行全量概览。"""
    recognizer = IntentRecognizer()
    assert recognizer.has_specific_business_dimension("查询华为的所有合作情况", []) is True
    assert recognizer.has_specific_business_dimension("查询华为的全部合作业务", []) is True


def test_cooperation_generic_still_fails_gate():
    """泛"合作情况"（无所有/全部前缀）仍不算具体 → 首轮继续引导。"""
    recognizer = IntentRecognizer()
    assert recognizer.has_specific_business_dimension("查询华为的合作情况", []) is False


def test_has_specific_business_dimension_coop_item_names_true():
    """具体合作项名（企业网银/现金管理）也是具体维度 → 维度闸门放行。"""
    recognizer = IntentRecognizer()
    assert recognizer.has_specific_business_dimension("查询华为的企业网银情况", []) is True
    assert recognizer.has_specific_business_dimension("查询华为的现金管理情况", []) is True


def test_resolve_sufficient_coop_item_names():
    """答具体合作项名且客户已落地 → 信息足够提前放行合作下钻。"""
    recognizer = IntentRecognizer()
    result = recognizer.resolve_sufficient("查询华为的企业网银情况", [], ["华为"])
    assert result is not None
    assert result.intent_code == "customer_insight.cooperation"


def test_cooperation_overview_resolves_sufficient():
    """答"所有"且客户已落地 → 信息足够提前放行合作概览。"""
    recognizer = IntentRecognizer()
    result = recognizer.resolve_sufficient("查询华为的所有合作情况", [], ["华为"])
    assert result is not None
    assert result.intent_code == "customer_insight.cooperation"


# ── detect_multi_intents:确定性多意图识别 ──

class TestMultiIntentDetection:
    def test_two_intents_in_mention_order(self):
        r = IntentRecognizer()
        assert r.detect_multi_intents("查询华为的存款和贷款情况") == [
            "customer_insight.deposit", "customer_insight.loan"]

    def test_mention_order_respected(self):
        # 先提贷款再提存款 → 顺序跟着用户说出口的顺序
        r = IntentRecognizer()
        assert r.detect_multi_intents("查询华为的贷款和存款情况") == [
            "customer_insight.loan", "customer_insight.deposit"]

    def test_single_intent(self):
        r = IntentRecognizer()
        assert r.detect_multi_intents("查询华为的存款情况") == ["customer_insight.deposit"]

    def test_dedup(self):
        # 同一意图的多个关键词去重
        r = IntentRecognizer()
        assert r.detect_multi_intents("查询华为的存款、活期和贷款情况") == [
            "customer_insight.deposit", "customer_insight.loan"]

    def test_vague_cooperation_not_counted(self):
        # 泛词"合作"不算具体维度 → 不命中
        r = IntentRecognizer()
        assert r.detect_multi_intents("格力，和它家合作的事") == []

    def test_credit_and_risk(self):
        r = IntentRecognizer()
        assert r.detect_multi_intents("查询华为的授信和风险情况") == [
            "customer_insight.credit", "customer_insight.risk"]

    def test_resolve_sufficient_multi(self):
        # 引导信息足够时的多意图也应带完整列表
        r = IntentRecognizer()
        result = r.resolve_sufficient("华为的存款和贷款", [], ["华为"])
        assert result is not None
        assert result.intent_codes == ["customer_insight.deposit", "customer_insight.loan"]


# ── recognize:规则层覆盖 LLM 单意图 ──

class _FakeLLM:
    def __init__(self, answer: str):
        self.answer = answer

    def call(self, prompt: str, response_format: str | None = None) -> tuple[str, dict]:
        return self.answer, {"total_tokens": 50, "prompt_tokens": 25, "completion_tokens": 25}


def test_recognize_multi_overrides_llm_single():
    """LLM 只报第一个意图(deposit)，规则层识别到 deposit+loan → 补全为多意图。"""
    fake = _FakeLLM('{"intent_code": "customer_insight.deposit", "confidence": 0.95}')
    r = IntentRecognizer(llm_client=fake)
    result = r.recognize("查询华为的存款和贷款情况")
    assert result.intent_codes == ["customer_insight.deposit", "customer_insight.loan"]
    assert result.intent_code == "customer_insight.deposit"
    assert result.confidence >= 0.8


def test_recognize_single_intent_keeps_llm_semantics():
    """单意图（如 compare）规则层只命中 1 个 → 保留 LLM 结果，不覆盖。"""
    fake = _FakeLLM('{"intent_code": "customer_insight.compare", "confidence": 0.9}')
    r = IntentRecognizer(llm_client=fake)
    result = r.recognize("对比华为和腾讯的存款")
    assert result.intent_code == "customer_insight.compare"
    assert result.intent_codes == ["customer_insight.compare"]


def test_recognize_merges_raw_query_when_rewriter_drops_dimension():
    """模拟 rewriter 重构时丢掉"风险"维度：raw 有 4 个维度、rewritten 只剩 3 个。
    规则层用原话兜底，4 个意图一个都不能少。"""
    fake = _FakeLLM('{"intent_code": "customer_insight.deposit", "confidence": 0.95}')
    r = IntentRecognizer(llm_client=fake)
    result = r.recognize(
        "查询华为的存款、贷款、授信情况",        # rewritten：丢了三之后的"风险"
        raw_query="华为的存款、贷款、授信和风险",   # 用户原话：4 个维度齐
    )
    assert result.intent_codes == [
        "customer_insight.deposit",
        "customer_insight.loan",
        "customer_insight.credit",
        "customer_insight.risk",
    ]
