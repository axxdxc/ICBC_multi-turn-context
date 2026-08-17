# 多轮上下文 Demo 增强 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在现有手动 Pipeline 基础上，按规格 v0.2 分 7 个阶段（P0–P6）落地长期记忆、客户点选、菜单跳转、行级权限隔离与 PipelineResponse V2，并产出汇报演示脚本。

**Architecture:** 保留手动 Pipeline 编排（不引入 LangGraph）。新增 `CustomerRegistry`（客户实体唯一 source of truth）、`CustomerResolver`（实体解析，不依赖 LT）、`CustomerSelector`（歧义候选展示与选择解析，注入 LT 弱排序）、`LongTermMemory`（用户画像）、`SceneJump` + `LegacyActionMenuAdapter`（结构化 Action）、`MockDataRepository`（按 customer_id 二次校验权限）。GlobalState/MemoryStore 升级为 `user_id + session_id` 隔离。

**Tech Stack:** Python 3.11+，Streamlit，SQLite（无迁移，删库重建），pytest（`testpaths = tests`），OpenAI SDK（现有 `LLMClient`）。新机制全部纯规则实现，不新增 LLM 调用。

## Global Constraints

以下约束来自规格 v0.2，每个任务隐含遵守：

- **手动 Pipeline**：`Pipeline.process(session_id, raw_query, user_id="U1001", selection=None)`，向后兼容，不引入 LangGraph。
- **不新增 LLM**：`recommended_questions`、点选答案解析、LT 排序、SceneJump、LegacyAdapter 全部纯规则/纯函数。
- **统一业务尾链**：普通查询与点选恢复都收敛到 `_complete_business_execution`（`_execute → _persist → _post_process → _build_response`），不绕过 `_persist`/`_post_process`。
- **顺序消歧**：一个 AMBIGUOUS slot 确认后检查下一个 AMBIGUOUS slot，全部 RESOLVED 才执行；`PendingSelection` 携带 `resolved_slots`（已确认槽位快照）防重解析丢失。
- **提及级解析**：整句兜底用 `extract_customer_mentions(raw_query)` 产出 mention 级结构，每个 mention 独立成 slot，不把多客户合并成一个 AMBIGUOUS slot。
- **业务层不生成 URL**：SceneJump 只产 `SceneAction(scene_code, params)`；旧 `action_menu` 由 `LegacyActionMenuAdapter` 转换。
- **SceneJump 判定源**：用 `ExecutionContext.raw_query`（用户原话）判断概览/下钻与 compare，不用 LLM `answer_text`；compare 用 `params["customer_ids"]` 列表，普通洞察用 `params["customer_id"]`。
- **长期记忆**：永不写 `anchor_customer`；仅作候选弱排序；计数口径 = 单客户多意图 customer 只 +1、compare 多客户各成功查询 +1；LT 写入条件 = 「客户已解析 + intent 已确定 + `insight_result.success == True`」，不用 intent_code 间接推断成功。
- **customer_id 稳定主键**：C001–C006 ID 不变；银行客户改名只改实体资料；业务数据按 `customer_id` 关联（`MOCK_CUSTOMER_DATA`，Repository 按 `customer_id + intent_code` 读取，主要演示客户少量差异）。
- **行级权限**：`USER_PERMISSIONS` 只存 `customer_id`；Resolver 前置过滤 + 数据读取层二次校验（defense-in-depth）；LT 读接口与 allowed 求交集。
- **grounding 用真实 user**：`_is_grounded(state, slots, user_id)`，supplement 解析一律用当前真实 `user_id`，不硬编码 U1001。
- **P2 不放行 AMBIGUOUS**：AMBIGUOUS 在 P2 不算 grounded（进引导/澄清），P3 才由 `_route` 引向 CustomerSelector；不允许中间 commit 错误执行业务。
- **SQLite 不迁移**：P1 启动时删除旧 `demo_state.db` 重建 V2 Schema。
- **V2 契约字段**：PipelineResponse V2 正式字段为 `recommended_questions`；旧 `recommend_questions` 由只读兼容属性适配（与 LegacyActionMenuAdapter 同理）。
- **git 提交**：沿用仓库规范，提交信息以 `feat:` / `fix:` / `refactor:` 开头，附 `Co-Authored-By: Claude <noreply@anthropic.com>`。
- **测试运行**：`python -m pytest`（pytest.ini 已限定 `testpaths = tests`）。

---

## 文件结构

**新建：**
- `data/customer_registry.py` — 客户实体 + 别名 + 权限 + `extract_customer_mentions`（唯一 source of truth）
- `pipeline/customer_resolver.py` — 实体解析统一入口（不依赖 LT；含整句 mention 级解析）
- `pipeline/customer_selector.py` — 点选候选展示/解析/恢复（P4 注入 LT 排序）
- `storage/long_term_memory.py` — 用户画像长期记忆（维护 customer_name / last_used_at）
- `pipeline/scene_jump.py` — SceneJump（raw_query 判定 + compare 多 customer_ids）+ LegacyActionMenuAdapter
- `tests/test_customer_registry.py` / `test_customer_resolver.py` / `test_customer_selector.py` / `test_long_term_memory.py` / `test_scene_jump.py`
- `演示脚本.md`（P6 交付物，根目录）

**修改：**
- `utils/schemas.py` — InteractionState / CustomerSlot / ResolutionResult / SelectionPrompt / SceneAction / PendingSelection（含 `resolved_slots`）/ PipelineResponse V2（`recommended_questions` 正式字段 + 兼容属性）/ InsightResult（`success`/`error_code`）/ ExecutionContext.user_id+customer_ids
- `data/mock_data.py` — 复用 registry 派生 `CUSTOMER_TO_ID`；银行改名；格力双实体进 registry（不进 CUSTOMER_TO_ID）；新增 `MOCK_CUSTOMER_DATA` 按 customer_id 关联业务数据
- `storage/global_state.py` — user_id 列 + 所有权校验
- `storage/memory_store.py` — user_id 列
- `pipeline/orchestrator.py` — `process()` 拆阶段 + `_complete_business_execution` 统一尾链 + 接线 resolver/selector/LT/SceneJump + grounding 改 `customer_slots`（真实 user_id）
- `pipeline/customer_insight.py` — 数据经 MockDataRepository 按 customer_id+intent 二次校验；`InsightResult.success/error_code`；去掉 LLM 产 URL 路径
- `prompts/summarizer.md` / `summarizer_multi.md` — 删除「Action Menu 格式」段
- `app.py` — 点选按钮 / 用户切换 / 长期记忆与菜单跳转调试 tab / customer_slots 展示
- `scenarios.py` — S9 改名；新增点选/顺序消歧/越权场景
- `tests/test_assert_helpers.py` / `test_orchestrator.py` / `test_scenarios.py` / `test_customer_insight.py` — 按业务语义重设计

---

## P0 — Mock Customer Domain Normalization

### Task 1: CustomerRegistry（实体 + 别名 + 权限）

**Files:**
- Create: `data/customer_registry.py`
- Test: `tests/test_customer_registry.py`

**Interfaces:**
- Consumes: 无（独立于 mock_data，避免循环导入）
- Produces:
  - `CustomerEntity`（frozen dataclass：`customer_id / name / aliases / region`）
  - `ENTITIES: dict[str, CustomerEntity]`
  - `ALIAS_TO_CANDIDATES: dict[str, list[str]]`
  - `resolve_alias(name: str) -> list[str]`（精确命中；子串兜底仅唯一命中时返回）
  - `extract_candidates_from_text(text: str) -> list[str]`（扫描整句文本里的已知别名，可多命中→歧义；仅做候选合并，供 referent_check 等旧消费方）
  - `extract_customer_mentions(text: str) -> list[dict]`（**提及级**：`[{"mention": "...", "candidate_ids": [...]}]`，最长别名优先 + 字符占用去重，多客户各自成 mention，不做候选合并）
  - `USER_PERMISSIONS: dict[str, set[str]]`
  - `get_allowed_customer_ids(user_id: str) -> set[str]`
  - `CUSTOMER_TO_ID: dict[str, str]`（派生：仅唯一候选别名）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_customer_registry.py
import pytest
from data.customer_registry import (
    ENTITIES, ALIAS_TO_CANDIDATES, CUSTOMER_TO_ID,
    resolve_alias, extract_candidates_from_text, get_allowed_customer_ids,
)

def test_entities_and_ids():
    assert set(ENTITIES) >= {"C001", "C002", "C003", "C004", "C005", "C006", "C007", "C008"}
    assert ENTITIES["C003"].name == "中国中车股份有限公司"
    assert ENTITIES["C006"].name == "中国第一汽车集团有限公司"

def test_resolve_single_alias():
    assert resolve_alias("华为") == ["C001"]
    assert resolve_alias("华为技术有限公司") == ["C001"]

def test_resolve_ambiguous_gree():
    assert set(resolve_alias("格力")) == {"C007", "C008"}

def test_resolve_unknown_and_empty():
    assert resolve_alias("华宇集团") == []
    assert resolve_alias("") == []

def test_derived_customer_to_id_excludes_ambiguous():
    assert CUSTOMER_TO_ID["中车"] == "C003"
    assert CUSTOMER_TO_ID["一汽"] == "C006"
    assert "格力" not in CUSTOMER_TO_ID      # 歧义别名不进单值映射

def test_permissions_only_ids():
    assert get_allowed_customer_ids("U1001") == {"C001", "C002", "C005", "C006", "C007", "C008"}
    assert get_allowed_customer_ids("U1002") == {"C003", "C004"}
    assert get_allowed_customer_ids("U9999") == set()

def test_extract_candidates_from_text():
    # 整句扫描：格力 可多命中 → 歧义；一汽 唯一命中 → 单候选；无已知别名 → 空
    assert set(extract_candidates_from_text("帮我查下格力，合作金额")) == {"C007", "C008"}
    assert extract_candidates_from_text("帮我查下一汽的存款") == ["C006"]
    assert extract_candidates_from_text("查一下存款的情况") == []

def test_extract_customer_mentions_separate():
    """提及级：华为、比亚迪各成独立 mention，不合并为一个候选集合。"""
    ms = extract_customer_mentions("比较华为和比亚迪的存款")
    assert ms == [
        {"mention": "华为", "candidate_ids": ["C001"]},
        {"mention": "比亚迪", "candidate_ids": ["C002"]},
    ]

def test_extract_customer_mentions_ambiguous_and_longest():
    """格力(歧义) + 武汉格力(唯一) 各自成 mention；最长别名优先不重复计数。"""
    ms = extract_customer_mentions("比较格力，武汉格力")
    assert ms[0]["mention"] == "格力" and set(ms[0]["candidate_ids"]) == {"C007", "C008"}
    assert ms[1]["mention"] == "武汉格力" and ms[1]["candidate_ids"] == ["C008"]

