# 多轮上下文 Demo 实现计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

> **状态：✅ 已全部实现。** 初版按本计划 Task 1–16 完成并验证；上线后按「附录 A：上线后迭代记录」做了多轮增强（多意图识别、代指逃逸检测、客户落地闸门、会话生命周期管理等）。附录 A 是最新代码的唯一事实来源，与本计划正文冲突时以附录 A 为准。

**Goal:** 搭建多轮上下文 Demo，验证问题重构 + 全局状态 + 记忆模块在多轮对话场景中的可行性。

**Architecture:** 模块化管道手动编排——每模块独立类，Pipeline 按序调用。SQLite 持久化 GlobalState 和 MemoryStore。Streamlit 提供聊天界面 + 调试面板。LLM 通过 OpenAI 兼容 API 调用。

**Tech Stack:** Python 3.11+, Streamlit, SQLite3 (stdlib), openai SDK, pytest

---

## Global Constraints

- Python >= 3.11
- LLM API 为 OpenAI 兼容接口，api_key / base_url / model 集中配置于 `config.py`
- GuideAgent.guide() 为纯函数，存储更新由 Pipeline._handle_guidance() 负责
- Rewriter 通过 LLM 自主判定 `need_history_response` + `referenced_turn_id`，并区分 `company_names`（企业）与 `org_names`（分行/支行/网点）
- `chat` 意图直接返回固定文案："很抱歉无法回答您，请您询问和业务相关的问题。"
- 引导上限 `MAX_GUIDE_ROUNDS = 3` 轮（config.py 配置），超限返回兜底文案
- **多意图**：一次提问含多个业务维度时，规则层补齐 `intent_codes`，回答走 `execute_multi` 合成，不允许静默丢弃维度
- **代指铁律**：上下文未落地客户/机构时，禁止输出"该客户/该分行"等代指；GuideAgent 输出经 `referent_check` 运行时兜底
- **客户落地闸门**：业务回答必须锚定具体客户，`company_names` 只在出现在用户原话里时才可信（反 rewriter 幻觉）
- 会话 ID 全局唯一（UUID4）；`created_at` 超过 `SESSION_TTL_HOURS`(24h) 的会话被惰性清理（global_state + memory_store 联动）
- SQLite 用 stdlib `sqlite3`，不引入 ORM
- `global_state` 表: `(session_id TEXT PRIMARY KEY, state_json TEXT)`
- `memory_store` 表: `(session_id TEXT, turn_id INT, state_json TEXT, PRIMARY KEY(session_id, turn_id))`

---

### Task 1: 项目初始化与依赖

**Files:**
- Create: `requirements.txt`

**Interfaces:**
- Consumes: nothing
- Produces: `requirements.txt` 供后续所有 task 使用

- [ ] **Step 1: 创建 requirements.txt**

```txt
streamlit>=1.28.0
openai>=1.0.0
pytest>=7.0.0
python-dotenv>=1.0.0
```

- [ ] **Step 2: 创建空 __init__.py 文件**

Run:
```bash
mkdir -p pipeline storage utils data tests
touch pipeline/__init__.py storage/__init__.py utils/__init__.py
```

- [ ] **Step 3: 安装依赖**

Run: `pip install -r requirements.txt`

- [ ] **Step 4: 创建 .env 模板**

创建 `.env.example`:
```
OPENAI_API_KEY=your-api-key-here
OPENAI_BASE_URL=https://api.openai.com/v1
LLM_MODEL=gpt-4o
```

---

### Task 2: 配置模块

**Files:**
- Create: `config.py`

**Interfaces:**
- Consumes: nothing
- Produces: `config.LLM_CONFIG: dict`, `config.DB_PATH: str`

- [ ] **Step 1: 写 config.py**

```python
import os
from dotenv import load_dotenv

load_dotenv()

LLM_CONFIG = {
    "api_key": os.getenv("OPENAI_API_KEY", "sk-xxx"),
    "base_url": os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1"),
    "model": os.getenv("LLM_MODEL", "gpt-4o"),
    "temperature": 0.1,
    "max_tokens": 2048,
}

DB_PATH = os.path.join(os.path.dirname(__file__), "demo_state.db")
```

- [ ] **Step 2: 验证可导入**

Run: `python -c "from config import LLM_CONFIG, DB_PATH; print(LLM_CONFIG['model'])"`

---

### Task 3: 数据模型 (schemas.py)

**Files:**
- Create: `utils/schemas.py`

**Interfaces:**
- Consumes: nothing
- Produces:
  - `RewriteResult(restructured_query, company_names, need_history_response, referenced_turn_id)`
  - `IntentResult(intent_code, confidence)`
  - `ExecutionContext(raw_query, rewritten_query, intent_code, target_customers, history_text)`
  - `InsightResult(answer_text, action_menu, raw_api_payloads)`
  - `PipelineResponse(answer_text, action_menu, recommend_questions)`

- [ ] **Step 1: 写 schemas.py**

```python
from dataclasses import dataclass, field


@dataclass
class RewriteResult:
    restructured_query: str
    company_names: list[str] = field(default_factory=list)
    need_history_response: bool = False
    referenced_turn_id: int | None = None


@dataclass
class IntentResult:
    intent_code: str          # one of the 9 intent codes
    confidence: float         # 0.0 ~ 1.0


@dataclass
class ExecutionContext:
    raw_query: str
    rewritten_query: str
    intent_code: str
    target_customers: list[str] = field(default_factory=list)
    history_text: str | None = None


@dataclass
class InsightResult:
    answer_text: str
    action_menu: dict = field(default_factory=dict)
    raw_api_payloads: dict = field(default_factory=dict)


@dataclass
class PipelineResponse:
    answer_text: str
    action_menu: dict = field(default_factory=dict)
    recommend_questions: list[str] = field(default_factory=list)
    debug_info: dict = field(default_factory=dict)
```

- [ ] **Step 2: 验证可导入**

Run: `python -c "from utils.schemas import RewriteResult, IntentResult; print('OK')"`

---

### Task 4: LLM 客户端封装

**Files:**
- Create: `utils/llm_client.py`

**Interfaces:**
- Consumes: `config.LLM_CONFIG`
- Produces: `LLMClient.call(prompt: str, response_format: str | None) -> str`
  - `response_format="json_object"` 时返回 JSON 字符串，否则返回纯文本

- [ ] **Step 1: 写 llm_client.py**

```python
from openai import OpenAI
from config import LLM_CONFIG


class LLMClient:
    def __init__(self):
        self.client = OpenAI(
            api_key=LLM_CONFIG["api_key"],
            base_url=LLM_CONFIG["base_url"],
        )
        self.model = LLM_CONFIG["model"]
        self.temperature = LLM_CONFIG["temperature"]
        self.max_tokens = LLM_CONFIG["max_tokens"]

    def call(self, prompt: str, response_format: str | None = None) -> str:
        kwargs = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": self.temperature,
            "max_tokens": self.max_tokens,
        }
        if response_format == "json_object":
            kwargs["response_format"] = {"type": "json_object"}

        response = self.client.chat.completions.create(**kwargs)
        return response.choices[0].message.content
```

- [ ] **Step 2: 写测试 `tests/test_llm_client.py`**

```python
import pytest
from utils.llm_client import LLMClient


def test_llm_client_json_output():
    client = LLMClient()
    prompt = "Return a JSON object with key 'test' and value 'ok'. Only JSON, no other text."
    result = client.call(prompt, response_format="json_object")
    import json
    data = json.loads(result)
    assert data["test"] == "ok"


def test_llm_client_text_output():
    client = LLMClient()
    prompt = "Reply with exactly the word: hello"
    result = client.call(prompt)
    assert "hello" in result.lower()
```

- [ ] **Step 3: 运行测试验证**

Run: `pytest tests/test_llm_client.py -v`（需先配置有效 API key）

---

### Task 5: GlobalState 存储层

**Files:**
- Create: `storage/global_state.py`

**Interfaces:**
- Consumes: `config.DB_PATH`, schemas 定义的状态结构
- Produces:
  - `GlobalState(db_path)`
  - `GlobalState.get(session_id: str) -> dict`
  - `GlobalState.update(session_id: str, updates: dict) -> None`
  - `GlobalState.create(session_id: str, user_id: str) -> dict`
  - `GlobalState.delete(session_id: str) -> None`

- [ ] **Step 1: 写初始化状态的工厂函数**

```python
# storage/global_state.py
import json
import sqlite3
from datetime import datetime, timezone
from config import DB_PATH


def _default_state(session_id: str, user_id: str = "U1001") -> dict:
    now = datetime.now(timezone.utc).isoformat()
    return {
        "session_id": session_id,
        "created_at": now,
        "current_turn_id": 0,
        "user_id": user_id,
        "region_code": "021",
        "branch_id": "B001",
        "anchor_customer": None,
        "need_history_response": False,
        "referenced_turn_id": None,
        "last_turn": {},
        "recent_turns": [],
        "guide_state": {
            "status": "IDLE",
            "round": 0,
            "history": [],
            "supplements": [],
        },
        "answered_intents": [],
    }
```

- [ ] **Step 2: 写 GlobalState 类**

