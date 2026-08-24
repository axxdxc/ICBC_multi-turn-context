import json
import os
from utils.schemas import RewriteResult
from utils.llm_client import LLMClient


class Rewriter:
    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "rewriter.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.prompt_template = f.read()

    def rewrite(self, raw_query: str, global_state: dict) -> RewriteResult:
        history = self._build_history(global_state)
        prompt = self._build_prompt(history, raw_query)
        response_text, _ = self.llm.call(prompt, response_format="json_object")
        return self._parse_response(response_text, raw_query)

    def _build_history(self, state: dict) -> list[dict]:
        history = []
        for t in state.get("recent_turns", []):
            topic = t.get("intent", "") or ""
            entity = t.get("key_entity", "") or ""
            summary = f"[系统回复了关于{entity}{topic}的信息]"
            history.append({
                "question": t.get("raw_query", ""),
                "answer": summary,
            })

        guide_state = state.get("guide_state", {})
        if guide_state.get("status") == "GUIDING":
            for h in guide_state.get("history", []):
                history.append({
                    "question": h.get("user_supplement", ""),
                    "answer": h.get("agent_question", ""),
                })
        return history

    def _build_prompt(self, history: list[dict], query: str) -> str:
        history_json = json.dumps(history, ensure_ascii=False, indent=2)
        system_part = self.prompt_template.strip()
        user_part = (
            f"\n\n## 当前输入\n\n"
            f"history: {history_json}\n"
            f"query: \"{query}\"\n\n"
            f"请按照上述规则和输出格式，输出标准 JSON。"
        )
        return system_part + user_part

    def _parse_response(self, response_text: str, raw_query: str) -> RewriteResult:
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
            return RewriteResult(
                restructured_query=raw_query,
                company_names=[],
                org_names=[],
                need_history_response=False,
                referenced_turn_id=None,
            )
        return RewriteResult(
            restructured_query=data.get("restructured_query", raw_query),
            company_names=data.get("company_names", []),
            org_names=data.get("org_names", []),
            need_history_response=data.get("need_history_response", False),
            referenced_turn_id=data.get("referenced_turn_id"),
        )
