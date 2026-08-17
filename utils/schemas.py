from dataclasses import dataclass, field
from enum import Enum


class InteractionState(str, Enum):
    """PipelineResponse 交互状态机（Schemas V2）。

    成员名精确：NORMAL / AWAITING_GUIDANCE / AWAITING_CUSTOMER_SELECTION /
    ACCESS_DENIED / NOT_FOUND / CHAT / EXHAUSTED / ERROR。
    """
    NORMAL = "NORMAL"
    AWAITING_GUIDANCE = "AWAITING_GUIDANCE"
    AWAITING_CUSTOMER_SELECTION = "AWAITING_CUSTOMER_SELECTION"
    ACCESS_DENIED = "ACCESS_DENIED"
    NOT_FOUND = "NOT_FOUND"
    CHAT = "CHAT"
    EXHAUSTED = "EXHAUSTED"
    ERROR = "ERROR"


@dataclass
class CustomerSlot:
    """客户槽位：消歧 / 顺序补全中追踪单个槽位状态。"""
    slot_id: str
    status: str                            # RESOLVED / AMBIGUOUS / PENDING
    customer_id: str | None = None
    customer_name: str | None = None
    source: str | None = None              # explicit / alias / anchor / history


@dataclass
class ResolutionResult:
    """槽位解析结果：一次解析尝试后每个槽位的归属。"""
    slot_id: str
    status: str                            # RESOLVED / AMBIGUOUS / PENDING
    customer_id: str | None = None
    customer_name: str | None = None
    candidates: list[dict] = field(default_factory=list)


@dataclass
class SelectionPrompt:
    """待用户消歧的选择提示：候选列表 + 提示语。"""
    selection_id: str
    slot_id: str
    candidates: list[dict] = field(default_factory=list)
    message: str = ""


@dataclass
class SceneAction:
    """前端场景动作：scene_code 控制跳转，params 携带入参。"""
    scene_code: str
    params: dict = field(default_factory=dict)


@dataclass
class PendingSelection:
    """挂起的选择会话：供后续轮次回填用户选定的候选。"""
    selection_id: str
    target_slot_id: str
    candidates: list[dict] = field(default_factory=list)
    original_query: str = ""
    rewritten_query: str = ""
    intent_code: str = ""
    intent_codes: list[str] = field(default_factory=list)
    customer_names: list[str] = field(default_factory=list)
    resolved_slots: list[dict] = field(default_factory=list)   # 已确认槽位 [{"slot_id","customer_id","customer_name"}]，顺序消歧用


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
    user_id: str = "U1001"                # 数据层二次校验与 LT 计数用（T8/T10 填充）
    customer_ids: list[str] = field(default_factory=list)


@dataclass
class InsightResult:
    answer_text: str
    action_menu: dict = field(default_factory=dict)
    raw_api_payloads: dict = field(default_factory=dict)
    success: bool = True                  # LT 写入与状态推导依据
    error_code: str | None = None         # "ACCESS_DENIED" / "NO_DATA" / "LLM_ERROR" / None


@dataclass
class PipelineResponse:
    """V2：正式字段 recommended_questions；recommend_questions 仅作只读属性兼容 V1 读访问。

    自定义 __init__ 同时接受 V1 旧关键字 recommend_questions= 与 V2 正式字段
    recommended_questions=，保证既有 orchestrator 构造不受影响（V1 别名仅用于构造，
    正式契约与后续 T6 起的 _recommend 返回值统一使用 recommended_questions）。
    """
    answer_text: str
    interaction_state: InteractionState = InteractionState.NORMAL
    selection: SelectionPrompt | None = None
    actions: list[SceneAction] = field(default_factory=list)
    recommended_questions: list[str] = field(default_factory=list)
    action_menu: dict = field(default_factory=dict)
    debug_info: dict = field(default_factory=dict)

    def __init__(
        self,
        answer_text: str,
        interaction_state: InteractionState = InteractionState.NORMAL,
        selection: SelectionPrompt | None = None,
        actions: list[SceneAction] | None = None,
        recommended_questions: list[str] | None = None,
        action_menu: dict | None = None,
        debug_info: dict | None = None,
        recommend_questions: list[str] | None = None,   # V1 兼容别名（构造期归一）
    ):
        self.answer_text = answer_text
        self.interaction_state = interaction_state
        self.selection = selection
        self.actions = actions if actions is not None else []
        if recommend_questions is not None:
            self.recommended_questions = recommend_questions
        else:
            self.recommended_questions = recommended_questions if recommended_questions is not None else []
        self.action_menu = action_menu if action_menu is not None else {}
        self.debug_info = debug_info if debug_info is not None else {}

    @property
    def recommend_questions(self) -> list[str]:
        """V1 兼容别名（调整 9）：旧 Streamlit / 既有测试按旧字段名访问仍可用，
        不再把旧字段固化进 V2 契约。与 LegacyActionMenuAdapter 同理，删除时仅清此属性。"""
        return self.recommended_questions