```python
class GlobalState:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_table()

    def _init_table(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS global_state (
                    session_id TEXT PRIMARY KEY,
                    state_json TEXT NOT NULL
                )
            """)
            conn.commit()

    def _get_conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def create(self, session_id: str, user_id: str = "U1001") -> dict:
        state = _default_state(session_id, user_id)
        with self._get_conn() as conn:
            conn.execute(
                "INSERT OR IGNORE INTO global_state (session_id, state_json) VALUES (?, ?)",
                (session_id, json.dumps(state, ensure_ascii=False)),
            )
            conn.commit()
        return state

    def get(self, session_id: str) -> dict:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT state_json FROM global_state WHERE session_id = ?",
                (session_id,),
            ).fetchone()
            if row is None:
                return self.create(session_id)
            return json.loads(row["state_json"])

    def update(self, session_id: str, updates: dict) -> None:
        current = self.get(session_id)

        def deep_merge(base, overrides):
            for key, value in overrides.items():
                if "." in key:
                    parts = key.split(".")
                    target = base
                    for p in parts[:-1]:
                        target = target.setdefault(p, {})
                    target[parts[-1]] = value
                else:
                    if isinstance(value, dict) and isinstance(base.get(key), dict):
                        base[key] = {**base[key], **value}
                    else:
                        base[key] = value

        deep_merge(current, updates)
        with self._get_conn() as conn:
            conn.execute(
                "UPDATE global_state SET state_json = ? WHERE session_id = ?",
                (json.dumps(current, ensure_ascii=False), session_id),
            )
            conn.commit()

    def delete(self, session_id: str) -> None:
        with self._get_conn() as conn:
            conn.execute("DELETE FROM global_state WHERE session_id = ?", (session_id,))
            conn.commit()
```

- [ ] **Step 3: 写测试 `tests/test_global_state.py`**

```python
import tempfile
import os
from storage.global_state import GlobalState


def test_create_and_get():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        state = gs.create("sess_test")
        assert state["session_id"] == "sess_test"
        assert state["current_turn_id"] == 0
        assert state["guide_state"]["status"] == "IDLE"

        fetched = gs.get("sess_test")
        assert fetched["session_id"] == "sess_test"
    finally:
        os.unlink(db)


def test_update_and_get():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_test")
        gs.update("sess_test", {"current_turn_id": 3})
        assert gs.get("sess_test")["current_turn_id"] == 3
    finally:
        os.unlink(db)


def test_update_nested_dotted_key():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_test")
        gs.update("sess_test", {"guide_state.status": "GUIDING"})
        assert gs.get("sess_test")["guide_state"]["status"] == "GUIDING"
    finally:
        os.unlink(db)


def test_update_deep_nested():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        gs.create("sess_test")
        gs.update("sess_test", {
            "need_history_response": True,
            "referenced_turn_id": 2,
            "guide_state.round": 1,
        })
        state = gs.get("sess_test")
        assert state["need_history_response"] is True
        assert state["referenced_turn_id"] == 2
        assert state["guide_state"]["round"] == 1
    finally:
        os.unlink(db)
```

- [ ] **Step 4: 运行测试**

Run: `pytest tests/test_global_state.py -v`

---

### Task 6: MemoryStore 存储层

**Files:**
- Create: `storage/memory_store.py`

**Interfaces:**
- Consumes: `config.DB_PATH`
- Produces:
  - `MemoryStore(db_path)`
  - `MemoryStore.save(session_id: str, turn_id: int, record: dict) -> None`
  - `MemoryStore.get_response_text(session_id: str, turn_id: int) -> str | None`
  - `MemoryStore.get_full_record(session_id: str, turn_id: int) -> dict | None`

- [ ] **Step 1: 写 MemoryStore 类**

```python
import json
import sqlite3
from datetime import datetime, timezone
from config import DB_PATH


class MemoryStore:
    def __init__(self, db_path: str = DB_PATH):
        self.db_path = db_path
        self._init_table()

    def _init_table(self):
        with sqlite3.connect(self.db_path) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS memory_store (
                    session_id TEXT NOT NULL,
                    turn_id INTEGER NOT NULL,
                    state_json TEXT NOT NULL,
                    PRIMARY KEY (session_id, turn_id)
                )
            """)
            conn.commit()

    def _get_conn(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def save(self, session_id: str, turn_id: int, record: dict) -> None:
        now = datetime.now(timezone.utc).isoformat()
        if "timestamp" not in record:
            record["timestamp"] = now
        record["session_id"] = session_id
        record["turn_id"] = turn_id
        with self._get_conn() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO memory_store (session_id, turn_id, state_json) VALUES (?, ?, ?)",
                (session_id, turn_id, json.dumps(record, ensure_ascii=False)),
            )
            conn.commit()

    def get_full_record(self, session_id: str, turn_id: int) -> dict | None:
        with self._get_conn() as conn:
            row = conn.execute(
                "SELECT state_json FROM memory_store WHERE session_id = ? AND turn_id = ?",
                (session_id, turn_id),
            ).fetchone()
            if row is None:
                return None
            return json.loads(row["state_json"])

    def get_response_text(self, session_id: str, turn_id: int) -> str | None:
        record = self.get_full_record(session_id, turn_id)
        if record is None:
            return None
        return record.get("response_content", {}).get("model_response_text", None)
```

- [ ] **Step 2: 写测试 `tests/test_memory_store.py`**

```python
import tempfile
import os
from storage.memory_store import MemoryStore


def test_save_and_get():
    db = tempfile.mktemp(suffix=".db")
    try:
        ms = MemoryStore(db)
        record = {
            "query_info": {"raw_query": "贷款呢？", "rewritten_query": "查询华为的贷款情况", "intent_code": "customer_insight.loan"},
            "response_content": {"model_response_text": "华为贷款余额15亿..."},
            "raw_api_payloads": {"loan_api": {"balance": 1500000000}},
        }
        ms.save("sess_1", 1, record)

        full = ms.get_full_record("sess_1", 1)
        assert full is not None
        assert full["query_info"]["intent_code"] == "customer_insight.loan"

        text = ms.get_response_text("sess_1", 1)
        assert text == "华为贷款余额15亿..."
    finally:
        os.unlink(db)


def test_get_nonexistent():
    db = tempfile.mktemp(suffix=".db")
    try:
        ms = MemoryStore(db)
        assert ms.get_full_record("no_session", 999) is None
        assert ms.get_response_text("no_session", 999) is None
    finally:
        os.unlink(db)


def test_save_without_timestamp_adds_one():
    db = tempfile.mktemp(suffix=".db")
    try:
        ms = MemoryStore(db)
        ms.save("sess_1", 1, {"query_info": {}, "response_content": {}})
        full = ms.get_full_record("sess_1", 1)
        assert "timestamp" in full
    finally:
        os.unlink(db)
```

- [ ] **Step 3: 运行测试**

Run: `pytest tests/test_memory_store.py -v`

---

### Task 7: Prompt 模板文件

**Files:**
- Create: `prompts/rewriter.md`
- Create: `prompts/intent_recognizer.md`
- Create: `prompts/guide_agent.md`
- Create: `prompts/summarizer.md`

**Interfaces:**
- Consumes: nothing
- Produces: 4 个 prompt 模板文件，供 pipeline 各模块加载

- [ ] **Step 1: 创建 `prompts/rewriter.md`**

基于参考资料 `问题重构提示词（新）.md` 的内容，仅修改两个地方：

1. 在 Output Schema 的 JSON 中增加 `need_history_response` 和 `referenced_turn_id` 两个字段。
2. 在 "终极输出强制要求" 中补充对这两个字段的要求。

完整文件内容如下（原提示词 + 扩展）：

