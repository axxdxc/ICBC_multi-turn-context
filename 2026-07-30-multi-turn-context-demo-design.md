# 多轮上下文 Demo 设计文档

> 基于《岗位智能体多轮上下文技术方案文档 V2.0》，搭建最小可行 demo，
> 验证**问题重构 + 全局状态 + 记忆模块**机制在多轮对话场景中的可行性。

## 1. 总体架构

```
┌──────────────────────────────────────────────────────────────────┐
│                        Streamlit Chat UI                         │
│  左侧: 对话窗口 | 右侧: 调试面板 (全局状态 / 记忆模块 / 中间结果)     │
└──────────────────────────────────────────────────────────────────┘
                              │
                              ▼
┌──────────────────────────────────────────────────────────────────┐
│                         Pipeline (编排器)                         │
│                                                                  │
│  ① 读取 GlobalState ──► ② Rewriter(问题重构)                     │
│        │                    │                                    │
│        │                    ▼                                    │
│        │              写入 need_history_response                 │
│        │              + referenced_turn_id 至 GlobalState         │
│        │                    │                                    │
│        │                    ▼                                    │
│        │              ③ IntentRecognizer                         │
│        │                 ├── 明确 ──► ⑧ ContextBridge            │
│        │                 │                                        │
│        │                 ├── 闲聊 ──► 固定兜底 + 写回             │
│        │                 │   "很抱歉无法回答您，请您询问和         │
│        │                 │    业务相关的问题。"                   │
│        │                 │                                        │
│        │                 └── 不明确 ──► ④ GuideAgent             │
│        │                                  │                       │
│        │                   ┌──────────────┴──────────────┐       │
│        │                   │ 引导轮数 <= 2?               │       │
│        │                   ├── 是 ──► ⑤ MemoryStore.save │       │
│        │                   │          ⑥ GlobalState.update│      │
│        │                   │          ⑦ 返回澄清问题       │       │
│        │                   └── 否 ──► 兜底回复             │       │
│        │                                                  │       │
│        │                                        ┌─────────┘       │
│        │                                        ▼                 │
│        │                 ⑧ ContextBridge                          │
│        │                    读 need_history_response               │
│        │                    true → 拉 MemoryStore.get(            │
│        │                            session_id, referenced_turn_id)│
│        │                    组装 ExecutionContext                  │
│        │                    重置拉取标志                          │
│        │                                        │                 │
│        │                                        ▼                 │
│        │                 ⑨ CustomerInsight                        │
│        │                    意图→mock数据 → LLM总结               │
│        │                    history_text 有值→拼接提示词           │
│        │                                        │                 │
│        │                                        ▼                 │
│        │                 ⑩ 写回 MemoryStore + GlobalState         │
│        │                                        │                 │
│        │                                        ▼                 │
│        │                 ⑪ 返回前端                               │
└──────────────────────────────────────────────────────────────────┘

                    ┌──────────────┐  ┌──────────────┐
                    │ GlobalState  │  │ MemoryStore  │
                    │ (SQLite)     │  │ (SQLite)     │
                    └──────────────┘  └──────────────┘
```

### 1.1 设计原则

- **模块化管道 + 手动编排**：每模块独立类，Pipeline 按序调用
- `GuideAgent.guide()` 为纯函数，存储更新由 Pipeline 编排
- Rewriter 通过 LLM 自主判定 `need_history_response` + `referenced_turn_id`
- 各模块通过 `@dataclass` 传递数据，接口清晰

---

## 2. 意图编码体系

| 意图编码 | 含义 | 数据维度 |
|----------|------|---------|
| `customer_insight.basic_info` | 客户基本信息 | 企业概况、法人、注册资本 |
| `customer_insight.deposit` | 存款情况 | 日均存款、存款结构 |
| `customer_insight.loan` | 贷款情况 | 贷款余额、期限结构 |
| `customer_insight.credit` | 授信额度 | 授信金额、可用额度 |
| `customer_insight.risk` | 风险预警 | 风险等级、预警信号 |
| `customer_insight.cooperation` | 合作产品 | 已合作产品、合作历史 |
| `customer_insight.compare` | 多客户对比 | 两方或多方对比 |
| `chat` | 闲聊/非业务 | — |
| `unclear` | 意图不明 | — |

