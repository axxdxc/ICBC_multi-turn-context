import tempfile, os
import json
import sqlite3
from datetime import datetime, timezone, timedelta
from pipeline.orchestrator import Pipeline, CHAT_FALLBACK
from utils.schemas import RewriteResult, IntentResult, InsightResult
from tests.assert_helpers import assert_company_in


def _new_pipeline():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    return p


def test_process_first_turn():
    p = _new_pipeline()
    try:
        sess = "sess_t1"
        resp = p.process(sess, "查一下华为的基本信息")
        assert len(resp.answer_text) > 0
        assert resp.debug_info["intent_code"] == "customer_insight.basic_info"
        assert resp.debug_info["need_history_response"] is False
    finally:
        os.unlink(p.db_path)


def test_process_chat():
    p = _new_pipeline()
    try:
        sess = "sess_t2"
        resp = p.process(sess, "今天天气怎么样")
        assert resp.answer_text == CHAT_FALLBACK
        assert resp.debug_info["intent_code"] == "chat"
    finally:
        os.unlink(p.db_path)


def test_process_omit_subject():
    """S1: 省略主语"""
    p = _new_pipeline()
    try:
        sess = "sess_t3"
        p.process(sess, "华为的存款情况")
        resp = p.process(sess, "贷款呢？")
        assert "华为" in resp.debug_info["rewritten_query"] or "华为" in resp.debug_info["company_names"]
    finally:
        os.unlink(p.db_path)


def test_process_guide_then_complete():
    """S5: 引导后补全"""
    p = _new_pipeline()
    try:
        sess = "sess_t4"
        # Round 1: 模糊提问 → 引导
        resp1 = p.process(sess, "那个东西怎么样了")
        assert len(resp1.answer_text) > 0  # 引导问题
        # Round 2: 用户补充 → 仍模糊 → 再引导
        resp2 = p.process(sess, "就是上次说的那个合作的事")
        assert len(resp2.answer_text) > 0
        # Round 3: 维度已明确但客户仍未落地 → 引导补客户，而非编造“该客户”回答
        resp3 = p.process(sess, "合作金额")
        assert resp3.debug_info["intent_code"] == "unclear"
        assert len(resp3.answer_text) > 0
        # Round 4: 补上客户 → 正常执行
        resp4 = p.process(sess, "华为，合作金额")
        assert "customer_insight.cooperation" in resp4.debug_info["intent_code"]
    finally:
        os.unlink(p.db_path)


def test_process_guide_exhausted():
    """引导超限(最多 3 轮引导,第 4 次模糊才兜底)"""
    p = _new_pipeline()
    try:
        sess = "sess_t5"
        p.process(sess, "那个东西")      # → 引导 Q1
        p.process(sess, "就是那个")      # → 引导 Q2
        p.process(sess, "还是那个")      # → 引导 Q3(第3轮)
        resp = p.process(sess, "再想想") # → 兜底
        assert "抱歉" in resp.answer_text
    finally:
        os.unlink(p.db_path)


def test_guide_round_3_still_asks_question(monkeypatch):
    """第 3 轮引导仍应出引导问题(上限为 3,而非 2)。"""
    p = _new_pipeline()
    monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请补充信息")
    try:
        sess = "sess_r3"
        p.global_state.create(sess)
        p.global_state.update(sess, {"guide_state.status": "GUIDING", "guide_state.round": 2})
        resp = p._handle_guidance(sess, "还是那个", RewriteResult("还是那个", ["华为"]))
        assert resp.answer_text == "请补充信息"
        assert p.global_state.get(sess)["guide_state"]["round"] == 3
    finally:
        os.unlink(p.db_path)