def test_extract_customer_mentions_empty():
    assert extract_customer_mentions("查一下存款的情况") == []
    assert extract_customer_mentions("") == []
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_customer_registry.py -v`
Expected: FAIL（ModuleNotFoundError / 断言失败）

- [ ] **Step 3: 实现 registry**

```python
# data/customer_registry.py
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
    - 同一个 mention 保留其在文本中的首个出现位置顺序；
    - 歧义别名（格力）candidate_ids 可含多实体；唯一别名（华为）单实体。
    """
    mentions: list[dict] = []
    if not text:
        return mentions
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
                mentions.append({"mention": alias,
                                 "candidate_ids": list(ALIAS_TO_CANDIDATES[alias])})
                seen_aliases.add(alias)
                for i in range(pos, pos + len(alias)):
                    covered[i] = True
            idx = pos + 1
    return mentions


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
```

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_customer_registry.py -v`
Expected: PASS（registry 全量含 mentions 用例）

- [ ] **Step 5: 提交**

```bash
git add data/customer_registry.py tests/test_customer_registry.py
git commit -m "feat: add CustomerRegistry (stable customer_id, aliases, permissions)

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 2: mock_data 复用 registry + 银行改名语义更新 + 受影响测试

**Files:**
- Modify: `data/mock_data.py:91-109`（CUSTOMER_TO_ID 段改为派生导入）
- Modify: `tests/test_assert_helpers.py`、`tests/test_orchestrator.py`、`tests/test_scenarios.py`、`scenarios.py:18`
- Test: 上述测试文件

**Interfaces:**
- Consumes: `data.customer_registry.CUSTOMER_TO_ID`（Task 1）
- Produces:
  - 保持 `from data.mock_data import CUSTOMER_TO_ID` 对所有既有消费者的行为不变（银行别名改名后按新实体解析）
  - 新增 `MOCK_CUSTOMER_DATA: dict[str, dict[str, dict]]`（按 customer_id 关联业务数据；调整 5）
  - `MOCK_DATA_MAP` / `COOP_ITEMS` 保留为共享兜底模板（T16 Repository 未配置的客户/意图回退到它）

- [ ] **Step 1: 先重设计受影响测试（保留原业务语义）**

`tests/test_assert_helpers.py` 全部示例替换（银行别名 → 企业别名，保留"全称↔简称"语义）：

```python
# tests/test_assert_helpers.py 逐条替换
def test_short_vs_full_enterprise_name():
    # 中车 ↔ 中国中车 视为同一客户
    assert_company_in(_result(company_names=["中车"]), "中国中车")
    assert_company_in(_result(rewritten="查询中车的存款情况"), "中国中车")

def test_full_vs_short_name():
    assert_company_in(_result(company_names=["中国中车"]), "中车")

def test_first_auto_alias():
    # 农行(农业银行) → 一汽(中国第一汽车)
    assert_company_in(_result(rewritten="一汽的存款"), "中国第一汽车")

def test_shipping_alias():
    # 工行(工商银行) → 中远海运(中国远洋海运)
    assert_company_in(_result(company_names=["中远海运"]), "中国远洋海运")

def test_exact_name():
    assert_company_in(_result(company_names=["华为"]), "华为")

def test_company_in_long_name():
    # 简称是长名的子串
    assert_company_in(_result(company_names=["华为技术有限公司"]), "华为")

def test_wrong_customer_raises():
    with pytest.raises(AssertionError):
        assert_company_in(_result(company_names=["中国中车"]), "华为")
```

`tests/test_assert_helpers.py` 文件顶部 docstring 同步更新（"建行/农行/工行" → "中车/一汽/中远海运"）。

`tests/test_orchestrator.py`：
- `TestCustomerGroundingGate.test_known_customer_alias_in_raw_query_grounds` 会在 T8 删除（其语义由新闸门承接），**本轮不改**。
- `test_process_customer_switch`：`"换建行看看"` → `"换比亚迪看看"`，`assert_company_in(resp, "建设银行")` → `assert_company_in(resp, "比亚迪")`。原因：中车(C003)属 U1002 权限，U1001 查中车会命中 ACCESS_DENIED；「客户切换」演示语义需要切换到有权限客户，比亚迪(C002) 在 U1001 权限内。

`tests/test_scenarios.py`：
- `test_s4_correct`：`"帮我查下农行的存款"` → `"帮我查下中车的存款"`；`"不是农行，是农商行"` → `"不是中车，是中远海运"`；断言 `"农行" not in` → `"中车" not in`、`"农行" not in rewritten` → `"中车" not in rewritten`（「中」前缀保留纠正语义；中远海运不含"中车"子串，断言成立）。
- `test_s9`：`"换建行看看"` → `"换比亚迪看看"`，`_assert_company_in(r2, "建设银行")` → `_assert_company_in(r2, "比亚迪")`。

`scenarios.py` S9：
```python
"S9 客户切换": ["华为的存款多少", "换比亚迪看看"],
```

> 注意：`tests/test_rewriter.py::TestParseOrgNames` 的「工商银行上海分行」是 `_parse_response` 纯解析测试，不读 CUSTOMER_TO_ID，**不改**；`prompts/rewriter.md` 示例、历史文档与 `打包输出/` 存档**不改**。

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_assert_helpers.py tests/test_orchestrator.py tests/test_scenarios.py -v`
Expected: FAIL（bank 别名已从 mock_data 移除后找不到映射 / 断言失败）

- [ ] **Step 3: mock_data 改为派生导入 + 新增 MOCK_CUSTOMER_DATA**

`data/mock_data.py`：删除原 `CUSTOMER_TO_ID` 字面量段（约 91-109 行），替换为：

```python
from data.customer_registry import CUSTOMER_TO_ID  # noqa: E402  派生兼容映射
```

新增按 `customer_id` 关联的业务数据（调整 5：主要演示客户少量差异，珠海/武汉格力结果真正不同；`MOCK_DATA_MAP` 保留为未配置客户的共享兜底模板）：

```python
# 按 customer_id 关联业务数据：Repository 按 customer_id + intent_code 读取。
# 只给主要演示客户准备差异化数据；其余客户回退到 MOCK_DATA_MAP 模板。
MOCK_CUSTOMER_DATA: dict[str, dict[str, dict]] = {
    "C001": {  # 华为
        "customer_insight.deposit": {
            "近三月日均存款": "85.6亿元", "较上季变动": "+3.2%",
            "活期存款余额": "34.2亿元", "定期存款余额": "51.4亿元",
            "活期占比": "40%", "定期占比": "60%",
        },
        "customer_insight.loan": {
            "贷款余额": "152亿元", "短期贷款": "52亿元", "中长期贷款": "100亿元",
            "五级分类": "正常", "贷款利率": "LPR+50bp",
        },
        "compare_snapshot": {"存款": "85.6亿元", "贷款": "152亿元", "授信": "500亿元"},
    },
    "C002": {  # 比亚迪
        "customer_insight.deposit": {
            "近三月日均存款": "58.2亿元", "较上季变动": "+8.5%",
            "活期存款余额": "21.6亿元", "定期存款余额": "36.6亿元",
            "活期占比": "37%", "定期占比": "63%",
        },
        "customer_insight.loan": {
            "贷款余额": "96亿元", "短期贷款": "38亿元", "中长期贷款": "58亿元",
            "五级分类": "正常", "贷款利率": "LPR+40bp",
        },
        "compare_snapshot": {"存款": "58.2亿元", "贷款": "96亿元", "授信": "320亿元"},
    },
    "C007": {  # 格力电器珠海
        "customer_insight.deposit": {
            "近三月日均存款": "32.5亿元", "较上季变动": "+1.1%",
            "活期存款余额": "12.8亿元", "定期存款余额": "19.7亿元",
            "活期占比": "39%", "定期占比": "61%",
        },
        "customer_insight.cooperation": {
            "合作起始年份": "2006", "近一年交易笔数": "1,860笔",
            "近一年结算金额": "240亿元", "综合贡献度": "A级",
        },
        "compare_snapshot": {"存款": "32.5亿元", "贷款": "68亿元", "授信": "120亿元"},
    },
    "C008": {  # 格力电器武汉
        "customer_insight.deposit": {
            "近三月日均存款": "18.6亿元", "较上季变动": "-0.8%",
            "活期存款余额": "7.4亿元", "定期存款余额": "11.2亿元",
            "活期占比": "40%", "定期占比": "60%",
        },
        "customer_insight.cooperation": {
            "合作起始年份": "2013", "近一年交易笔数": "920笔",
            "近一年结算金额": "110亿元", "综合贡献度": "B级",
        },
        "compare_snapshot": {"存款": "18.6亿元", "贷款": "35亿元", "授信": "60亿元"},
    },
}
```

其余（`MOCK_DATA_MAP` / `COOP_ITEMS`）保持不动，作为共享兜底模板。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest -v`
Expected: PASS（全量，除 test_scenarios_config 外均绿；registry 单测含内）

- [ ] **Step 5: 提交**

```bash
git add data/mock_data.py tests/test_assert_helpers.py tests/test_orchestrator.py tests/test_scenarios.py scenarios.py
git commit -m "refactor: mock customer domain normalization - banks renamed to enterprises, CUSTOMER_TO_ID derived from registry

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## P1 — 存储隔离 + PipelineResponse V2 + process() 拆阶段

> 先删除旧库：`rm -f demo_state.db`（SQLite 不迁移，V2 Schema 重建；GlobalState/MemoryStore `CREATE TABLE IF NOT EXISTS` 用新主键，旧表若已存在需手动删除，P1 一次性处理）。

### Task 3: GlobalState 升级 user_id + session_id 隔离

**Files:**
- Modify: `storage/global_state.py`（全文）
- Test: `tests/test_global_state.py`（新建）

**Interfaces:**
- Consumes: `config.DB_PATH`
- Produces:
  - `create(session_id: str, user_id: str = "U1001") -> dict`
  - `get(session_id: str, user_id: str = "U1001") -> dict`（所有权校验：无该 user 记录即新建）
  - `update(session_id: str, updates: dict, user_id: str = "U1001") -> None`
  - `delete(session_id: str, user_id: str = "U1001") -> None`
  - `cleanup(max_age_hours: int = 24) -> list[str]`
  - 新默认状态含 `"customer_slots": []`、`"pending_selection": None`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_global_state.py
import os, tempfile
from storage.global_state import GlobalState

def _db():
    return tempfile.mktemp(suffix=".db")

def test_user_session_isolated():
    db = _db(); g = GlobalState(db)
    try:
        g.create("sess_1", user_id="U1001")
        g.create("sess_1", user_id="U1002")          # 同名 session 不同 user 各自独立
        g.update("sess_1", {"anchor_customer": {"customer_name": "华为", "confirmed_at_turn": 1}}, user_id="U1001")
        assert g.get("sess_1", user_id="U1001")["anchor_customer"]["customer_name"] == "华为"
        assert g.get("sess_1", user_id="U1002")["anchor_customer"] is None
    finally:
        os.unlink(db)

def test_new_default_has_customer_slots():
    db = _db(); g = GlobalState(db)
    try:
        s = g.get("sess_new", user_id="U1001")
        assert s["customer_slots"] == []
        assert s["pending_selection"] is None
    finally:
        os.unlink(db)
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_global_state.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

```python
# storage/global_state.py —— 关键改动
def _init_table(self):
    conn = sqlite3.connect(self.db_path)
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS global_state (
                user_id TEXT NOT NULL,
                session_id TEXT NOT NULL,
                state_json TEXT NOT NULL,
                PRIMARY KEY (user_id, session_id)
            )
        """)
        conn.commit()
    finally:
        conn.close()
```
`_default_state` 增加：
```python
"customer_slots": [],
"pending_selection": None,
```
`get`：
```python
def get(self, session_id: str, user_id: str = "U1001") -> dict:
    conn = self._get_conn()
    try:
        row = conn.execute(
            "SELECT state_json FROM global_state WHERE user_id = ? AND session_id = ?",
            (user_id, session_id),
        ).fetchone()
        if row is None:
            return self.create(session_id, user_id)
        return json.loads(row["state_json"])
    finally:
        conn.close()
```
`create` / `update` / `delete` 均改为带 `user_id` 条件；`cleanup` 遍历后按 `(user_id, session_id)` 删除。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_global_state.py tests/test_orchestrator.py -v`
Expected: PASS（现有 orchestrator 测试经默认 U1001 无需改动）

- [ ] **Step 5: 提交**

```bash
git add storage/global_state.py tests/test_global_state.py
git commit -m "feat: GlobalState user_id+session_id isolation, customer_slots/pending_selection fields

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 4: MemoryStore 升级 user_id 隔离

**Files:**
- Modify: `storage/memory_store.py`（全文）
- Test: `tests/test_memory_store.py`（新建）

**Interfaces:**
- Consumes: `config.DB_PATH`
- Produces:
  - `save(session_id, turn_id, record, user_id="U1001") -> None`
  - `get_full_record(session_id, turn_id, user_id="U1001") -> dict | None`
  - `get_response_text(session_id, turn_id, user_id="U1001") -> str | None`
  - `cleanup_orphans() -> None`（按 (user_id, session_id) 与 global_state 关联）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_memory_store.py
import os, tempfile
from storage.memory_store import MemoryStore

def test_memory_user_isolated():
    db = tempfile.mktemp(suffix=".db"); m = MemoryStore(db)
    try:
        m.save("s1", 1, {"query_info": {"raw_query": "华为存款"}, "response_content": {"model_response_text": "A"}}, user_id="U1001")
        m.save("s1", 1, {"query_info": {"raw_query": "中车存款"}, "response_content": {"model_response_text": "B"}}, user_id="U1002")
        assert m.get_full_record("s1", 1, user_id="U1001")["response_content"]["model_response_text"] == "A"
        assert m.get_full_record("s1", 1, user_id="U1002")["response_content"]["model_response_text"] == "B"
    finally:
        os.unlink(db)
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_memory_store.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

`_init_table` 主键改为 `(user_id, session_id, turn_id)`，加 `user_id TEXT NOT NULL`；`save` / `get_full_record` / `get_response_text` 增加 `user_id="U1001"` 参数并纳入 WHERE/INSERT；`cleanup_orphans` 改为：

```python
conn.execute(
    "DELETE FROM memory_store WHERE (user_id, session_id) NOT IN "
    "(SELECT user_id, session_id FROM global_state)"
)
```

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest -v`
Expected: PASS（全量）

- [ ] **Step 5: 提交**

```bash
git add storage/memory_store.py tests/test_memory_store.py
git commit -m "feat: MemoryStore user_id isolation

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 5: Schemas V2（InteractionState / 结构体 / PipelineResponse）

**Files:**
- Modify: `utils/schemas.py`（全文）
- Test: `tests/test_schemas.py`（新建）

**Interfaces:**
- Consumes: 无
- Produces（后续任务引用）:
  - `InteractionState`（str Enum：`NORMAL / AWAITING_GUIDANCE / AWAITING_CUSTOMER_SELECTION / ACCESS_DENIED / NOT_FOUND / CHAT / EXHAUSTED / ERROR`）
  - `CustomerSlot(slot_id, status, customer_id=None, customer_name=None, source=None)`
  - `ResolutionResult(slot_id, status, customer_id=None, customer_name=None, candidates=[])`
  - `SelectionPrompt(selection_id, slot_id, candidates, message)`
  - `SceneAction(scene_code, params)`
  - `PendingSelection(selection_id, target_slot_id, candidates, original_query, rewritten_query, intent_code, intent_codes, customer_names, resolved_slots)`（`resolved_slots` 为已确认槽位快照，顺序消歧用，调整 2）
  - `PipelineResponse(answer_text, interaction_state=NORMAL, selection=None, actions=[], recommended_questions=[], action_menu={}, debug_info={})`，并提供只读 `@property recommend_questions` 兼容 V1 访问（调整 9）
  - `InsightResult` 增加 `success: bool = True`、`error_code: str | None = None`（LT 写入与状态推导依据，调整 11）
  - `ExecutionContext` 增加 `user_id: str = "U1001"`、`customer_ids: list[str] = field(default_factory=list)`（数据层二次校验与 LT 计数用，T8/T10 填充）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_schemas.py
from utils.schemas import (
    InteractionState, PipelineResponse, CustomerSlot,
    ResolutionResult, SelectionPrompt, SceneAction, PendingSelection, ExecutionContext,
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
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_schemas.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

在 `utils/schemas.py` 追加上述 dataclass / Enum（`InteractionState` 用 `from enum import Enum`；注意 `dataclass` 已导入）。`PipelineResponse` 必填字段 `answer_text` 必须排在最前（dataclass 禁止默认字段后出现非默认字段），其后字段全部带默认值，保证既有 `PipelineResponse(answer_text=..., action_menu=..., recommend_questions=..., debug_info=...)` 关键字构造不受影响：

```python
@dataclass
class PipelineResponse:
    answer_text: str
    interaction_state: InteractionState = InteractionState.NORMAL
    selection: SelectionPrompt | None = None
    actions: list[SceneAction] = field(default_factory=list)
    recommended_questions: list[str] = field(default_factory=list)
    action_menu: dict = field(default_factory=dict)
    debug_info: dict = field(default_factory=dict)

    @property
    def recommend_questions(self) -> list[str]:
        """V1 兼容别名（调整 9）：旧 Streamlit / 既有测试按旧字段名访问仍可用，
        不再把旧字段固化进 V2 契约。与 LegacyActionMenuAdapter 同理，删除时仅清此属性。"""
        return self.recommended_questions

