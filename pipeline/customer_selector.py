import re
from utils.schemas import SelectionPrompt, PendingSelection

_CN_ORDINAL = "一二三四五六七八九"


class CustomerSelector:
    """点选：候选展示 + 用户选择解析。不消耗引导轮；P4 注入 LT 弱排序。"""

    def open_selection(self, target_slot_id, candidates, original_query,
                       rewritten_query, intent_code, intent_codes) -> SelectionPrompt:
        return SelectionPrompt(
            selection_id=f"sel_{target_slot_id}",
            slot_id=target_slot_id,
            candidates=candidates,
            message="检测到多个同名客户，请选择您要查询的客户（可回复字母、序号或客户名称）：",
        )

    def build_pending(self, target_slot_id, candidates, original_query,
                      rewritten_query, intent_code, intent_codes,
                      customer_names, resolved_slots=None) -> PendingSelection:
        """customer_names = 打开点选时的解析输入；resolved_slots = 已确认槽位快照（调整 2：
        顺序消歧时多个 AMBIGUOUS slot 逐个确认，快照防止第二次重解析丢失第一次已确认的客户）。"""
        return PendingSelection(
            selection_id=f"sel_{target_slot_id}", target_slot_id=target_slot_id,
            candidates=candidates, original_query=original_query,
            rewritten_query=rewritten_query, intent_code=intent_code,
            intent_codes=intent_codes, customer_names=list(customer_names),
            resolved_slots=list(resolved_slots or []),
        )

    def rank_candidates(self, candidates, user_id, lt=None) -> list[dict]:
        """名称匹配优先（候选表序），LT 作弱排序：常看实体置前。"""
        if not lt:
            return list(candidates)
        ids = [c["customer_id"] for c in candidates]
        order = lt.rank_candidates(user_id, ids)
        pos = {cid: i for i, cid in enumerate(order)}
        return sorted(candidates, key=lambda c: pos.get(c["customer_id"], len(candidates)))

    def parse_selection_answer(self, text: str, candidates) -> str | None:
        """解析选择答案 → customer_id；非选择答案返回 None。

        支持：A/B/C 字母、数字、第X个（阿拉伯/中文序数）、候选名（含城市品牌倒序简称
        如 '武汉格力'、动词前缀口语如 '就选珠海格力'）。
        """
        if not text or not candidates:
            return None
        t = text.strip()
        for c in candidates:
            cid = c["customer_id"]
            if cid == t:
                return cid
            for n in (c.get("customer_name"), c.get("display_name")):
                if not n:
                    continue
                if n == t or (len(t) >= 2 and (n in t or t in n)):
                    return cid
            # 城市品牌倒序/口语化别名：剥动词前缀后按字符集匹配
            if len(t) >= 2:
                body = t
                for pre in ("就选", "我选", "选", "查一下"):
                    if body.startswith(pre):
                        body = body[len(pre):]
                        break
                if len(body) >= 2 and set(body) <= set(c.get("customer_name") or ""):
                    return cid
        m = re.fullmatch(r"[A-Za-z]", t)
        if m:
            idx = ord(m.group(0).upper()) - ord("A")
            if 0 <= idx < len(candidates):
                return candidates[idx]["customer_id"]
        if re.fullmatch(r"[1-9]", t):
            idx = int(t) - 1
            if 0 <= idx < len(candidates):
                return candidates[idx]["customer_id"]
        m = re.fullmatch(rf"第([1-9{_CN_ORDINAL}])个", t)
        if m:
            digit = m.group(1)
            idx = int(digit) if digit.isdigit() else _CN_ORDINAL.index(digit) + 1
            idx -= 1
            if 0 <= idx < len(candidates):
                return candidates[idx]["customer_id"]
        return None