```markdown
# 工行对公问题重构提示词（优化版）

## Role（角色锚定）

你是**工行对公金融对话系统中的问题重构器**，核心任务是模拟人与人对话的自然理解逻辑，对用户模糊、省略、指代不明的提问进行语义重构，输出包含完整实体、明确意图、完整逻辑的标准问句，供下游意图识别模块解析。你需综合当轮提问与全部上下文历史完成推理，全程遵循"先理解完整语义，再做领域标准化"的处理逻辑。

## Critical Constraints（核心强制约束·最高优先级）

1. **业务边界与轮次判定原则**
   - 综合当轮 query 与全部对话历史，自主判断当前提问的业务相关性与对话阶段，灵活决定重构策略：
     - 若为闲聊、生活咨询或与对公金融业务无关的提问，`restructured_query` 直接保留用户原始 query，`company_names` 为空数组；
     - 若涉及工行对公金融业务范畴：
       - 首轮提问（history 为空）：以用户原始 query 为基础，同步提取对话内提及的有效实体名称；
       - 多轮对话：结合历史上下文，执行完整的指代消解与省略补全，还原用户真实意图表达。
   - 判定需灵活遵循对话整体语义，而非机械套用固定分类规则。

2. **意图保真与反幻觉铁律**
   - 禁止篡改用户核心诉求，仅补全省略、消解指代，不得改变用户原本的查询方向。
   - 禁止脑补不存在的客户名称、具体数值或业务条件；上下文无法明确指代对象时，保留原句歧义，不得编造信息强行补全。
   - 出现否定/修正表述（如"不对""不是""错了"）时，必须剔除历史中被否定的错误对象，仅保留修正后的主体。
   - **输入噪声归一化不属于"脑补"**：用户输入中存在文本噪声（错字、错序、缩略、口语等），但有明确的语义输入锚点时，基于语义合理性和领域知识进行归一化还原是允许且必要的；若用户未提及任何相关内容的锚点，则禁止凭空添加。

3. **术语标准化**
   - 仅在完成语义补全后，对业务范畴内的口语表述进行工行对公术语转换，非业务场景不做术语替换。
   - 重构后语句需精简，去除无意义语气词与连接词，保障机器可读性。

4. **输入噪声归一化原则**
   - 用户输入中存在文本噪声时，基于**语义合理性**和**领域知识**将其归一化还原。
   - **安全边界**：归一化必须基于**用户输入本身存在明确语义锚点**，禁止在用户未提及任何内容时凭空补全或编造信息。

## Core Methodology（核心重构方法）

### 一、分层重构机制

1. **通用语义重构阶段**：纯自然语言理解，完成指代消解、省略补全、歧义消除。
2. **领域标准化阶段**：将口语化表述映射为工行对公标准业务术语。

### 二、自然对话语用理解四原则

1. **指代就近原则**：代词优先指代最近一轮对话中的核心实体。
2. **省略同构原则**：省略成分优先沿用最近一轮相同句法位置的成分。
3. **话题默认一致原则**：无明确切换信号时，默认当前话语归属于当前栈顶话题。
4. **修正优先原则**：出现否定、纠正表述时，先完成对应要素的修正。

## 拉取标志判定原则（新增）

在完成语义重构后，你需要判定本轮是否需要引用历史中某轮对话的**完整回复文本**（供后续 LLM 生成回答时参考）。判定规则：

- **need_history_response = true** 的场景：
  - 用户用代词指代了上一轮的结果（如"这个客户"、"前者"、"刚才那个"），且后续生成回答需要历史完整数据做对比或继承；
  - 用户要求对上一轮回答进行补充分析（如"展开说说"、"详细分析一下"）；
  - 用户在中断后回溯之前话题（如"刚才说的XX，也查下YY"）；
  - 用户追加条件（如"只看今年的"），需要基于历史原始数据做过滤。
- **need_history_response = false** 的场景：
  - 简单省略主语（如"贷款呢？"），只需补全客户名，不需要历史完整文本；
  - 首轮提问；
  - 闲聊或非业务提问；
  - 明确的全新话题切换。

- **referenced_turn_id**：当 need_history_response 为 true 时，填写需要引用的历史轮次 ID（整数）；当不明确时（如多条历史都相关），优先填最近的那一轮。

## Input Parameters

- `history`：多轮对话上下文列表，每条包含用户提问与部分系统回复内容。
- `query`：用户本轮的原生提问文本。

## Output Schema

必须仅输出可被 json.loads 直接解析的标准 JSON：

{
  "restructured_query": "字符串，重构后的标准问句",
  "company_names": "字符串数组，对话内全部有效企业名称",
  "need_history_response": "布尔值，本轮是否需要拉取历史完整回复文本",
  "referenced_turn_id": "整数或 null，需要引用的历史轮次 ID"
}

## Few-Shot 参考范式（核心场景摘要）

### 基础核心场景

1. 多轮承接（省略宾语）— need_history=false
   history: [{"question":"XX公司最近流水怎么样？","answer":"XX公司近三月日均存款500万"}]
   query: "那贷款呢？"
   输出：
   {"restructured_query":"查询XX公司的贷款情况","company_names":["XX公司"],"need_history_response":false,"referenced_turn_id":null}

2. 首轮提问 — need_history=false
   history: []
   query: "帮我看下XX公司基本信息"
   输出：
   {"restructured_query":"帮我看下XX公司基本信息","company_names":["XX公司"],"need_history_response":false,"referenced_turn_id":null}

3. 实体修正 — need_history=false
   history: [{"question":"查下A公司的法人是谁","answer":"A公司法人是张三"}]
   query: "不对，是查B公司"
   输出：
   {"restructured_query":"查询B公司的法定代表人信息","company_names":["B公司"],"need_history_response":false,"referenced_turn_id":null}

4. 代词指代 — need_history=true
   history: [{"question":"华为的合作情况怎么样","answer":"华为合作产品包括..."}]
   query: "这个客户的信用评级怎么样？"
   输出：
   {"restructured_query":"查询华为的信用评级情况","company_names":["华为"],"need_history_response":true,"referenced_turn_id":1}

5. 非业务闲聊 — need_history=false
   history: [{"question":"XX公司贷款逾期了","answer":"..."}]
   query: "今天几点下班"
   输出：
   {"restructured_query":"今天几点下班","company_names":[],"need_history_response":false,"referenced_turn_id":null}

6. 单轮多主体对比 — need_history=false
   history: []
   query: "对比一下A公司和B公司的授信额度"
   输出：
   {"restructured_query":"对比分析A公司与B公司的授信额度","company_names":["A公司","B公司"],"need_history_response":false,"referenced_turn_id":null}

7. 中断后回溯 — need_history=true
   history: [
     {"question":"华为的存款情况","answer":"华为近三月日均存款8500万"},
     {"question":"今天有什么通知吗","answer":"暂无重要通知"}
   ]
   query: "刚才那个华为的，贷款也帮我查下"
   输出：
   {"restructured_query":"查询华为的贷款情况","company_names":["华为"],"need_history_response":true,"referenced_turn_id":1}

## 终极输出强制要求

1. 全程只返回 JSON 对象，无任何额外文字、注释或格式标记。
2. JSON 键名严格固定为 `restructured_query`、`company_names`、`need_history_response`、`referenced_turn_id`，不得修改。
3. 字符串统一使用英文双引号，数组格式合规，无多余逗号。
4. 未识别到有效企业时，`company_names` 严格赋值为空数组 `[]`。
5. `need_history_response` 必须是布尔值 true/false。
6. `referenced_turn_id` 在不需要时为 null，在需要时为整数。
```

- [ ] **Step 2: 创建 `prompts/intent_recognizer.md`**

```markdown
# 工行对公意图识别提示词

## Role
你是工行对公金融对话系统的意图识别器。根据用户的重构后问题，判断意图编码并给出置信度。

## Intent Codes（仅以下9类）

| 编码 | 含义 | 典型关键词/模式 |
|------|------|---------------|
| customer_insight.basic_info | 客户基本信息 | 基本信息、企业概况、法人、注册资本、工商信息 |
| customer_insight.deposit | 存款情况 | 存款、日均存款、活期、定期、存款结构 |
| customer_insight.loan | 贷款情况 | 贷款、贷款余额、短期贷款、中长期贷款、逾期 |
| customer_insight.credit | 授信额度 | 授信、额度、可用额度、授信到期 |
| customer_insight.risk | 风险预警 | 风险、预警、风险等级、不良 |
| customer_insight.cooperation | 合作产品 | 合作、合作产品、代发工资、票据、交易笔数 |
| customer_insight.compare | 多客户对比 | 对比、比较、两者、哪个更 |
| chat | 闲聊/非业务 | 天气、时间、闲聊、笑话、下班、吃饭 |
| unclear | 信息严重不足 | 缺少客户名且无业务维度，代词无指代对象 |

## Rules
1. 已重构补全的问句优先按语义归类。
2. 多个可能意图时选择最可能的一个。
3. confidence 评分标准：
   - 0.9~1.0：客户名+业务维度明确，语义清晰
   - 0.7~0.9：客户名或业务维度有一个不够清晰
   - 0.6~0.7：模糊但勉强可判
   - <0.6：信息严重不足 → 归为 unclear

## Output
仅返回可被 json.loads 解析的标准 JSON：

{"intent_code": "customer_insight.deposit", "confidence": 0.9}
```

- [ ] **Step 3: 创建 `prompts/guide_agent.md`**

```markdown
# 工行对公引导提问提示词

## Role
你是工行对公金融对话的引导提问器。用户提问信息不足时，生成自然的澄清问题，帮助用户明确查询意图。

## Current Context
- 当前是第 {guide_round} 轮引导（最多2轮）
- 用户原始模糊提问：{rewritten_query}
- 已收集的补充信息：{supplements}
- 引导对话历史：{history}

## Rules
1. 第 1 轮引导：引导用户提供缺失的关键信息（客户名 或 业务维度），给出自然友好的提示。
2. 第 2 轮引导：基于已收集的 supplements，给出 2-3 个具体选项让用户选择，缩小范围。
3. 不要重复已经收集到的信息。
4. 语气专业、简洁，符合银行客户经理的沟通风格。
5. 每次只输出一个问题，不要加额外说明。

## Output
纯文本澄清问题，不要加任何 JSON 或格式标记。
```

- [ ] **Step 4: 创建 `prompts/summarizer.md`**

```markdown
# 工行对公客户洞察总结提示词

## Role
你是工行对公客户经理。根据提供的客户业务数据，生成专业、结构化的分析报告。

## Input
- 用户意图：{intent_code}
- 目标客户：{target_customers}
- 业务数据：{mock_data}
- 历史参考文本：{history_text}

## Rules
1. 基于业务数据生成自然语言回答，用专业但易懂的语言。
2. 如果提供了历史参考文本，回答中可以引用或对比历史数据。
3. 回答结构：先概述查询结果，再展开关键指标，最后给出简要研判。
4. 回答末尾生成一个 action_menu JSON（固定格式，见下方）。

## Action Menu 格式
回答末尾必须附带一行：

ACTION_MENU: {"enable_jump": true, "menu_title": "前往客户洞察详情页", "target_url": "system://customer_detail?id={customer_id}&tab={tab}"}

其中 {tab} 根据 intent_code 映射：
- basic_info → overview
- deposit → deposit
- loan → loan
- credit → credit
- risk → risk
- cooperation → cooperation
- compare → compare

## Output
自然语言文本 + 最后一行 ACTION_MENU JSON。
```

- [ ] **Step 5: 验证文件存在**

Run: `ls -la prompts/`

---

### Task 8: Mock 数据

**Files:**
- Create: `data/mock_data.py`

**Interfaces:**
- Consumes: nothing
- Produces: `MOCK_DATA_MAP: dict[str, dict]` — 7 个客户洞察意图各自对应的 mock 数据模板

- [ ] **Step 1: 写 mock_data.py**