@dataclass
class ExecutionContext:
    raw_query: str
    rewritten_query: str
    intent_code: str
    target_customers: list[str] = field(default_factory=list)
    history_text: str | None = None
    intent_codes: list[str] = field(default_factory=list)
    user_id: str = "U1001"
    customer_ids: list[str] = field(default_factory=list)

@dataclass
class InsightResult:
    answer_text: str
    action_menu: dict = field(default_factory=dict)
    raw_api_payloads: dict = field(default_factory=dict)
    success: bool = True                     # 调整 11：LT 写入与状态推导依据
    error_code: str | None = None            # "ACCESS_DENIED" / "NO_DATA" / "LLM_ERROR" / None
```

`PendingSelection` 增加 `resolved_slots`（顺序消歧快照）：

```python
@dataclass
class PendingSelection:
    selection_id: str
    target_slot_id: str
    candidates: list[dict] = field(default_factory=list)
    original_query: str = ""
    rewritten_query: str = ""
    intent_code: str = ""
    intent_codes: list[str] = field(default_factory=list)
    customer_names: list[str] = field(default_factory=list)
    resolved_slots: list[dict] = field(default_factory=list)   # 已确认槽位 [{"slot_id","customer_id","customer_name"}]
```

> V2 正式字段为 `recommended_questions`（规格 v0.2 用语）。orchestrator 构造与 T6 起的 `_recommend` 返回值统一用它；既有测试/Streamlit 读 `resp.recommend_questions` 走属性别名，行为不变。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest -v`
Expected: PASS（全量）

- [ ] **Step 5: 提交**

```bash
git add utils/schemas.py tests/test_schemas.py
git commit -m "feat: PipelineResponse V2 with InteractionState enum and structured slots

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 6: process() 拆阶段（行为不变）

**Files:**
- Modify: `pipeline/orchestrator.py`
- Test: 既有全量测试（行为回归护栏）

**Interfaces:**
- Consumes: `PipelineResponse`（Task 5）
- Produces:
  - `_load_context(user_id, session_id) -> dict`（调 `global_state.get(session_id, user_id)`）
  - `_pending_interaction(user_id, session_id, raw_query, selection) -> PipelineResponse | None`（P2 前恒 `None`）
  - `_nlu(raw_query, state) -> (RewriteResult, IntentResult)`（rewriter + 写拉取标志 + intent）
  - `_customer_resolution(user_id, session_id, raw_query, rewrite_result) -> (list[CustomerSlot], list[ResolutionResult])`（P2 前恒 `([], [])`）
  - `_route(user_id, session_id, raw_query, rewrite_result, intent_result, resolution, state) -> PipelineResponse | None`
  - `_execute(user_id, session_id, raw_query, rewrite_result, intent_result, resolution) -> (InsightResult, ExecutionContext)`（内部填 exec_ctx.user_id / customer_ids 再跑 Insight）
  - `_run_insight(exec_ctx, intent_result) -> InsightResult`（多意图 `execute_multi` / 单意图 `execute` 的分发）
  - `_complete_business_execution(user_id, session_id, raw_query, rewrite_result, intent_result, resolution, state, exec_ctx=None) -> PipelineResponse`（**统一业务尾链**：`_execute → _persist → _post_process → _build_response`；普通查询与点选恢复共用，调整 1）
  - `_post_process(intent_result, insight_result, resolution, state, query) -> (list[SceneAction], dict)`（P5 前恒 `([], insight_result.action_menu)`；`query` = raw_query，调整 7）
  - `_persist(user_id, session_id, raw_query, rewrite_result, intent_result, insight_result, resolution) -> None`（= `_writeback` 包一层；P4 起追加 LT touch）
  - 内部方法 `_handle_chat/_handle_guidance/_writeback/_writeback_chat` 增加 `user_id: str = "U1001"` 参数（默认保持既有直接调用不破）
  - `ContextBridge.build_context` 增加 `user_id: str = "U1001"`，把 user_id 透传给内部 `global_state.get/update` 与 `memory_store.get_response_text`

- [ ] **Step 1: 拆出方法骨架（行为完全不变）**

把现有 `process()` 的 ①–⑩ 段分别搬入新方法；`_pending_interaction` 返回 `None`、`_customer_resolution` 返回 `([], [])`、`_post_process` 返回 `([], insight_result.action_menu)`。`process()` 变为：

```python
def process(self, session_id: str, raw_query: str,
            user_id: str = "U1001", selection=None) -> PipelineResponse:
    # ① 惰性清理过期会话（创建超过 24h）
    self.cleanup_expired_sessions()

    # ② 读全局状态（按 user 隔离）
    state = self._load_context(user_id, session_id)

    # ②.5 待定选择门（P3 前恒 None）
    early = self._pending_interaction(user_id, session_id, raw_query, selection)
    if early is not None:
        return early

    # ③ Rewriter + 写拉取标志 + ④ IntentRecognizer
    rewrite_result, intent_result = self._nlu(raw_query, state)

    # ── 闲聊 ──
    if intent_result.intent_code == "chat":
        return self._handle_chat(session_id, raw_query, rewrite_result, user_id=user_id)

    # ── 客户解析（P2 前恒空）──
    resolution = self._customer_resolution(user_id, session_id, raw_query, rewrite_result)

    # ── 引导 / 正常业务路由 ──
    routed = self._route(user_id, session_id, raw_query, rewrite_result,
                         intent_result, resolution, state)
    if routed is not None:
        return routed

    # 统一业务尾链：_execute → _persist → _post_process → 构造响应
    return self._complete_business_execution(
        user_id, session_id, raw_query, rewrite_result, intent_result, resolution, state)
```

新增 `_run_insight` / `_execute` / `_complete_business_execution`：

```python
def _run_insight(self, exec_ctx, intent_result) -> InsightResult:
    if len(intent_result.intent_codes or []) >= 2:
        return self.customer_insight.execute_multi(exec_ctx)
    return self.customer_insight.execute(exec_ctx)

def _execute(self, user_id, session_id, raw_query, rewrite_result,
             intent_result, resolution) -> tuple[InsightResult, ExecutionContext]:
    exec_ctx = self.context_bridge.build_context(
        rewrite_result=rewrite_result, raw_query=raw_query,
        session_id=session_id, intent_result=intent_result, user_id=user_id)
    slots, _ = resolution
    exec_ctx.user_id = user_id
    exec_ctx.customer_ids = [s.customer_id for s in slots
                             if s.status == "RESOLVED" and s.customer_id]
    insight_result = self._run_insight(exec_ctx, intent_result)
    return insight_result, exec_ctx

def _complete_business_execution(self, user_id, session_id, raw_query, rewrite_result,
                                 intent_result, resolution, state,
                                 exec_ctx=None) -> PipelineResponse:
    """统一业务尾链（调整 1）：普通查询与点选恢复共用同一出口，
    不绕过 _persist（LT.touch）与 _post_process（SceneJump/actions）。"""
    if exec_ctx is None:
        insight_result, exec_ctx = self._execute(
            user_id, session_id, raw_query, rewrite_result, intent_result, resolution)
    else:
        # 点选恢复路径：exec_ctx 已构建且 customer_ids 已填，直接跑 Insight
        insight_result = self._run_insight(exec_ctx, intent_result)
    self._persist(user_id, session_id, raw_query, rewrite_result,
                  intent_result, insight_result, resolution)
    actions, menu = self._post_process(intent_result, insight_result,
                                       resolution, state, raw_query)
    # 状态推导：Insight 显式失败时如实上报（调整 11）
    if insight_result.success:
        interaction_state = InteractionState.NORMAL
    elif insight_result.error_code == "ACCESS_DENIED":
        interaction_state = InteractionState.ACCESS_DENIED
    elif insight_result.error_code == "NO_DATA":
        interaction_state = InteractionState.NOT_FOUND
    else:
        interaction_state = InteractionState.ERROR
    return PipelineResponse(
        answer_text=insight_result.answer_text,
        interaction_state=interaction_state,
        actions=actions,
        action_menu=menu,
        recommended_questions=self._recommend(intent_result.intent_code, state),
        debug_info=self._build_debug(state, rewrite_result, intent_result, exec_ctx),
    )
```

`_route` 暂时保留现有 74-142 行的全部逻辑（coop 判定 → 引导分支 → `_customer_grounded` 闸门 → 返回 `None` 表示应执行）；`_persist` 调 `_writeback(user_id, session_id, ...)`；`_post_process` 返回 `([], insight_result.action_menu)`（P5 再填充）。所有内部方法仅加 `user_id` 参数透传，行为不变。

- [ ] **Step 2: 运行回归**

Run: `python -m pytest -v`
Expected: PASS（行为不变）

- [ ] **Step 3: 提交**

```bash
git add pipeline/orchestrator.py
git commit -m "refactor: split process() into stage methods, behavior unchanged

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## P2 — CustomerResolver + customer_slots grounding

### Task 7: CustomerResolver（独立于 LT）

**Files:**
- Create: `pipeline/customer_resolver.py`
- Test: `tests/test_customer_resolver.py`

**Interfaces:**
- Consumes: `data.customer_registry.{ENTITIES, resolve_alias, extract_customer_mentions, get_allowed_customer_ids}`、`utils.schemas.ResolutionResult`
- Produces:
  - `CustomerResolver.resolve(customer_names: list[str], user_id: str) -> list[ResolutionResult]`（显式名字列表，逐个解析；**不做整句候选合并**）
  - `CustomerResolver.resolve_query_text(text: str, user_id: str) -> list[ResolutionResult]`（**提及级**：用 `extract_customer_mentions` 扫整句，每个 mention 独立成 slot，多客户各自解析，调整 3）
  - 每个名字解析结果 `ResolutionResult(slot_id, status, customer_id, customer_name, candidates)`，`slot_id = f"slot_{i+1}"` 按提及顺序

- [ ] **Step 1: 写失败测试**

```python
# tests/test_customer_resolver.py
from pipeline.customer_resolver import CustomerResolver

def _r():
    return CustomerResolver()

def test_resolved():
    res = _r().resolve(["华为"], "U1001")
    assert res[0].status == "RESOLVED" and res[0].customer_id == "C001"

def test_ambiguous_gree_two_candidates():
    res = _r().resolve(["格力"], "U1001")
    assert res[0].status == "AMBIGUOUS"
    assert {c["customer_id"] for c in res[0].candidates} == {"C007", "C008"}

def test_missing_empty_name():
    res = _r().resolve([], "U1001")
    assert res == []

def test_not_found():
    res = _r().resolve(["华宇集团"], "U1001")
    assert res[0].status == "NOT_FOUND"

def test_access_denied_unique_but_no_permission():
    res = _r().resolve(["中车"], "U1001")          # C003 不在 U1001 权限
    assert res[0].status == "ACCESS_DENIED"
    assert res[0].customer_id == "C003"

def test_ambiguous_all_denied_degrades_to_denied():
    res = _r().resolve(["格力"], "U1002")          # U1002 无权 C007/C008
    assert res[0].status == "ACCESS_DENIED"
    assert res[0].candidates == []

def test_resolve_query_text_single_hit():
    """整句原话（重写器漏提场景的兜底）：'一汽' 唯一命中。"""
    res = _r().resolve_query_text("帮我查下一汽的存款", "U1001")
    assert res[0].status == "RESOLVED" and res[0].customer_id == "C006"

def test_resolve_query_text_ambiguous_gree():
    """整句原话里的 '格力' 同时命中 C007/C008 → AMBIGUOUS。"""
    res = _r().resolve_query_text("格力，合作金额", "U1001")
    assert res[0].status == "AMBIGUOUS"
    assert {c["customer_id"] for c in res[0].candidates} == {"C007", "C008"}

def test_resolve_query_text_multi_mentions_separate_slots():
    """调整 3：多客户原话兜底 → 各自独立 slot，不合并成一个 AMBIGUOUS。"""
    res = _r().resolve_query_text("比较华为和比亚迪的存款", "U1001")
    assert [r.slot_id for r in res] == ["slot_1", "slot_2"]
    assert res[0].status == "RESOLVED" and res[0].customer_id == "C001"
    assert res[1].status == "RESOLVED" and res[1].customer_id == "C002"

def test_resolve_query_text_mixed_ambiguous_and_unique():
    """格力(歧义) + 武汉格力(唯一) → slot_1 AMBIGUOUS、slot_2 RESOLVED。"""
    res = _r().resolve_query_text("比较格力，武汉格力", "U1001")
    assert res[0].slot_id == "slot_1" and res[0].status == "AMBIGUOUS"
    assert {c["customer_id"] for c in res[0].candidates} == {"C007", "C008"}
    assert res[1].slot_id == "slot_2" and res[1].status == "RESOLVED"
    assert res[1].customer_id == "C008"
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_customer_resolver.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

```python
# pipeline/customer_resolver.py
from utils.schemas import ResolutionResult
from data.customer_registry import (
    ENTITIES, resolve_alias, extract_customer_mentions, get_allowed_customer_ids,
)


