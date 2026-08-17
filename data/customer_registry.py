"""客户实体注册表：被服务的企业客户唯一 source of truth。

银行自身分行/支行/网点属于 OrganizationEntity，不进本表（走 org_names 通道）。
customer_id 是稳定主键；改名只改实体资料，不改 ID。
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class CustomerEntity:
    customer_id: str
    name: str
    aliases: list[str]
    region: str


ENTITIES: dict[str, CustomerEntity] = {
    "C001": CustomerEntity("C001", "华为技术有限公司", ["华为"], "深圳"),
    "C002": CustomerEntity("C002", "比亚迪股份有限公司", ["比亚迪"], "深圳"),
    "C003": CustomerEntity("C003", "中国中车股份有限公司", ["中车"], "北京"),
    "C004": CustomerEntity("C004", "中国远洋海运集团有限公司", ["中远海运"], "上海"),
    "C005": CustomerEntity("C005", "腾讯科技", ["腾讯"], "深圳"),
    "C006": CustomerEntity("C006", "中国第一汽车集团有限公司", ["一汽"], "长春"),
    "C007": CustomerEntity("C007", "格力电器珠海", ["格力", "珠海格力", "格力电器珠海"], "珠海"),
    "C008": CustomerEntity("C008", "格力电器武汉", ["格力", "武汉格力", "格力电器武汉"], "武汉"),
    "C099": CustomerEntity("C099", "XX公司", [], "未知"),
}

ALIAS_TO_CANDIDATES: dict[str, list[str]] = {}
for _e in ENTITIES.values():
    for _alias in _e.aliases:
        ALIAS_TO_CANDIDATES.setdefault(_alias, []).append(_e.customer_id)


def resolve_alias(name: str) -> list[str]:
    """名称/简称/别名 → 候选 customer_id 列表。

    先精确命中别名表；再子串兜底（与 assert_helpers 语义一致：
    全称包含别名 或 别名包含全称），仅当命中唯一实体时返回。
    """
    if not name:
        return []
    name = name.strip()
    if name in ALIAS_TO_CANDIDATES:
        return list(ALIAS_TO_CANDIDATES[name])
    hit = set()
    for e in ENTITIES.values():
        if name in e.name or e.name in name or any(a and (a in name or name in a) for a in e.aliases):
            hit.add(e.customer_id)
    return sorted(hit) if len(hit) == 1 else []


def extract_candidates_from_text(text: str) -> list[str]:
    """扫描整句文本里的已知别名（子串），返回命中的候选 customer_id 列表（去重保序）。

    与 resolve_alias 的区别：这里允许"格力"同时命中多个实体（→ 歧义由上层处理），
    用于 referent_check 等旧消费方做候选合并兜底。
    """
    hits: list[str] = []
    if not text:
        return hits
    for alias, cands in ALIAS_TO_CANDIDATES.items():
        if alias and alias in text:
            for cid in cands:
                if cid not in hits:
                    hits.append(cid)
    return hits


def extract_customer_mentions(text: str) -> list[dict]:
    """扫描整句文本，输出**提及级**结构：每个 mention 独立，不合并候选。

    [{"mention": "华为", "candidate_ids": ["C001"]},
     {"mention": "格力", "candidate_ids": ["C007", "C008"]}]

    规则：
    - 最长别名优先匹配，已覆盖的字符不再参与后续匹配（避免"珠海格力"里再数一个"格力"）；
    - 输出按各 mention 在文本中的首次出现位置排序（文本顺序）；
    - 歧义别名（格力）candidate_ids 可含多实体；唯一别名（华为）单实体。
    """
    mentions: list[tuple[int, dict]] = []
    if not text:
        return []
    covered = [False] * len(text)
    seen_aliases: set[str] = set()
    for alias in sorted(ALIAS_TO_CANDIDATES.keys(), key=len, reverse=True):
        if alias in seen_aliases:
            continue
        idx = 0
        while True:
            pos = text.find(alias, idx)
            if pos < 0:
                break
            if not covered[pos]:
                mentions.append((pos, {"mention": alias,
                                       "candidate_ids": list(ALIAS_TO_CANDIDATES[alias])}))
                seen_aliases.add(alias)
                for i in range(pos, pos + len(alias)):
                    covered[i] = True
            idx = pos + 1
    mentions.sort(key=lambda item: item[0])   # 文本顺序输出
    return [m for _, m in mentions]


# 行级权限：只保存 customer_id
USER_PERMISSIONS: dict[str, set[str]] = {
    "U1001": {"C001", "C002", "C005", "C006", "C007", "C008"},
    "U1002": {"C003", "C004"},
}


def get_allowed_customer_ids(user_id: str) -> set[str]:
    return set(USER_PERMISSIONS.get(user_id, set()))


# 派生兼容映射：仅唯一候选别名 → id（格力等歧义别名不在其中），
# 供既有消费者（assert_helpers / referent_check / grounding 启发式）使用。
CUSTOMER_TO_ID: dict[str, str] = {
    alias: cands[0] for alias, cands in ALIAS_TO_CANDIDATES.items() if len(cands) == 1
}