def test_guide_round_4_exhausted():
    """第 4 次仍模糊 → 兜底,不再问引导问题。"""
    p = _new_pipeline()
    try:
        sess = "sess_r4"
        p.global_state.create(sess)
        p.global_state.update(sess, {"guide_state.status": "GUIDING", "guide_state.round": 3})
        resp = p._handle_guidance(sess, "再想想", RewriteResult("再想想", ["华为"]))
        assert "抱歉" in resp.answer_text
        assert p.global_state.get(sess)["guide_state"]["status"] == "EXHAUSTED"
    finally:
        os.unlink(p.db_path)


def test_sufficient_info_skips_guidance(monkeypatch):
    """已收集到客户名+业务维度时,即使意图识别为 unclear 也应跳过引导直接执行。"""
    p = _new_pipeline()
    rr = RewriteResult("华为的贷款情况", ["华为"])
    monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
    monkeypatch.setattr(p.intent_recognizer, "recognize", lambda q, raw=None: IntentResult("unclear", 0.3))
    monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("华为贷款余额 152 亿"))
    # 若错误进入引导,直接报错暴露问题
    monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应进入引导")))
    try:
        sess = "sess_ok"
        resp = p.process(sess, "华为的贷款情况")
        assert resp.debug_info["intent_code"] == "customer_insight.loan"
        assert resp.answer_text == "华为贷款余额 152 亿"
    finally:
        os.unlink(p.db_path)


