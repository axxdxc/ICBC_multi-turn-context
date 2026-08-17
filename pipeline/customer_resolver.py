# pipeline/customer_resolver.py
from utils.schemas import ResolutionResult
from data.customer_registry import (
    ENTITIES, resolve_alias, extract_customer_mentions, get_allowed_customer_ids,
)


class CustomerResolver:
    """客户实体解析统一入口（前置过滤）。不排序、不写状态、不读业务数据、不依赖 LT。"""

    def resolve(self, customer_names: list[str], user_id: str) -> list[ResolutionResult]:
        """显式名字列表：每个名字独立解析。不做整句候选合并（合并会造成多客户
        退化成单个 AMBIGUOUS slot 的 bug，调整 3）。"""
        allowed = get_allowed_customer_ids(user_id)
        return [self._resolve_one(name, allowed, i) for i, name in enumerate(customer_names or [])]

    def resolve_query_text(self, text: str, user_id: str) -> list[ResolutionResult]:
        """整句原话兜底：按 mention 级解析，每个 mention 独立成 slot。"""
        allowed = get_allowed_customer_ids(user_id)
        mentions = extract_customer_mentions(text)
        return [self._resolve_one(m["mention"], allowed, i) for i, m in enumerate(mentions)]

    def _resolve_one(self, name: str, allowed: set[str], idx: int) -> ResolutionResult:
        slot_id = f"slot_{idx + 1}"
        if not name:
            return ResolutionResult(slot_id=slot_id, status="MISSING")
        cands = resolve_alias(name)
        if not cands:
            return ResolutionResult(slot_id=slot_id, status="NOT_FOUND")
        allowed_cands = [c for c in cands if c in allowed]
        if not allowed_cands:
            # 唯一命中但越权 / 歧义但全越权 → 统一 ACCESS_DENIED，不展示候选
            cid = cands[0]
            unique = len(set(cands)) == 1
            return ResolutionResult(
                slot_id=slot_id, status="ACCESS_DENIED",
                customer_id=cid if unique else None,
                customer_name=ENTITIES[cid].name if unique else None,
                candidates=[],
            )
        if len(allowed_cands) > 1:
            return ResolutionResult(
                slot_id=slot_id, status="AMBIGUOUS",
                candidates=[{"customer_id": c, "customer_name": ENTITIES[c].name} for c in allowed_cands],
            )
        cid = allowed_cands[0]
        return ResolutionResult(slot_id=slot_id, status="RESOLVED",
                                customer_id=cid, customer_name=ENTITIES[cid].name)
