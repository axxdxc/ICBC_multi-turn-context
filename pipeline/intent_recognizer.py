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

    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "intent_recognizer.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.system_prompt = f.read()

    def recognize(self, rewritten_query: str) -> IntentResult:
        # 快速规则预筛：极明显闲聊
        for keyword, code in self.SIMPLE_RULES.items():
            if keyword in rewritten_query:
                return IntentResult(intent_code=code, confidence=0.95)

        prompt = self._build_prompt(rewritten_query)
        response_text = self.llm.call(prompt, response_format="json_object")
        return self._parse_response(response_text)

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