def test_vague_business_dimension_still_guides(monkeypatch):
    """业务意图但维度泛化（如仅"合作"）→ 应继续引导，而非直接放行。
    客户已点名（格力）→ 确定性问"某一项还是所有"，不再走 LLM。"""
    p = _new_pipeline()
    rr = RewriteResult("查询格力与合作相关的情况", ["格力"])
    monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
    monkeypatch.setattr(p.intent_recognizer, "recognize",
                        lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
    monkeypatch.setattr(p.guide_agent, "guide",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应走 LLM 引导")))
    try:
        sess = "sess_vague"
        resp = p.process(sess, "格力，和它家合作的事")
        assert "某一项" in resp.answer_text, f"应确定性问单项还是所有: {resp.answer_text}"
        assert "所有" in resp.answer_text
        assert "哪位客户" not in resp.answer_text
    finally:
        os.unlink(p.db_path)


def test_specific_business_dimension_executes(monkeypatch):
    """业务维度已具体（如“合作金额”）→ 直接放行执行。"""
    p = _new_pipeline()
    rr = RewriteResult("查询格力合作金额", ["格力"])
    monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
    monkeypatch.setattr(p.intent_recognizer, "recognize",
                        lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
    monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("合作金额数据"))
    monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应进入引导")))
    try:
        sess = "sess_spec"
        resp = p.process(sess, "格力，合作金额")
        assert resp.answer_text == "合作金额数据"
        assert resp.debug_info["intent_code"] == "customer_insight.cooperation"
    finally:
        os.unlink(p.db_path)


def test_first_turn_specific_coop_item_executes(monkeypatch):
    """首轮直接问"华为企业网银" → 具体合作项名算充分维度，直接执行，不引导。"""
    p = _new_pipeline()
    rr = RewriteResult("查询华为的企业网银情况", ["华为"])
    monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
    monkeypatch.setattr(p.intent_recognizer, "recognize",
                        lambda q, raw=None: IntentResult("unclear", 0.3))
    monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("华为企业网银详情"))
    monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请补充具体信息")
    try:
        sess = "sess_B1"
        resp = p.process(sess, "华为，企业网银")
        assert resp.answer_text == "华为企业网银详情"
        assert resp.debug_info["intent_code"] == "customer_insight.cooperation"
    finally:
        os.unlink(p.db_path)


class TestCooperationOverviewDirectRule:
    """合作概览直连规则兜底：上一轮是引导轮、引导话题是"合作"（以 user_supplement 为准）、
    本轮答范围词且客户已落地 → 放行概览；即使引导问题措辞没含"所有"、rewriter 偏航
    （"合作的所有情况"等不命中词表）也放行，避免重复引导死循环。"""

    _COOP_QUESTION = ("请问您具体想了解某一项合作的详细情况，还是所有合作的整体情况？"
                      "可回复某项合作名称（如票据贴现、代发工资），或直接回复『所有』查看全部合作情况")

    def _seed_guide(self, p, sess: str, question: str, supplements: list[str],
                    user_supplement: str = "华为的合作情况"):
        p.global_state.create(sess)
        p.global_state.update(sess, {
            "guide_state.status": "GUIDING",
            "guide_state.round": 1,
            "guide_state.history": [{
                "round": 1,
                "agent_question": question,
                "user_supplement": user_supplement,
            }],
            "guide_state.supplements": supplements,
        })

    def _patch_execute(self, p, monkeypatch, answer: str = "华为全部合作概览"):
        monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult(answer))
        monkeypatch.setattr(p.guide_agent, "guide",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应进入引导")))

    def test_direct_rule_fires_when_confident(self, monkeypatch):
        """LLM 已判 cooperation 但维度闸门仍拦（泛合作）→ 直连规则放行概览。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为的合作情况", ["华为"])  # 偏航：丢了"所有"
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        self._patch_execute(p, monkeypatch)
        try:
            sess = "sess_coop1"
            self._seed_guide(p, sess, self._COOP_QUESTION, ["华为"])
            resp = p.process(sess, "所有")
            assert resp.answer_text == "华为全部合作概览"
            assert resp.debug_info["intent_code"] == "customer_insight.cooperation"
        finally:
            os.unlink(p.db_path)

    def test_direct_rule_fires_when_unclear(self, monkeypatch):
        """LLM 判 unclear 且 resolve_sufficient 不足 → 直连规则同样放行。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为的合作情况", ["华为"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("unclear", 0.3))
        self._patch_execute(p, monkeypatch)
        try:
            sess = "sess_coop2"
            self._seed_guide(p, sess, self._COOP_QUESTION, ["华为"])
            resp = p.process(sess, "所有")
            assert resp.answer_text == "华为全部合作概览"
            assert resp.debug_info["intent_code"] == "customer_insight.cooperation"
        finally:
            os.unlink(p.db_path)

    def test_direct_rule_fires_even_without_all_in_guide(self, monkeypatch):
        """引导问题措辞没含'所有'（如'请问您具体指哪方面的合作？'）+ rewriter 偏航成
        '合作的所有情况'（词表不命中）→ 直连规则仍应放行，不依赖 LLM 引导问题措辞。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为合作的所有情况", ["华为"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        self._patch_execute(p, monkeypatch)
        try:
            sess = "sess_coop4"
            self._seed_guide(p, sess, "请问您具体指哪方面的合作？", ["华为"])
            resp = p.process(sess, "所有")
            assert resp.answer_text == "华为全部合作概览"
        finally:
            os.unlink(p.db_path)

    def test_direct_rule_not_fired_for_non_cooperation_guide(self, monkeypatch):
        """上一轮引导话题不是合作（user_supplement 无'合作'）→ 直连规则不误放行。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为的东西", ["华为"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("unclear", 0.3))
        monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请补充具体信息")
        try:
            sess = "sess_coop5"
            self._seed_guide(p, sess, "请问您具体想了解华为的什么？", ["华为"],
                             user_supplement="查询华为的东西")
            resp = p.process(sess, "所有")
            assert resp.answer_text == "请补充具体信息"  # 仍进引导
            assert resp.debug_info["intent_code"] == "unclear"
        finally:
            os.unlink(p.db_path)

    def test_direct_rule_not_fired_when_customer_not_collected(self, monkeypatch):
        """合作答案但客户未落地 → 确定性索要客户名，不再让 LLM 重复问"单项还是所有"。"""
        p = _new_pipeline()
        rr = RewriteResult("查询所有客户的合作情况", [])  # rewriter 把"所有"理解成"所有客户"
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        monkeypatch.setattr(p.guide_agent, "guide",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应走 LLM 引导")))
        try:
            sess = "sess_coop6"
            self._seed_guide(p, sess, self._COOP_QUESTION, [],
                             user_supplement="查询合作情况")
            resp = p.process(sess, "所有")
            assert "客户名称" in resp.answer_text  # 确定性索要客户
            assert resp.debug_info["intent_code"] == "unclear"
        finally:
            os.unlink(p.db_path)


class TestCooperationDetailAnswerRule:
    """合作下钻直连规则兜底：上一轮引导话题是"合作"（以 user_supplement 为准）、
    本轮用户答具体合作项名（如"企业网银"）→ 放行合作明细执行，
    不再重复问"单项还是所有"（修复：答了具体项仍循环问同一句）。"""

    _COOP_QUESTION = ("请问您具体想了解某一项合作的详细情况，还是所有合作的整体情况？"
                      "可回复某项合作名称（如票据贴现、代发工资），或直接回复『所有』查看全部合作情况")

    def _seed_guide(self, p, sess: str, supplements: list[str],
                    user_supplement: str = "华为的合作情况"):
        p.global_state.create(sess)
        p.global_state.update(sess, {
            "guide_state.status": "GUIDING",
            "guide_state.round": 1,
            "guide_state.history": [{
                "round": 1,
                "agent_question": self._COOP_QUESTION,
                "user_supplement": user_supplement,
            }],
            "guide_state.supplements": supplements,
        })

    def _patch_execute(self, p, monkeypatch, answer: str = "华为企业网银合作详情"):
        monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult(answer))
        monkeypatch.setattr(p.guide_agent, "guide",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应进入引导")))

    def test_answer_item_executes_when_confident(self, monkeypatch):
        """LLM 已判 cooperation 但维度闸门拦（企业网银非词表）→ 直连规则放行下钻。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为的企业网银合作情况", ["华为"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        self._patch_execute(p, monkeypatch)
        try:
            sess = "sess_coopD1"
            self._seed_guide(p, sess, ["华为"])
            resp = p.process(sess, "企业网银")
            assert resp.answer_text == "华为企业网银合作详情"
            assert resp.debug_info["intent_code"] == "customer_insight.cooperation"
        finally:
            os.unlink(p.db_path)

    def test_answer_item_executes_when_unclear(self, monkeypatch):
        """LLM 判 unclear 且 resolve_sufficient 不足（企业网银非词表）→ 直连规则同样放行。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为的企业网银合作情况", ["华为"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("unclear", 0.3))
        self._patch_execute(p, monkeypatch)
        try:
            sess = "sess_coopD2"
            self._seed_guide(p, sess, ["华为"])
            resp = p.process(sess, "企业网银")
            assert resp.answer_text == "华为企业网银合作详情"
            assert resp.debug_info["intent_code"] == "customer_insight.cooperation"
        finally:
            os.unlink(p.db_path)

    def test_answer_item_not_fired_for_non_cooperation_guide(self, monkeypatch):
        """上一轮引导话题不是合作 → 答具体项不误放行，仍进引导。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为的东西", ["华为"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("unclear", 0.3))
        monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请补充具体信息")
        try:
            sess = "sess_coopD3"
            self._seed_guide(p, sess, ["华为"], user_supplement="查询华为的东西")
            resp = p.process(sess, "企业网银")
            assert resp.answer_text == "请补充具体信息"
            assert resp.debug_info["intent_code"] == "unclear"
        finally:
            os.unlink(p.db_path)

    def test_answer_item_no_customer_not_repeat_single_vs_all(self, monkeypatch):
        """答具体合作项但客户未落地 → 不再重复问"单项还是所有"（走要客户名/LLM 引导）。"""
        p = _new_pipeline()
        rr = RewriteResult("查询企业网银合作情况", [])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请补充客户名称")
        try:
            sess = "sess_coopD4"
            self._seed_guide(p, sess, [], user_supplement="查询合作情况")
            resp = p.process(sess, "企业网银")
            assert resp.debug_info["intent_code"] == "unclear"
            assert "某一项" not in resp.answer_text  # 不重复问"单项还是所有"
            assert "客户名称" in resp.answer_text
        finally:
            os.unlink(p.db_path)

    def test_answer_unknown_item_uses_llm_not_reask(self, monkeypatch):
        """答了列表外合作项（如"信用证"）→ 不重复问"单项还是所有"，走 LLM 引导给出更具体追问。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为的信用证合作情况", ["华为"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("unclear", 0.3))
        monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "暂未收录该合作，请从列表中确认")
        try:
            sess = "sess_coopC1"
            self._seed_guide(p, sess, ["华为"])
            resp = p.process(sess, "信用证")
            assert resp.answer_text == "暂未收录该合作，请从列表中确认"
            assert "某一项" not in resp.answer_text  # 不重复问"单项还是所有"
        finally:
            os.unlink(p.db_path)


class TestCooperationDetailThenPronoun:
    """S3 变体确定性链路：引导 → 答具体合作项（票据贴现）→ 下钻执行并写回 anchor →
    代词"这个客户"续问信用评级。固定 rewriter 两跳理想输出，把 Phase1 找到的
    单点依赖（T2 的 anchor 写回）钉进测试——不依赖 LLM、绝不闪断。
    该链路已实现，此测试是回归契约：未来任何改动破坏它都会立刻变红。"""

    def test_detail_then_pronoun(self, monkeypatch):
        p = _new_pipeline()
        monkeypatch.setattr(p.guide_agent, "guide",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应进入 LLM 引导")))
        try:
            sess = "sess_DP1"

            # T1 华为的合作情况 → 确定性引导问句（单项还是所有）
            p.rewriter.rewrite = lambda raw, state: RewriteResult("查询华为的合作情况", ["华为"])
            p.intent_recognizer.recognize = lambda q, raw=None: IntentResult("unclear", 0.3)
            r1 = p.process(sess, "华为的合作情况")
            assert r1.debug_info["intent_code"] == "unclear"
            assert "某一项" in r1.answer_text

            # T2 票据贴现 → 下钻合作明细 + anchor 写回华为
            p.rewriter.rewrite = lambda raw, state: RewriteResult("查询华为的票据贴现合作情况", ["华为"])
            p.intent_recognizer.recognize = lambda q, raw=None: IntentResult("unclear", 0.3)
            p.customer_insight.execute = lambda ctx: InsightResult("华为票据贴现明细")
            r2 = p.process(sess, "票据贴现")
            assert r2.answer_text == "华为票据贴现明细"
            assert "某一项" not in r2.answer_text, "T2 不应重复问单项还是所有"
            assert r2.debug_info["intent_code"] == "customer_insight.cooperation"
            # Phase1 单点依赖：anchor 必须写华为，代词才能落地
            assert p.global_state.get(sess)["anchor_customer"]["customer_name"] == "华为"

            # T3 代词续问 → risk 执行，不退回补客户
            p.rewriter.rewrite = lambda raw, state: RewriteResult(
                "查询华为的信用评级情况", ["华为"], need_history_response=True, referenced_turn_id=2)
            p.intent_recognizer.recognize = lambda q, raw=None: IntentResult("customer_insight.risk", 0.9)
            p.customer_insight.execute = lambda ctx: InsightResult("华为风险信息")
            r3 = p.process(sess, "这个客户的信用评级怎么样？")
            assert r3.answer_text == "华为风险信息"
            assert r3.debug_info["intent_code"] == "customer_insight.risk"
            assert "华为" in (r3.debug_info.get("company_names") or []) \
                or "华为" in r3.debug_info.get("rewritten_query", "")
        finally:
            os.unlink(p.db_path)


class TestCooperationGuideQuestion:
    """合作维度首轮引导的确定性问句：用户已点名客户（格力/华为）时问"单项还是所有"，
    不得再问"哪位客户"；未点名客户时先要客户名。绕过 LLM 措辞波动。"""

    def _patch(self, p, monkeypatch, rr):
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("unclear", 0.3))
        monkeypatch.setattr(p.guide_agent, "guide",
                            lambda *a, **k: (_ for _ in ()).throw(AssertionError("不应走 LLM 引导")))

    def test_first_guide_named_customer_asks_single_vs_all(self, monkeypatch):
        """用户已点名"格力"→ 问单项还是所有，不重复问"哪位客户"。"""
        p = _new_pipeline()
        rr = RewriteResult("介绍一下跟格力的合作情况", ["格力"])
        self._patch(p, monkeypatch, rr)
        try:
            sess = "sess_cg1"
            resp = p.process(sess, "介绍一下跟格力的合作情况")
            assert "某一项" in resp.answer_text, f"应问单项还是所有: {resp.answer_text}"
            assert "所有" in resp.answer_text
            assert "哪位客户" not in resp.answer_text, f"不应重复问客户名: {resp.answer_text}"
        finally:
            os.unlink(p.db_path)

    def test_first_guide_no_customer_asks_customer_name(self, monkeypatch):
        """只说"合作情况"未点名客户 → 先要客户名。"""
        p = _new_pipeline()
        rr = RewriteResult("查询合作情况", [])
        self._patch(p, monkeypatch, rr)
        try:
            sess = "sess_cg2"
            resp = p.process(sess, "合作情况")
            assert "客户名称" in resp.answer_text, f"应先要客户名: {resp.answer_text}"
        finally:
            os.unlink(p.db_path)

    def test_guide_question_pure_non_cooperation_none(self):
        """纯函数：非合作主题 → None，走 LLM 引导。"""
        p = _new_pipeline()
        try:
            assert p._cooperation_guide_question("华为的存款情况", "查询华为的存款情况", {}, ["华为"]) is None
        finally:
            os.unlink(p.db_path)

    def test_guide_question_pure_known_customer_single_vs_all(self):
        p = _new_pipeline()
        try:
            q = p._cooperation_guide_question("介绍一下跟格力的合作情况",
                                              "介绍一下跟格力的合作情况", {}, ["格力"])
            assert q is not None and "某一项" in q
            # 已知客户别名直接出现在原话（重构器漏提）也算落地
            q2 = p._cooperation_guide_question("华为的合作情况", "查询合作情况", {}, [])
            assert q2 is not None and "某一项" in q2
        finally:
            os.unlink(p.db_path)

    def test_guide_question_pure_unknown_customer_need_customer(self):
        p = _new_pipeline()
        try:
            q = p._cooperation_guide_question("合作情况", "查询合作情况", {}, [])
            assert q is not None and "客户名称" in q
        finally:
            os.unlink(p.db_path)

    def test_guide_question_no_reask_after_item_answer(self):
        """作答轮：上一轮已问过"单项还是所有"、本轮答具体项 → 不再重复问同一句。"""
        p = _new_pipeline()
        try:
            guide_state = {
                "supplements": ["华为"],
                "history": [{"round": 1,
                             "agent_question": "请问您具体想了解某一项合作的详细情况，还是所有合作的整体情况？",
                             "user_supplement": "华为的合作情况"}],
            }
            q = p._cooperation_guide_question("企业网银", "查询华为的企业网银合作情况",
                                              guide_state, ["华为"])
            assert q is None  # 不重复问"单项还是所有"
        finally:
            os.unlink(p.db_path)


class TestCustomerGroundingGate:
    """客户落地闸门：无锚定客户的业务提问必须回到引导，禁止生成“该客户”式回答或采信幻觉客户名。"""

    def test_grounded_logic(self):
        p = _new_pipeline()
        try:
            state_empty = {}
            assert p._customer_grounded("查一下存款的情况", ["华为技术有限公司"], state_empty) is False
            assert p._customer_grounded("华为的存款情况", ["华为"], state_empty) is True
            assert p._customer_grounded("贷款呢？", ["华为"],
                                        {"anchor_customer": {"customer_name": "华为", "confirmed_at_turn": 1}}) is True
            # 上一轮是引导轮但 supplements 已收集到客户 → 视为落地
            assert p._customer_grounded("这个客户的信用评级怎么样？", ["华为"],
                                        {"guide_state": {"supplements": ["华为"]}}) is True
        finally:
            os.unlink(p.db_path)

    def test_known_customer_alias_in_raw_query_grounds(self):
        """已知客户别名直接出现在用户原话（即使重构器漏提 company_names）→ 应视为已落地。
        反幻觉立场不变：只采信用户原话里明确写出的已知客户，不采信重构器幻觉名。"""
        p = _new_pipeline()
        try:
            # 重构器漏提"农行"（company_names 空）→ 已知客户表兜底放行
            assert p._customer_grounded("帮我查下农行的存款", [], {}) is True
            # 用户原话确实不含已知客户 → 兜底不误伤,照旧拦截
            assert p._customer_grounded("查一下存款的情况", [], {}) is False
            assert p._customer_grounded("中小制造企业的积分权益使用规则", [], {}) is False
        finally:
            os.unlink(p.db_path)

    def test_no_customer_business_query_guides(self, monkeypatch):
        """客户未落地（company_names 空且无锚点）→ 走引导补客户，不允许执行业务回答。"""
        p = _new_pipeline()
        rr = RewriteResult("查询该客户的存款情况", [])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请提供客户名称")
        monkeypatch.setattr(p.customer_insight, "execute",
                            lambda ctx: (_ for _ in ()).throw(AssertionError("客户未落地，不应执行业务回答")))
        try:
            sess = "sess_gate1"
            resp = p.process(sess, "他的存款情况")
            assert resp.answer_text == "请提供客户名称"
            assert resp.debug_info["intent_code"] == "unclear"
        finally:
            os.unlink(p.db_path)

    def test_fabricated_company_not_grounded_guides(self, monkeypatch):
        """rewriter 幻觉补出的公司名（不在用户原话中）→ 仍应引导，不得直接执行。"""
        p = _new_pipeline()
        rr = RewriteResult("查询华为技术有限公司的存款情况", ["华为技术有限公司"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.95))
        monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请问您想了解哪位客户的存款情况？")
        monkeypatch.setattr(p.customer_insight, "execute",
                            lambda ctx: (_ for _ in ()).throw(AssertionError("幻觉客户不应执行")))
        try:
            sess = "sess_gate2"
            resp = p.process(sess, "查一下存款的情况")  # 用户原话没提华为
            assert resp.debug_info["intent_code"] == "unclear"
        finally:
            os.unlink(p.db_path)

    def test_anchored_followup_still_executes(self, monkeypatch):
        """上一轮已锚定客户 → 本轮省略主语（贷款呢？）仍直接执行业务。"""
        p = _new_pipeline()
        p.global_state.create("sess_gate3")
        p.global_state.update("sess_gate3",
                              {"anchor_customer": {"customer_name": "华为", "confirmed_at_turn": 1}})
        rr = RewriteResult("查询华为的贷款情况", ["华为"])
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.loan", 0.9))
        monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("贷款数据"))
        try:
            sess = "sess_gate3"
            resp = p.process(sess, "贷款呢？")
            assert resp.answer_text == "贷款数据"
        finally:
            os.unlink(p.db_path)


