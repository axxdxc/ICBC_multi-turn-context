import tempfile, os
from pipeline.orchestrator import Pipeline
from utils.schemas import RewriteResult, IntentResult, InsightResult, ResolutionResult

def _new_pipeline():
    return Pipeline(tempfile.mktemp(suffix=".db"))

def test_ambiguous_with_specific_dimension_opens_selection(monkeypatch):
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询格力合作金额", ["格力"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        resp = p.process("s", "格力，合作金额")
        assert resp.interaction_state.name == "AWAITING_CUSTOMER_SELECTION"
        assert {c["customer_id"] for c in resp.selection.candidates} == {"C007", "C008"}
    finally:
        os.unlink(p.db_path)

def test_ambiguous_vague_dimension_guides(monkeypatch):
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询格力与合作相关的情况", ["格力"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        resp = p.process("s", "格力，和它家合作的事")
        assert resp.interaction_state.name == "AWAITING_GUIDANCE"
    finally:
        os.unlink(p.db_path)

def test_selection_confirm_resumes_task_without_rewriter(monkeypatch):
    p = _new_pipeline()
    try:
        calls = {"n": 0}
        def fake_rewrite(raw, state):
            calls["n"] += 1
            return RewriteResult("查询格力合作金额", ["格力"])
        monkeypatch.setattr(p.rewriter, "rewrite", fake_rewrite)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        r1 = p.process("s", "格力，合作金额")
        assert r1.interaction_state.name == "AWAITING_CUSTOMER_SELECTION"
        before = calls["n"]
        monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("格力电器珠海合作金额"))
        # 文本路径：回复 "A" 选珠海
        r2 = p.process("s", "A")
        assert r2.answer_text == "格力电器珠海合作金额"
        assert calls["n"] == before            # 恢复执行不再走 rewriter
        assert p.global_state.get("s")["anchor_customer"]["customer_name"] == "格力电器珠海"
    finally:
        os.unlink(p.db_path)

def test_selection_button_direct_customer_id(monkeypatch):
    """按钮直达：selection 参数携带已选 customer_id。"""
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询格力合作金额", ["格力"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        r1 = p.process("s", "格力，合作金额")
        monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("格力电器武汉合作金额"))
        r2 = p.process("s", "格力电器武汉", selection="C008")   # 按钮带 customer_id
        assert r2.answer_text == "格力电器武汉合作金额"
    finally:
        os.unlink(p.db_path)

def test_new_question_abandons_selection(monkeypatch):
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询格力合作金额", ["格力"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        r1 = p.process("s", "格力，合作金额")
        assert r1.interaction_state.name == "AWAITING_CUSTOMER_SELECTION"
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询华为的贷款情况", ["华为"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.loan", 0.9))
        monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("华为贷款"))
        r2 = p.process("s", "帮我查下华为的贷款")   # 含新维度词 → 放弃点选
        assert r2.answer_text == "华为贷款"
        assert p.global_state.get("s")["pending_selection"] is None
    finally:
        os.unlink(p.db_path)

def test_sequential_disambiguation_two_ambiguous_slots(monkeypatch):
    """调整 2：多 AMBIGUOUS slot 逐个确认，全部 RESOLVED 才执行；执行带全部 customer_ids。"""
    p = _new_pipeline()
    try:
        fake = [
            ResolutionResult("slot_1", "AMBIGUOUS",
                             candidates=[{"customer_id": "C007", "customer_name": "格力电器珠海"},
                                         {"customer_id": "C008", "customer_name": "格力电器武汉"}]),
            ResolutionResult("slot_2", "AMBIGUOUS",
                             candidates=[{"customer_id": "C007", "customer_name": "格力电器珠海"},
                                         {"customer_id": "C008", "customer_name": "格力电器武汉"}]),
        ]
        monkeypatch.setattr(p.customer_resolver, "resolve", lambda names, uid: fake)
        monkeypatch.setattr(p.rewriter, "rewrite",
                            lambda raw, state: RewriteResult("比较格力，格力", ["格力"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.compare", 0.9,
                                                             ["customer_insight.compare"]))
        captured = {}
        def fake_execute(ctx):
            captured["ctx"] = ctx
            return InsightResult("格力双方对比")
        monkeypatch.setattr(p.customer_insight, "execute", fake_execute)
        r1 = p.process("s", "比较格力，格力")
        assert r1.interaction_state.name == "AWAITING_CUSTOMER_SELECTION"
        assert r1.selection.slot_id == "slot_1"
        r2 = p.process("s", "A")                       # slot_1 → 珠海
        assert r2.interaction_state.name == "AWAITING_CUSTOMER_SELECTION"
        assert r2.selection.slot_id == "slot_2"        # 下一个 AMBIGUOUS slot
        r3 = p.process("s", "B")                       # slot_2 → 武汉
        assert r3.interaction_state.name == "NORMAL"
        assert r3.answer_text == "格力双方对比"
        assert captured["ctx"].customer_ids == ["C007", "C008"]
    finally:
        os.unlink(p.db_path)

def test_selection_mixed_ambiguous_and_resolved(monkeypatch):
    """调整 2/3：格力(歧义) + 格力电器武汉(唯一) → 只点选一个 slot 即全部 RESOLVED 执行。"""
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite",
                            lambda raw, state: RewriteResult("查询格力与格力电器武汉的合作", ["格力", "格力电器武汉"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.compare", 0.9,
                                                             ["customer_insight.compare"]))
        captured = {}
        def fake_execute(ctx):
            captured["ctx"] = ctx
            return InsightResult("格力珠海对比格力武汉")
        monkeypatch.setattr(p.customer_insight, "execute", fake_execute)
        r1 = p.process("s", "比较格力，格力电器武汉")
        assert r1.interaction_state.name == "AWAITING_CUSTOMER_SELECTION"
        assert r1.selection.slot_id == "slot_1"
        r2 = p.process("s", "A")                       # 格力 → 珠海，slot_2 已唯一
        assert r2.interaction_state.name == "NORMAL"
        assert captured["ctx"].customer_ids == ["C007", "C008"]
    finally:
        os.unlink(p.db_path)