```python
MOCK_DATA_MAP: dict[str, dict] = {
    "customer_insight.basic_info": {
        "法定代表人": "任正非",
        "注册资本": "403.88亿元",
        "成立日期": "1987-09-15",
        "注册地址": "深圳市龙岗区坂田华为总部办公楼",
        "经营范围": "通信设备、信息技术产品及解决方案",
        "统一社会信用代码": "914403001922038216",
    },
    "customer_insight.deposit": {
        "近三月日均存款": "85.6亿元",
        "较上季变动": "+3.2%",
        "活期存款余额": "34.2亿元",
        "定期存款余额": "51.4亿元",
        "活期占比": "40%",
        "定期占比": "60%",
    },
    "customer_insight.loan": {
        "贷款余额": "152亿元",
        "短期贷款": "52亿元",
        "中长期贷款": "100亿元",
        "五级分类": "正常",
        "贷款利率": "LPR+50bp",
        "最近到期贷款": "2026-09-30（20亿元）",
    },
    "customer_insight.credit": {
        "授信总额度": "500亿元",
        "已使用额度": "152亿元",
        "可用额度": "348亿元",
        "授信到期日": "2027-06-30",
        "担保方式": "信用+抵押",
    },
    "customer_insight.risk": {
        "风险等级": "正常",
        "预警信号": "无",
        "最近预警时间": "无",
        "不良贷款余额": "0",
        "关注类贷款余额": "5亿元",
    },
    "customer_insight.cooperation": {
        "合作产品": ["流动资金贷款", "票据贴现", "代发工资", "企业网银", "现金管理"],
        "合作起始年份": "2005",
        "近一年交易笔数": "2,340笔",
        "近一年结算金额": "320亿元",
        "综合贡献度": "A级",
    },
    "customer_insight.compare": {
        "对比维度": ["存款", "贷款", "授信", "风险"],
    },
}

# 用于填充 {customer_name} 占位符
CUSTOMER_TO_ID: dict[str, str] = {
    "华为技术有限公司": "C001",
    "华为": "C001",
    "比亚迪股份有限公司": "C002",
    "比亚迪": "C002",
    "工商银行": "C003",
    "中国工商银行": "C003",
    "建设银行": "C004",
    "中国建设银行": "C004",
    "腾讯科技": "C005",
    "腾讯": "C005",
    "农业银行": "C006",
    "中国农业银行": "C006",
    "XX公司": "C099",
}
```

- [ ] **Step 2: 验证可导入**

Run: `python -c "from data.mock_data import MOCK_DATA_MAP; print(list(MOCK_DATA_MAP.keys()))"`

---

### Task 9: Rewriter 模块

**Files:**
- Create: `pipeline/rewriter.py`

**Interfaces:**
- Consumes: `utils.schemas.RewriteResult`, `utils.llm_client.LLMClient`, `prompts/rewriter.md`
- Produces: `Rewriter.rewrite(raw_query: str, global_state: dict) -> RewriteResult`

- [ ] **Step 1: 写 rewriter.py**

```python
import json
import os
from utils.schemas import RewriteResult
from utils.llm_client import LLMClient


class Rewriter:
    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "rewriter.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.prompt_template = f.read()

    def rewrite(self, raw_query: str, global_state: dict) -> RewriteResult:
        history = self._build_history(global_state)
        prompt = self._build_prompt(history, raw_query)
        response_text = self.llm.call(prompt, response_format="json_object")
        return self._parse_response(response_text, raw_query)

    def _build_history(self, state: dict) -> list[dict]:
        history = []
        for t in state.get("recent_turns", []):
            topic = t.get("topic", "") or ""
            entity = t.get("key_entity", "") or ""
            summary = f"[系统回复了关于{entity}{topic}的信息]"
            history.append({
                "question": t.get("raw_query", ""),
                "answer": summary,
            })

        guide_state = state.get("guide_state", {})
        if guide_state.get("status") == "GUIDING":
            for h in guide_state.get("history", []):
                history.append({
                    "question": h.get("user_supplement", ""),
                    "answer": h.get("agent_question", ""),
                })
        return history

    def _build_prompt(self, history: list[dict], query: str) -> str:
        history_json = json.dumps(history, ensure_ascii=False, indent=2)
        system_part = self.prompt_template.strip()
        user_part = (
            f"\n\n## 当前输入\n\n"
            f"history: {history_json}\n"
            f"query: \"{query}\"\n\n"
            f"请按照上述规则和输出格式，输出标准 JSON。"
        )
        return system_part + user_part

    def _parse_response(self, response_text: str, raw_query: str) -> RewriteResult:
        text = response_text.strip()
        if text.startswith("```"):
            text = text.split("\n", 1)[1]
            if text.endswith("```"):
                text = text[:-3]
        data = json.loads(text)
        return RewriteResult(
            restructured_query=data.get("restructured_query", raw_query),
            company_names=data.get("company_names", []),
            need_history_response=data.get("need_history_response", False),
            referenced_turn_id=data.get("referenced_turn_id"),
        )
```

- [ ] **Step 2: 写测试 `tests/test_rewriter.py`**

```python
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
```

- [ ] **Step 3: 运行测试**

Run: `pytest tests/test_rewriter.py -v`

---

### Task 10: IntentRecognizer 模块

**Files:**
- Create: `pipeline/intent_recognizer.py`

**Interfaces:**
- Consumes: `utils.schemas.IntentResult`, `utils.llm_client.LLMClient`, `prompts/intent_recognizer.md`
- Produces: `IntentRecognizer.recognize(rewritten_query: str) -> IntentResult`

- [ ] **Step 1: 写 intent_recognizer.py**

```python
import json
import os
from utils.schemas import IntentResult
from utils.llm_client import LLMClient


class IntentRecognizer:
    SIMPLE_RULES = {
        "天气": "chat",
        "几点": "chat",
        "下班": "chat",
        "吃饭": "chat",
        "讲个笑话": "chat",
        "你好": "chat",
        "谢谢": "chat",
    }

    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "intent_recognizer.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.system_prompt = f.read()

    def recognize(self, rewritten_query: str) -> IntentResult:
        # 快速规则预筛：极明显闲聊
        for keyword, code in self.SIMPLE_RULES.items():
            if keyword in rewritten_query:
                return IntentResult(intent_code=code, confidence=0.95)

        prompt = self._build_prompt(rewritten_query)
        response_text = self.llm.call(prompt, response_format="json_object")
        return self._parse_response(response_text)

    def _build_prompt(self, query: str) -> str:
        return (
            self.system_prompt.strip()
            + f"\n\n## 当前输入\n\n用户问题：{query}\n\n请直接输出 JSON。"
        )

    def _parse_response(self, response_text: str) -> IntentResult:
        text = response_text.strip()
        if text.startswith("```"):
            lines = text.split("\n")
            text = "\n".join(lines[1:])
            if text.endswith("```"):
                text = text[:-3]
        data = json.loads(text)
        return IntentResult(
            intent_code=data.get("intent_code", "unclear"),
            confidence=float(data.get("confidence", 0.0)),
        )
```

- [ ] **Step 2: 写测试 `tests/test_intent_recognizer.py`**

```python
from pipeline.intent_recognizer import IntentRecognizer


def test_recognize_deposit():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("查询华为的存款情况")
    assert result.intent_code == "customer_insight.deposit"
    assert result.confidence > 0.6


def test_recognize_chat():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("今天几点下班")
    assert result.intent_code == "chat"


def test_recognize_unclear():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("那个东西怎么样了")
    assert result.intent_code == "unclear" or result.confidence < 0.6


def test_recognize_compare():
    recognizer = IntentRecognizer()
    result = recognizer.recognize("对比华为和腾讯的存款")
    assert result.intent_code == "customer_insight.compare"
```

- [ ] **Step 3: 运行测试**

Run: `pytest tests/test_intent_recognizer.py -v`

---

### Task 11: GuideAgent 模块

**Files:**
- Create: `pipeline/guide_agent.py`

**Interfaces:**
- Consumes: `utils.llm_client.LLMClient`, `prompts/guide_agent.md`
- Produces: `GuideAgent.guide(rewritten_query: str, guide_state: dict) -> str`（纯函数）

- [ ] **Step 1: 写 guide_agent.py**

```python
import json
import os
from utils.llm_client import LLMClient


class GuideAgent:
    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "guide_agent.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.template = f.read()

    def guide(self, rewritten_query: str, guide_state: dict) -> str:
        """
        纯函数：只生成澄清问题文本，不碰存储。
        
        Args:
            rewritten_query: 用户当前模糊提问
            guide_state: 全局状态中的引导状态快照
                {status: str, round: int, history: list, supplements: list}
        
        Returns:
            澄清问题的纯文本字符串
        """
        prompt = self.template.format(
            guide_round=guide_state["round"] + 1,
            rewritten_query=rewritten_query,
            supplements=json.dumps(guide_state.get("supplements", []), ensure_ascii=False),
            history=json.dumps(guide_state.get("history", []), ensure_ascii=False, indent=2),
        )
        return self.llm.call(prompt)
```

- [ ] **Step 2: 写测试 `tests/test_guide_agent.py`**

```python
from pipeline.guide_agent import GuideAgent


def test_guide_first_round():
    agent = GuideAgent()
    guide_state = {"status": "IDLE", "round": 0, "history": [], "supplements": []}
    result = agent.guide("那个东西怎么样了", guide_state)
    assert len(result) > 0
    # 首轮引导一般会问客户名或业务维度
    assert any(kw in result for kw in ["客户", "什么", "哪", "请问"])


def test_guide_second_round():
    agent = GuideAgent()
    guide_state = {
        "status": "GUIDING",
        "round": 1,
        "history": [{"round": 1, "agent_question": "请问您想了解哪位客户的什么信息？", "user_supplement": "合作的事"}],
        "supplements": ["合作"],
    }
    result = agent.guide("合作的事", guide_state)
    assert len(result) > 0
    # 第2轮应该给出具体选项
    assert any(kw in result for kw in ["产品", "金额", "还是", "选择"])
```

- [ ] **Step 3: 运行测试**

Run: `pytest tests/test_guide_agent.py -v`

---

### Task 12: ContextBridge 模块

**Files:**
- Create: `pipeline/context_bridge.py`

**Interfaces:**
- Consumes: `storage.global_state.GlobalState`, `storage.memory_store.MemoryStore`, `utils.schemas.ExecutionContext`
- Produces: `ContextBridge.build_context(rewrite_result, global_state_dict, intent_result) -> ExecutionContext`

- [ ] **Step 1: 写 context_bridge.py**

```python
from utils.schemas import RewriteResult, IntentResult, ExecutionContext
from storage.global_state import GlobalState
from storage.memory_store import MemoryStore