判定逻辑：
- `chat` → 直接返回固定兜底语
- `unclear` 或 `confidence < 0.6` → 触发 GuideAgent（若引导信息已足够则提前放行，见 §2.2）
- 其他 → ContextBridge → CustomerInsight

### 2.1 多意图识别（规则层确定性兜底）

一次提问可能包含多个业务维度（"华为的存款、贷款、授信和风险"）。LLM 单意图识别
只输出一个 `intent_code`，会**吞掉后面的维度**，导致回答只覆盖第一个意图。

设计：`IntentResult` 增加 `intent_codes: list[str]`（按提及顺序），由**确定性规则层**补齐：

1. `detect_multi_intents(text)`：扫描 `BUSINESS_KEYWORDS`（意图→具体维度词），按
   首次出现位置排序、去重，返回命中的全部业务意图编码。
2. `recognize()` 同时扫**用户原话 `raw_query`** 与**重构问句 `rewritten_query`**，
   用 `_merge_intent_codes` 合并去重。原因：Rewriter 是 LLM，重构时可能丢掉某个维度词，
   原话是最忠实的信息源，可兜底补回。
3. 仅当命中 **≥2 个**业务意图才覆盖 LLM 结果（`intent_code` 取第一个，`confidence` 抬到 ≥0.8）；
   单意图仍以 LLM 为准，保留 compare 等规则层读不出的语义。
4. 覆盖结果 → `ExecutionContext.intent_codes` → Orchestrator 按 `len(intent_codes) >= 2`
   路由到 `CustomerInsight.execute_multi()`（合成回答，见 §3.5）。

> 规则层泛词过滤：`cooperation` 只命中"具体"合作词（合作金额/合作产品/代发工资…），
> 泛词"合作"不算命中——用户没说清合作哪项时仍需引导。

### 2.2 引导信息足够时提前放行（resolve_sufficient）

引导场景下，LLM 可能保守地返回 `unclear`，但 `guide_state.supplements` + 本轮重构已凑齐
"客户名 + 业务维度"。此时 `resolve_sufficient()` 用规则层直接解析为具体意图，
跳过引导直接执行，避免明明信息够了还反复追问。维度不具体（仅泛词"合作"）则继续引导，
由 `has_specific_business_dimension()` 判定。

---

## 3. Prompt 模板

### 3.1 Rewriter

复用[问题重构提示词（新）.md]()模板，扩展输出字段：

```json
{
  "restructured_query": "查询华为的贷款情况",
  "company_names": ["华为技术有限公司"],
  "org_names": ["上海分行"],
  "need_history_response": false,
  "referenced_turn_id": null
}
```

- `need_history_response` + `referenced_turn_id` 由 LLM 自主判定
- `org_names`（新增）：分行/支行/网点/营业部等**机构名**，与 `company_names`（企业名）分开填，
  同样受反幻觉约束——只采信出现在用户原话里的机构名，防止 LLM 凭空补造

### 3.2 IntentRecognizer

```
Role: 工行对公金融对话意图识别器
Input: 重构后问题 + 用户原话
Output: {"intent_code": "customer_insight.deposit", "confidence": 0.9}
9 类意图详见编码表

LLM 输出单意图；多意图由规则层 detect_multi_intents 兜底补齐（§2.1）
```

### 3.3 GuideAgent

```
Role: 工行对公金融对话引导提问器
Input: rewritten_query + guide_round + history + supplements + org_names
Output: 澄清问题纯文本
规则: 第1轮问缺失的客户名/业务维度；第2轮给出具体选项；
      第3轮给出最可能的客户猜测让用户确认（上限 MAX_GUIDE_ROUNDS=3）
```

