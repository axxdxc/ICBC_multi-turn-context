# -*- coding: utf-8 -*-
"""SlotResolver：三层 Memory Integration 的 Layer 2 核心。

优先级链：Current Turn > Session Context > Long-Term Memory > Default

置信度门控：
- AUTO_FILL（≥5 次）：自动填入长期记忆中的高频客户槽位
- SUGGEST（≥2 次）：返回建议客户名，让引导层用确定性问句确认
- IGNORE（<2 次）：频次不足，不介入

设计原则：
- 只解析"当前查询无显式客户名 + 无会话锚定"的场景
- 避免 LLM 幻觉：不修改 canonical query，不依赖 Rewriter
- 可测试：纯逻辑 + 阈值，无 LLM 调用
"""

from utils.schemas import CustomerSlot


class SlotResolver:
    """三层 Slot Resolution + 置信度门控。"""

    AUTO_FILL_THRESHOLD = 5
    SUGGEST_THRESHOLD = 2

    def resolve(self, slots: list, state: dict,
                lt_profile: dict | None, user_id: str) -> tuple[list, str | None]:
        """执行三层解析。

        Args:
            slots: 当前轮已解析槽位（来自 _customer_resolution）
            state: 全局状态（含 anchor_customer）
            lt_profile: 用户长期记忆画像（None 或 dict）
            user_id: 当前用户 ID

        Returns:
            (slots, suggested_customer):
                slots 可能被注入 lt_autofill 槽位；
                suggested_customer 在 SUGGEST 模式时返回建议客户名，否则 None。
        """
        # 1) Explicit：当前查询已含客户名（无论 RESOLVED 还是 AMBIGUOUS）→ LT 不介入
        #    AMBIGUOUS 表示用户已明确提及客户名但有歧义，LT 不应覆盖用户的显式意图
        if slots:
            return slots, None

        # 2) Session Context：上轮已锚定客户 → LT 不介入
        if state.get("anchor_customer"):
            return slots, None

        # 3) LT Memory：无显式客户也无会话锚定，查长期记忆
        if not lt_profile:
            return slots, None

        top = next(iter(lt_profile.get("frequent_customers", [])), None)
        if not top:
            return slots, None

        count = top.get("count", 0)

        # AUTO_FILL：高频客户，自动填入槽位
        if count >= self.AUTO_FILL_THRESHOLD:
            new_slot = CustomerSlot(
                slot_id="slot_lt_autofill",
                status="RESOLVED",
                customer_id=top["customer_id"],
                customer_name=top["customer_name"],
                source="lt_autofill",
            )
            return [new_slot], None

        # SUGGEST：中等频率，建议引导层用确定性问句确认
        if count >= self.SUGGEST_THRESHOLD:
            return slots, top["customer_name"]

        # IGNORE：频次不足，不介入
        return slots, None