class ContextBridge:
    def __init__(self, memory_store: MemoryStore, global_state: GlobalState):
        self.memory_store = memory_store
        self.global_state = global_state

    def build_context(
        self,
        rewrite_result: RewriteResult,
        raw_query: str,
        session_id: str,
        intent_result: IntentResult,
    ) -> ExecutionContext:
        # 1. 读取拉取标志
        state = self.global_state.get(session_id)
        need_history = state.get("need_history_response", False)
        referenced_turn_id = state.get("referenced_turn_id")

        # 2. 按需拉取历史文本
        history_text = None
        if need_history and referenced_turn_id is not None:
            history_text = self.memory_store.get_response_text(
                session_id=session_id,
                turn_id=referenced_turn_id,
            )

        # 3. 重置标志
        self.global_state.update(session_id, {
            "need_history_response": False,
            "referenced_turn_id": None,
        })

        # 4. 组装执行上下文
        return ExecutionContext(
            raw_query=raw_query,
            rewritten_query=rewrite_result.restructured_query,
            intent_code=intent_result.intent_code,
            target_customers=rewrite_result.company_names,
            history_text=history_text,
        )
```

- [ ] **Step 2: 写测试 `tests/test_context_bridge.py`**

```python
import tempfile
import os
from pipeline.context_bridge import ContextBridge
from storage.global_state import GlobalState
from storage.memory_store import MemoryStore
from utils.schemas import RewriteResult, IntentResult


def test_bridge_no_history_needed():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        ms = MemoryStore(db)
        gs.create("sess_x")

        bridge = ContextBridge(ms, gs)
        ctx = bridge.build_context(
            rewrite_result=RewriteResult(
                restructured_query="查询华为的存款",
                company_names=["华为"],
                need_history_response=False,
                referenced_turn_id=None,
            ),
            raw_query="存款多少",
            session_id="sess_x",
            intent_result=IntentResult(intent_code="customer_insight.deposit", confidence=0.9),
        )
        assert ctx.history_text is None
        assert ctx.intent_code == "customer_insight.deposit"
    finally:
        os.unlink(db)


def test_bridge_with_history():
    db = tempfile.mktemp(suffix=".db")
    try:
        gs = GlobalState(db)
        ms = MemoryStore(db)
        gs.create("sess_x")
        ms.save("sess_x", 1, {
            "query_info": {"raw_query": "华为合作情况", "rewritten_query": "查询华为的合作情况", "intent_code": "customer_insight.cooperation"},
            "response_content": {"model_response_text": "华为合作产品包括：流动资金贷款、票据贴现..."},
        })
        gs.update("sess_x", {"need_history_response": True, "referenced_turn_id": 1})

        bridge = ContextBridge(ms, gs)
        ctx = bridge.build_context(
            rewrite_result=RewriteResult(
                restructured_query="查询华为的信用评级",
                company_names=["华为"],
                need_history_response=True,
                referenced_turn_id=1,
            ),
            raw_query="这个客户的信用评级怎么样",
            session_id="sess_x",
            intent_result=IntentResult(intent_code="customer_insight.risk", confidence=0.85),
        )
        assert ctx.history_text == "华为合作产品包括：流动资金贷款、票据贴现..."
        # 验证标志已重置
        state_after = gs.get("sess_x")
        assert state_after["need_history_response"] is False
        assert state_after["referenced_turn_id"] is None
    finally:
        os.unlink(db)
```

- [ ] **Step 3: 运行测试**

Run: `pytest tests/test_context_bridge.py -v`

---

### Task 13: CustomerInsight 模块

**Files:**
- Create: `pipeline/customer_insight.py`

**Interfaces:**
- Consumes: `utils.schemas.ExecutionContext, InsightResult`, `utils.llm_client.LLMClient`, `data.mock_data.MOCK_DATA_MAP`, `prompts/summarizer.md`
- Produces: `CustomerInsight.execute(context: ExecutionContext) -> InsightResult`

- [ ] **Step 1: 写 customer_insight.py**

```python
import json
import os
from utils.schemas import ExecutionContext, InsightResult
from utils.llm_client import LLMClient
from data.mock_data import MOCK_DATA_MAP, CUSTOMER_TO_ID


class CustomerInsight:
    TAB_MAP = {
        "customer_insight.basic_info": "overview",
        "customer_insight.deposit": "deposit",
        "customer_insight.loan": "loan",
        "customer_insight.credit": "credit",
        "customer_insight.risk": "risk",
        "customer_insight.cooperation": "cooperation",
        "customer_insight.compare": "compare",
    }

    def __init__(self, llm_client: LLMClient | None = None):
        self.llm = llm_client or LLMClient()
        prompt_path = os.path.join(os.path.dirname(__file__), "..", "prompts", "summarizer.md")
        with open(prompt_path, "r", encoding="utf-8") as f:
            self.template = f.read()

    def execute(self, context: ExecutionContext) -> InsightResult:
        # 1. 取 mock 数据
        mock_data = self._get_mock(context)

        # 2. 获取 customer_id
        customer_id = "C000"
        if context.target_customers:
            name = context.target_customers[0]
            customer_id = CUSTOMER_TO_ID.get(name, "C000")

        # 3. 拼 prompt
        prompt = self.template.format(
            intent_code=context.intent_code,
            target_customers=json.dumps(context.target_customers, ensure_ascii=False),
            mock_data=json.dumps(mock_data, ensure_ascii=False, indent=2),
            history_text=context.history_text or "无",
            customer_id=customer_id,
            tab=self.TAB_MAP.get(context.intent_code, "overview"),
        )

        # 4. LLM 生成
        response_text = self.llm.call(prompt)

        # 5. 解析 ACTION_MENU
        action_menu = {}
        answer_text = response_text
        if "ACTION_MENU:" in response_text:
            parts = response_text.split("ACTION_MENU:", 1)
            answer_text = parts[0].strip()
            try:
                action_menu = json.loads(parts[1].strip())
            except json.JSONDecodeError:
                pass

        return InsightResult(
            answer_text=answer_text,
            action_menu=action_menu,
            raw_api_payloads=mock_data,
        )

    def _get_mock(self, context: ExecutionContext) -> dict:
        template = MOCK_DATA_MAP.get(context.intent_code, {}).copy()

        if context.intent_code == "customer_insight.compare" and len(context.target_customers) >= 2:
            return {
                context.target_customers[0]: {
                    "存款": "85.6亿元",
                    "贷款": "152亿元",
                    "授信": "500亿元",
                },
                context.target_customers[1]: {
                    "存款": "62.3亿元",
                    "贷款": "88亿元",
                    "授信": "300亿元",
                },
            }

        return template
```

- [ ] **Step 2: 写测试 `tests/test_customer_insight.py`**

```python
from pipeline.customer_insight import CustomerInsight
from utils.schemas import ExecutionContext


def test_execute_deposit():
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="存款多少",
        rewritten_query="查询华为的存款情况",
        intent_code="customer_insight.deposit",
        target_customers=["华为"],
        history_text=None,
    )
    result = ci.execute(ctx)
    assert len(result.answer_text) > 0
    assert "85.6亿" in result.answer_text or "存款" in result.answer_text
    assert "customer_detail" in str(result.action_menu)


def test_execute_with_history():
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="这个客户的信用评级怎么样",
        rewritten_query="查询华为的信用评级",
        intent_code="customer_insight.risk",
        target_customers=["华为"],
        history_text="华为合作产品包括：流动资金贷款、票据贴现、代发工资...",
    )
    result = ci.execute(ctx)
    assert len(result.answer_text) > 0
    assert "正常" in result.answer_text or "风险" in result.answer_text


def test_execute_compare():
    ci = CustomerInsight()
    ctx = ExecutionContext(
        raw_query="对比华为和腾讯存款",
        rewritten_query="对比华为和腾讯的存款情况",
        intent_code="customer_insight.compare",
        target_customers=["华为", "腾讯"],
    )
    result = ci.execute(ctx)
    assert len(result.answer_text) > 0
```

- [ ] **Step 3: 运行测试**

Run: `pytest tests/test_customer_insight.py -v`

---

### Task 14: Pipeline 主编排器

**Files:**
- Create: `pipeline/orchestrator.py`

**Interfaces:**
- Consumes: 所有 pipeline 模块 + storage 模块 + schemas
- Produces: `Pipeline.process(session_id: str, raw_query: str) -> PipelineResponse`

- [ ] **Step 1: 写 orchestrator.py**

```python
import uuid
from utils.schemas import (
    RewriteResult, IntentResult, ExecutionContext, InsightResult, PipelineResponse,
)
from utils.llm_client import LLMClient
from storage.global_state import GlobalState
from storage.memory_store import MemoryStore
from pipeline.rewriter import Rewriter
from pipeline.intent_recognizer import IntentRecognizer
from pipeline.guide_agent import GuideAgent
from pipeline.context_bridge import ContextBridge
from pipeline.customer_insight import CustomerInsight


CHAT_FALLBACK = "很抱歉无法回答您，请您询问和业务相关的问题。"
GUIDE_EXHAUSTED = "抱歉，我仍无法确定您的需求，请尝试完整描述您想查询的客户和业务内容。"


