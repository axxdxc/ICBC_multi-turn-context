import json
import os
from utils.schemas import ExecutionContext, InsightResult
from utils.llm_client import LLMClient
from data.mock_data import MOCK_DATA_MAP, CUSTOMER_TO_ID, COOP_ITEMS


class CustomerInsight:
    TAB_MAP = {
        "customer_insight.basic_info": "overview",
        "customer_insight.deposit": "deposit",
        "customer_insight.loan": "loan",
        "customer_insight.credit": "credit",
        "customer_insight.risk": "risk",
        "customer_insight.cooperation": "cooperation",
        "customer_insight.compare": "compare",
    }

    INTENT_LABELS = {
        "customer_insight.basic_info": "基本信息",
        "customer_insight.deposit": "存款情况",
        "customer_insight.loan": "贷款情况",
        "customer_insight.credit": "授信额度",
        "customer_insight.risk": "风险预警",
        "customer_insight.cooperation": "合作产品",
        "customer_insight.compare": "多客户对比",
    }

    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "summarizer.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.template = f.read()
        multi_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "summarizer_multi.md")
        with open(multi_path, "r", encoding="utf-8") as f:
            self.multi_template = f.read()

    def execute(self, context: ExecutionContext) -> InsightResult:
        # 1. 取 mock 数据
        mock_data = self._get_mock(context)

        # 2. 获取 customer_id
        customer_id = "C000"
        if context.target_customers:
            name = context.target_customers[0]
            customer_id = CUSTOMER_TO_ID.get(name, "C000")

        # 3. 拼 prompt
        prompt = self.template.format(
            intent_code=context.intent_code,
            target_customers=json.dumps(context.target_customers, ensure_ascii=False),
            mock_data=json.dumps(mock_data, ensure_ascii=False, indent=2),
            history_text=context.history_text or "无",
            customer_id=customer_id,
            tab=self.TAB_MAP.get(context.intent_code, "overview"),
        )

        # 4. LLM 生成
        response_text = self.llm.call(prompt)

        # 5. 解析 ACTION_MENU
        action_menu = {}
        answer_text = response_text
        if "ACTION_MENU:" in response_text:
            parts = response_text.split("ACTION_MENU:", 1)
            answer_text = parts[0].strip()
            try:
                action_menu = json.loads(parts[1].strip())
            except json.JSONDecodeError:
                pass

        return InsightResult(
            answer_text=answer_text,
            action_menu=action_menu,
            raw_api_payloads=mock_data,
        )

    def execute_multi(self, context: ExecutionContext) -> InsightResult:
        """多意图合成回答：一次提问问了多个维度（存款+贷款）时，
        把各维度 mock 数据拼成一份 prompt，LLM 一次生成覆盖全部的回答。
        意图少于 2 个时回退到单意图 execute()。

        不设意图数量上限：静默丢弃某个维度正是要修的 bug 类，宁可回答长一点
        也要全部覆盖（业务意图最多 6 个，token 可控）。
        """
        codes = list(context.intent_codes)
        if len(codes) < 2:
            return self.execute(context)

        # 每个维度一节，节名用人类可读标签，数据用该意图的 mock
        sections = []
        for code in codes:
            label = self.INTENT_LABELS.get(code, code)
            data = MOCK_DATA_MAP.get(code, {})
            sections.append(f"### {label}（{code}）\n{json.dumps(data, ensure_ascii=False, indent=2)}")

        customer_id = "C000"
        if context.target_customers:
            customer_id = CUSTOMER_TO_ID.get(context.target_customers[0], "C000")

        prompt = self.multi_template.format(
            target_customers=json.dumps(context.target_customers, ensure_ascii=False),
            sections="\n\n".join(sections),
            history_text=context.history_text or "无",
            customer_id=customer_id,
            primary_tab=self.TAB_MAP.get(codes[0], "overview"),
        )

        response_text = self.llm.call(prompt)

        action_menu = {}
        answer_text = response_text
        if "ACTION_MENU:" in response_text:
            parts = response_text.split("ACTION_MENU:", 1)
            answer_text = parts[0].strip()
            try:
                action_menu = json.loads(parts[1].strip())
            except json.JSONDecodeError:
                pass

        return InsightResult(
            answer_text=answer_text,
            action_menu=action_menu,
            raw_api_payloads={"intent_codes": codes},
        )

    def _cooperation_mock(self, context: ExecutionContext) -> dict:
        """合作维度两级执行（复用同一份 COOP_ITEMS）：
        - 详情模式：query 中命中某项具体合作（如"票据贴现"）→ 返回该合作明细；
        - 概览模式：未命中具体项（"所有/全部合作"等）→ 返回整体情况 + 各项合作摘要数据。
        ExecutionContext 已带 raw_query + rewritten_query，扫描两者取并集，防 rewriter 重构丢词。
        """
        text = f"{context.raw_query or ''} {context.rewritten_query or ''}"
        for item in COOP_ITEMS:
            if item in text:
                return {"cooperation_item": item, **COOP_ITEMS[item]}
        return {
            "整体情况": {
                "合作起始年份": "2005",
                "近一年交易笔数": "2,340笔",
                "近一年结算金额": "320亿元",
                "综合贡献度": "A级",
            },
            "各项合作概览": COOP_ITEMS,
        }

    def _get_mock(self, context: ExecutionContext) -> dict:
        template = MOCK_DATA_MAP.get(context.intent_code, {}).copy()

        if context.intent_code == "customer_insight.cooperation":
            return self._cooperation_mock(context)

        if context.intent_code == "customer_insight.compare" and len(context.target_customers) >= 2:
            return {
                context.target_customers[0]: {
                    "存款": "85.6亿元",
                    "贷款": "152亿元",
                    "授信": "500亿元",
                },
                context.target_customers[1]: {
                    "存款": "62.3亿元",
                    "贷款": "88亿元",
                    "授信": "300亿元",
                },
            }

        return template