**代指铁律**（prompt 强制约束）：上下文未明确具体客户时，禁止用"该客户/这个客户/这家公司"
等把客户当作既定对象的代称，应问"哪位客户/请提供客户名称"；业务维度未明确时同理。

**运行时兜底**（`guide_agent.py`）：LLM 返回的澄清问题经 `utils/referent_check.py`
检测，若仍出现未落地的代指（如"该分行"但上下文无机构名），用 `SAFE_GUIDE_FALLBACK`
安全问句替换，不让逃逸输出出门。

### 3.4 CustomerInsight Summarizer

```
Role: 工行对公客户经理
Input: intent_code + target_customers + mock_data + history_text(可选)
Output: 结构化自然语言回答 + action_menu
```

### 3.5 CustomerInsight Summarizer（多意图版）

多意图合成回答使用独立模板 `prompts/summarizer_multi.md`，由 `execute_multi()` 调用：

```
Role: 工行对公客户经理
Input: target_customers + 各维度 mock 数据区块(### 标签分隔) + history_text
Output: 覆盖全部维度的分节回答 + action_menu(primary_tab 取第一个维度)

规则: 必须逐节覆盖每个维度，不得遗漏；不设意图数量上限
```

**不设上限的原因**：`execute_multi` 曾设 `MAX_MULTI_INTENTS = 3` 静默截断维度，
正是"华为的存款、贷款、授信和风险"只回 3 块 bug 的来源。业务意图最多 6 个、
token 可控，宁可回答长一点也绝不静默丢弃维度。

---

## 4. GlobalState Schema

SQLite 单表：`global_state(session_id TEXT PRIMARY KEY, state_json TEXT)`

```python
{
    "session_id": "sess_20260729_0001",
    "created_at": "2026-07-29T14:00:00",
    "current_turn_id": 3,
    "user_id": "U1001",
    "region_code": "021",
    "branch_id": "B001",

    "anchor_customer": {
        "customer_name": "华为技术有限公司",
        "customer_id": "C001",
        "confirmed_at_turn": 2
    },

    "need_history_response": False,
    "referenced_turn_id": None,

    "last_turn": {
        "turn_id": 2,
        "raw_query": "贷款呢？",
        "rewritten_query": "查询华为的贷款情况",
        "intent": "customer_insight.loan",
        "customers": [{"customer_name": "华为技术有限公司", "customer_id": "C001"}],
        "topic": "贷款"
    },

    "recent_turns": [
        # 滑动窗口，最多 5 轮
    ],

    "guide_state": {
        "status": "IDLE",          # IDLE | GUIDING | EXHAUSTED
        "round": 0,
        "history": [],             # [{round, agent_question, user_supplement}]
        "supplements": [],         # 用户补充关键词
        "org_names": []            # 已落地机构名（分行/支行/网点），供代指兜底绑定
    },

    "answered_intents": []
}
```

### 4.1 guide_state 字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `status` | enum | `IDLE`=空闲；`GUIDING`=引导中，下轮 Rewriter 识别为引导回复；`EXHAUSTED`=超限 |
| `round` | int | 0→1→2→3→EXHAUSTED；每轮引导 `round++`，达到 `MAX_GUIDE_ROUNDS`(3) 触发兜底 |
| `history` | list | 引导对话记录 `[{round, agent_question, user_supplement}]`，GuideAgent 避免重复提问 |
| `supplements` | list | 从用户回答中提炼的关键词，二轮引导时缩小范围用 |
| `org_names` | list | 已落地的机构名。只采信"出现在用户原话里"的机构名（与客户落地闸门同款反幻觉思路），用于代指逃逸检测时把"该分行"绑定到已明确的机构 |

### 4.2 会话生命周期