def test_process_customer_switch():
    """S9: 客户切换"""
    p = _new_pipeline()
    try:
        sess = "sess_t6"
        p.process(sess, "华为的存款多少")
        resp = p.process(sess, "换比亚迪看看")
        # 归一化匹配：rewriter 输出"比亚迪"或"比亚迪股份有限公司"都算命中同一客户
        assert_company_in(resp, "比亚迪")
    finally:
        os.unlink(p.db_path)


def test_multi_intent_routes_to_execute_multi(monkeypatch):
    """多意图（存款+贷款）→ 走 execute_multi 合成回答，而非只答第一个。"""
    p = _new_pipeline()
    rr = RewriteResult("查询华为的存款和贷款情况", ["华为"])
    monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
    multi = IntentResult(
        intent_code="customer_insight.deposit",
        confidence=0.9,
        intent_codes=["customer_insight.deposit", "customer_insight.loan"],
    )
    monkeypatch.setattr(p.intent_recognizer, "recognize", lambda q, raw=None: multi)
    monkeypatch.setattr(p.customer_insight, "execute_multi",
                        lambda ctx: InsightResult("华为存款+贷款合成回答"))
    monkeypatch.setattr(p.customer_insight, "execute",
                        lambda ctx: (_ for _ in ()).throw(AssertionError("多意图不应走单意图 execute")))
    try:
        sess = "sess_multi"
        resp = p.process(sess, "华为的存款和贷款")
        assert resp.answer_text == "华为存款+贷款合成回答"
        assert resp.debug_info["intent_codes"] == ["customer_insight.deposit", "customer_insight.loan"]
    finally:
        os.unlink(p.db_path)