class CustomerResolver:
    """客户实体解析统一入口（前置过滤）。不排序、不写状态、不读业务数据、不依赖 LT。"""

    def resolve(self, customer_names: list[str], user_id: str) -> list[ResolutionResult]:
        """显式名字列表：每个名字独立解析。不做整句候选合并（合并会造成多客户
        退化成单个 AMBIGUOUS slot 的 bug，调整 3）。"""
        allowed = get_allowed_customer_ids(user_id)
        return [self._resolve_one(name, allowed, i) for i, name in enumerate(customer_names or [])]

    def resolve_query_text(self, text: str, user_id: str) -> list[ResolutionResult]:
        """整句原话兜底：按 mention 级解析，每个 mention 独立成 slot。"""
        allowed = get_allowed_customer_ids(user_id)
        mentions = extract_customer_mentions(text)
        return [self._resolve_one(m["mention"], allowed, i) for i, m in enumerate(mentions)]

    def _resolve_one(self, name: str, allowed: set[str], idx: int) -> ResolutionResult:
        slot_id = f"slot_{idx + 1}"
        if not name:
            return ResolutionResult(slot_id=slot_id, status="MISSING")
        cands = resolve_alias(name)
        if not cands:
            return ResolutionResult(slot_id=slot_id, status="NOT_FOUND")
        allowed_cands = [c for c in cands if c in allowed]
        if not allowed_cands:
            # 唯一命中但越权 / 歧义但全越权 → 统一 ACCESS_DENIED，不展示候选
            cid = cands[0]
            unique = len(set(cands)) == 1
            return ResolutionResult(
                slot_id=slot_id, status="ACCESS_DENIED",
                customer_id=cid if unique else None,
                customer_name=ENTITIES[cid].name if unique else None,
                candidates=[],
            )
        if len(allowed_cands) > 1:
            return ResolutionResult(
                slot_id=slot_id, status="AMBIGUOUS",
                candidates=[{"customer_id": c, "customer_name": ENTITIES[c].name} for c in allowed_cands],
            )
        cid = allowed_cands[0]
        return ResolutionResult(slot_id=slot_id, status="RESOLVED",
                                customer_id=cid, customer_name=ENTITIES[cid].name)
```

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_customer_resolver.py -v`
Expected: PASS（含多提及/compare 用例）

- [ ] **Step 5: 提交**

```bash
git add pipeline/customer_resolver.py tests/test_customer_resolver.py
git commit -m "feat: CustomerResolver with RESOLVED/AMBIGUOUS/MISSING/NOT_FOUND/ACCESS_DENIED

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 8: orchestrator 接线 customer_slots + grounding 改造 + 路由

**Files:**
- Modify: `pipeline/orchestrator.py`
- Modify: `tests/test_orchestrator.py`（grounding 相关断言）
- Test: 新增 `tests/test_resolution_routing.py`

**Interfaces:**
- Consumes: `CustomerResolver`（Task 7）、`CustomerSlot`（Task 5）、`ContextBridge`（T6 已加 user_id）
- Produces:
  - `_customer_resolution(user_id, session_id, raw_query, rewrite_result) -> (list[CustomerSlot], list[ResolutionResult])`（反幻觉：仅解析出现在 `raw_query` 里的名字；为空时用 `resolve_query_text(raw_query)` 按 mention 级兜底（调整 3））
  - `_merge_guide_supplements(user_id, slots) -> list[CustomerSlot]`（引导补全轮收集到的已知客户 supplements → 结构化 customer_slots，去重不覆盖；grounding 不再依赖模糊 supplements，调整 4 更理想版）
  - `_is_grounded(state, slots, user_id) -> bool`（anchor / RESOLVED 槽位 / 引导补全轮中按**真实 user_id** 可解析的已知 supplement；**AMBIGUOUS 不算 grounded**（P2 不执行业务，P3 由 `_route` 引向点选），调整 4/6）
  - `_handle_access_denied(session_id, raw_query, rewrite_result, customer_name, user_id="U1001") -> PipelineResponse`（不写 anchor / answered_intents / LT）
  - 删除 `_customer_grounded` 方法与 `tests/test_orchestrator.py::TestCustomerGroundingGate` 中的两个直调测试
  - `ContextBridge.build_context(..., user_id="U1001")` 落地（T6 已声明）

- [ ] **Step 1: 写失败测试（路由行为）**

```python
# tests/test_resolution_routing.py
import tempfile, os
from pipeline.orchestrator import Pipeline
from utils.schemas import RewriteResult, IntentResult, InsightResult, CustomerSlot

def _new_pipeline():
    return Pipeline(tempfile.mktemp(suffix=".db"))

def test_access_denied_routes_prompt(monkeypatch):
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询中车的存款", ["中车"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        monkeypatch.setattr(p.customer_insight, "execute",
                            lambda ctx: (_ for _ in ()).throw(AssertionError("越权不应执行")))
        resp = p.process("s", "中车的存款")
        assert resp.interaction_state.name == "ACCESS_DENIED"
        assert "无权限" in resp.answer_text
        st = p.global_state.get("s")
        assert st["anchor_customer"] is None and st["answered_intents"] == []
    finally:
        os.unlink(p.db_path)

def test_not_found_routes_guidance(monkeypatch):
    p = _new_pipeline()
    try:
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询华宇集团的存款", ["华宇集团"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        monkeypatch.setattr(p.guide_agent, "guide", lambda *a, **k: "请提供有效客户名称")
        resp = p.process("s", "华宇集团的存款")
        assert resp.interaction_state.name == "AWAITING_GUIDANCE"
    finally:
        os.unlink(p.db_path)

def test_grounded_logic_slots():
    """新闸门纯函数（调整 4/6）：anchor / RESOLVED / 已知客户 supplement（真实 user_id）→ 落地；
    AMBIGUOUS / 空槽位 / 无 anchor / 幻觉 supplement → 不落地。"""
    p = _new_pipeline()
    try:
        assert p._is_grounded({"anchor_customer": {"customer_name": "华为"}}, [], "U1001") is True
        assert p._is_grounded({}, [CustomerSlot("slot_1", "RESOLVED", "C001", "华为", "explicit")], "U1001") is True
        assert p._is_grounded({}, [CustomerSlot("slot_1", "AMBIGUOUS")], "U1001") is False   # P2 不放行
        assert p._is_grounded({}, [], "U1001") is False
        assert p._is_grounded({"guide_state": {"supplements": ["华为"]}}, [], "U1001") is True       # 已知客户
        assert p._is_grounded({"guide_state": {"supplements": ["华宇集团"]}}, [], "U1001") is False  # 幻觉/未知
        # 权限语义：U1002 无权华为，supplement "华为" 对 U1002 不算已落地
        assert p._is_grounded({"guide_state": {"supplements": ["华为"]}}, [], "U1002") is False
    finally:
        os.unlink(p.db_path)
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_resolution_routing.py -v`
Expected: FAIL（`_is_grounded` 未定义；ACCESS_DENIED 未实现）

- [ ] **Step 3: 实现**

在 `Pipeline.__init__` 增加：

```python
from pipeline.customer_resolver import CustomerResolver
...
self.customer_resolver = CustomerResolver()
```

新增解析与闸门方法：

```python
def _customer_resolution(self, user_id, session_id, raw_query, rewrite_result):
    """反幻觉解析：只解析出现在用户原话里的公司名；重写器漏提时按 mention 级整句兜底（调整 3）。"""
    names = [n for n in rewrite_result.company_names if n and n in raw_query]
    if names:
        results = self.customer_resolver.resolve(names, user_id)
    else:
        results = self.customer_resolver.resolve_query_text(raw_query, user_id)
    slots = [
        CustomerSlot(slot_id=r.slot_id, status=r.status, customer_id=r.customer_id,
                     customer_name=r.customer_name,
                     source="explicit" if r.status == "RESOLVED" else None)
        for r in results
    ]
    slots = self._merge_guide_supplements(user_id, slots)   # 引导补全的已知客户并入槽位
    self.global_state.update(session_id, {"customer_slots": slots}, user_id=user_id)
    return slots, results

def _merge_guide_supplements(self, user_id, slots, state) -> list[CustomerSlot]:
    """引导补全轮收集到的已知客户 supplements → 结构化 customer_slots（调整 4 更理想版）。

    只并入"当前 user 有权限且能解析到实体"的名字；按 customer_id 去重、不覆盖已有槽位。
    grounding 此后主要依据 anchor + RESOLVED slot，不再依赖模糊 supplements 判断。
    """
    guide = state.get("guide_state") or {}
    supplements = guide.get("supplements") or []
    if not supplements:
        return slots
    merged = list(slots)
    seen = {s.customer_id for s in merged if s.customer_id}
    next_idx = len(merged) + 1
    for sup in supplements:
        res = self.customer_resolver.resolve([sup], user_id)
        if not res:
            continue
        r = res[0]
        if r.status in ("RESOLVED", "AMBIGUOUS") and r.customer_id not in seen:
            merged.append(CustomerSlot(slot_id=f"slot_{next_idx}", status=r.status,
                                       customer_id=r.customer_id,
                                       customer_name=r.customer_name, source="guide"))
            if r.customer_id:
                seen.add(r.customer_id)
            next_idx += 1
    return merged

def _is_grounded(self, state, slots, user_id) -> bool:
    """客户落地判定（调整 4/6）：anchor 或 RESOLVED 槽位；AMBIGUOUS 不算 grounded
    （P2 不进业务执行，P3 由 _route 引向点选）。引导补全轮兜底：按**真实 user_id**
    解析 supplements，只认有权限的已知实体（防幻觉 + 不破坏权限语义）。"""
    if state.get("anchor_customer"):
        return True
    if any(s.status == "RESOLVED" for s in slots):
        return True
    guide = state.get("guide_state") or {}
    if guide.get("status") == "GUIDING":
        for sup in guide.get("supplements", []):
            res = self.customer_resolver.resolve([sup], user_id)
            if res and res[0].status in ("RESOLVED", "AMBIGUOUS"):
                return True
    return False
```

> 说明：`_customer_resolution` 内部先 `slots = self._merge_guide_supplements(user_id, slots, self.global_state.get(session_id, user_id))` 再写入。`_is_grounded` 的 supplement 兜底保留：合作直连规则等测试直接 seed `guide_state.supplements`（不经 `_handle_guidance`），此时 slots 尚未并入，需兜底判定。AMBIGUOUS 兜底在 `_is_grounded` 中不算 grounded，但引导补全的歧义 supplement 并入槽位后会在 P3 由 `_route` 引向点选。

`_route` 内：在 `_customer_resolution` 之后、coop/引导分支之前加入越权拦截；把原 `_customer_grounded` 闸门（orchestrator.py:118）替换为 `_is_grounded`：

```python
# —— 越权优先：任一槽位 ACCESS_DENIED → 整体拒绝（不展示越权数据，不做部分回答）
denied = next((r for r in results if r.status == "ACCESS_DENIED"), None)
if denied:
    return self._handle_access_denied(session_id, raw_query, rewrite_result,
                                      denied.customer_name, user_id=user_id)

# ……（coop_target / 引导分支原样保留）……

# —— 闸门：业务回答必须锚定到具体客户（AMBIGUOUS 不算 grounded，P2 进引导）
if not self._is_grounded(state, slots, user_id):
    return self._handle_guidance(session_id, raw_query, rewrite_result, user_id=user_id)
```

新增 `_handle_access_denied`：

```python
def _handle_access_denied(self, session_id, raw_query, rewrite_result, customer_name,
                          user_id="U1001") -> PipelineResponse:
    state = self.global_state.get(session_id, user_id)
    new_turn_id = state["current_turn_id"] + 1
    name = customer_name or "该客户"
    text = f"您没有权限查看「{name}」的客户数据，请联系管理员开通访问权限。"
    self.memory_store.save(session_id, new_turn_id, {
        "query_info": {"raw_query": raw_query,
                       "rewritten_query": rewrite_result.restructured_query,
                       "intent_code": "access_denied"},
        "response_content": {"model_response_text": text},
    }, user_id=user_id)
    self.global_state.update(session_id, {"current_turn_id": new_turn_id}, user_id=user_id)
    return PipelineResponse(
        interaction_state=InteractionState.ACCESS_DENIED,
        answer_text=text,
        debug_info={"intent_code": "access_denied", "turn_id": new_turn_id,
                    "customer_slots": self.global_state.get(session_id, user_id).get("customer_slots")},
    )
```

同步修改：
- 删除 `_customer_grounded` 方法（orchestrator.py:449-470）与其唯一的调用点（:118）。
- 删除 `tests/test_orchestrator.py::TestCustomerGroundingGate` 中直调 `_customer_grounded` 的两个测试（`test_grounded_logic`、`test_known_customer_alias_in_raw_query_grounds`），其语义由 `test_resolution_routing.py::test_grounded_logic_slots` 承接；该类其余三个 pipeline 行为测试（`test_no_customer_business_query_guides` / `test_fabricated_company_not_grounded_guides` / `test_anchored_followup_still_executes`）在新闸门下继续通过（mention 兜底 + anchor 语义不变）。
- `tests/test_orchestrator.py::test_specific_business_dimension_executes`（格力+合作金额）在 **P2 阶段更新**为期望 `interaction_state == AWAITING_GUIDANCE`（调整 6：AMBIGUOUS 不执行业务，进引导澄清）；P3 的 T10 再更新为期望 `AWAITING_CUSTOMER_SELECTION`。保证每个 Phase 独立行为正确，不存在中间 commit 错误执行。
- `_handle_guidance` 收集的 supplements 由下一轮 `_customer_resolution` 的 `_merge_guide_supplements` 并入 `customer_slots`；本轮 grounding 走 `_is_grounded` 的 supplement 兜底。
- `_execute` 组装 exec_ctx 后设置 `exec_ctx.user_id = user_id` 与 `exec_ctx.customer_ids`；`context_bridge.build_context(..., user_id=user_id)`。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_resolution_routing.py tests/test_orchestrator.py -v`
Expected: PASS

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest -v` → PASS

```bash
git add pipeline/orchestrator.py tests/test_resolution_routing.py tests/test_orchestrator.py
git commit -m "feat: customer_slots grounding, route ACCESS_DENIED/NOT_FOUND/AMBIGUOUS

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## P3 — CustomerSelector + pending_selection + 顺序消歧 + 前端

### Task 9: CustomerSelector（纯函数解析，不依赖 LT）

**Files:**
- Create: `pipeline/customer_selector.py`
- Test: `tests/test_customer_selector.py`

**Interfaces:**
- Consumes: `utils.schemas.{SelectionPrompt, PendingSelection}`
- Produces:
  - `CustomerSelector.open_selection(target_slot_id, candidates, original_query, rewritten_query, intent_code, intent_codes) -> SelectionPrompt`
  - `CustomerSelector.parse_selection_answer(text, candidates) -> str | None`（返回命中 customer_id；None 表示非选择答案）
  - `CustomerSelector.build_pending(..., customer_names, resolved_slots) -> PendingSelection`（`resolved_slots` = 已确认槽位快照，顺序消歧用，调整 2）
  - `CustomerSelector.rank_candidates(candidates, user_id) -> list[dict]`（P4 注入 LT；P3 先返回原序）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_customer_selector.py