- 会话 ID 由 `utils/session_id.new_session_id()` 生成（`sess_` + UUID4 hex），
  全局唯一，杜绝"新建会话误复用旧会话"。
- **惰性清理**：`Pipeline.process()` 入口调用 `cleanup_expired_sessions()`，删除
  `created_at` 超过 `SESSION_TTL_HOURS`(24h) 的会话，并联动清理 `memory_store`
  中残留的孤儿记录（`GlobalState.cleanup` + `MemoryStore.cleanup_orphans`）。

---

## 5. MemoryStore Schema

SQLite 单表：`memory_store(session_id TEXT, turn_id INT, state_json TEXT, PRIMARY KEY(session_id, turn_id))`

```python
{
    "session_id": "sess_20260729_0001",
    "turn_id": 1,
    "timestamp": "2026-07-29T14:02:00",
    "query_info": {
        "raw_query": "贷款呢？",
        "rewritten_query": "查询华为的贷款情况",
        "intent_code": "customer_insight.loan"
    },
    "response_content": {
        "model_response_text": "华为技术有限公司当前贷款余额15亿...",
        "action_menu": {
            "enable_jump": True,
            "menu_title": "前往客户洞察详情页",
            "target_url": "system://customer_detail?id=C001&tab=loan"
        }
    },
    "raw_api_payloads": {
        "loan_api": {"balance": 1500000000, "short_term": 500000000}
    },
    "metadata": {
        "model_version": "deepseek-v4-pro",
        "execution_time_ms": 840,
        "token_count": 320
    }
}
```

- `raw_api_payloads`：mock 数据存档，调试面板展示，方便对照 "mock数据 → LLM总结"
- 引导提问轮次：`response_content.model_response_text` 存引导问题文本，`intent_code` 为 `unclear`

---

## 6. 模块接口摘要

| 模块 | 核心方法 | 输入 | 输出 | 调用 LLM |
|------|---------|------|------|---------|
| Rewriter | `rewrite()` | raw_query + GlobalState | RewriteResult(restructured + company_names + **org_names** + need_history + referenced_turn) | ✅ |
| IntentRecognizer | `recognize(rewritten_query, raw_query=None)` | 重构问句 + **用户原话** | IntentResult(intent_code + confidence + **intent_codes**) | ✅(规则层兜底多意图) |
| IntentRecognizer | `resolve_sufficient()` / `has_specific_business_dimension()` | 重构问句 + supplements + company_names | IntentResult \| None / bool（引导信息足够时提前放行） | ❌ |
| GuideAgent | `guide(rewritten_query, guide_state, org_names=None)` | 重构问句 + 引导状态 + **机构名** | 澄清问题文本(纯函数, 代指兜底) | ✅ |
| ContextBridge | `build_context()` | RewriteResult + GlobalState + IntentResult | ExecutionContext(含 **intent_codes**) | ❌ |
| CustomerInsight | `execute()` | ExecutionContext | InsightResult(answer + menu + raw_api) | ✅ |
| CustomerInsight | `execute_multi()` | ExecutionContext(intent_codes≥2) | InsightResult(覆盖全部维度的合成回答) | ✅ |
| Pipeline | `process()` | session_id + raw_query | PipelineResponse | ❌(编排) |

GuideAgent 调用后的存储更新由 Pipeline._handle_guidance() 负责：MemoryStore.save → GlobalState.update → 返回澄清问题。

### 6.1 编排关键分支（Pipeline.process）

```
LLM 识别
 ├─ chat ────────────────────────► 固定兜底语 + 写回
 ├─ unclear / confidence<0.6 ────► resolve_sufficient 信息足够? 
 │        ├─ 是 ─► 用规则层意图继续执行
 │        └─ 否 ─► _handle_guidance（引导/超限兜底）
 ├─ 业务意图但维度泛化(仅"合作") ─► _handle_guidance
 └─ 业务意图 ────────────────────► 客户落地闸门 _customer_grounded?
          ├─ 否(未点名/未锚定/幻觉名) ─► _handle_guidance 补客户
          └─ 是 ─► ContextBridge → len(intent_codes)>=2 ? execute_multi : execute
```

