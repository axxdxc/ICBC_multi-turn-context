from dataclasses import dataclass, field


@dataclass
class RewriteResult:
    restructured_query: str
    company_names: list[str] = field(default_factory=list)
    org_names: list[str] = field(default_factory=list)  # 分行/支行/网点等机构名，与公司名分开
    need_history_response: bool = False
    referenced_turn_id: int | None = None


@dataclass
class IntentResult:
    intent_code: str          # one of the 9 intent codes（多意图时为主意图/第一个）
    confidence: float         # 0.0 ~ 1.0
    intent_codes: list[str] = field(default_factory=list)  # 多意图列表（按提及顺序）；单意图时为空或单元素


@dataclass
class ExecutionContext:
    raw_query: str
    rewritten_query: str
    intent_code: str
    target_customers: list[str] = field(default_factory=list)
    history_text: str | None = None
    intent_codes: list[str] = field(default_factory=list)  # 多意图列表，execute_multi 用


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
