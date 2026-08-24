import json
import os
from utils.schemas import ExecutionContext, InsightResult
from utils.llm_client import LLMClient
from data.mock_data import MOCK_DATA_MAP, CUSTOMER_TO_ID, COOP_ITEMS, MOCK_CUSTOMER_DATA
from data.mock_data_repo import MockDataRepository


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
        self.repo = MockDataRepository()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "summarizer.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.template = f.read()
        multi_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "summarizer_multi.md")
        with open(multi_path, "r", encoding="utf-8") as f:
            self.multi_template = f.read()

    def _get_customer_id(self, ctx) -> str:
        """优先取已解析的 customer_ids（T8/T10 填充）；否则按 target_customers[0] 走注册表兜底。"""
        if getattr(ctx, "customer_ids", None):
            return ctx.customer_ids[0]
        name = ctx.target_customers[0] if ctx.target_customers else ""
        return CUSTOMER_TO_ID.get(name, "C000")

    def execute(self, context: ExecutionContext) -> InsightResult:
        # 1. 取 mock 数据（经 MockDataRepository 二次校验）
        mock_data = self._get_mock(context)

        # 2. 越权/空数据门控
        if mock_data is None:
            return InsightResult(
                answer_text="无权限访问该客户数据",
                action_menu={}, raw_api_payloads={},
                success=False, error_code="ACCESS_DENIED",
            )
        if mock_data == {}:
            return InsightResult(
                answer_text="暂未查询到该客户的相关数据",
                action_menu={}, raw_api_payloads={},
                success=False, error_code="NO_DATA",
            )

        # 3. 获取 customer_id
        customer_id = self._get_customer_id(context)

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
        response_text, _ = self.llm.call(prompt)

        # 5. Action Menu 由 SceneJump 接管（T15），CustomerInsight 不再解析
        answer_text = response_text

        return InsightResult(
            answer_text=answer_text,
            action_menu={},
            raw_api_payloads=mock_data,
            success=True, error_code=None,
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

        cid = self._get_customer_id(context)

        # 越权检查
        data0 = self.repo.get_data(cid, codes[0], context.user_id)
        if data0 is None:
            return InsightResult(
                answer_text="无权限访问该客户数据",
                action_menu={}, raw_api_payloads={},
                success=False, error_code="ACCESS_DENIED",
            )

        # 每个维度一节，节名用人类可读标签，数据经 repo 按 customer_id 读取
        sections = []
        has_data = False
        for code in codes:
            label = self.INTENT_LABELS.get(code, code)
            data = self.repo.get_data(cid, code, context.user_id) or {}
            if data:
                has_data = True
            sections.append(f"### {label}（{code}）\n{json.dumps(data, ensure_ascii=False, indent=2)}")

        if not has_data:
            return InsightResult(
                answer_text="暂未查询到该客户的相关数据",
                action_menu={}, raw_api_payloads={},
                success=False, error_code="NO_DATA",
            )

        customer_id = cid

        prompt = self.multi_template.format(
            target_customers=json.dumps(context.target_customers, ensure_ascii=False),
            sections="\n\n".join(sections),
            history_text=context.history_text or "无",
            customer_id=customer_id,
            primary_tab=self.TAB_MAP.get(codes[0], "overview"),
        )

        response_text, _ = self.llm.call(prompt)

        # Action Menu 由 SceneJump 接管（T15）
        answer_text = response_text

        return InsightResult(
            answer_text=answer_text,
            action_menu={},
            raw_api_payloads={"intent_codes": codes},
            success=True, error_code=None,
        )

    def _cooperation_mock(self, context: ExecutionContext, cid: str, coop_data: dict) -> dict:
        """合作维度两级执行（经 MockDataRepository 取数，保留原有概览/下钻逻辑）：
        - 详情模式：query 中命中某项具体合作（如"票据贴现"）→ 返回该合作明细；
        - 概览模式：未命中具体项（"所有/全部合作"等）→ 返回整体情况 + 各项合作摘要数据。
        coop_data 来自 repo（MOCK_CUSTOMER_DATA[cid] 优先，否则回退 COOP_ITEMS 共享模板）。
        ExecutionContext 已带 raw_query + rewritten_query，扫描两者取并集，防 rewriter 重构丢词。
        """
        text = f"{context.raw_query or ''} {context.rewritten_query or ''}"
        for item in COOP_ITEMS:
            if item in text:
                return {"cooperation_item": item, **COOP_ITEMS[item]}
        # 概览模式：coop_data 含客户专属概览字段时优先使用，否则用默认值
        overview = {
            "合作起始年份": coop_data.get("合作起始年份", "2005"),
            "近一年交易笔数": coop_data.get("近一年交易笔数", "2,340笔"),
            "近一年结算金额": coop_data.get("近一年结算金额", "320亿元"),
            "综合贡献度": coop_data.get("综合贡献度", "A级"),
        }
        return {"整体情况": overview, "各项合作概览": COOP_ITEMS}

    def _get_mock(self, context: ExecutionContext) -> dict | None:
        cid = self._get_customer_id(context)
        data = self.repo.get_data(cid, context.intent_code, context.user_id)
        if data is None:
            return None  # 越权

        if context.intent_code == "customer_insight.cooperation":
            return self._cooperation_mock(context, cid, data)

        if context.intent_code == "customer_insight.compare" and len(context.target_customers) >= 2:
            # 对比模式：取各客户快照数据（硬编码兜底兼容既有测试）
            c1_name = context.target_customers[0]
            c2_name = context.target_customers[1]
            cid1 = CUSTOMER_TO_ID.get(c1_name, "C000")
            cid2 = CUSTOMER_TO_ID.get(c2_name, "C000")
            snap1 = MOCK_CUSTOMER_DATA.get(cid1, {}).get("compare_snapshot", {})
            snap2 = MOCK_CUSTOMER_DATA.get(cid2, {}).get("compare_snapshot", {})
            if not snap1 and not snap2:
                return {}
            return {c1_name: dict(snap1), c2_name: dict(snap2)}

        return data
