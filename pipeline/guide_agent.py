import json
import os
from utils.llm_client import LLMClient


class GuideAgent:
    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "guide_agent.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.template = f.read()

    def guide(self, rewritten_query: str, guide_state: dict) -> str:
        """
        纯函数：只生成澄清问题文本，不碰存储。

        Args:
            rewritten_query: 用户当前模糊提问
            guide_state: 全局状态中的引导状态快照
                {status: str, round: int, history: list, supplements: list}

        Returns:
            澄清问题的纯文本字符串
        """
        prompt = self.template.format(
            guide_round=guide_state["round"] + 1,
            rewritten_query=rewritten_query,
            supplements=json.dumps(guide_state.get("supplements", []), ensure_ascii=False),
            history=json.dumps(guide_state.get("history", []), ensure_ascii=False, indent=2),
        )
        try:
            return self.llm.call(prompt)
        except Exception:
            return "请问您可以提供更详细的信息吗？比如客户名称或您想了解的业务维度。"
