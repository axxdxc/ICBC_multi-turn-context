from pipeline.customer_insight import CustomerInsight
from data.mock_data import COOP_ITEMS
from utils.schemas import ExecutionContext


def test_execute_deposit():
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="存款多少",
        rewritten_query="查询华为的存款情况",
        intent_code="customer_insight.deposit",
        target_customers=["华为"],
        history_text=None,
    )
    result = ci.execute(ctx)
    assert len(result.answer_text) > 0
    assert "85.6亿" in result.answer_text or "存款" in result.answer_text
    assert result.action_menu == {}


def test_execute_with_history():
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="这个客户的信用评级怎么样",
        rewritten_query="查询华为的信用评级",
        intent_code="customer_insight.risk",
        target_customers=["华为"],
        history_text="华为合作产品包括：流动资金贷款、票据贴现、代发工资...",
    )
    result = ci.execute(ctx)
    assert len(result.answer_text) > 0
    assert "正常" in result.answer_text or "风险" in result.answer_text


def test_execute_compare():
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="对比华为和腾讯存款",
        rewritten_query="对比华为和腾讯的存款情况",
        intent_code="customer_insight.compare",
        target_customers=["华为", "腾讯"],
    )
    result = ci.execute(ctx)
    assert len(result.answer_text) > 0


# ── _cooperation_mock:合作维度两级执行(概览/详情) ──

def test_cooperation_mock_overview_mode():
    """答'所有'（或直问所有合作）→ 概览模式：整体情况 + 各项合作摘要数据。"""
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="所有",
        rewritten_query="查询华为的所有合作情况",
        intent_code="customer_insight.cooperation",
        target_customers=["华为"],
    )
    mock = ci._cooperation_mock(ctx, "C001", COOP_ITEMS)
    assert "各项合作概览" in mock            # 概览模式标记
    assert "票据贴现" in mock["各项合作概览"]
    assert "cooperation_item" not in mock


def test_cooperation_mock_detail_mode():
    """下钻某具体合作 → 详情模式：返回该合作明细，不返回整块概览。"""
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="详细介绍一下票据贴现",
        rewritten_query="查询华为票据贴现合作的详细情况",
        intent_code="customer_insight.cooperation",
        target_customers=["华为"],
    )
    mock = ci._cooperation_mock(ctx, "C001", COOP_ITEMS)
    assert mock["cooperation_item"] == "票据贴现"
    assert "合作规模" in mock                # 单项明细字段
    assert "各项合作概览" not in mock


def test_cooperation_mock_detail_wins_over_all():
    """同句同时出现'所有'和具体合作项 → 具体项优先（下钻意图更强）。"""
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="所有合作里，重点介绍下票据贴现",
        rewritten_query="查询华为票据贴现合作的详细情况",
        intent_code="customer_insight.cooperation",
        target_customers=["华为"],
    )
    mock = ci._cooperation_mock(ctx, "C001", COOP_ITEMS)
    assert mock["cooperation_item"] == "票据贴现"


def test_cooperation_mock_reads_raw_when_rewriter_drops_item():
    """rewriter 重构时丢了具体项名，raw_query 兜底命中 → 仍是详情模式。"""
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="详细介绍一下代发工资",
        rewritten_query="查询华为的合作详细情况",
        intent_code="customer_insight.cooperation",
        target_customers=["华为"],
    )
    mock = ci._cooperation_mock(ctx, "C001", COOP_ITEMS)
    assert mock["cooperation_item"] == "代发工资"


# ── execute_multi:多意图合成回答 ──

class _CaptureLLM:
    """固定输出 + 记录收到的 prompt，用于验证合成回答把多个维度都拼了进去。"""
    def __init__(self, answer: str):
        self.answer = answer
        self.last_prompt = None

    def call(self, prompt: str) -> tuple[str, dict]:
        self.last_prompt = prompt
        return self.answer, {"total_tokens": 50, "prompt_tokens": 25, "completion_tokens": 25}


def test_execute_multi_covers_all_intents():
    fake = _CaptureLLM(
        "华为存款和贷款都查好了。"
    )
    ci = CustomerInsight(llm_client=fake)
    ctx = ExecutionContext(
        raw_query="华为的存款和贷款",
        rewritten_query="查询华为的存款和贷款情况",
        intent_code="customer_insight.deposit",
        intent_codes=["customer_insight.deposit", "customer_insight.loan"],
        target_customers=["华为"],
    )
    result = ci.execute_multi(ctx)
    assert result.answer_text == "华为存款和贷款都查好了。"
    # prompt 必须同时包含两个维度及各自数据，不能漏贷款
    assert "存款情况" in fake.last_prompt
    assert "贷款情况" in fake.last_prompt
    assert "85.6亿" in fake.last_prompt      # deposit 数据
    assert "152亿" in fake.last_prompt       # loan 数据
    assert result.action_menu == {}


def test_execute_multi_four_intents_not_truncated():
    """4 个维度（存款+贷款+授信+风险）必须全部进入合成回答，不允许静默丢弃。"""
    fake = _CaptureLLM("好了")
    ci = CustomerInsight(llm_client=fake)
    ctx = ExecutionContext(
        raw_query="存款、贷款、授信和风险",
        rewritten_query="查询华为的存款、贷款、授信和风险情况",
        intent_code="customer_insight.deposit",
        intent_codes=["customer_insight.deposit", "customer_insight.loan",
                      "customer_insight.credit", "customer_insight.risk"],
        target_customers=["华为"],
    )
    ci.execute_multi(ctx)
    assert "存款情况" in fake.last_prompt
    assert "贷款情况" in fake.last_prompt
    assert "授信额度" in fake.last_prompt
    assert "风险预警" in fake.last_prompt


def test_execute_multi_single_falls_back():
    """只有一个意图 → 回退到单意图 execute，不拼多 section。"""
    fake = _CaptureLLM("单意图回答")
    ci = CustomerInsight(llm_client=fake)
    ctx = ExecutionContext(
        raw_query="存款",
        rewritten_query="查询华为的存款情况",
        intent_code="customer_insight.deposit",
        intent_codes=["customer_insight.deposit"],
        target_customers=["华为"],
    )
    result = ci.execute_multi(ctx)
    assert result.answer_text == "单意图回答"
    # 单意图不应包含多意图模板的分节标题
    assert "### 存款情况" not in fake.last_prompt