---

## 7. 场景覆盖

| 场景 | Rewriter 核心能力 | need_history | 引导状态机 |
|------|-----------------|-------------|-----------|
| S1 省略主语 | 省略同构补全 | ❌ | — |
| S2 省略意图 | 意图继承补全 | ❌ | — |
| S3 代词指代 | 指代就近消解 | ✅ | — |
| S4 条件追加/修正 | 修正优先 + 条件识别 | ✅/❌ | — |
| S5 引导循环 | 引导回复识别 | — | ✅ IDLE→GUIDING→IDLE |
| S8 意图切换 | 话题切换检测 | ❌ | — |
| S9 客户切换 | 实体替换 + 意图继承 | ❌ | — |
| S11 引导中断 | 引导中检测新意图 | — | ✅ GUIDING→IDLE(强制) |
| S12 中断回溯 | 跨轮回溯匹配 | ✅ | — |
| S13 多意图合成 | 多维度词保留 + 原话兜底 | ❌ | — |
| S14 客户未落地闸门 | 禁止"该客户"代指回答 | ❌ | ✅ 引导补客户 |
| S15 机构主体 | 分行/支行/网点提取(org_names) | ❌ | — |
| S16 简称归一化 | 建行↔建设银行 等别名映射 | ❌ | — |

---

## 8. 项目目录结构

```
multi-turn-demo/
├── app.py                        # Streamlit 入口
├── config.py                     # LLM 配置 + SESSION_TTL_HOURS + MAX_GUIDE_ROUNDS
├── requirements.txt
│
├── pipeline/                     # 核心管线
│   ├── __init__.py
│   ├── orchestrator.py           # Pipeline 主编排(引导/闸门/多意图路由)
│   ├── rewriter.py
│   ├── intent_recognizer.py      # 规则层多意图识别 + resolve_sufficient
│   ├── guide_agent.py            # 代指运行时兜底(SAFE_GUIDE_FALLBACK)
│   ├── context_bridge.py
│   └── customer_insight.py       # execute() + execute_multi()
│
├── storage/                      # 持久化
│   ├── __init__.py
│   ├── global_state.py           # cleanup() 过期会话清理
│   └── memory_store.py           # cleanup_orphans()
│
├── prompts/                      # Prompt .md 文件
│   ├── rewriter.md               # 含 org_names 输出字段
│   ├── intent_recognizer.md
│   ├── guide_agent.md            # 含代指铁律 + max_rounds
│   ├── summarizer.md
│   └── summarizer_multi.md       # 多意图合成回答
│
├── utils/
│   ├── __init__.py
│   ├── llm_client.py             # LLM 统一封装
│   ├── schemas.py                # dataclass(含 intent_codes / org_names)
│   ├── referent_check.py         # 代指逃逸检测(纯函数)
│   └── session_id.py             # UUID4 唯一会话 ID
│
├── data/
│   └── mock_data.py              # 各意图 mock 数据 + 客户别名表
│
└── tests/
    ├── assert_helpers.py         # 客户名归一化断言
    ├── test_scenarios.py         # 场景集成测试
    └── ...                       # 各模块单元测试
```

---

## 8.1 代指逃逸检测（utils/referent_check.py）

**问题背景**：输出文本把"客户/机构/业务项"当作既定对象（"该客户""该分行""那笔贷款"），
但当前上下文没有可绑定的具体实体——这就是"没弄清客户是谁就以'客户'代指"的 bug 来源。

**设计**：纯函数 `has_referent_escape(text, context)`，不依赖 LLM。

- `REFERENT_PATTERNS`：按实体类别（customer / org / business）定义定指/近指代称模式
  （"该客户""这个分行""那笔贷款"…）。刻意排除"他/他们"等高误报词。