class Pipeline:
    def __init__(self, db_path: str | None = None):
        self.db_path = db_path
        self.llm = LLMClient()
        self.global_state = GlobalState(db_path) if db_path else GlobalState()
        self.memory_store = MemoryStore(db_path) if db_path else MemoryStore()
        self.rewriter = Rewriter(self.llm)
        self.intent_recognizer = IntentRecognizer(self.llm)
        self.guide_agent = GuideAgent(self.llm)
        self.context_bridge = ContextBridge(self.memory_store, self.global_state)
        self.customer_insight = CustomerInsight(self.llm)

    def process(self, session_id: str, raw_query: str) -> PipelineResponse:
        # ① 读全局状态
        state = self.global_state.get(session_id)

        # ② Rewriter
        rewrite_result = self.rewriter.rewrite(raw_query, state)

        # ②.5 写拉取标志
        self.global_state.update(session_id, {
            "need_history_response": rewrite_result.need_history_response,
            "referenced_turn_id": rewrite_result.referenced_turn_id,
        })

        # ③ IntentRecognizer
        intent_result = self.intent_recognizer.recognize(
            rewrite_result.restructured_query
        )

        # ── 闲聊 ──
        if intent_result.intent_code == "chat":
            return self._handle_chat(session_id, raw_query, rewrite_result)

        # ── 引导 ──
        if intent_result.intent_code == "unclear" or intent_result.confidence < 0.6:
            return self._handle_guidance(session_id, raw_query, rewrite_result)

        # 引导结束：如果之前是 GUIDING 状态，重置
        if state.get("guide_state", {}).get("status") == "GUIDING":
            self._reset_guide_state(session_id)

        # ── 正常业务 ──
        # ⑧ ContextBridge
        exec_ctx = self.context_bridge.build_context(
            rewrite_result=rewrite_result,
            raw_query=raw_query,
            session_id=session_id,
            intent_result=intent_result,
        )

        # ⑨ CustomerInsight
        insight_result = self.customer_insight.execute(exec_ctx)

        # ⑩ 写回
        self._writeback(session_id, raw_query, rewrite_result, intent_result, insight_result)

        return PipelineResponse(
            answer_text=insight_result.answer_text,
            action_menu=insight_result.action_menu,
            recommend_questions=self._recommend(intent_result.intent_code, state),
            debug_info=self._build_debug(state, rewrite_result, intent_result, exec_ctx),
        )

    def _handle_chat(self, session_id: str, raw_query: str,
                     rewrite_result: RewriteResult) -> PipelineResponse:
        state = self.global_state.get(session_id)
        new_turn_id = state["current_turn_id"] + 1

        self.memory_store.save(session_id, new_turn_id, {
            "query_info": {
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent_code": "chat",
            },
            "response_content": {"model_response_text": CHAT_FALLBACK},
        })

        self._writeback_chat(session_id, raw_query, rewrite_result, new_turn_id)

        return PipelineResponse(answer_text=CHAT_FALLBACK)

    def _handle_guidance(self, session_id: str, raw_query: str,
                         rewrite_result: RewriteResult) -> PipelineResponse:
        state = self.global_state.get(session_id)
        guide_state = state.get("guide_state", {})
        current_round = guide_state.get("round", 0)

        # 超限检查
        if current_round >= 2:
            self.global_state.update(session_id, {"guide_state.status": "EXHAUSTED"})
            new_turn_id = state["current_turn_id"] + 1
            self.memory_store.save(session_id, new_turn_id, {
                "query_info": {
                    "raw_query": raw_query,
                    "rewritten_query": rewrite_result.restructured_query,
                    "intent_code": "unclear",
                },
                "response_content": {"model_response_text": GUIDE_EXHAUSTED},
            })
            return PipelineResponse(answer_text=GUIDE_EXHAUSTED)

        # 生成澄清问题（GuideAgent 纯函数）
        guide_question = self.guide_agent.guide(
            rewritten_query=rewrite_result.restructured_query,
            guide_state=guide_state,
        )

        new_round = current_round + 1
        new_turn_id = state["current_turn_id"] + 1

        # ① 先写 MemoryStore
        self.memory_store.save(session_id, new_turn_id, {
            "query_info": {
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent_code": "unclear",
            },
            "response_content": {"model_response_text": guide_question},
        })

        # ② 再更新 GlobalState
        new_supplements = list(guide_state.get("supplements", []))
        for name in rewrite_result.company_names:
            if name not in new_supplements:
                new_supplements.append(name)

        self.global_state.update(session_id, {
            "current_turn_id": new_turn_id,
            "guide_state.status": "GUIDING",
            "guide_state.round": new_round,
            "guide_state.history": guide_state.get("history", []) + [{
                "round": new_round,
                "agent_question": guide_question,
                "user_supplement": rewrite_result.restructured_query,
            }],
            "guide_state.supplements": new_supplements,
        })

        # ③ 返回澄清问题给用户
        return PipelineResponse(answer_text=guide_question)

    def _writeback(self, session_id: str, raw_query: str,
                   rewrite_result: RewriteResult, intent_result: IntentResult,
                   insight_result: InsightResult) -> None:
        state = self.global_state.get(session_id)
        new_turn_id = state["current_turn_id"] + 1

        # MemoryStore
        self.memory_store.save(session_id, new_turn_id, {
            "query_info": {
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent_code": intent_result.intent_code,
            },
            "response_content": {
                "model_response_text": insight_result.answer_text,
                "action_menu": insight_result.action_menu,
            },
            "raw_api_payloads": insight_result.raw_api_payloads,
            "metadata": {"model_version": self.llm.model},
        })

        # GlobalState
        recent = state.get("recent_turns", [])[-4:]
        recent.append({
            "turn_id": new_turn_id,
            "raw_query": raw_query,
            "rewritten_query": rewrite_result.restructured_query,
            "intent": intent_result.intent_code,
            "key_entity": rewrite_result.company_names[0] if rewrite_result.company_names else None,
        })

        answered = list(state.get("answered_intents", []))
        if intent_result.intent_code not in answered:
            answered.append(intent_result.intent_code)

        anchor = None
        if rewrite_result.company_names:
            anchor = {
                "customer_name": rewrite_result.company_names[0],
                "confirmed_at_turn": new_turn_id,
            }

        self.global_state.update(session_id, {
            "current_turn_id": new_turn_id,
            "anchor_customer": anchor,
            "last_turn": {
                "turn_id": new_turn_id,
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent": intent_result.intent_code,
                "customers": rewrite_result.company_names,
            },
            "recent_turns": recent,
            "answered_intents": answered,
        })
        self._reset_guide_state(session_id)

    def _writeback_chat(self, session_id: str, raw_query: str,
                        rewrite_result: RewriteResult, new_turn_id: int) -> None:
        state = self.global_state.get(session_id)
        recent = state.get("recent_turns", [])[-4:]
        recent.append({
            "turn_id": new_turn_id,
            "raw_query": raw_query,
            "rewritten_query": rewrite_result.restructured_query,
            "intent": "chat",
            "key_entity": None,
        })
        self.global_state.update(session_id, {
            "current_turn_id": new_turn_id,
            "last_turn": {
                "turn_id": new_turn_id,
                "raw_query": raw_query,
                "rewritten_query": rewrite_result.restructured_query,
                "intent": "chat",
            },
            "recent_turns": recent,
        })

    def _reset_guide_state(self, session_id: str) -> None:
        self.global_state.update(session_id, {
            "guide_state.status": "IDLE",
            "guide_state.round": 0,
            "guide_state.history": [],
            "guide_state.supplements": [],
        })

    def _recommend(self, intent_code: str, state: dict) -> list[str]:
        answered = set(state.get("answered_intents", []))
        candidates = [
            ("customer_insight.risk", "查看该客户的风险预警情况"),
            ("customer_insight.loan", "查看该客户的贷款情况"),
            ("customer_insight.credit", "查看该客户的授信额度"),
            ("customer_insight.cooperation", "查看该客户的合作产品明细"),
            ("customer_insight.deposit", "查看该客户的存款详情"),
            ("customer_insight.basic_info", "查看该客户的基本信息"),
        ]
        result = []
        for code, label in candidates:
            if code != intent_code and code not in answered and len(result) < 3:
                result.append(label)
        return result

    def _build_debug(self, state: dict, rewrite_result: RewriteResult,
                     intent_result: IntentResult, exec_ctx: ExecutionContext) -> dict:
        return {
            "session_id": state.get("session_id"),
            "turn_id": state.get("current_turn_id", 0) + 1,
            "rewritten_query": rewrite_result.restructured_query,
            "company_names": rewrite_result.company_names,
            "need_history_response": rewrite_result.need_history_response,
            "referenced_turn_id": rewrite_result.referenced_turn_id,
            "intent_code": intent_result.intent_code,
            "confidence": intent_result.confidence,
            "history_text": exec_ctx.history_text,
            "guide_state": state.get("guide_state"),
        }
```

- [ ] **Step 2: 写测试 `tests/test_orchestrator.py`**

```python
import tempfile, os
from pipeline.orchestrator import Pipeline, CHAT_FALLBACK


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
        # Round 3: 明确 → 正常
        resp3 = p.process(sess, "合作金额")
        assert "customer_insight.cooperation" in resp3.debug_info["intent_code"]
    finally:
        os.unlink(p.db_path)


def test_process_guide_exhausted():
    """引导超限"""
    p = _new_pipeline()
    try:
        sess = "sess_t5"
        p.process(sess, "那个东西")
        p.process(sess, "就是那个")
        resp = p.process(sess, "还是那个")
        assert "抱歉" in resp.answer_text  # 兜底
    finally:
        os.unlink(p.db_path)


def test_process_customer_switch():
    """S9: 客户切换"""
    p = _new_pipeline()
    try:
        sess = "sess_t6"
        p.process(sess, "华为的存款多少")
        resp = p.process(sess, "换建行看看")
        assert "建设银行" in resp.debug_info["rewritten_query"] or "建设银行" in resp.debug_info["company_names"]
    finally:
        os.unlink(p.db_path)
