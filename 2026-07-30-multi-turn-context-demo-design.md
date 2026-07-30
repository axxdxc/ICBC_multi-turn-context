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
- `unclear` 或 `confidence < 0.6` → 触发 GuideAgent
- 其他 → ContextBridge → CustomerInsight

---

## 3. Prompt 模板

### 3.1 Rewriter

复用[问题重构提示词（新）.md]()模板，扩展输出字段：

```json
{
  "restructured_query": "查询华为的贷款情况",
  "company_names": ["华为技术有限公司"],
  "need_history_response": false,
  "referenced_turn_id": null
}
```

`need_history_response` + `referenced_turn_id` 由 LLM 自主判定。

### 3.2 IntentRecognizer

```
Role: 工行对公金融对话意图识别器
Input: 重构后问题
Output: {"intent_code": "customer_insight.deposit", "confidence": 0.9}
9 类意图详见编码表
```

### 3.3 GuideAgent

```
Role: 工行对公金融对话引导提问器
Input: rewritten_query + guide_round + history + supplements
Output: 澄清问题纯文本
规则: 第1轮引导提供客户名或业务维度，第2轮给出具体选项
```

### 3.4 CustomerInsight Summarizer

```
Role: 工行对公客户经理
Input: intent_code + target_customers + mock_data + history_text(可选)
Output: 结构化自然语言回答 + action_menu
```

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
        "supplements": []          # 用户补充关键词
    },

    "answered_intents": []
}
```

### 4.1 guide_state 字段说明

| 字段 | 类型 | 说明 |
|------|------|------|
| `status` | enum | `IDLE`=空闲；`GUIDING`=引导中，下轮 Rewriter 识别为引导回复；`EXHAUSTED`=超限 |
| `round` | int | 0→1→2→EXHAUSTED；每轮引导 `round++`，>2 触发兜底 |
| `history` | list | 引导对话记录 `[{round, agent_question, user_supplement}]`，GuideAgent 避免重复提问 |
| `supplements` | list | 从用户回答中提炼的关键词，二轮引导时缩小范围用 |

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
| Rewriter | `rewrite()` | raw_query + GlobalState | RewriteResult(含 need_history + referenced_turn) | ✅ |
| IntentRecognizer | `recognize()` | rewritten_query | IntentResult(intent_code + confidence) | ✅ |
| GuideAgent | `guide()` | rewritten_query + guide_state | 澄清问题文本(纯函数) | ✅ |
| ContextBridge | `build_context()` | RewriteResult + GlobalState + IntentResult | ExecutionContext | ❌ |
| CustomerInsight | `execute()` | ExecutionContext | InsightResult(answer + menu + raw_api) | ✅ |
| Pipeline | `process()` | session_id + raw_query | PipelineResponse | ❌(编排) |

GuideAgent 调用后的存储更新由 Pipeline._handle_guidance() 负责：MemoryStore.save → GlobalState.update → 返回澄清问题。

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

---

## 8. 项目目录结构

```
multi-turn-demo/
├── app.py                        # Streamlit 入口
├── config.py                     # LLM API key、model 等配置
├── requirements.txt
│
├── pipeline/                     # 核心管线
│   ├── __init__.py
│   ├── orchestrator.py           # Pipeline 主编排
│   ├── rewriter.py
│   ├── intent_recognizer.py
│   ├── guide_agent.py
│   ├── context_bridge.py
│   └── customer_insight.py
│
├── storage/                      # 持久化
│   ├── __init__.py
│   ├── global_state.py
│   └── memory_store.py
│
├── prompts/                      # Prompt .md 文件
│   ├── rewriter.md
│   ├── intent_recognizer.md
│   ├── guide_agent.md
│   └── summarizer.md
│
├── utils/
│   ├── __init__.py
│   ├── llm_client.py             # LLM 统一封装
│   └── schemas.py                # 所有 dataclass
│
├── data/
│   └── mock_data.py              # 各意图 mock 数据
│
└── tests/
    └── test_scenarios.py         # 9 个场景测试
```

---

## 9. 技术栈

- **语言**：Python 3.11+
- **编排**：手动 Pipeline（非 LangGraph），模块化可独立测试
- **UI**：Streamlit（聊天窗口 + 右侧调试面板）
- **存储**：SQLite（GlobalState + MemoryStore）
- **LLM**：OpenAI 兼容 API（用户自备 key）
- **数据**：CustomerInsight 各意图对应 mock 静态数据