from pipeline.customer_selector import CustomerSelector

CAND = [{"label":"A","customer_id":"C007","customer_name":"格力电器珠海","display_name":"格力电器珠海"},
        {"label":"B","customer_id":"C008","customer_name":"格力电器武汉","display_name":"格力电器武汉"}]
SEL = CustomerSelector()

def test_parse_letter():
    assert SEL.parse_selection_answer("A", CAND) == "C007"
    assert SEL.parse_selection_answer("B", CAND) == "C008"

def test_parse_number_and_order():
    assert SEL.parse_selection_answer("2", CAND) == "C008"
    assert SEL.parse_selection_answer("第二个", CAND) == "C008"

def test_parse_name_and_zouxuan():
    assert SEL.parse_selection_answer("格力电器珠海", CAND) == "C007"
    assert SEL.parse_selection_answer("就选珠海格力", CAND) == "C007"
    assert SEL.parse_selection_answer("武汉格力", CAND) == "C008"

def test_parse_non_selection_returns_none():
    assert SEL.parse_selection_answer("帮我查下中车的存款", CAND) is None
    assert SEL.parse_selection_answer("这个呢", CAND) is None

def test_open_selection_prompt_has_abc_labels():
    prompt = SEL.open_selection("slot_1", CAND, "格力，合作金额", "查询格力合作金额",
                                "customer_insight.cooperation", ["customer_insight.cooperation"])
    assert [c["label"] for c in prompt.candidates] == ["A", "B"]
    assert prompt.slot_id == "slot_1"

def test_build_pending_carries_resolved_slots():
    """调整 2：PendingSelection 携带已确认槽位快照，供顺序消歧防丢失。"""
    p = SEL.build_pending("slot_2", CAND, "格力，合作金额", "查询格力合作金额",
                          "customer_insight.cooperation", ["customer_insight.cooperation"],
                          ["格力"], resolved_slots=[{"slot_id": "slot_1", "customer_id": "C008",
                                                     "customer_name": "格力电器武汉"}])
    assert p.target_slot_id == "slot_2"
    assert p.resolved_slots[0]["customer_id"] == "C008"
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_customer_selector.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

```python
# pipeline/customer_selector.py
import re
from utils.schemas import SelectionPrompt, PendingSelection


class CustomerSelector:
    """点选：候选展示 + 用户选择解析。不消耗引导轮；P4 注入 LT 弱排序。"""

    def open_selection(self, target_slot_id, candidates, original_query,
                       rewritten_query, intent_code, intent_codes) -> SelectionPrompt:
        return SelectionPrompt(
            selection_id=f"sel_{target_slot_id}",
            slot_id=target_slot_id,
            candidates=candidates,
            message="检测到多个同名客户，请选择您要查询的客户（可回复字母、序号或客户名称）：",
        )

    def build_pending(self, target_slot_id, candidates, original_query,
                      rewritten_query, intent_code, intent_codes,
                      customer_names, resolved_slots=None) -> PendingSelection:
        """customer_names = 打开点选时的解析输入（T8 `_customer_resolution` 的 names），
        恢复执行时用它重跑 Resolver 补齐槽位、强制目标槽位为已选实体。
        resolved_slots = 已确认槽位快照（调整 2）：顺序消歧时多个 AMBIGUOUS slot
        逐个确认，快照防止第二次重解析丢失第一次已确认的客户。"""
        return PendingSelection(
            selection_id=f"sel_{target_slot_id}", target_slot_id=target_slot_id,
            candidates=candidates, original_query=original_query,
            rewritten_query=rewritten_query, intent_code=intent_code,
            intent_codes=intent_codes, customer_names=list(customer_names),
            resolved_slots=list(resolved_slots or []),
        )

    def rank_candidates(self, candidates, user_id) -> list[dict]:
        """候选排序：名称匹配优先（此处为候选表序），LT 弱排序由 P4 注入。"""
        return list(candidates)

    def parse_selection_answer(self, text: str, candidates) -> str | None:
        """解析选择答案 → customer_id；非选择答案返回 None。

        支持：A/B/C 字母、数字、第X个、候选名（含简称子串）、就选X。
        """
        if not text or not candidates:
            return None
        t = text.strip()
        for c in candidates:
            if c["customer_id"] == t:
                return c["customer_id"]
            if any(n and (n == t or (len(t) >= 2 and n in t or t in n))
                   for n in (c.get("customer_name"), c.get("display_name"))):
                return c["customer_id"]
        m = re.fullmatch(r"[A-Za-z]", t)
        if m:
            idx = ord(m.group(0).upper()) - ord("A")
            if 0 <= idx < len(candidates):
                return candidates[idx]["customer_id"]
        m = re.fullmatch(r"[1-9]", t) or re.fullmatch(r"第([1-9])个", t)
        if m:
            idx = int(m.group(1) or m.group(1)) - 1
            if 0 <= idx < len(candidates):
                return candidates[idx]["customer_id"]
        return None
```

> `parse_selection_answer` 中对 `re.fullmatch(r"第([1-9])个", t)`，组 1 即序号；数字分支组 1 亦然（两种正则都只有一组捕获，统一 `int(m.group(1))`）。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_customer_selector.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add pipeline/customer_selector.py tests/test_customer_selector.py
git commit -m "feat: CustomerSelector selection parsing (ABC/number/order/name)

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 10: orchestrator pending 门 + 开点选 + 恢复执行 + 顺序消歧

**Files:**
- Modify: `pipeline/orchestrator.py`
- Test: `tests/test_selection_flow.py`（新建）；`tests/test_orchestrator.py::test_specific_business_dimension_executes`（格力改为期望点选）

**Interfaces:**
- Consumes: `CustomerSelector`（Task 9）、`CustomerResolver`（Task 7）、`_customer_resolution`（Task 8）、`_complete_business_execution`（Task 6）
- Produces:
  - `_pending_interaction(user_id, session_id, raw_query, selection) -> PipelineResponse | None`：有 pending 时优先解析选择；`selection` 参数可携带已选 `customer_id`（按钮直达）；恢复执行不走 Rewriter/IntentRecognizer
  - `_open_selection(user_id, session_id, raw_query, rewrite_result, results, intent_result) -> PipelineResponse`（AWAITING_CUSTOMER_SELECTION + selection + 存 pending，含 `resolved_slots` 快照）
  - `_resume_from_selection(user_id, session_id, pending, target_cid) -> PipelineResponse`：重跑确定性 Resolver 补齐槽位并**合并已确认槽位** → 目标槽位强制已选实体 → **检查下一个 AMBIGUOUS slot，有则继续点选（顺序消歧，调整 2）** → 全部 RESOLVED 才经 `_complete_business_execution` 执行（调整 1，不绕过 _persist/_post_process）
  - `_route` 中 AMBIGUOUS 槽位 + 维度已具体 → `_open_selection`；维度仍泛 → 引导（T8 已放行的补全轮/引导分支不变）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_selection_flow.py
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
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_selection_flow.py -v`
Expected: FAIL（`_pending_interaction` 恒 None，AMBIGUOUS 走引导）

- [ ] **Step 3: 实现**

`_route` 在 `_is_grounded` 闸门前插入 AMBIGUOUS 点选分支：

```python
ambiguous = next((r for r in results if r.status == "AMBIGUOUS"), None)
if ambiguous:
    return self._open_selection(user_id, session_id, raw_query, rewrite_result,
                                results, intent_result)
```

（此处位于 coop/引导分支之后、闸门之前：维度模糊的 AMBIGUOUS 已在引导分支拦截，走到这里的 AMBIGUOUS 均维度已具体。）

```python
def _open_selection(self, user_id, session_id, raw_query, rewrite_result,
                    results, intent_result) -> PipelineResponse:
    target = next(r for r in results if r.status == "AMBIGUOUS")
    sel = self.customer_selector
    candidates = sel.rank_candidates(target.candidates, user_id)      # T13 注入 LT
    prompt = sel.open_selection(target.slot_id, candidates, raw_query,
                                rewrite_result.restructured_query,
                                intent_result.intent_code,
                                intent_result.intent_codes or [intent_result.intent_code])
    names = [n for n in rewrite_result.company_names if n and n in raw_query]
    # 调整 2：把当前已 RESOLVED 的槽位快照存入 pending，顺序消歧时防重解析丢失
    state = self.global_state.get(session_id, user_id)
    resolved_slots = [
        {"slot_id": s.slot_id, "customer_id": s.customer_id, "customer_name": s.customer_name}
        for s in state.get("customer_slots") or [] if s.status == "RESOLVED" and s.customer_id
    ]
    pending = sel.build_pending(target.slot_id, candidates, raw_query,
                                rewrite_result.restructured_query,
                                intent_result.intent_code,
                                intent_result.intent_codes or [intent_result.intent_code],
                                customer_names=names or [raw_query],
                                resolved_slots=resolved_slots)
    from dataclasses import asdict
    self.global_state.update(session_id, {"pending_selection": asdict(pending)}, user_id=user_id)
    return PipelineResponse(
        interaction_state=InteractionState.AWAITING_CUSTOMER_SELECTION,
        answer_text=prompt.message,
        selection=prompt,
        debug_info={"intent_code": intent_result.intent_code,
                    "turn_id": state["current_turn_id"],
                    "customer_slots": state.get("customer_slots")},
    )
```

`_pending_interaction`（T6 已留空实现，此处填充）：

```python
def _pending_interaction(self, user_id, session_id, raw_query, selection) -> PipelineResponse | None:
    state = self.global_state.get(session_id, user_id)
    pending = state.get("pending_selection")
    if pending is None:
        return None
    sel = self.customer_selector
    # 1) 按钮直达（selection 携带已选 customer_id）或文本命中候选
    target = selection if (selection and any(
        c["customer_id"] == selection for c in pending["candidates"])) else None
    if target is None:
        target = sel.parse_selection_answer(raw_query, pending["candidates"])
    if target:
        return self._resume_from_selection(user_id, session_id, pending, target)
    # 2) 新问题判定：输入含业务维度词 → 放弃点选，走完整 Pipeline
    if (self.intent_recognizer.has_specific_business_dimension(raw_query, [])
            or self.intent_recognizer.detect_multi_intents(raw_query)):
        self.global_state.update(session_id, {"pending_selection": None}, user_id=user_id)
        return None
    # 3) 换成查询另一个已解析客户（如"换比亚迪看看"）→ 放弃点选
    #    （调整 3：用 mention 级整句解析，避免整句无命中被误判为已解析客户）
    res = self.customer_resolver.resolve_query_text(raw_query, user_id)
    if res and res[0].status == "RESOLVED":
        self.global_state.update(session_id, {"pending_selection": None}, user_id=user_id)
        return None
    # 4) 模糊 → 保留 pending，追问
    return PipelineResponse(
        interaction_state=InteractionState.AWAITING_CUSTOMER_SELECTION,
        answer_text="请选择上面的候选客户，或直接输入新的查询问题。",
        selection=sel.open_selection(pending["target_slot_id"], pending["candidates"],
                                     pending["original_query"], pending["rewritten_query"],
                                     pending["intent_code"], pending["intent_codes"]),
        debug_info={"intent_code": "selection"},
    )
```

`_resume_from_selection`：

```python
def _resume_from_selection(self, user_id, session_id, pending, target_cid) -> PipelineResponse:
    from data.customer_registry import ENTITIES
    state = self.global_state.get(session_id, user_id)
    sel = self.customer_selector
    # ① 确定性重解析 pending.customer_names 补齐槽位（不过 rewriter/intent）
    results = self.customer_resolver.resolve(pending["customer_names"], user_id)
    # ② 合并已确认槽位（调整 2）：先应用 resolved_slots 快照，再强制本轮目标槽位
    resolved_map = {s["slot_id"]: s for s in pending.get("resolved_slots", [])}
    for r in results:
        if r.slot_id in resolved_map:
            prev = resolved_map[r.slot_id]
            r.status, r.customer_id, r.customer_name = "RESOLVED", prev["customer_id"], prev["customer_name"]
        if r.slot_id == pending["target_slot_id"]:
            r.status, r.customer_id, r.customer_name = "RESOLVED", target_cid, ENTITIES[target_cid].name
    slots = [CustomerSlot(slot_id=r.slot_id, status=r.status, customer_id=r.customer_id,
                          customer_name=r.customer_name, source="selection") for r in results]
    # ③ 检查下一个 AMBIGUOUS slot → 有则继续点选（顺序消歧）
    next_r = next((r for r in results if r.status == "AMBIGUOUS"), None)
    if next_r:
        next_prompt = sel.open_selection(next_r.slot_id, next_r.candidates,
                                         pending["original_query"], pending["rewritten_query"],
                                         pending["intent_code"], pending["intent_codes"])
        pending["target_slot_id"] = next_r.slot_id
        pending["candidates"] = next_r.candidates
        pending["resolved_slots"] = [
            {"slot_id": s.slot_id, "customer_id": s.customer_id, "customer_name": s.customer_name}
            for s in slots if s.status == "RESOLVED" and s.customer_id
        ]
        self.global_state.update(session_id, {"pending_selection": pending, "customer_slots": slots},
                                 user_id=user_id)
        return PipelineResponse(
            interaction_state=InteractionState.AWAITING_CUSTOMER_SELECTION,
            answer_text=next_prompt.message,
            selection=next_prompt,
            debug_info={"intent_code": pending["intent_code"], "turn_id": state["current_turn_id"]},
        )
    # ④ 全部 RESOLVED → 走统一业务尾链（调整 1：_execute → _persist → _post_process）
    self.global_state.update(session_id, {"pending_selection": None, "customer_slots": slots},
                             user_id=user_id)
    intent_result = IntentResult(pending["intent_code"], 0.9, pending["intent_codes"])
    resolved_names = [r.customer_name for r in results if r.status == "RESOLVED"]
    rr = RewriteResult(pending["rewritten_query"], resolved_names)
    exec_ctx = self.context_bridge.build_context(rewrite_result=rr,
                                                 raw_query=pending["original_query"],
                                                 session_id=session_id, intent_result=intent_result,
                                                 user_id=user_id)
    exec_ctx.user_id = user_id
    exec_ctx.customer_ids = [r.customer_id for r in results if r.status == "RESOLVED"]
    return self._complete_business_execution(
        user_id, session_id, pending["original_query"], rr, intent_result,
        (slots, results), state, exec_ctx=exec_ctx)
