from utils.schemas import (
    InteractionState, PipelineResponse, CustomerSlot,
    ResolutionResult, SelectionPrompt, SceneAction, PendingSelection, ExecutionContext,
    InsightResult,
)

def test_interaction_states():
    names = {s.name for s in InteractionState}
    assert names == {"NORMAL","AWAITING_GUIDANCE","AWAITING_CUSTOMER_SELECTION",
                     "ACCESS_DENIED","NOT_FOUND","CHAT","EXHAUSTED","ERROR"}

def test_pipeline_response_v2_fields():
    r = PipelineResponse(answer_text="x", interaction_state=InteractionState.AWAITING_CUSTOMER_SELECTION,
                         selection=SelectionPrompt("sel","slot_1",[{"label":"A","customer_id":"C007"}],"请选择"),
                         actions=[SceneAction("GS014", {"customer_id":"C001","tab":"deposit"})])
    assert r.selection.selection_id == "sel"
    assert r.actions[0].scene_code == "GS014"
    assert r.action_menu == {} and r.recommended_questions == []
    assert r.recommend_questions == []   # V1 兼容属性（调整 9）

def test_slots_and_pending():
    slot = CustomerSlot("slot_1","RESOLVED","C001","华为","explicit")
    assert slot.slot_id == "slot_1"
    p = PendingSelection("pid","slot_2",[{"label":"A","customer_id":"C007"}],"格力，合作金额","查询格力合作金额","customer_insight.cooperation",["customer_insight.cooperation"],["格力"],
                         resolved_slots=[{"slot_id":"slot_1","customer_id":"C001"}])
    assert p.target_slot_id == "slot_2" and p.customer_names == ["格力"]
    assert p.resolved_slots == [{"slot_id":"slot_1","customer_id":"C001"}]   # 顺序消歧快照

def test_insight_result_success_fields():
    r = InsightResult(answer_text="ok")
    assert r.success is True and r.error_code is None
    bad = InsightResult(answer_text="无权限", success=False, error_code="ACCESS_DENIED")
    assert bad.success is False and bad.error_code == "ACCESS_DENIED"

def test_execution_context_user_and_customer_ids_defaults():
    assert ExecutionContext(raw_query="q", rewritten_query="q", intent_code="chat").user_id == "U1001"
    assert ExecutionContext(raw_query="q", rewritten_query="q", intent_code="chat").customer_ids == []