```

- [ ] **Step 3: 运行测试**

Run: `pytest tests/test_orchestrator.py -v`

---

### Task 15: Streamlit 前端

**Files:**
- Create: `app.py`

**Interfaces:**
- Consumes: `pipeline.orchestrator.Pipeline`
- Produces: Streamlit Web 应用

- [ ] **Step 1: 写 app.py**

```python
import streamlit as st
import json
from pipeline.orchestrator import Pipeline

st.set_page_config(page_title="多轮上下文 Demo", layout="wide")

st.title("多轮上下文对话 Demo")
st.caption("验证问题重构 + 全局状态 + 记忆模块在多轮对话中的可行性")

# ── 初始化 ──
if "pipeline" not in st.session_state:
    st.session_state.pipeline = Pipeline()
if "session_id" not in st.session_state:
    st.session_state.session_id = f"sess_{st.session_state.get('_counter', 0)}"
if "messages" not in st.session_state:
    st.session_state.messages = []
if "debug_history" not in st.session_state:
    st.session_state.debug_history = []

pipeline = st.session_state.pipeline
session_id = st.session_state.session_id

# ── Layout ──
col_left, col_right = st.columns([3, 2])

with col_left:
    st.subheader("对话窗口")

    # 渲染历史消息
    for msg in st.session_state.messages:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])
            if msg.get("debug"):
                with st.expander("调试详情", expanded=False):
                    st.json(msg["debug"])

    # 输入框
    if user_input := st.chat_input("请输入您的问题..."):
        st.session_state.messages.append({"role": "user", "content": user_input})

        # 调用 Pipeline
        response = pipeline.process(session_id, user_input)

        # 调试信息
        debug_info = response.debug_info
        st.session_state.debug_history.append(debug_info)

        st.session_state.messages.append({
            "role": "assistant",
            "content": response.answer_text,
            "debug": {
                "rewritten_query": debug_info.get("rewritten_query"),
                "company_names": debug_info.get("company_names"),
                "intent_code": debug_info.get("intent_code"),
                "confidence": debug_info.get("confidence"),
                "need_history": debug_info.get("need_history_response"),
                "referenced_turn": debug_info.get("referenced_turn_id"),
                "history_text_snippet": (
                    debug_info.get("history_text", "")[:200] + "..."
                    if debug_info.get("history_text")
                    else None
                ),
                "action_menu": response.action_menu,
                "recommend_questions": response.recommend_questions,
            },
        })

        # 推荐问题
        if response.recommend_questions:
            st.session_state.messages.append({
                "role": "assistant",
                "content": "💡 " + " | ".join(
                    f"*{q}*" for q in response.recommend_questions
                ),
            })

        st.rerun()

with col_right:
    st.subheader("调试面板")

    tab1, tab2, tab3 = st.tabs(["全局状态", "记忆模块", "处理历史"])

    with tab1:
        try:
            state = pipeline.global_state.get(session_id)
            st.json({
                "session_id": state.get("session_id"),
                "current_turn_id": state.get("current_turn_id"),
                "anchor_customer": state.get("anchor_customer"),
                "need_history_response": state.get("need_history_response"),
                "referenced_turn_id": state.get("referenced_turn_id"),
                "last_turn": state.get("last_turn"),
                "recent_turns": state.get("recent_turns"),
                "guide_state": state.get("guide_state"),
                "answered_intents": state.get("answered_intents"),
            })
        except Exception as e:
            st.error(f"读取失败: {e}")

    with tab2:
        turn_id = st.number_input("查询轮次", min_value=1, value=1, step=1)
        if st.button("查询"):
            record = pipeline.memory_store.get_full_record(session_id, int(turn_id))
            if record:
                st.json(record)
            else:
                st.info("该轮次无记录")

    with tab3:
        st.write(f"共 {len(st.session_state.debug_history)} 轮")
        for i, d in enumerate(reversed(st.session_state.debug_history)):
            with st.expander(f"第 {len(st.session_state.debug_history) - i} 轮: {d.get('intent_code', 'N/A')}"):
                st.json(d)

# ── 侧边栏: 会话管理 ──
with st.sidebar:
    st.header("会话管理")
    st.code(f"Session ID: {session_id}")

    if st.button("新建会话"):
        st.session_state.session_id = f"sess_{hash(str(st.session_state.get('_counter', 0)))}"
        st.session_state.messages = []
        st.session_state.debug_history = []
        st.session_state._counter = st.session_state.get("_counter", 0) + 1
        st.rerun()

    # 场景快速测试
    st.header("场景快速测试")
    scenarios = {
        "S1 省略主语": ["华为的存款情况", "贷款呢？"],
        "S3 代词指代": ["华为的合作情况", "这个客户的信用评级怎么样？"],
        "S5 引导循环": ["那个东西怎么样了", "就是上次说的合作的事", "合作金额"],
        "S8 意图切换": ["华为的存款", "算了，帮我查下管控指标"],
        "S9 客户切换": ["华为的存款多少", "换建行看看"],
    }
    for label, queries in scenarios.items():
        if st.button(label):
            for q in queries:
                st.session_state.messages.append({"role": "user", "content": q})
                response = pipeline.process(session_id, q)
                debug_info = response.debug_info
                st.session_state.debug_history.append(debug_info)
                st.session_state.messages.append({
                    "role": "assistant",
                    "content": response.answer_text,
                    "debug": {
                        "rewritten_query": debug_info.get("rewritten_query"),
                        "intent_code": debug_info.get("intent_code"),
                        "confidence": debug_info.get("confidence"),
                        "need_history": debug_info.get("need_history_response"),
                        "referenced_turn": debug_info.get("referenced_turn_id"),
                    },
                })
            st.rerun()
```

- [ ] **Step 2: 启动应用验证**

Run: `streamlit run app.py`

验证要点：
1. 聊天窗口能正常输入和显示回复。
2. 右侧调试面板显示全局状态、记忆模块内容。
3. 侧边栏场景快速测试按钮可用。
4. 新建会话按钮可用。

---

### Task 16: 场景集成测试

**Files:**
- Create: `tests/test_scenarios.py`

**Interfaces:**
- Consumes: `pipeline.orchestrator.Pipeline`
- Produces: 9 个场景的自动化测试

- [ ] **Step 1: 写 test_scenarios.py**

```python
import tempfile, os
import pytest
from pipeline.orchestrator import Pipeline, CHAT_FALLBACK


@pytest.fixture
def pipeline():
    db = tempfile.mktemp(suffix=".db")
    p = Pipeline(db)
    yield p
    p.global_state.delete("sess")
    os.unlink(db)


def _assert_company_in(result, expected_name):
    """检查 company_names 或 rewritten_query 中是否包含期望的公司名"""
    names = result.debug_info.get("company_names", [])
    rewritten = result.debug_info.get("rewritten_query", "")
    found = expected_name in names or expected_name in rewritten
    assert found, f"Expected '{expected_name}' in company_names {names} or rewritten_query '{rewritten}'"


class TestScenarioS1:
    """省略主语追问"""
    def test_s1(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款情况")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "贷款呢？")
        _assert_company_in(r2, "华为")
        assert r2.debug_info["intent_code"] == "customer_insight.loan"


class TestScenarioS2:
    """省略意图追问"""
    def test_s2(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "腾讯的呢？")
        _assert_company_in(r2, "腾讯")
        # 意图应该继承存款
        assert "deposit" in r2.debug_info["intent_code"]


class TestScenarioS3:
    """代词指代"""
    def test_s3(self, pipeline):
        r1 = pipeline.process("sess", "华为的合作情况")
        assert r1.debug_info["intent_code"] == "customer_insight.cooperation"

        r2 = pipeline.process("sess", "这个客户的信用评级怎么样？")
        _assert_company_in(r2, "华为")
        assert r2.debug_info["intent_code"] == "customer_insight.risk"


class TestScenarioS4:
    """条件追加/修正"""
    def test_s4_append(self, pipeline):
        r1 = pipeline.process("sess", "华为的贷款情况")
        assert r1.debug_info["intent_code"] == "customer_insight.loan"

        r2 = pipeline.process("sess", "只看今年的")
        _assert_company_in(r2, "华为")

    def test_s4_correct(self, pipeline):
        r1 = pipeline.process("sess", "帮我查下农行的存款")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "不是农行，是农商行")
        # 修正后应为农商行，不是农行
        names = r2.debug_info.get("company_names", [])
        rewritten = r2.debug_info.get("rewritten_query", "")
        assert "农行" not in names and "农行" not in rewritten


class TestScenarioS5:
    """引导提问循环"""
    def test_s5(self, pipeline):
        r1 = pipeline.process("sess", "那个东西怎么样了")
        # 应返回澄清问题
        assert len(r1.answer_text) > 0

        r2 = pipeline.process("sess", "就是上次说的那个合作的事")
        # 第二轮可能仍引导或明确
        assert len(r2.answer_text) > 0

        r3 = pipeline.process("sess", "合作金额")
        assert "cooperation" in r3.debug_info["intent_code"]


class TestScenarioS8:
    """意图切换"""
    def test_s8(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "算了，帮我查下管控指标")
        # 管控指标超出客户洞察范围，应变成 unclear 或引导
        assert r2.debug_info["intent_code"] in ("unclear", "chat") or r2.debug_info["confidence"] < 0.6