```

同时更新 `tests/test_orchestrator.py::test_specific_business_dimension_executes`：格力+合作金额 → 期望 `interaction_state == AWAITING_CUSTOMER_SELECTION`，断言 `{c["customer_id"] for c in resp.selection.candidates} == {"C007","C008"}`（不再直接执行）。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_selection_flow.py tests/test_orchestrator.py -v`
Expected: PASS

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest -v` → PASS

```bash
git add pipeline/orchestrator.py tests/test_selection_flow.py tests/test_orchestrator.py
git commit -m "feat: pending selection gate, selection resume without rewriter, sequential disambiguation

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 11: app.py 点选按钮 + 用户切换 + 调试展示

**Files:**
- Modify: `app.py`
- Modify: `scenarios.py`（新增点选场景；S9 已在 Task 2 改）
- Test: `tests/test_scenarios_config.py`（追加新场景配置断言）

**Interfaces:**
- Consumes: `PipelineResponse.selection` / `interaction_state` / `actions` / `customer_slots` / `pending_selection`
- Produces: Streamlit 增量 UI（点选按钮、用户切换、长期记忆与菜单跳转调试 tab 占位——LT 数据 P4 填、SceneJump 数据 P5 填）

- [ ] **Step 1: 写失败测试（新场景配置）**

```python
# tests/test_scenarios_config.py 追加
def test_selection_scenario_configured():
    assert SCENARIOS["S14 客户点选"] == ["格力，合作金额", "A"]
    assert SCENARIOS["S15 权限拒绝"] == ["中车的存款"]

def test_s9_scenario_uses_accessible_customer():
    # 客户切换目标必须是有权限客户（中车 C003 属 U1002，U1001 查会命中 ACCESS_DENIED）
    assert SCENARIOS["S9 客户切换"] == ["华为的存款多少", "换比亚迪看看"]
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_scenarios_config.py -v`
Expected: FAIL（S14/S15 未配置、S9 仍是建行）

- [ ] **Step 3: scenarios.py 新增场景**

```python
SCENARIOS = {
    "S1 省略主语": ["华为的存款情况", "贷款呢？"],
    "S3 代词指代": ["我行与华为的合作情况", "票据贴现", "这个公司的信用评级怎么样"],
    "S5 引导循环": ["那个东西怎么样了", "格力，和它家合作的事", "合作金额"],
    "S8 意图切换": ["华为的存款", "算了，帮我查下授信额度"],
    "S9 客户切换": ["华为的存款多少", "换比亚迪看看"],
    "S14 客户点选": ["格力，合作金额", "A"],
    "S15 权限拒绝": ["中车的存款"],
}
```

- [ ] **Step 4: app.py 增量 UI**

```python
# app.py —— 侧边栏加用户切换（USER_IDS 与现有 SCENARIOS 按钮同区）
USER_IDS = ["U1001", "U1002"]
user_id = st.sidebar.selectbox("模拟客户经理", USER_IDS, key="sim_user")

# 对话区（chat 消息渲染）+ 待点选按钮渲染在输入框上方
def _render_selection(response):
    sel = response.selection
    if not sel:
        return
    st.caption(sel.message)
    for c in sel.candidates:
        if st.button(f"{c['label']}. {c['display_name']}",
                     key=f"sel_{sel.selection_id}_{c['customer_id']}"):
            # 按钮直达：携带已选 customer_id 重走 process（_pending_interaction 命中）
            st.session_state.messages.append({"role": "user", "content": c["display_name"]})
            resp = pipeline.process(st.session_state.session_id, c["display_name"],
                                    user_id=user_id, selection=c["customer_id"])
            st.session_state.messages.append({"role": "assistant", "content": resp.answer_text})
            st.session_state["pending_resp"] = None
            st.rerun()

# 主循环
user_input = st.chat_input("请输入您的问题...")
if st.session_state.get("pending_resp"):
    _render_selection(st.session_state["pending_resp"])
if user_input:
    st.session_state.messages.append({"role": "user", "content": user_input})
    resp = pipeline.process(st.session_state.session_id, user_input, user_id=user_id)
    st.session_state.messages.append({"role": "assistant", "content": resp.answer_text})
    st.session_state["pending_resp"] = (
        resp if resp.interaction_state == InteractionState.AWAITING_CUSTOMER_SELECTION else None)
    st.rerun()
```

> 说明：既有 app.py 的 debug 面板（全局状态/记忆模块/处理历史）与推荐问题按钮原样保留；`pipeline.process(session_id, user_input)` 调用统一加 `user_id=user_id`。推荐问题按钮读 `resp.recommend_questions` 仍可用（T5 兼容属性）；如需展示 V2 契约可改读 `resp.recommended_questions`。`_render_selection` 在每轮 rerun 顶部渲染候选按钮，点击后用 `selection=customer_id` 直达确认（T10 已实现该通道）。

- [ ] **Step 5: 运行确认通过**

Run: `python -m pytest -v`
Expected: PASS

手动冒烟：`streamlit run app.py`（改 app.py 后需重启，见仓库说明），侧边栏选 S14 → 出现 A/B 候选 → 点 A → 出珠海格力回答；选 S15 → 无权限提示。

- [ ] **Step 6: 提交**

```bash
git add app.py scenarios.py tests/test_scenarios_config.py
git commit -m "feat: selection buttons and user switcher in Streamlit, new demo scenarios

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## P4 — LongTermMemory + LT 弱排序

### Task 12: LongTermMemory 存储 + 计数口径

**Files:**
- Create: `storage/long_term_memory.py`
- Test: `tests/test_long_term_memory.py`

**Interfaces:**
- Consumes: `config.DB_PATH`
- Produces:
  - `LongTermMemory(db_path=None)`；`get_profile(user_id) -> dict | None`；`touch(user_id, customer_ids, intent_codes) -> None`；`rank_candidates(user_id, entity_ids) -> list[str]`；`seed_default(user_id) -> dict`；`get_allowed_customer_ids` 交集由调用方/自身完成
  - 计数口径：单客户多意图 customer 只 +1；compare 各客户各 +1
  - **真实维护（调整 10）**：新客户 `customer_name = ENTITIES[cid].name`；每次 `touch` 更新 customer 与 dimension 的 `last_used_at`；LT 排序第一版仍只按 count

- [ ] **Step 1: 写失败测试**

```python
# tests/test_long_term_memory.py
import os, tempfile
from storage.long_term_memory import LongTermMemory

def _db():
    return tempfile.mktemp(suffix=".db")

def test_seed_and_profile():
    db = _db(); m = LongTermMemory(db)
    try:
        prof = m.seed_default("U1001")
        assert prof["frequent_customers"][0]["customer_id"] == "C007"
        assert prof["frequent_customers"][0]["count"] == 8
    finally:
        os.unlink(db)

def test_single_customer_multi_intent_counts_customer_once():
    db = _db(); m = LongTermMemory(db); m.seed_default("U1001")
    try:
        m.touch("U1001", ["C001"], ["customer_insight.deposit", "customer_insight.loan"])
        prof = m.get_profile("U1001")
        c = next(x for x in prof["frequent_customers"] if x["customer_id"] == "C001")
        assert c["count"] == 1                              # 只 +1
        dims = {d["intent_code"]: d["count"] for d in prof["frequent_dimensions"]}
        assert dims["customer_insight.deposit"] == 7        # 6 预置 + 1
        assert dims["customer_insight.loan"] == 1
    finally:
        os.unlink(db)

def test_compare_multiple_customers_each_once():
    db = _db(); m = LongTermMemory(db); m.seed_default("U1001")
    try:
        m.touch("U1001", ["C001", "C005"], ["customer_insight.deposit"])
        prof = m.get_profile("U1001")
        counts = {x["customer_id"]: x["count"] for x in prof["frequent_customers"]}
        assert counts["C001"] == 1 and counts["C005"] == 1
    finally:
        os.unlink(db)

def test_touch_maintains_name_and_last_used_at():
    """调整 10：新客户写入 customer_name（实体名）；每次 touch 更新 last_used_at。"""
    db = _db(); m = LongTermMemory(db); m.seed_default("U1001")
    try:
        m.touch("U1001", ["C002"], ["customer_insight.loan"])   # C002 预置无 → 新写入
        prof = m.get_profile("U1001")
        c = next(x for x in prof["frequent_customers"] if x["customer_id"] == "C002")
        assert c["customer_name"] == "比亚迪股份有限公司"      # 来自 ENTITIES，不是 "C002"
        assert isinstance(c["last_used_at"], str) and c["last_used_at"]
        # 已有客户 touch：count +1 且 last_used_at 更新为本次时间戳
        before = next(x for x in prof["frequent_customers"] if x["customer_id"] == "C007")["last_used_at"]
        m.touch("U1001", ["C007"], ["customer_insight.deposit"])
        prof2 = m.get_profile("U1001")
        c7 = next(x for x in prof2["frequent_customers"] if x["customer_id"] == "C007")
        assert c7["count"] == 9
        assert c7["last_used_at"] >= before
        dim = next(x for x in prof2["frequent_dimensions"] if x["intent_code"] == "customer_insight.deposit")
        assert isinstance(dim["last_used_at"], str) and dim["last_used_at"]
    finally:
        os.unlink(db)

def test_rank_candidates_intersects_allowed():
    db = _db(); m = LongTermMemory(db); m.seed_default("U1001")
    try:
        m.touch("U1001", ["C007"], ["customer_insight.deposit"])   # 珠海格力 +1
        ranked = m.rank_candidates("U1001", ["C007", "C008"])
        assert ranked[0] == "C007"                     # 常看珠海排前
        assert m.rank_candidates("U1002", ["C007", "C008"]) == []  # 全越权 → 空
    finally:
        os.unlink(db)
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_long_term_memory.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

```python
# storage/long_term_memory.py
import json, sqlite3
from datetime import datetime, timezone
from config import DB_PATH
from data.customer_registry import get_allowed_customer_ids, ENTITIES


class LongTermMemory:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_table()

    def _init_table(self):
        conn = sqlite3.connect(self.db_path)
        try:
            conn.execute("CREATE TABLE IF NOT EXISTS long_term_memory "
                         "(user_id TEXT PRIMARY KEY, profile_json TEXT NOT NULL)")
            conn.commit()
        finally:
            conn.close()

    def _get_conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def seed_default(self, user_id: str = "U1001") -> dict:
        profile = {
            "frequent_customers": [
                {"customer_id": "C007", "customer_name": "格力电器珠海", "count": 8,
                 "last_used_at": "2026-08-01T00:00:00+00:00"}],
            "frequent_dimensions": [
                {"intent_code": "customer_insight.deposit", "count": 6, "last_used_at": "2026-08-01T00:00:00+00:00"},
                {"intent_code": "customer_insight.cooperation", "count": 5, "last_used_at": "2026-08-01T00:00:00+00:00"}],
        }
        conn = self._get_conn()
        try:
            conn.execute("INSERT OR IGNORE INTO long_term_memory (user_id, profile_json) VALUES (?, ?)",
                         (user_id, json.dumps(profile, ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()
        return profile

    def get_profile(self, user_id: str) -> dict | None:
        conn = self._get_conn()
        try:
            row = conn.execute("SELECT profile_json FROM long_term_memory WHERE user_id = ?",
                               (user_id,)).fetchone()
            return json.loads(row["profile_json"]) if row else None
        finally:
            conn.close()

    def touch(self, user_id: str, customer_ids: list[str], intent_codes: list[str]) -> None:
        profile = self.get_profile(user_id) or {"frequent_customers": [], "frequent_dimensions": []}
        now = datetime.now(timezone.utc).isoformat()
        for cid in set(customer_ids):
            cust = next((c for c in profile["frequent_customers"] if c["customer_id"] == cid), None)
            if cust:
                cust["count"] += 1
                cust["last_used_at"] = now                 # 调整 10：touch 更新 last_used_at
            else:
                entity = ENTITIES.get(cid)
                profile["frequent_customers"].append({
                    "customer_id": cid,
                    "customer_name": entity.name if entity else cid,   # 真实实体名，不是 "C001"
                    "count": 1, "last_used_at": now,
                })
        for code in set(intent_codes):
            dim = next((d for d in profile["frequent_dimensions"] if d["intent_code"] == code), None)
            if dim:
                dim["count"] += 1
                dim["last_used_at"] = now                  # 调整 10：维度同样更新
            else:
                profile["frequent_dimensions"].append({"intent_code": code, "count": 1, "last_used_at": now})
        conn = self._get_conn()
        try:
            conn.execute("INSERT OR REPLACE INTO long_term_memory (user_id, profile_json) VALUES (?, ?)",
                         (user_id, json.dumps(profile, ensure_ascii=False)))
            conn.commit()
        finally:
            conn.close()

    def rank_candidates(self, user_id: str, entity_ids: list[str]) -> list[str]:
        """候选弱排序：按 frequent_customers.count 降序；与当前权限求交集防泄漏。"""
        allowed = get_allowed_customer_ids(user_id)
        profile = self.get_profile(user_id) or {}
        counts = {c["customer_id"]: c["count"] for c in profile.get("frequent_customers", [])}
        visible = [c for c in entity_ids if c in allowed]
        return sorted(visible, key=lambda c: counts.get(c, 0), reverse=True)
```

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_long_term_memory.py -v`
Expected: PASS（4 tests）

- [ ] **Step 5: 提交**

```bash
git add storage/long_term_memory.py tests/test_long_term_memory.py
git commit -m "feat: LongTermMemory user profile with counting rules and allowed-intersect ranking

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 13: Selector 注入 LT 弱排序 + persist LT.touch + 调试 tab

