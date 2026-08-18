from utils.schemas import SceneAction


class SceneJump:
    """菜单跳转：场景码 → 优先级 → 标签 → 结构化 Action。业务层不生成 URL。
    判定源是用户 Query（调整 7），不是 LLM answer_text；compare 携带全部 customer_ids（调整 8）。"""

    SCENE_REGISTRY = {
        "customer_insight.basic_info": "GS014",
        "customer_insight.deposit": "GS014",
        "customer_insight.loan": "GS014",
        "customer_insight.credit": "GS014",
        "customer_insight.risk": "GS014",
        "customer_insight.cooperation": "GS014",
        "customer_insight.compare": "GS015",
    }
    TAB_MAP = {
        "customer_insight.basic_info": "overview",
        "customer_insight.deposit": "deposit",
        "customer_insight.loan": "loan",
        "customer_insight.credit": "credit",
        "customer_insight.risk": "risk",
        "customer_insight.cooperation": "cooperation",
        "customer_insight.compare": "compare",
    }
    COOP_ITEMS = ("票据贴现", "代发工资", "流动资金贷款", "企业网银", "现金管理")

    def build_action(self, intent_code, intent_codes, customer_ids, query) -> SceneAction:
        if intent_code == "customer_insight.compare" or "customer_insight.compare" in (intent_codes or []):
            # compare：多客户（调整 8），params 用 customer_ids 列表
            return SceneAction(
                scene_code=self.SCENE_REGISTRY["customer_insight.compare"],
                params={"customer_ids": list(customer_ids), "tab": "compare", "source_page": "chat"},
            )
        tab = self.TAB_MAP.get(intent_code, "overview")
        if "customer_insight.cooperation" in (intent_codes or [intent_code]):
            if any(item in query for item in self.COOP_ITEMS):
                tab = "cooperation_item"
        cid = (customer_ids or ["C000"])[0]
        return SceneAction(
            scene_code=self.SCENE_REGISTRY.get(intent_code, "GS014"),
            params={"customer_id": cid, "tab": tab, "source_page": "chat"},
        )

    def build_actions(self, intent_codes, customer_ids, query) -> list[SceneAction]:
        primary = (intent_codes or ["customer_insight.deposit"])[0]
        return [self.build_action(primary, intent_codes, customer_ids, query)]


class LegacyActionMenuAdapter:
    """把 SceneAction 转为旧 action_menu 字段（仅供当前 Streamlit；未来直接删）。
    URL 只在本 Adapter 内生成；compare 转 customer_compare，普通转 customer_detail。"""

    @staticmethod
    def to_action_menu(action: SceneAction) -> dict:
        if "customer_ids" in action.params:
            ids = ",".join(action.params["customer_ids"])
            return {
                "enable_jump": True,
                "menu_title": "前往客户对比页",
                "target_url": f"system://customer_compare?id={ids}&tab=compare",
            }
        return {
            "enable_jump": True,
            "menu_title": "前往客户洞察详情页",
            "target_url": (f"system://customer_detail?id={action.params.get('customer_id')}"
                           f"&tab={action.params.get('tab')}"),
        }