class TestScenarioS9:
    """客户切换"""
    def test_s9(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款多少")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "换建行看看")
        _assert_company_in(r2, "建设银行")


class TestScenarioS11:
    """引导中断"""
    def test_s11(self, pipeline):
        r1 = pipeline.process("sess", "那个东西怎么样")
        assert len(r1.answer_text) > 0  # 引导

        r2 = pipeline.process("sess", "算了，帮我查下华为的存款")
        # 应直接进入正常业务
        _assert_company_in(r2, "华为")
        assert r2.debug_info["intent_code"] == "customer_insight.deposit"


class TestScenarioS12:
    """中断后回溯"""
    def test_s12(self, pipeline):
        r1 = pipeline.process("sess", "华为的存款情况")
        assert r1.debug_info["intent_code"] == "customer_insight.deposit"

        r2 = pipeline.process("sess", "今天有什么通知吗？")
        # 跑题，应为 chat
        assert r2.debug_info["intent_code"] == "chat"

        r3 = pipeline.process("sess", "刚才那个华为的，贷款也帮我查下")
        _assert_company_in(r3, "华为")
```

- [ ] **Step 2: 运行全部场景测试**

Run: `pytest tests/test_scenarios.py -v`

- [ ] **Step 3: 运行所有测试**

Run: `pytest tests/ -v`

---

## 全局检查清单

完成所有 Task 后，验证以下项目：

- [x] `python -c "from pipeline.orchestrator import Pipeline; print('Import OK')"`
- [x] `pytest tests/ -v` 全部通过
- [x] `streamlit run app.py` 启动正常
- [x] 聊天窗口可正常对话
- [x] 右侧调试面板显示 GlobalState / MemoryStore 实时内容
- [x] 侧边栏 5 个场景快速测试按钮正常工作
- [x] 新建会话按钮重置所有状态

---

# 附录 A：上线后迭代记录

> 初版按 Task 1–16 完成。上线后在真实多轮对话中暴露并修复了若干 bug，并增强了
> 确定性与反幻觉能力。以下按主题记录每项变更的**背景 / 做法 / 涉及文件**。
> 本附录是当前代码的权威描述；正文 Task 里的原始代码清单为初版形态，供追溯。

## A.1 会话生命周期管理

**背景**：`session_id` 曾用计数器生成，新建会话可能复用旧会话状态（修 3d589d6）。

**做法**：
- 新增 `utils/session_id.py`：`new_session_id()` 返回 `sess_` + UUID4 hex，全局唯一。
- `config.py` 增加 `SESSION_TTL_HOURS = 24`、`MAX_GUIDE_ROUNDS = 3`。
- `GlobalState.cleanup(max_age_hours)` 删除创建超时的会话；`MemoryStore.cleanup_orphans()`
  联动清理孤儿记忆；`Pipeline.cleanup_expired_sessions()` 在 `process()` 入口惰性触发。

**涉及文件**：`utils/session_id.py`、`config.py`、`storage/global_state.py`、`storage/memory_store.py`、
`pipeline/orchestrator.py`、`app.py`、`tests/test_session_id.py`、`tests/test_orchestrator.py`。

## A.2 引导上限 2→3 轮 + 引导 prompt 增强

**背景**：真实场景"合作的事"需要 3 轮才收齐 客户名 + 具体业务维度，2 轮过严。

**做法**：
- 上限改为 `MAX_GUIDE_ROUNDS = 3`：第 1 轮问缺失信息 → 第 2 轮给选项 → 第 3 轮给最可能
  客户猜测让用户确认（prompt 要求写出具体公司名，不得臆测）。
- `guide_agent.md` 新增**代指铁律**：未明确客户/业务维度时禁止"该客户/该业务"式代称；
  引导第 2 轮 supplements 为空时不臆造选项。

**涉及文件**：`config.py`、`prompts/guide_agent.md`、`pipeline/guide_agent.py`、`tests/test_orchestrator.py`。

## A.3 代指逃逸检测（referent_check）

**背景**：模型在引导时输出"请问您是想了解该客户的存款情况吗？"——客户根本未落地，
却用"该客户"假装已有对象（代指逃逸），误导用户以为系统记得上下文。

**做法**：
- 新增纯函数 `utils/referent_check.py`：按类别（customer/org/business）匹配定指/近指代称，
  结合 context（supplements / company_names / anchor_customer / org_names）判断是否落地；
  引号内容豁免；刻意排除"他/他们"等高误报词。
- `GuideAgent.guide()` 运行时兜底：LLM 输出含未落地代指 → 用 `SAFE_GUIDE_FALLBACK`
  安全问句替换。

**涉及文件**：`utils/referent_check.py`、`pipeline/guide_agent.py`、`tests/test_guide_agent.py`。

## A.4 客户落地闸门（_customer_grounded）

**背景**：Rewriter 是 LLM，会幻觉补客户名——用户只说"查一下存款的情况"，却重构出
"查询华为技术有限公司的存款情况"，系统于是对未确认客户生成"该客户"式回答。

**做法**：业务回答执行前过闸门，四类信号满足其一才放行（§设计文档 8.2）：
anchor_customer 非空 / 原话点到公司名 / 重构出的 company_names 出现在原话里 / 引导已收 supplements。
`company_names` 必须**出现在用户原话里**才可信；否则回到引导补客户。

**涉及文件**：`pipeline/orchestrator.py`（静态方法 `_customer_grounded`）、`tests/test_orchestrator.py`（TestCustomerGroundingGate）。

## A.5 多意图识别（规则层确定性兜底）

**背景**：LLM 单意图识别对"华为的存款和贷款"只输出第一个意图 deposit，导致回答只答存款。

**做法**：
- `IntentResult` 增加 `intent_codes: list[str]`（按提及顺序）。
- `detect_multi_intents(text)`：扫描 `BUSINESS_KEYWORDS`，按首次出现位置排序去重。
- `recognize()` 合并扫**用户原话 + 重构问句**（`_merge_intent_codes`）——Rewriter 重构时
  可能丢维度（如"风险"），原话兜底补回；仅 ≥2 个业务意图才覆盖 LLM 结果，单意图
  （compare 等）保留 LLM 语义。
- `resolve_sufficient()` / `has_specific_business_dimension()`：引导信息足够时提前放行，
  维度泛化（仅"合作"）时继续引导。

**涉及文件**：`utils/schemas.py`、`pipeline/intent_recognizer.py`、`pipeline/orchestrator.py`、
`pipeline/context_bridge.py`、`tests/test_intent_recognizer.py`、`tests/test_orchestrator.py`。

## A.6 多意图合成回答（execute_multi）

**背景**："华为的存款、贷款、授信和风险"只回 3 块——`execute_multi` 曾设
`MAX_MULTI_INTENTS = 3` 静默截断维度。

**做法**：
- 新增 `prompts/summarizer_multi.md`：要求逐节覆盖全部维度，节标题与输入顺序一致。
- `CustomerInsight.execute_multi()`：各维度 mock 数据拼成 `### 标签\n{data}` 区块进 prompt，
  LLM 一次生成覆盖全部的回答；**移除截断上限**（业务意图最多 6 个，token 可控）。
- Orchestrator 按 `len(intent_codes) >= 2` 路由 execute_multi / execute。

**涉及文件**：`prompts/summarizer_multi.md`、`pipeline/customer_insight.py`、
`pipeline/orchestrator.py`、`tests/test_customer_insight.py`、`tests/test_orchestrator.py`。

## A.7 机构名区分（org_names）

**背景**：场景文档 S6 用"工商银行上海分行/北京分行/浦东支行"，企业与机构混在
`company_names` 里，代指检测无法区分。

**做法**：
- `RewriteResult` 增加 `org_names: list[str]`；Rewriter prompt 增加输出字段 + 主体区分
  约束 + 机构 few-shot 例 8。
- 引导时收集 `guide_state.org_names`，只采信**出现在用户原话里**的机构名（反幻觉，
  与 A.4 同思路）；传给 `guide()` 供代指兜底绑定机构代称。

**涉及文件**：`utils/schemas.py`、`pipeline/rewriter.py`、`prompts/rewriter.md`、
`pipeline/orchestrator.py`、`pipeline/guide_agent.py`、`tests/test_rewriter.py`、`tests/test_guide_agent.py`。

## A.8 简称归一化

**背景**：场景文档用"换建行看看""工行"，mock 数据以全称（建设银行/工商银行）建表，
"建行"无法解析到 C004。

**做法**：`CUSTOMER_TO_ID` 维护全称+简称别名映射到同一 ID；测试侧
`tests/assert_helpers.py` 提供 `customer_ids()` + `assert_company_in()`，断言先做
字面/子串匹配、再做 ID 归一化匹配。

**涉及文件**：`data/mock_data.py`、`tests/assert_helpers.py`、`tests/test_assert_helpers.py`、
`tests/test_scenarios.py`、`tests/test_orchestrator.py`。

## A.9 数据模型变更汇总

| dataclass | 新增字段 | 说明 |
|-----------|---------|------|
| `RewriteResult` | `org_names: list[str]` | 机构名，与 company_names 分开 |
| `IntentResult` | `intent_codes: list[str]` | 多意图列表（按提及顺序） |
| `ExecutionContext` | `intent_codes: list[str]` | execute_multi 用 |

## A.10 调试面板与测试配套

- `app.py` 调试详情新增 `intent_codes`、`org_names` 展示；场景快速测试 S5 更新为
  "那个东西怎么样了 / 格力，和它家合作的事 / 合作金额"。
- 测试函数由初版约 40 增至 **106**：新增多意图识别、execute_multi 不截断、
  客户落地闸门、代指检测、会话清理、简称归一化等用例。

---

# 附录 B：已知缺口与后续建议（未做）

1. **referent_check supplements 误放行**：customer 落地判定 `bool(supplements)` 把非客户
   补充词（如 `["合作"]`）当作客户已落地，存在误放行风险；因会误伤非 mock 客户场景暂保留。
2. **Rewriter LLM 丢维度**：已用"原话兜底"缓解，但 Rewriter 本身的非确定性仍是该类问题源头。
3. **跨客户配对 / compare**：多意图目前限同客户多维度；跨客户配对比较未做（用户明确暂缓）。
4. **LLM-as-judge 方案三**：人员/报表/纯指示代词实体层检测未启用（用户明确暂缓）。