**Files:**
- Modify: `pipeline/customer_selector.py`、`pipeline/orchestrator.py`
- Modify: `app.py`（长期记忆调试 tab）
- Test: `tests/test_lt_integration.py`（新建）

**Interfaces:**
- Consumes: `LongTermMemory`（Task 12）
- Produces:
  - `CustomerSelector.rank_candidates(candidates, user_id, lt) -> list[dict]`（按 LT 排序，名称匹配优先在前）
  - `_persist` 在成功执行后调用 `lt.touch(user_id, 成功 customer_ids, intent_codes)`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_lt_integration.py
import tempfile, os
from pipeline.orchestrator import Pipeline
from utils.schemas import RewriteResult, IntentResult, InsightResult

def _new_pipeline():
    return Pipeline(tempfile.mktemp(suffix=".db"))

def test_lt_ranks_gree_candidates(monkeypatch):
    p = _new_pipeline()
    try:
        # 预置画像：珠海(C007) 常看
        p.long_term_memory.seed_default("U1001")
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询格力合作金额", ["格力"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.cooperation", 0.9))
        resp = p.process("s", "格力，合作金额")
        assert resp.interaction_state.name == "AWAITING_CUSTOMER_SELECTION"
        assert resp.selection.candidates[0]["customer_id"] == "C007"   # 珠海排前
    finally:
        os.unlink(p.db_path)

def test_lt_touched_only_on_success(monkeypatch):
    p = _new_pipeline()
    try:
        p.long_term_memory.seed_default("U1001")
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询华为的存款", ["华为"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        monkeypatch.setattr(p.customer_insight, "execute", lambda ctx: InsightResult("华为存款"))
        p.process("s", "华为的存款")
        prof = p.long_term_memory.get_profile("U1001")
        c = next(x for x in prof["frequent_customers"] if x["customer_id"] == "C001")
        assert c["count"] == 1
        # 越权轮（中车 C003）不 touch：先改 rewriter，再走 denied 路由
        monkeypatch.setattr(p.rewriter, "rewrite",
                            lambda raw, state: RewriteResult("查询中车的存款", ["中车"]))
        denied = p.process("s", "中车的存款")
        assert denied.interaction_state.name == "ACCESS_DENIED"
        prof2 = p.long_term_memory.get_profile("U1001")
        assert all(x["customer_id"] != "C003" for x in prof2["frequent_customers"])
    finally:
        os.unlink(p.db_path)

def test_lt_not_touched_when_insight_fails(monkeypatch):
    """调整 11：Insight 显式失败（success=False）→ 不污染画像。"""
    p = _new_pipeline()
    try:
        p.long_term_memory.seed_default("U1001")
        monkeypatch.setattr(p.rewriter, "rewrite", lambda raw, state: RewriteResult("查询华为的存款", ["华为"]))
        monkeypatch.setattr(p.intent_recognizer, "recognize",
                            lambda q, raw=None: IntentResult("customer_insight.deposit", 0.9))
        # 数据层失败：success=False, error_code="NO_DATA"
        monkeypatch.setattr(p.customer_insight, "execute",
                            lambda ctx: InsightResult("暂无该客户数据", success=False, error_code="NO_DATA"))
        resp = p.process("s", "华为的存款")
        assert resp.interaction_state.name == "NOT_FOUND"
        prof = p.long_term_memory.get_profile("U1001")
        assert all(x["customer_id"] != "C001" for x in prof["frequent_customers"])
    finally:
        os.unlink(p.db_path)
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_lt_integration.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

- `CustomerSelector.rank_candidates`：

```python
def rank_candidates(self, candidates, user_id, lt=None) -> list[dict]:
    """名称匹配优先（候选表序），LT 作弱排序：常看实体置前。"""
    if not lt:
        return list(candidates)
    ids = [c["customer_id"] for c in candidates]
    order = lt.rank_candidates(user_id, ids)
    pos = {cid: i for i, cid in enumerate(order)}
    return sorted(candidates, key=lambda c: pos.get(c["customer_id"], len(candidates)))
```

- `Pipeline.__init__` 增加 `self.long_term_memory = LongTermMemory(db_path or DB_PATH)`（`from config import DB_PATH`）；`_open_selection`（T10）把 `rank_candidates(target.candidates, user_id)` 调用升级为 `rank_candidates(target.candidates, user_id, self.long_term_memory)`。
- `_persist` 成功分支追加 LT touch（单客户多意图 customer 只 +1；compare 各成功客户各 +1，由 `customer_ids` 列表承载；调整 11：以 `insight_result.success == True` 为写入条件，不用 intent_code 间接推断）：

```python
slots, _ = resolution          # _customer_resolution 返回 (slots, results)
resolved_ids = [s.customer_id for s in slots if s.status == "RESOLVED" and s.customer_id]
if (resolved_ids and intent_result.intent_code not in ("chat", "unclear", "access_denied")
        and insight_result.success):
    self.long_term_memory.touch(user_id, resolved_ids,
                                intent_result.intent_codes or [intent_result.intent_code])
```

- app.py 长期记忆 tab：

```python
with tab4:
    lt = pipeline.long_term_memory.get_profile(user_id) or {}
    st.json(lt)
```

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_lt_integration.py -v`
Expected: PASS

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest -v` → PASS

```bash
git add pipeline/customer_selector.py pipeline/orchestrator.py app.py tests/test_lt_integration.py
git commit -m "feat: LT weak ranking in selector and success-only LT.touch in persist

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## P5 — SceneJump + LegacyAdapter + 数据层二次校验

### Task 14: SceneJump + LegacyActionMenuAdapter

**Files:**
- Create: `pipeline/scene_jump.py`
- Test: `tests/test_scene_jump.py`

**Interfaces:**
- Consumes: `SceneAction`（T5）
- Produces:
  - `SCENE_REGISTRY: dict[str, str]`
  - `SceneJump.build_action(intent_code, intent_codes, customer_ids: list[str], query) -> SceneAction`（调整 7：`query` 为 raw_query；调整 8：compare 携带全部 `customer_ids`）
  - `SceneJump.build_actions(intent_codes, customer_ids: list[str], query) -> list[SceneAction]`
  - `LegacyActionMenuAdapter.to_action_menu(scene_action) -> dict`（普通 → `customer_detail`；compare → `customer_compare`）

- [ ] **Step 1: 写失败测试**

```python
# tests/test_scene_jump.py
from pipeline.scene_jump import SceneJump, LegacyActionMenuAdapter

def test_scene_registry_deposit():
    a = SceneJump().build_action("customer_insight.deposit", ["customer_insight.deposit"], ["C001"], "华为存款")
    assert a.scene_code == "GS014"
    assert a.params["customer_id"] == "C001" and a.params["tab"] == "deposit"
    assert "url" not in str(a).lower()                      # 不含 URL

def test_compare_priority():
    # 多意图：主意图场景优先
    acts = SceneJump().build_actions(["customer_insight.deposit", "customer_insight.loan"], ["C001"], "华为存款贷款")
    assert acts[0].scene_code == "GS014"
    assert acts[0].params["tab"] == "deposit"

def test_compare_multi_customer_ids():
    # 调整 8：compare 携带全部 customer_ids 列表
    a = SceneJump().build_action("customer_insight.compare", ["customer_insight.compare"], ["C007", "C008"], "比较格力电器珠海和武汉的存款")
    assert a.scene_code == "GS015"
    assert a.params["customer_ids"] == ["C007", "C008"]
    assert a.params["tab"] == "compare"

def test_coop_overview_vs_detail():
    # 调整 7：概览/下钻由 raw_query 判定（非 LLM answer_text）
    assert SceneJump().build_action("customer_insight.cooperation", ["customer_insight.cooperation"], ["C001"], "华为所有合作").params["tab"] == "cooperation"
    assert SceneJump().build_action("customer_insight.cooperation", ["customer_insight.cooperation"], ["C001"], "华为票据贴现").params["tab"] == "cooperation_item"

def test_legacy_adapter_no_url_in_core():
    a = SceneJump().build_action("customer_insight.deposit", ["customer_insight.deposit"], ["C001"], "华为存款")
    menu = LegacyActionMenuAdapter.to_action_menu(a)
    assert menu["enable_jump"] is True
    assert "system://customer_detail" in menu["target_url"]

def test_legacy_adapter_compare_url():
    a = SceneJump().build_action("customer_insight.compare", ["customer_insight.compare"], ["C007", "C008"], "比较格力")
    menu = LegacyActionMenuAdapter.to_action_menu(a)
    assert "system://customer_compare" in menu["target_url"]
    assert "C007,C008" in menu["target_url"]
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_scene_jump.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

```python
# pipeline/scene_jump.py
from utils.schemas import SceneAction


class SceneJump:
    """菜单跳转：场景码 → 优先级 → 标签 → 结构化 Action。业务层不生成 URL。
    判定源是用户 Query（调整 7），不是 LLM answer_text；compare 携带全部 customer_ids（调整 8）。"""

    SCENE_REGISTRY = {
        "customer_insight.basic_info": "GS014",
        "customer_insight.deposit": "GS014",
        "customer_insight.loan": "GS014",
        "customer_insight.credit": "GS014",
        "customer_insight.risk": "GS014",
        "customer_insight.cooperation": "GS014",
        "customer_insight.compare": "GS015",
    }
    TAB_MAP = {
        "customer_insight.basic_info": "overview",
        "customer_insight.deposit": "deposit",
        "customer_insight.loan": "loan",
        "customer_insight.credit": "credit",
        "customer_insight.risk": "risk",
        "customer_insight.cooperation": "cooperation",
        "customer_insight.compare": "compare",
    }
    COOP_ITEMS = ("票据贴现", "代发工资", "流动资金贷款", "企业网银", "现金管理")

    def build_action(self, intent_code, intent_codes, customer_ids, query) -> SceneAction:
        if intent_code == "customer_insight.compare" or "customer_insight.compare" in (intent_codes or []):
            # compare：多客户（调整 8），params 用 customer_ids 列表
            return SceneAction(
                scene_code=self.SCENE_REGISTRY["customer_insight.compare"],
                params={"customer_ids": list(customer_ids), "tab": "compare", "source_page": "chat"},
            )
        tab = self.TAB_MAP.get(intent_code, "overview")
        if "customer_insight.cooperation" in (intent_codes or [intent_code]):
            if any(item in query for item in self.COOP_ITEMS):
                tab = "cooperation_item"
        cid = (customer_ids or ["C000"])[0]
        return SceneAction(
            scene_code=self.SCENE_REGISTRY.get(intent_code, "GS014"),
            params={"customer_id": cid, "tab": tab, "source_page": "chat"},
        )

    def build_actions(self, intent_codes, customer_ids, query) -> list[SceneAction]:
        primary = (intent_codes or ["customer_insight.deposit"])[0]
        return [self.build_action(primary, intent_codes, customer_ids, query)]


class LegacyActionMenuAdapter:
    """把 SceneAction 转为旧 action_menu 字段（仅供当前 Streamlit；未来直接删）。
    URL 只在本 Adapter 内生成；compare 转 customer_compare，普通转 customer_detail。"""

    @staticmethod
    def to_action_menu(action: SceneAction) -> dict:
        if "customer_ids" in action.params:
            ids = ",".join(action.params["customer_ids"])
            return {
                "enable_jump": True,
                "menu_title": "前往客户对比页",
                "target_url": f"system://customer_compare?id={ids}&tab=compare",
            }
        return {
            "enable_jump": True,
            "menu_title": "前往客户洞察详情页",
            "target_url": (f"system://customer_detail?id={action.params.get('customer_id')}"
                           f"&tab={action.params.get('tab')}"),
        }
```

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_scene_jump.py -v`
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add pipeline/scene_jump.py tests/test_scene_jump.py
git commit -m "feat: SceneJump structured actions + LegacyActionMenuAdapter

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 15: orchestrator 接线 actions + summarizer 去 ACTION_MENU + 测试更新

**Files:**
- Modify: `pipeline/orchestrator.py`（`_post_process` 填充 actions + action_menu）
- Modify: `prompts/summarizer.md`、`prompts/summarizer_multi.md`（删除 Action Menu 段）
- Modify: `pipeline/customer_insight.py`（去掉 ACTION_MENU 解析，action_menu 置空）
- Modify: `tests/test_customer_insight.py`（action_menu 断言改为 SceneJump 来源）
- Test: 上述测试

**Interfaces:**
- Consumes: `SceneJump` / `LegacyActionMenuAdapter`（Task 14）
- Produces: `PipelineResponse.actions` 由 `_post_process` 填充；`action_menu` 由 Adapter 转换；CustomerInsight 不再产 URL

- [ ] **Step 1: 先改测试**

`tests/test_customer_insight.py`：
- `test_execute_deposit`：删除 `assert "customer_detail" in str(result.action_menu)`，改为 `assert result.action_menu == {}`（LLM 不再产菜单）。
- `test_execute_multi_covers_all_intents`：fake LLM 输出去掉 `ACTION_MENU:` 行，断言改为 `assert result.action_menu == {}`。

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_customer_insight.py -v`
Expected: FAIL（当前 LLM 仍产菜单、断言不符）

- [ ] **Step 3: 实现**

- `prompts/summarizer.md`：删除「## Action Menu 格式」整段及其后的「## Output」中 `+ 最后一行 ACTION_MENU JSON` 字样。
- `prompts/summarizer_multi.md`：同样删除 Action Menu 相关段落（如存在）。
- `pipeline/customer_insight.py`：`execute` / `execute_multi` 删除 `ACTION_MENU:` 解析逻辑，`action_menu` 一律 `{}`；`raw_api_payloads` 保留。
- orchestrator `_post_process`（调整 7：`query` = raw_query，由 `_complete_business_execution` 传入，**不用** `insight_result.answer_text`；compare 传全量 resolved `cids`）：

