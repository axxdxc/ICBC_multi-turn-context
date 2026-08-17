import pytest
from pipeline.rewriter import Rewriter


# 用空 history 的 global_state 做首轮测试
def _empty_state():
    return {
        "session_id": "sess_test",
        "recent_turns": [],
        "guide_state": {"status": "IDLE", "round": 0, "history": [], "supplements": []},
    }


def test_rewriter_first_turn():
    """首轮提问：直接提取实体，不需要历史"""
    rewriter = Rewriter()
    state = _empty_state()
    result = rewriter.rewrite("查一下华为的基本信息", state)
    assert "华为" in result.restructured_query or "华为" in result.company_names
    assert result.need_history_response is False


def test_rewriter_omit_subject():
    """S1 省略主语：从 recent_turns 补全客户名"""
    rewriter = Rewriter()
    state = _empty_state()
    state["recent_turns"] = [{
        "turn_id": 1,
        "raw_query": "华为存款多少",
        "rewritten_query": "查询华为的存款情况",
        "key_entity": "华为",
    }]
    result = rewriter.rewrite("贷款呢？", state)
    assert "华为" in result.restructured_query.lower() or "华为" in result.company_names


def test_rewriter_chat():
    """闲聊：直接保留原始 query"""
    rewriter = Rewriter()
    state = _empty_state()
    result = rewriter.rewrite("今天天气怎么样", state)
    # 非业务提问，need_history 应为 false
    assert result.need_history_response is False


# ── 引导提问选项回答（A/B/C）──
# 引导给出带选项的澄清问题，用户用字母/序号作答，甚至再追加新指令时，
# 重构器必须：选项解析为完整含义 + 保留原始主题 + 合并追加指令，三者缺一不可。

def _guidance_state(agent_question: str, user_supplement: str = "帮我整理一份中小制造企业的银行数字积分权益使用规则"):
    """引导进行中（GUIDING）且引导问题带选项的状态。"""
    return {
        "session_id": "sess_test",
        "recent_turns": [],
        "guide_state": {
            "status": "GUIDING",
            "round": 1,
            "history": [{
                "round": 1,
                "agent_question": agent_question,
                "user_supplement": user_supplement,
            }],
            "supplements": [],
            "org_names": [],
        },
    }


ABC_QUESTION = ("请问您希望按哪种方式查询？A. 按具体企业名称查询（如格力、美的等） "
                "B. 按所在城市或区域查询（如珠海、佛山等） "
                "C. 按企业规模或行业细分查询（如年营收5000万-2亿、装备制造等）")
PLAIN_QUESTION = ("您好，为了帮您准确查询中小制造企业的银行数字积分权益使用规则，"
                  "请问您具体想查询**哪位客户**的积分权益情况？麻烦提供一下客户名称。")


def test_rewrite_guide_option_bare_answer():
    """用户只答选项字母 'A'：必须解析为『按具体企业名称查询』，而不是退回原问句。"""
    rewriter = Rewriter()
    state = _guidance_state(ABC_QUESTION)
    result = rewriter.rewrite("A", state)
    assert "按具体企业名称" in result.restructured_query


def test_rewrite_guide_option_answer_with_appended():
    """答选项 'A' 并追加新指令：原始主题 + 选项含义 + 追加指令三者都要保留。"""
    rewriter = Rewriter()
    state = _guidance_state(ABC_QUESTION)
    result = rewriter.rewrite("A\n给出三种解决方案，并给出推荐理由", state)
    rq = result.restructured_query
    assert "按具体企业名称" in rq, f"选项含义丢失: {rq}"
    assert "三种解决方案" in rq, f"追加指令丢失: {rq}"
    assert ("数字积分" in rq or "积分权益" in rq), f"原始主题丢失: {rq}"


def test_rewrite_guide_plain_answer_with_appended():
    """引导问题是普通澄清问（无选项），用户答非所问但追加了指令：
    必须保留原始主题 + 追加指令，不得把主题整个丢掉。"""
    rewriter = Rewriter()
    state = _guidance_state(PLAIN_QUESTION)
    result = rewriter.rewrite("A\n给出三种解决方案，并给出推荐理由", state)
    rq = result.restructured_query
    assert ("数字积分" in rq or "积分权益" in rq), f"原始主题丢失: {rq}"
    assert "三种解决方案" in rq, f"追加指令丢失: {rq}"


# ── 合作概览引导回答("所有")──

COOP_QUESTION = ("请问您具体想了解某一项合作的详细情况，还是所有合作的整体情况？"
                 "可回复某项合作名称（如票据贴现、代发工资），或直接回复『所有』查看全部合作情况")


def test_rewrite_guide_answer_all_cooperation():
    """引导轮答'所有' → 归一化为'所有合作情况'，保留客户名，不得丢主题。"""
    rewriter = Rewriter()
    state = _guidance_state(COOP_QUESTION, user_supplement="华为的合作情况")
    result = rewriter.rewrite("所有", state)
    rq = result.restructured_query
    assert "所有合作" in rq, f"'所有'未归一化为全量范围: {rq}"
    assert ("华为" in rq or "华为" in result.company_names), f"客户名丢失: {rq}"


class TestParseOrgNames:
    """_parse_response 的纯函数解析测试（不调 LLM），覆盖 org_names 字段。"""

    def test_parse_org_names(self):
        r = Rewriter()
        text = ('{"restructured_query": "查询工商银行上海分行的存款情况", '
                '"company_names": ["工商银行"], "org_names": ["上海分行"], '
                '"need_history_response": false, "referenced_turn_id": null}')
        result = r._parse_response(text, "查一下工商银行上海分行的存款情况")
        assert result.org_names == ["上海分行"]
        assert result.company_names == ["工商银行"]
        assert result.restructured_query == "查询工商银行上海分行的存款情况"

    def test_parse_missing_org_names_defaults_empty(self):
        # 模型未输出 org_names 键 → 默认空数组，不崩
        r = Rewriter()
        text = ('{"restructured_query": "查询华为的存款情况", '
                '"company_names": ["华为"], '
                '"need_history_response": false, "referenced_turn_id": null}')
        result = r._parse_response(text, "华为的存款情况")
        assert result.org_names == []
        assert result.company_names == ["华为"]

    def test_parse_malformed_json_fallback(self):
        r = Rewriter()
        result = r._parse_response("不是 json", "那个东西")
        assert result.org_names == []
        assert result.company_names == []
        assert result.restructured_query == "那个东西"
