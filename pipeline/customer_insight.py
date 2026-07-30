import json
import os
from utils.schemas import ExecutionContext, InsightResult
from utils.llm_client import LLMClient
from data.mock_data import MOCK_DATA_MAP, CUSTOMER_TO_ID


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

    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "summarizer.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.template = f.read()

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

    def _get_mock(self, context: ExecutionContext) -> dict:
        template = MOCK_DATA_MAP.get(context.intent_code, {}).copy()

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
