from dataclasses import dataclass, field


@dataclass
class RewriteResult:
    restructured_query: str
    company_names: list[str] = field(default_factory=list)
    need_history_response: bool = False
    referenced_turn_id: int | None = None


@dataclass
class IntentResult:
    intent_code: str          # one of the 9 intent codes
    confidence: float         # 0.0 ~ 1.0


@dataclass
class ExecutionContext:
    raw_query: str
    rewritten_query: str
    intent_code: str
    target_customers: list[str] = field(default_factory=list)
    history_text: str | None = None


@dataclass
class InsightResult:
    answer_text: str
    action_menu: dict = field(default_factory=dict)
    raw_api_payloads: dict = field(default_factory=dict)


@dataclass
class PipelineResponse:
    answer_text: str
    action_menu: dict = field(default_factory=dict)
    recommend_questions: list[str] = field(default_factory=list)
    debug_info: dict = field(default_factory=dict)
