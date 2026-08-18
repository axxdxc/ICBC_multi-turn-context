from data.customer_registry import get_allowed_customer_ids
from data.mock_data import MOCK_DATA_MAP, COOP_ITEMS, MOCK_CUSTOMER_DATA


class MockDataRepository:
    """按 customer_id + intent_code 读取业务数据（调整 5：MOCK_CUSTOMER_DATA 优先，
    主要演示客户少量差异；其余回退共享模板 MOCK_DATA_MAP / COOP_ITEMS），
    读取前二次校验 AccessScope（defense-in-depth）。"""

    def check_access(self, customer_id: str, user_id: str) -> bool:
        return customer_id in get_allowed_customer_ids(user_id)

    def get_data(self, customer_id: str, intent_code: str, user_id: str) -> dict | None:
        if not self.check_access(customer_id, user_id):
            return None
        per_customer = MOCK_CUSTOMER_DATA.get(customer_id, {})
        if intent_code in per_customer:
            return dict(per_customer[intent_code])
        if intent_code == "customer_insight.cooperation":
            return dict(COOP_ITEMS)
        if intent_code == "customer_insight.compare":
            return dict(MOCK_DATA_MAP.get("customer_insight.deposit", {}))
        return dict(MOCK_DATA_MAP.get(intent_code, {}))