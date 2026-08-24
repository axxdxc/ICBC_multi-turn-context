import json
import os
from utils.schemas import IntentResult
from utils.llm_client import LLMClient


class IntentRecognizer:
    SIMPLE_RULES = {
        "天气": "chat",
        "几点": "chat",
        "下班": "chat",
        "吃饭": "chat",
        "讲个笑话": "chat",
        "你好": "chat",
        "谢谢": "chat",
    }

    # 业务维度关键词 → 意图编码（用于引导信息足够时提前放行的规则兜底）。
    # 注意：cooperation 只放行"具体"合作词（合作金额/合作产品/代发工资等），
    # 泛词"合作"本身不算充分——用户未说清具体合作哪项时必须继续引导。
    # "所有/全部合作"类词是"合作情况→引导→答所有"这条链路的放行口：引导轮
    # 用户答"所有"后 rewriter 归一化为"所有合作情况"，命中此处即执行全量概览。
    # 注意"合作情况"本身（无"所有/全部"前缀）仍不放行，保住首轮引导。
    BUSINESS_KEYWORDS = {
        "customer_insight.basic_info": ["基本信息", "企业概况", "法人", "注册资本", "工商信息"],
        "customer_insight.deposit": ["存款", "日均存款", "活期", "定期", "存款结构"],
        "customer_insight.loan": ["贷款", "贷款余额", "短期贷款", "中长期贷款", "逾期"],
        "customer_insight.credit": ["授信", "额度", "可用额度", "授信到期"],
        "customer_insight.risk": ["风险", "预警", "风险等级", "不良", "信用评级"],
        "customer_insight.cooperation": ["合作产品", "代发工资", "票据", "票据贴现", "流动资金贷款", "企业网银", "网银", "现金管理", "交易笔数", "合作金额", "合作明细", "结算", "所有合作", "全部合作", "所有合作情况"],
    }

    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "intent_recognizer.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.system_prompt = f.read()

    def recognize(self, rewritten_query: str, raw_query: str | None = None) -> IntentResult:
        # 快速规则预筛：极明显闲聊
        for keyword, code in self.SIMPLE_RULES.items():
            if keyword in rewritten_query:
                return IntentResult(intent_code=code, confidence=0.95)

        prompt = self._build_prompt(rewritten_query)
        response_text, _ = self.llm.call(prompt, response_format="json_object")
        result = self._parse_response(response_text)

        # 确定性多意图增强：LLM 对"华为的存款和贷款"只报第一个意图（deposit），
        # 规则层扫出全部具体业务维度词补全列表，从根上避免只答第一个。
        # 仅当命中 ≥2 个业务意图才覆盖 LLM 结果；单意图仍以 LLM 为准，
        # 保留 compare 等规则层读不出的语义。
        #
        # 维度词同时扫用户原话与重构问句再合并：rewriter 是 LLM，重构时可能
        # 丢掉某个维度（如"风险"），原话是最忠实的信息源，可兜底补回。
        rule_multi = self._merge_intent_codes(
            self.detect_multi_intents(raw_query) if raw_query else [],
            self.detect_multi_intents(rewritten_query),
        )
        if len(rule_multi) >= 2:
            result.intent_code = rule_multi[0]
            result.intent_codes = rule_multi
            result.confidence = max(result.confidence, 0.8)
        elif result.intent_code not in ("chat", "unclear"):
            result.intent_codes = [result.intent_code]
        return result

    @staticmethod
    def _merge_intent_codes(*lists: list[str]) -> list[str]:
        """合并多份意图列表，去重且保留首次出现顺序（原话优先）。"""
        seen: list[str] = []
        for lst in lists:
            for code in lst:
                if code not in seen:
                    seen.append(code)
        return seen

    def detect_multi_intents(self, text: str) -> list[str]:
        """扫描文本，按首次提及顺序返回命中的全部业务意图（去重）。

        命中几个具体业务维度词就出几个意图——这是"华为的存款和贷款"
        这类多意图提问的确定性识别层，不依赖 LLM，杜绝"只取第一个"。
        泛词（如 cooperation 的"合作"）不在词表里，不算命中。
        """
        first_pos: dict[str, int] = {}
        for code, keywords in self.BUSINESS_KEYWORDS.items():
            for kw in keywords:
                pos = text.find(kw)
                if pos != -1 and (code not in first_pos or pos < first_pos[code]):
                    first_pos[code] = pos
        return [c for c, _ in sorted(first_pos.items(), key=lambda x: x[1])]

    def _build_prompt(self, query: str) -> str:
        return (
            self.system_prompt.strip()
            + f"\n\n## 当前输入\n\n用户问题：{query}\n\n请直接输出 JSON。"
        )

    def _parse_response(self, response_text: str) -> IntentResult:
        text = response_text.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            if len(lines) > 1:
                text = "\n".join(lines[1:])
            if text.endswith("```"):
                text = text[:-3]
        try:
            data = json.loads(text)
        except (json.JSONDecodeError, ValueError):
            return IntentResult(intent_code="unclear", confidence=0.0)
        return IntentResult(
            intent_code=data.get("intent_code", "unclear"),
            confidence=float(data.get("confidence", 0.0)),
        )

    def resolve_sufficient(self, restructured_query: str, supplements: list[str],
                           company_names: list[str]) -> IntentResult | None:
        """引导信息足够时，把 unclear 提前解析为具体业务意图；不足则返回 None。

        判断标准：同时具备 客户名 + 业务维度词（业务维度可从当前重构问题
        或已收集的 supplements 中命中）。这样即使 LLM 意图识别保守地返回
        unclear，只要信息已够就不再追问，直接执行查询。
        """
        if not company_names:
            return None
        text = restructured_query + " " + " ".join(supplements)
        rule_multi = self.detect_multi_intents(text)
        if not rule_multi:
            return None
        return IntentResult(
            intent_code=rule_multi[0],
            confidence=0.8,
            intent_codes=rule_multi,
        )

    def has_specific_business_dimension(self, restructured_query: str,
                                        supplements: list[str]) -> bool:
        """业务维度是否已具体到可执行（含客户名）——用于业务意图下判断是否还需引导。

        仅命中泛词（如 cooperation 的"合作"）不算具体，需命中可执行的具体业务词。
        """
        text = restructured_query + " " + " ".join(supplements)
        return any(
            kw in text
            for keywords in self.BUSINESS_KEYWORDS.values()
            for kw in keywords
        )