def test_single_intent_still_uses_execute(monkeypatch):
    """单意图 → 维持原路径 execute，不误入 execute_multi。"""
    p = _new_pipeline()
    rr = RewriteResult("查询华为的存款情况", ["华为"])
    monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: rr)
    single = IntentResult(intent_code="customer_insight.deposit", confidence=0.9,
                          intent_codes=["customer_insight.deposit"])
    monkeypatch.setattr(p.intent_recognizer, "recognize", lambda q, raw=None: single)
    monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("单意图存款回答"))
    monkeypatch.setattr(p.customer_insight, "execute_multi",
                        lambda ctx: (_ for _ in ()).throw(AssertionError("单意图不应走 execute_multi")))
    try:
        sess = "sess_single"
        resp = p.process(sess, "华为的存款")
        assert resp.answer_text == "单意图存款回答"
    finally:
        os.unlink(p.db_path)


def test_process_cleans_expired_sessions():
    """process() 入口应清理过期会话（global_state + memory_store 联动）"""
    p = _new_pipeline()
    try:
        sess_alive = "sess_alive"
        sess_expired = "sess_expired"

        # 活跃会话
        p.process(sess_alive, "查一下华为的基本信息")

        # 过期会话：建记录并把 created_at 改到 25h 前
        p.global_state.create(sess_expired)
        p.memory_store.save(sess_expired, 1, {"query_info": {}, "response_content": {}})
        conn = sqlite3.connect(p.db_path)
        try:
            row = conn.execute(
                "SELECT state_json FROM global_state WHERE session_id = ?",
                (sess_expired,),
            ).fetchone()
            state = json.loads(row[0])
            state["created_at"] = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
            conn.execute(
                "UPDATE global_state SET state_json = ? WHERE session_id = ?",
                (json.dumps(state, ensure_ascii=False), sess_expired),
            )
            conn.commit()
        finally:
            conn.close()

        # 触发 process() → 内部惰性清理
        p.process(sess_alive, "贷款呢？")

        conn = sqlite3.connect(p.db_path)
        try:
            assert conn.execute(
                "SELECT session_id FROM global_state WHERE session_id = ?",
                (sess_expired,),
            ).fetchone() is None
            assert conn.execute(
                "SELECT session_id FROM memory_store WHERE session_id = ?",
                (sess_expired,),
            ).fetchone() is None
            assert conn.execute(
                "SELECT session_id FROM global_state WHERE session_id = ?",
                (sess_alive,),
            ).fetchone() is not None
        finally:
            conn.close()
    finally:
        os.unlink(p.db_path)
