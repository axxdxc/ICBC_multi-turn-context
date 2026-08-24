import json
import os
from config import MAX_GUIDE_ROUNDS
from utils.llm_client import LLMClient
from utils.referent_check import has_referent_escape

SAFE_GUIDE_FALLBACK = "请问您可以提供更具体的客户名称或业务维度吗？方便我为您准确查询。"


class GuideAgent:
    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "guide_agent.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.template = f.read()

    def guide(self, rewritten_query: str, guide_state: dict,
              org_names: list[str] | None = None) -> str:
        """
        纯函数：只生成澄清问题文本，不碰存储。

        Args:
            rewritten_query: 用户当前模糊提问
            guide_state: 全局状态中的引导状态快照
                {status: str, round: int, history: list, supplements: list, org_names: list}
            org_names: 已落地的机构名（分行/支行/网点），用于运行时兜底判定机构代称
                      是否可绑定；None 时视为未提供

        Returns:
            澄清问题的纯文本字符串
        """
        prompt = self.template.format(
            guide_round=guide_state["round"] + 1,
            max_rounds=MAX_GUIDE_ROUNDS,
            rewritten_query=rewritten_query,
            supplements=json.dumps(guide_state.get("supplements", []), ensure_ascii=False),
            history=json.dumps(guide_state.get("history", []), ensure_ascii=False, indent=2),
        )
        try:
            answer, _ = self.llm.call(prompt)
        except Exception:
            return "请问您可以提供更详细的信息吗？比如客户名称或您想了解的业务维度。"
        # 运行时兜底：模型仍违反“代指铁律”时，用安全问句替换，不让逃逸输出出门
        escapes = has_referent_escape(answer, {
            "supplements": guide_state.get("supplements", []),
            "org_names": org_names or [],
        })
        if escapes:
            return SAFE_GUIDE_FALLBACK
        return answer
