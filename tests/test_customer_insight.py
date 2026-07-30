from pipeline.customer_insight import CustomerInsight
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
    assert "customer_detail" in str(result.action_menu)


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