- 每类各自独立的落地判定：
  - **customer**：已锚定客户 / 上下文有公司名 / supplements 非空 / 文本自身点到已知客户
  - **org**：仅上下文明确给出机构名（`org_names`）才算——"该分行"不能自证
  - **business**：文本或 supplements 命中 `BUSINESS_GROUNDING_WORDS`（存款/贷款/授信/金额…）
- 引号包裹的内容不参与匹配（模型常引述用户原话，不算逃逸）。
- 命中未落地代指 → 返回 `[{category, token}]`；空列表表示通过。

**两处使用**：
1. `GuideAgent.guide()` 运行时兜底：LLM 生成的澄清问题含未落地代指时，用
   `SAFE_GUIDE_FALLBACK` 安全问句替换（防逃逸输出出门）。
2. 审查/测试脚本复用，见 [utils/referent_check.py](utils/referent_check.py)。

> 已知缺口（未修）：customer 落地判定里 `bool(supplements)` 会把非客户的补充词
> （如 `["合作"]`）也当作客户已落地，存在误放行风险；因会误伤非 mock 客户场景，暂保留。

## 8.2 客户落地闸门（_customer_grounded）

业务回答必须锚定到具体客户，否则回到引导补客户。四类信号满足其一即视为落地：

1. 上一轮已锚定（`anchor_customer` 非空）
2. 本轮在用户原话中点到了公司名
3. 本轮重构出的公司名出现在用户原话里（含简称归一化：`建行`↔`建设银行` 同一客户 ID）
4. 引导期间已收集到 `supplements`

**刻意不以"本轮 company_names 非空"作为充分条件**——那会被 Rewriter 的幻觉客户名骗过
（如用户只说"查一下存款的情况"，Rewriter 却补出"华为技术有限公司"）。
`company_names` 中的名字必须**出现在用户原话里**才可信；否则引导，禁止执行
"该客户"式代指回答或采信幻觉客户名。

## 8.3 简称归一化

场景文档多处使用简称（"换建行看看""工行""农行"），而 mock 数据以全称建表。
`data/mock_data.CUSTOMER_TO_ID` 为同一客户维护全称+简称别名，统一解析到同一 ID：

```
工行/工商银行/中国工商银行 → C003
建行/建设银行/中国建设银行 → C004
农行/农业银行/中国农业银行 → C006
华为/华为技术有限公司     → C001
```

测试侧 `tests/assert_helpers.py` 提供 `customer_ids(name)` + `assert_company_in()`，
断言时先做字面/子串匹配，再做 ID 归一化匹配，避免"建行 vs 建设银行"的断言抖动。

---

## 9. 技术栈

- **语言**：Python 3.11+
- **编排**：手动 Pipeline（非 LangGraph），模块化可独立测试
- **UI**：Streamlit（聊天窗口 + 右侧调试面板）
- **存储**：SQLite（GlobalState + MemoryStore，含 24h 惰性清理）
- **LLM**：OpenAI 兼容 API（用户自备 key）
- **数据**：CustomerInsight 各意图对应 mock 静态数据

---

## 10. 修订记录

| 日期 | 变更 |
|------|------|
| 2026-07-30 | 初版：问题重构 + 全局状态 + 记忆模块三机制 |
| 2026-08-04 | 会话 ID 唯一化（UUID4）；24h TTL 惰性清理；引导上限 2→3 轮 |
| 2026-08-05 | 代指逃逸检测 `referent_check.py` + GuideAgent 运行时兜底 + 客户落地闸门；Rewriter 增加 `org_names` 机构名区分 |
| 2026-08-06 | 规则层多意图识别（§2.1）+ `execute_multi` 合成回答（§3.5）；移除 3 意图截断上限 |
| 2026-08-11 | 识别层合并用户原话兜底（防 rewriter 丢维度）；简称归一化（§8.3） |

（实现细节与实现计划文档同步，见 `2026-07-30-implementation-plan.md`。）
