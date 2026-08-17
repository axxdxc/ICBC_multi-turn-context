# -*- coding: utf-8 -*-
"""代指逃逸检测：输出文本把“客户/机构/业务项”当作既定对象（该客户、那笔贷款……），
但当前上下文没有可绑定的具体实体。命中即可能重蹈“没弄清客户是谁就以‘客户’代指”的 bug。

纯函数、不依赖 LLM，供方案二断言测试、guide_agent 运行时兜底、审查脚本复用。

用法：
    has_referent_escape("请问您是想了解该客户的存款情况吗？", {"supplements": []})
    # => [{"category": "customer", "token": "该客户"}]
"""
import re

# 实体类别 → 定指/近指代称模式。
# 刻意排除“他/他们/其他”这类高误报词（“其他产品”里的“他”不是指代）。
REFERENT_PATTERNS = {
    "customer": [
        r"该客户", r"这个客户", r"这位客户", r"那位客户", r"那个客户",
        r"这家公司", r"该公司", r"该企业", r"这家企业",
    ],
    "org": [
        r"该分行", r"该支行", r"该网点", r"该营业部",
        r"这个分行", r"这个支行", r"那个网点",
    ],
    "business": [
        r"该业务", r"这笔业务", r"那笔业务",
        r"该产品", r"这个产品", r"那个产品",
        r"该合作", r"这个合作", r"那项合作", r"那个合作",
        r"该方案", r"该合同", r"该协议", r"该账户", r"这个账户", r"那笔贷款", r"那笔",
    ],
}

# 业务维度落地词：文本或 supplements 命中任意一个，即视为“业务项已明确”，那笔/该业务可绑定
BUSINESS_GROUNDING_WORDS = [
    "存款", "贷款", "授信", "风险", "合作产品", "代发工资", "票据",
    "金额", "余额", "额度", "理财", "开户", "结算", "信用评级",
    "基本信息", "预警", "流水", "批复", "进度",
]

# 引号包裹的内容不参与匹配（模型常引述用户原话如“那个东西”，并非代指逃逸）
_QUOTE_RE = re.compile(r"[“「『\"]([^”」』\"]*)[”」』\"]")

# 已知客户名（用于“文本自身点到客户”即算落地的兜底判断）
from data.mock_data import CUSTOMER_TO_ID  # noqa: E402
_KNOWN_COMPANY_KEYS = sorted(CUSTOMER_TO_ID.keys(), key=len, reverse=True)


def _probe(text: str) -> str:
    """去掉引号内容后再做代称匹配，避免把引述的用户原话当逃逸。"""
    return _QUOTE_RE.sub("", text)


def has_referent_escape(text: str, context: dict) -> list[dict]:
    """返回 [{category, token}] 逃逸列表；空列表表示通过。

    context 可含：
        supplements: list[str]   引导已收集信息（主要含公司名）
        company_names: list[str] 本轮解析出的公司名
        anchor_customer: str|None 已锚定客户名
        org_names: list[str]     已明确的分行/支行/网点名（本 demo 通常为空）
    """
    text_probe = _probe(text)
    if not text_probe.strip():
        return []

    supplements = list(context.get("supplements") or [])
    company_names = list(context.get("company_names") or [])
    org_names = list(context.get("org_names") or [])
    anchored = bool(context.get("anchor_customer"))
    pool = text + " " + " ".join(supplements)

    # 客户是否已落地：锚定 / 上下文有公司名 / 文本自身点到已知客户
    has_company = anchored or bool(company_names) or bool(supplements) \
        or any(k in text for k in _KNOWN_COMPANY_KEYS)
    # 机构是否已落地：仅上下文明确给出机构名才算（“该分行”本身不能自证；点名式如“上海分行”不会命中代称模式）
    has_org = bool(org_names)
    # 业务项是否已落地：文本或 supplements 命中业务落地词
    has_business = any(w in pool for w in BUSINESS_GROUNDING_WORDS)

    escapes = []
    for category, patterns in REFERENT_PATTERNS.items():
        for pat in patterns:
            if not re.search(pat, text_probe):
                continue
            grounded = {
                "customer": has_company,
                "org": has_org,
                "business": has_business,
            }[category]
            if not grounded:
                escapes.append({"category": category, "token": pat})
    return escapes