```python
def _post_process(self, intent_result, insight_result, resolution, state, query):
    slots, _ = resolution                    # _customer_resolution 返回 (slots, results)
    primary = intent_result.intent_code
    cids = [s.customer_id for s in slots if s.status == "RESOLVED" and s.customer_id]
    actions = self.scene_jump.build_actions(intent_result.intent_codes or [primary], cids, query)
    menu = LegacyActionMenuAdapter.to_action_menu(actions[0]) if actions else {}
    return actions, menu
```

`process()` 返回 `PipelineResponse(...)` 用 `actions` 与 `menu`（`action_menu=menu`）。`_complete_business_execution`（T6）在尾链中调用 `actions, menu = self._post_process(intent_result, insight_result, resolution, state, exec_ctx.raw_query)`。`Pipeline.__init__` 增加 `self.scene_jump = SceneJump()` 与 `self.mock_data_repo = MockDataRepository()`（T16 用，此处先接线）。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_customer_insight.py tests/test_scene_jump.py tests/test_orchestrator.py -v`
Expected: PASS

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest -v` → PASS

```bash
git add pipeline/orchestrator.py pipeline/customer_insight.py prompts/summarizer.md prompts/summarizer_multi.md tests/test_customer_insight.py
git commit -m "refactor: SceneJump owns menu actions, LLM no longer emits ACTION_MENU URL

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

### Task 16: MockDataRepository 二次校验（defense-in-depth）

**Files:**
- Create: `data/mock_data_repo.py`
- Modify: `pipeline/customer_insight.py`（数据经 repo 读取并校验）
- Test: `tests/test_mock_data_repo.py`（新建）+ 更新 `tests/test_customer_insight.py` 的 ctx

**Interfaces:**
- Consumes: `data.customer_registry.get_allowed_customer_ids`、`data.mock_data.MOCK_CUSTOMER_DATA`（T2，优先）/ `MOCK_DATA_MAP` / `COOP_ITEMS`（共享兜底）、`ExecutionContext.customer_ids / user_id`（T5 已加）
- Produces:
  - `MockDataRepository.get_data(customer_id, intent_code, user_id) -> dict | None`（越权返回 None；无显式配置回退共享模板）
  - `MockDataRepository.check_access(customer_id, user_id) -> bool`
  - CustomerInsight 结果门控（调整 11）：越权 → `InsightResult(success=False, error_code="ACCESS_DENIED")`；空数据 → `success=False, error_code="NO_DATA"`；正常 → `success=True, error_code=None`

- [ ] **Step 1: 写失败测试**

```python
# tests/test_mock_data_repo.py
from data.mock_data_repo import MockDataRepository

def test_access_allowed_returns_data():
    repo = MockDataRepository()
    data = repo.get_data("C001", "customer_insight.deposit", "U1001")
    assert isinstance(data, dict) and len(data) > 0

def test_access_denied_returns_none():
    repo = MockDataRepository()
    assert repo.get_data("C003", "customer_insight.deposit", "U1001") is None   # 中车越权

def test_bypass_resolver_still_blocked():
    repo = MockDataRepository()
    assert repo.check_access("C003", "U1001") is False
    assert repo.check_access("C001", "U1001") is True

def test_per_customer_data_differs():
    # 调整 5：珠海格力 C007 与武汉格力 C008 数据真正不同
    repo = MockDataRepository()
    zhuhai = repo.get_data("C007", "customer_insight.cooperation", "U1001")
    wuhan = repo.get_data("C008", "customer_insight.cooperation", "U1001")
    assert zhuhai != wuhan and len(zhuhai) > 0 and len(wuhan) > 0

def test_no_data_empty_dict():
    # 未配置的意图/客户回退共享模板；MOCK_DATA_MAP 也缺失时为空 dict（→ NO_DATA 门控）
    repo = MockDataRepository()
    assert repo.get_data("C001", "customer_insight.unknown", "U1001") == {}
```

- [ ] **Step 2: 运行确认失败**

Run: `python -m pytest tests/test_mock_data_repo.py -v`
Expected: FAIL

- [ ] **Step 3: 实现**

```python
# data/mock_data_repo.py
from data.customer_registry import get_allowed_customer_ids
from data.mock_data import MOCK_DATA_MAP, COOP_ITEMS, MOCK_CUSTOMER_DATA


class MockDataRepository:
    """按 customer_id + intent_code 读取业务数据（调整 5：MOCK_CUSTOMER_DATA 优先，
    主要演示客户少量差异；其余回退共享模板 MOCK_DATA_MAP / COOP_ITEMS），
    读取前二次校验 AccessScope（defense-in-depth）。"""

    def check_access(self, customer_id: str, user_id: str) -> bool:
        return customer_id in get_allowed_customer_ids(user_id)

    def get_data(self, customer_id: str, intent_code: str, user_id: str) -> dict | None:
        if not self.check_access(customer_id, user_id):
            return None
        per_customer = MOCK_CUSTOMER_DATA.get(customer_id, {})
        if intent_code in per_customer:
            return dict(per_customer[intent_code])
        if intent_code == "customer_insight.cooperation":
            return dict(COOP_ITEMS)
        if intent_code == "customer_insight.compare":
            return dict(MOCK_DATA_MAP.get("customer_insight.deposit", {}))
        return dict(MOCK_DATA_MAP.get(intent_code, {}))
```

`CustomerInsight` 改造（调整 11：success/error_code 门控）：
- `__init__` 增加 `self.repo = MockDataRepository()`（测试可注入）。
- 新增 `_get_customer_id(ctx) -> str`：

```python
def _get_customer_id(self, ctx) -> str:
    """优先取已解析的 customer_ids（T8/T10 填充）；否则按 target_customers[0] 走注册表兜底。"""
    if getattr(ctx, "customer_ids", None):
        return ctx.customer_ids[0]
    name = ctx.target_customers[0] if ctx.target_customers else ""
    return CUSTOMER_TO_ID.get(name, "C000")
```

- `execute / execute_multi / _get_mock / _cooperation_mock` 改为经 `self.repo.get_data(self._get_customer_id(ctx), intent_code, ctx.user_id)` 取数；`_cooperation_mock` 在取到的 `COOP_ITEMS`（或 `MOCK_CUSTOMER_DATA[cid]["customer_insight.cooperation"]`）之上保留既有两级（概览/下钻）逻辑。
- 结果门控（返回 InsightResult 时统一带上 success/error_code）：
  - `repo.get_data(...) is None`（越权）→ `InsightResult(answer_text="无权限访问该客户数据", action_menu={}, raw_api_payloads={}, success=False, error_code="ACCESS_DENIED")`，不生成业务内容。
  - `get_data(...) == {}`（该客户/意图无数据）→ `InsightResult(answer_text="暂未查询到该客户的相关数据", ..., success=False, error_code="NO_DATA")`。
  - 其余正常 → `success=True, error_code=None`。
  - 该 success/error_code 即 T13 `_persist` 的 LT 写入门控输入（仅 `success=True` 才 touch）。
- 兼容：既有 `tests/test_customer_insight.py` 的 ctx 无 `customer_ids` 时走 target_customers 兜底（华为→C001，U1001 有权），这些测试不需改 ctx。

- [ ] **Step 4: 运行确认通过**

Run: `python -m pytest tests/test_mock_data_repo.py tests/test_customer_insight.py -v`
Expected: PASS

- [ ] **Step 5: 全量回归 + 提交**

Run: `python -m pytest -v` → PASS

```bash
git add data/mock_data_repo.py pipeline/customer_insight.py utils/schemas.py tests/test_mock_data_repo.py tests/test_customer_insight.py
git commit -m "feat: MockDataRepository access re-check (defense-in-depth) keyed by customer_id

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## P6 — 演示脚本 + 新场景回归

### Task 17: 演示脚本 + 全量回归

**Files:**
- Create: `演示脚本.md`（根目录）
- Modify: `scenarios.py`（如 P3/P4 后需微调的点选/LT 场景文案）
- Test: 全量回归

**Interfaces:**
- Consumes: 全部已交付能力
- Produces: 汇报演示文档（岗位智能体 / 客户洞察 / 菜单跳转 三图对应）

- [ ] **Step 1: 写演示脚本**

按规格 §11 大纲撰写 `演示脚本.md`，包含：
1. **岗位智能体**：LT 画像展示 → 「格力，合作金额」→ 点选（LT 弱排序珠海在前）→ 确认 → 洞察回答 → LT 计数（customer 一次）。
2. **客户洞察**：S1/S3 历史回溯、S9 客户切换、S5 引导、顺序消歧双槽位示例。
3. **菜单跳转**：`scene_code + params` 链路 + LegacyAdapter 转换展示。
4. **权限隔离**：U1001 查中车 → 无权限；切 U1002 可查中车、查华为被拒；展示 Repository 二次校验。
每步标注：操作、预期输出、对照流程图节点。

- [ ] **Step 2: 全量回归**

Run: `python -m pytest -v`
Expected: PASS（全部）

- [ ] **Step 3: 手动冒烟（可选）**

Run: `streamlit run app.py`
验证：S14 点选 → A → 珠海格力；S15 权限拒绝；长期记忆 tab 计数变化；菜单跳转 tab 显示 GS014+params。

- [ ] **Step 4: 提交**

```bash
git add 演示脚本.md scenarios.py
git commit -m "docs: demo scenario script for leadership presentation

Co-Authored-By: Claude <noreply@anthropic.com>"
```

---

## Self-Review 结论

**1. Spec coverage**：v0.2 每节 → 任务映射：
- §2 原则 1-14 → Global Constraints + 对应任务（3/4→T7、4/5/顺序消歧→T9/T10、6→T8、7/defense-in-depth→T8/T16、8→T3/T4、9/计数→T12/T13、10→T14/T15、12→T5、13→T6）。
- §3 registry/权限/mock 归一 → T1/T2。
- §5 Schema（Enum/结构体）→ T5。
- §6 时序（pending 门/顺序消歧/恢复执行）→ T10。
- §7 边界表 → T8/T10/T13/T16。
- §8 交互 → T11。
- §9 分阶段 P0–P6 → T1-T17。
- §10 测试清单 → 各任务 Test 文件。
- §11 演示脚本 → T17。
- §12 修订记录 → 无需任务。

**2. Placeholder scan**：无 TBD/TODO；所有实现步骤含真实代码。

**3. Type consistency**（含 11 点调整后的签名核对）：
- `process(session_id, raw_query, user_id="U1001", selection=None)` 全计划一致。
- `extract_customer_mentions(text) -> list[dict]`（T1 定义，T7 `resolve_query_text` 消费，产出 `{"mention", "candidate_ids"}`）。
- `CustomerResolver.resolve_query_text(text, user_id) -> list[ResolutionResult]` / `resolve(names, user_id)`（T7 定义，T8/T10 消费）；`ResolutionResult.{mention, customer_id, status, candidates}` 顺序消歧一致。
- `CustomerSelector.{open_selection, parse_selection_answer, rank_candidates, build_pending}`（T9 定义，T10/T13 消费）；`build_pending(..., resolved_slots=None)` 携带 `resolved_slots`（T9）。
- `LongTermMemory.{get_profile, touch, rank_candidates, seed_default}`（T12 定义，T13 消费）；`touch` 维护 `customer_name`/`last_used_at`（T12）。
- `SceneJump.build_action(intent_code, intent_codes, customer_ids: list[str], query)` / `build_actions(intent_codes, customer_ids, query)`（T14 定义，T15 消费）；compare → `params["customer_ids"]`，普通 → `params["customer_id"]`；`query` 恒为 raw_query（非 `answer_text`）。
- `LegacyActionMenuAdapter.to_action_menu(scene_action)`（T14 定义，T15 消费）：compare → `customer_compare?id=C007,C008`，普通 → `customer_detail?id=..&tab=..`。
- `MockDataRepository.{get_data(customer_id, intent_code, user_id), check_access}`（T16 定义，CustomerInsight 消费）：`MOCK_CUSTOMER_DATA[cid][intent_code]` 优先，回退 `MOCK_DATA_MAP`/`COOP_ITEMS`；越权返回 `None`。
- `PipelineResponse.interaction_state` 从 T5 起使用，T8/T10 等赋值枚举值；`recommended_questions` 正式字段 + `@property recommend_questions` 兼容（T5），T11/T15 用 `recommend_questions` 处均可换 `recommended_questions`。
- `InsightResult.success: bool = True` / `error_code: str | None = None`（T5 定义，T13 `_persist` 写入门控、T16 结果门控赋值，T6 `_complete_business_execution` 状态推导消费）。
- `_complete_business_execution(user_id, session_id, raw_query, rewrite_result, intent_result, resolution, state, exec_ctx=None) -> PipelineResponse`（T6 定义，普通查询与 T10 `_resume_from_selection` 共用）；尾链 `_execute → _persist → _post_process → _build_response`。
- `_post_process(intent_result, insight_result, resolution, state, query) -> (list[SceneAction], dict)`（T6 定义 query=raw_query，T15 填充 SceneJump；T6 调用处传 `raw_query`，签名一致）。
- `ExecutionContext.user_id` 与 `customer_ids` 均在 T5 定义；T8 `_execute`、T10 `_resume_from_selection`、T16 `_get_customer_id` 消费。
- `_customer_resolution(raw_query, user_id) -> tuple[list[CustomerSlot], list[ResolutionResult]]`（T7 定义，T8/T10 消费，T10/T15 `_post_process` 用 `slots, _ = resolution` 解包）。
- `_is_grounded(state, slots, user_id) -> bool` 替换原 `_customer_grounded`（T8 定义）：AMBIGUOUS 不放行（调整 6）、已知客户补充校验、supplement 兜底用真实 `user_id`（调整 4）；`TestCustomerGroundingGate` 直接调用 `_customer_grounded` 的用例在 T8 删除。
- `PendingSelection.resolved_slots: list[dict]`（T5 定义，T9 `build_pending` 填充，T10 `_open_selection` 快照 + `_resume_from_selection` 合并应用）。
- S9 客户切换目标统一为**比亚迪**（U1001 可访问），`test_orchestrator` / `test_scenarios` / `scenarios.py` / `test_scenarios_config` 四处一致。
