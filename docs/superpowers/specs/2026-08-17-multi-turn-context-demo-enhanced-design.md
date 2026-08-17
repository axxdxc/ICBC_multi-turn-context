# 多轮上下文 Demo 增强设计

长期记忆（用户画像型） · 客户点选智能体 · 菜单跳转（静态/规则） · 行级权限隔离 · PipelineResponse V2

- 日期：2026-08-17（v0.2 合并 8 项调整）
- 状态：已确认设计方向，规格自审后待冻结
- 上游输入：`E:\工行实习相关\进展\第四周\菜单跳转.drawio` / `岗位智能体.drawio` / `客户洞察.drawio` 三张流程图
- 现有基线：`2026-07-30-multi-turn-context-demo-design.md`（V1 设计）、`参考资料\岗位智能体多轮上下文技术方案文档_V2.md`（生产 V2 参考）

---

## 1. 背景与目标

当前 demo 已验证：问题重构（Rewriter）、四级意图识别（IntentRecognizer）、全局状态（GlobalState）、短期记忆（MemoryStore）、引导补全（GuideAgent）、客户洞察（CustomerInsight）、多意图合成、代指逃逸校验、规则推荐。

本次升级对照三张生产流程图，**补充关键缺失机制**（非生产级复制），交付物为**汇报演示**：

1. **长期记忆**：用户画像型（跨会话），仅作客户候选**弱排序**信号，永不自动写 `anchor_customer`。
2. **客户点选智能体**：意图与业务维度明确、客户名歧义时的候选展示与用户确认；多槽位采用**顺序消歧**。
3. **菜单跳转机制**：静态/规则实现（场景码注册表 + 标签知识库 + 结构化 Action），业务层不生成 URL。
4. **行级权限隔离**：`user_id + allowed_customer_ids`，**defense-in-depth**（Resolver 前置过滤 + 数据读取层二次校验）。
5. **PipelineResponse V2**：稳定的响应契约（`interaction_state` 为枚举）。
6. **演示脚本**：按三张图组织，逐条演示。

**明确不做**（YAGNI）：Planner + 并行请求、日志监控插件、复杂 RBAC、LLM 生成推荐问题、引入 LangGraph、前端大改、SQLite 历史迁移。保留现有手动 Pipeline 编排。

---

## 2. 设计原则（约束，实现须遵守）

1. **保留手动 Pipeline**，不引入 LangGraph，避免 Demo 过度工程。
2. **长期记忆只作客户候选弱排序依据**，永不自动写入 `anchor_customer`。`anchor_customer` 必须来自：本会话明确点名客户 / 用户点选确认 / 已有会话锚点。排序原则**名称匹配优先，LT 仅作弱信号**。
3. **`CustomerResolver` 职责收敛**：只负责实体匹配、别名归一、权限过滤，输出 `RESOLVED / AMBIGUOUS / MISSING / NOT_FOUND / ACCESS_DENIED`。**不依赖 LongTermMemory**（P2 可独立实现，P4 再给 Selector 注入 LT ranking）。
4. **`CustomerSelector` 职责收敛**：只负责 AMBIGUOUS 候选排序（含 LT 加权）、候选展示、用户选择解析。存在 `pending_selection` 时，下一轮优先解析「第二个 / 某某客户 / 点击事件 / ABC 字母」，不重新经过 Rewriter 与 IntentRecognizer；支持用户中途放弃点选、提出新问题。多槽位歧义时**顺序消歧**：先确认第一个 slot，再处理下一个，不同时展示多个 Selector。
5. **`pending_selection` 保存完整上下文**（原始 query、rewritten query、intent_codes、目标槽位、候选），确认后恢复并继续执行原任务。
6. **修复现有 customer grounding**：不再用 `bool(supplements)` 判断客户落地；补充信息结构化，客户槽位为 `customer_slots: list[CustomerSlot]`（支持 compare / 多客户场景），机构、业务维度同样结构化表达。
7. **数据权限只做最核心的行级隔离**，不做复杂 RBAC，但采用 **defense-in-depth**：`CustomerResolver` 是**客户实体解析的统一入口**（前置过滤一次），但数据读取层（CustomerInsight / Mock Data Repository）在按 `customer_id` 读业务数据**前再次校验 AccessScope**；GlobalState、MemoryStore、LongTermMemory 按 `user_id` 隔离。模糊候选列表只返回有权限客户；明确查询无权限客户统一返回无权限提示。
8. **GlobalState 与 MemoryStore 升级为 `user_id + session_id` 隔离**，避免不同模拟客户经理读到彼此会话和记忆。
9. **LongTermMemory 只在「客户确定 + 意图确定 + CustomerInsight 成功回答」后更新**；引导、候选展示、失败、越权都不写入，避免画像污染。计数口径见 4.3。
10. **SceneJump 不让业务层生成 URL**：Runtime 核心只产出 `SceneAction(scene_code, params, ...)`；Streamlit 若仍需旧 `action_menu`，经独立的 **LegacyActionMenuAdapter** 兼容层转换；未来 React/Vue 接入可直接删除兼容层。
11. **`recommended_questions` 第一版规则生成**，不引入额外 LLM。
12. **设计稳定 `PipelineResponse V2`**：至少含 `interaction_state / answer / selection / actions / recommended_questions`；`interaction_state` 为枚举。Streamlit 暂不大改（仅必要增量），等 Runtime 与 Response Contract 稳定后再更新前端。
13. **Orchestrator 拆阶段**：加载上下文 → pending 交互 → NLU → 客户解析 → 路由 → 执行 → 后处理 → 持久化；仍保持手动 Pipeline，不把逻辑堆进一个巨大的 `process()`。
14. **冲突边界**按第 8 节规则判定。

---

## 3. 数据与实体

### 3.1 CustomerRegistry（新增 `data/customer_registry.py`，客户实体唯一 source of truth）

**实体模型分层**：

- `CustomerEntity`（被服务的企业客户）→ 进 CustomerRegistry。字段：`customer_id + name + aliases + region`。
- `OrganizationEntity`（银行自身分行/支行/网点，如「工商银行上海分行」）→ **不进 CustomerRegistry**，继续走现有 `org_names` 通道（参考流程图机构维度；本 demo 通常为空）。

**`customer_id` 是稳定主键**：C001～C006 ID 保持稳定不变；银行客户（工行/建行/农行）仅替换**实体资料**（名称/别名），不改 ID。Mock 业务数据按 `customer_id` 关联，不把客户名作为业务数据主键 → 以后改名不影响业务数据。

| entity_id | name | aliases | region | 权限说明 |
|---|---|---|---|---|
| C001 | 华为技术有限公司 | 华为 | 深圳 | U1001 有权 |
| C002 | 比亚迪股份有限公司 | 比亚迪 | 深圳 | U1001 有权 |
| C003 | 中国中车股份有限公司 | 中车 | 北京 | **原「工商银行/工行」改名，ID 不变**；U1001 无权限 |
| C004 | 中国远洋海运集团有限公司 | 中远海运 | 上海 | **原「建设银行/建行」改名，ID 不变**；U1001 无权限 |
| C005 | 腾讯科技 | 腾讯 | 深圳 | U1001 有权 |
| C006 | 中国第一汽车集团有限公司 | 一汽 | 长春 | **原「农业银行/农行」改名，ID 不变**；U1001 有权 |
| C007 | 格力电器珠海 | 格力 / 珠海格力 | 珠海 | **新增**；「格力」多法人歧义；LT 预置常看 |
| C008 | 格力电器武汉 | 格力 / 武汉格力 | 武汉 | **新增**；「格力」多法人歧义 |
| C099 | XX公司 | — | — | 保留占位 |

**歧义场景的架构定义**：候选歧义优先设计为**「同一集团/简称导致的多法人实体」**（如格力集团下的珠海格力 C007 与武汉格力 C008 共用简称「格力」），而非两个互不相干的重名公司。架构上即「集团/简称导致的多法人候选」。

**导出接口**：
- `ALIAS_TO_CANDIDATES: dict[str, list[str]]` —— 每个别名 → 候选实体 id 列表（「格力」→ `[C007, C008]`）。
- `ENTITY_BY_ID: dict[str, CustomerEntity]`。
- `resolve_alias(name) -> list[str]` —— 统一解析入口（名称/简称/别名 → `customer_id` 候选）。
- `CUSTOMER_TO_ID: dict[str, str]` —— 派生兼容映射：仅含「唯一候选」别名（`格力` 因歧义不在其中），保持既有消费者（`tests/assert_helpers.py`、`utils/referent_check.py`、grounding 启发式）可用。
- `USER_PERMISSIONS: dict[str, set[str]]` —— **只保存 `customer_id`**：`U1001: {C001, C002, C005, C006, C007, C008}`（C003/C004 无权限）；`U1002: {C003, C004}`（演示跨客户经理隔离）。

**Mock 业务数据归一**：`MOCK_DATA_MAP` 增加 `customer_id` 维度（或以 `{customer_id: {intent_code: data}}` 组织），客户名称不再作为业务数据主键；查询先按 `customer_id` 取数，再填充名称占位符。

### 3.2 LongTermMemory 画像预置（U1001）

```json
{
  "frequent_customers": [{"customer_id": "C007", "customer_name": "格力电器珠海", "count": 8, "last_used_at": "..."}],
  "frequent_dimensions": [{"intent_code": "customer_insight.deposit", "count": 6},
                          {"intent_code": "customer_insight.cooperation", "count": 5}]
}
```

`get_profile` / `rank_candidates` 返回内容**必须与当前 `allowed_customer_ids` 再次求交集**（防历史权限变化导致旧画像泄漏，见原则 7）。

---

## 4. 模块职责

### 4.1 CustomerResolver（新增 `pipeline/customer_resolver.py`）—— 原则 3、6、7

- **职责（收敛）**：客户实体解析的统一入口。输入客户提及 + `user_id`，输出每槽位的解析状态。**不排序（排序属 Selector）、不写状态、不读业务数据、不依赖 LongTermMemory**。
- **输出状态**：
  - `RESOLVED` → `{customer_id, customer_name}`
  - `AMBIGUOUS` → 权限过滤后的候选列表（**不含 LT 排序**，按注册表顺序/名称匹配度）
  - `MISSING` → 未提及客户
  - `NOT_FOUND` → 提及但无实体匹配
  - `ACCESS_DENIED` → 唯一命中但不在 `allowed_customer_ids`
- **判定顺序**：别名归一（`resolve_alias`）→ 候选命中 → 权限过滤 → 状态输出。
- **边界：AMBIGUOUS 但权限过滤后候选为空**（如 U1002 说「格力」，双候选都无权）→ 视为 `ACCESS_DENIED`，返回统一无权限提示，不展示候选。
- **权限定位（defense-in-depth）**：Resolver 做**前置过滤**，但不是唯一闸门；数据读取层仍须二次校验（见 4.4 与原则 7）。

### 4.2 CustomerSelector（新增 `pipeline/customer_selector.py`）—— 原则 4、5

- **触发条件**：某客户槽位 `AMBIGUOUS` **且** 业务维度已具体（`has_specific_business_dimension` 为真）。维度模糊（如仅「合作」）→ 交给 GuideAgent，不抢。
- **排序**：`rank_candidates(候选, user_id)` —— 名称匹配优先（`resolve_alias` 命中度/全称匹配），LT 仅作**弱排序**加权（P4 注入；P2/P3 阶段先无 LT，顺序消歧仍可用）。**永不写 anchor**。
- **`open_selection(...)`**：把 `PendingSelection` 写入 GlobalState（含候选、slot 定位、完整 query/intent_codes 上下文），返回 `SelectionPrompt`（候选带 A/B/C 标签）。
- **`resolve_next(input, state)`**：下一轮入口，输出三选一：
  1. **命中选择** → 恢复原任务；
  2. **新提问** → 清空 pending，按新问题走正常流程；
  3. **模糊** → 保留 pending，返回「请选择或继续提问」。
- **选择答案识别**（规则，无 LLM）：`A/B/C` 字母、`1/2/3` 数字、`第X个`、候选名（含简称子串）、`就选X`。
- **顺序消歧**：多槽位歧义时一次只弹出一个 Selector；确认当前槽位后若仍有歧义槽位，继续弹下一个。
- **恢复执行**：命中「选择答案」后，对 `pending_selection.rewritten_query` 重新做**确定性** Resolver 解析补齐各客户槽位（不经过 Rewriter/IntentRecognizer），目标槽位（`target_slot_id`）强制使用已选实体；再带完整 intent_codes 走执行（多意图 `execute_multi` / compare 保真）。
- 不消耗 `guide_state.round`（点选与引导独立）。

### 4.3 LongTermMemory（新增 `storage/long_term_memory.py`）—— 原则 2、9

- **存储**：`long_term_memory(user_id TEXT PRIMARY KEY, profile_json TEXT)`。
- **画像结构**：`frequent_customers[{customer_id, customer_name, count, last_used_at}]` + `frequent_dimensions[{intent_code, count, last_used_at}]`。
- **接口**：`get_profile(user_id)`（读）、`touch(user_id, customer_ids, intent_codes)`（写）、`rank_candidates(user_id, entity_ids)`（排序，须与 `allowed_customer_ids` 求交集）。
- **计数口径**（一次成功执行）：
  - 单客户 + 单意图：`customer +1`，`dimension +1`。
  - 单客户 + 多意图：**customer 只 +1**，各成功 dimension 分别 +1。
  - compare 多客户：每个**实际成功查询**的 customer 各 +1；dimension 按成功业务维度计数。
  - 禁止因一次 `execute_multi` 含多 intent 就把同一 customer 重复累计。
- **写入口约束**：仅在「解析成功 + 意图确定 + CustomerInsight 成功返回」后由 persist 阶段调用。引导、候选展示、失败、越权一律不写（原则 9）。
- **读接口**：只供 CustomerSelector 做弱排序（Resolver 不依赖 LT，见原则 3）。

### 4.4 数据读取层 / AccessScope 二次校验（改造 `pipeline/customer_insight.py`，新增 `data/` 仓储层）—— 原则 7

- 新增 Mock Data Repository（或 CustomerInsight 内部方法）：**按 `customer_id` 读取业务数据前再次校验 `user_id ∈ allowed(customer_id)`**。
- 与 Resolver 的配合：Resolver 前置过滤一次（决定路由与提示），Repository 二次校验（defense-in-depth）。即使调用方绕过 Resolver 直接取数，越权数据也不会被读取。
- `execute / execute_multi / compare` 对每个目标客户逐一校验；越权即抛/返回 `ACCESS_DENIED`，不产生回答内容、不写 anchor/LT。

### 4.5 SceneJump + LegacyActionMenuAdapter（新增 `pipeline/scene_jump.py`）—— 原则 10

- **场景码注册表** `SCENE_REGISTRY`：`intent_code → scene_code`（如 `customer_insight.deposit → GS014 客户洞察-存款页`，其余同理）。
- **优先级判定**：多意图取主场景（`compare > risk > 主意图`）；cooperation 概览/下钻各一场景。
- **标签知识库** `TAG_KB`：`intent_code → tab 参数`。
- **`build_action(...) → SceneAction{scene_code, params:{customer_id, tab, source_page}}`**——Runtime 核心**只产 SceneAction，内部禁止生成 URL**。
- **LegacyActionMenuAdapter**（独立兼容层）：把 `SceneAction` 转换为旧 `action_menu` 字段（如 `{"enable_jump": true, "menu_title": "...", "target_url": "system://customer_detail?id=...&tab=..."}`）供当前 Streamlit 消费。未来 React/Vue 接入时直接删除该层。
- **改造 summarizer prompt**：删除「Action Menu 格式」段，LLM 不再生成 `ACTION_MENU`。

### 4.6 Orchestrator 重构（改造 `pipeline/orchestrator.py`）—— 原则 1、13

```
process(user_id, session_id, raw_query, selection=None)
  ├─ _load_context(user_id, session_id)       所有权校验 + 状态加载 + LT 画像读取
  ├─ _pending_interaction(...)                存在 pending_selection 时先解析本轮输入
  ├─ _nlu(rewrite + intent)                   现有 Rewriter → IntentRecognizer
  ├─ _customer_resolution(...)                Resolver 逐槽位解析 → customer_slots
  ├─ _route(...)                              chat / guidance / selection / denied / execute
  ├─ _execute(...)                            ContextBridge → CustomerInsight（Repository 二次校验）
  ├─ _post_process(...)                       SceneJump.build_action + LegacyAdapter + 规则推荐
  └─ _persist(...)                            MemoryStore + GlobalState + 成功时 LT.touch
```

签名保持向后兼容：`process(self, session_id, raw_query, user_id="U1001", selection=None)`。

### 4.7 存储隔离迁移（改造 `storage/global_state.py`、`storage/memory_store.py`）—— 原则 7、8

```sql
global_state:      PRIMARY KEY (user_id, session_id)             -- 新增 user_id 列
memory_store:      PRIMARY KEY (user_id, session_id, turn_id)    -- 新增 user_id 列
long_term_memory:  PRIMARY KEY (user_id)                         -- 新表
```

- `GlobalState.get/update/delete`、`MemoryStore.save/get_*` 增加 `user_id` 入参；`get` 执行所有权校验（无该 user 的记录即视为新会话）。
- **SQLite 不做历史迁移**（原则 8/调整）：仅 Mock Demo，允许删除旧 `demo_state.db` 后按 V2 Schema 重建；实施计划中明确此操作，不做复杂 migration。

---

## 5. 状态 / Schema

### 5.1 InteractionState 枚举 + PipelineResponse V2（原则 12）

```python
class InteractionState(str, Enum):
    NORMAL = "NORMAL"
    AWAITING_GUIDANCE = "AWAITING_GUIDANCE"
    AWAITING_CUSTOMER_SELECTION = "AWAITING_CUSTOMER_SELECTION"
    ACCESS_DENIED = "ACCESS_DENIED"
    NOT_FOUND = "NOT_FOUND"
    CHAT = "CHAT"
    EXHAUSTED = "EXHAUSTED"
    ERROR = "ERROR"

@dataclass
class PipelineResponse:
    interaction_state: InteractionState
    answer_text: str
    selection: SelectionPrompt | None = None
    actions: list[SceneAction] = field(default_factory=list)
    recommended_questions: list[str] = field(default_factory=list)
    action_menu: dict = field(default_factory=dict)   # V1 兼容，由 LegacyActionMenuAdapter 填充
    debug_info: dict = field(default_factory=dict)
```

### 5.2 相关 dataclass（`utils/schemas.py`）

```python
@dataclass
class CustomerSlot:                       # 每客户槽位（支持 compare / 多客户）
    slot_id: str                          # e.g. "slot_1"
    status: str                           # RESOLVED|AMBIGUOUS|MISSING|NOT_FOUND|ACCESS_DENIED
    customer_id: str | None = None
    customer_name: str | None = None
    source: str | None = None             # explicit|selection|anchor|guide

@dataclass
class ResolutionResult:                   # 每槽位解析结果
    slot_id: str
    status: str
    customer_id: str | None = None
    customer_name: str | None = None
    candidates: list[dict] = field(default_factory=list)   # [{customer_id, customer_name}]

@dataclass
class SelectionPrompt:
    selection_id: str
    slot_id: str
    candidates: list[dict]                # [{label:"A", customer_id, customer_name, display_name}]
    message: str

@dataclass
class SceneAction:
    scene_code: str                       # e.g. "GS014"
    params: dict                          # {"customer_id": "C001", "tab": "deposit", "source_page": "..."}

@dataclass
class PendingSelection:                   # 存入 GlobalState.pending_selection
    selection_id: str
    target_slot_id: str                   # 本次要消歧的槽位
    candidates: list[dict]                # [{label, customer_id, customer_name, display_name}]
    original_query: str
    rewritten_query: str
    intent_code: str
    intent_codes: list[str]
```

### 5.3 GlobalState 新增字段

```json
{
  "customer_slots": [
    {"slot_id": "slot_1", "status": "RESOLVED", "customer_id": "C001",
     "customer_name": "华为", "source": "explicit"}
  ],
  "pending_selection": {
    "selection_id": "...", "target_slot_id": "slot_2",
    "candidates": [...], "original_query": "...", "rewritten_query": "...",
    "intent_code": "...", "intent_codes": [...]
  }
}
```

`guide_state.supplements` 保留（既有 prompt/测试兼容），但 **grounding 判定改用 `customer_slots`**（原则 6）。

---

## 6. Pipeline 时序（原则 13）

```
process(user_id, session_id, raw_query, selection=None)
  ├─ ① _load_context        所有权校验 + 状态 + LT 画像
  ├─ ② _pending_interaction 有 pending → 解析本轮输入
  │     ├─ 命中选择答案(ABC/数字/第X个/名字/就选X) → 标记目标槽位 RESOLVED → 跳 ④
  │     ├─ 判定新提问（含新业务维度词/可解析新客户）→ 清空 pending，继续
  │     └─ 模糊 → 保留 pending，返回“请选择或继续提问”
  ├─ ③ _nlu                 Rewriter → IntentRecognizer（现状不变）
  ├─ ④ _customer_resolution Resolver 逐槽位解析 → customer_slots
  │     ├─ 存在 AMBIGUOUS 槽位（顺序消歧：取第一个）且维度具体 → 开点选（返回 selection）
  │     ├─ ACCESS_DENIED       → 返回 denied 提示（不落 anchor/LT）
  │     ├─ MISSING / NOT_FOUND → 走引导
  │     └─ 全部 RESOLVED       → 继续
  ├─ ⑤ _execute              ContextBridge → CustomerInsight（Repository 按 customer_id 二次校验）
  ├─ ⑥ _post_process         SceneJump.build_action + LegacyAdapter + 规则推荐
  └─ ⑦ _persist              MemoryStore(user+session) + GlobalState
                             + 仅成功时 LT.touch（原则 9）
```

**点选恢复路径**：第 ② 步命中「选择答案」→ 目标槽位写已选实体 → 对 `pending_selection.rewritten_query` 重新过**确定性** Resolver 补齐其余槽位 → 若仍有歧义槽位则继续弹下一个 Selector（顺序消歧）→ 全部解析后构建执行上下文执行（不过 Rewriter/IntentRecognizer）→ 写回（anchor=所选客户，source=selection）并 LT.touch。

**顺序消歧循环**：多槽位歧义时，`customer_slots` 中已解析槽位持久化在 GlobalState；每轮只弹一个 `pending_selection`（`target_slot_id` 指向首个未解析歧义槽位）。

---

## 7. 冲突边界判定规则（原则 14）

| 边界 | 规则 |
|---|---|
| Guide vs Selector 优先级 | 维度已具体 + 客户槽位 AMBIGUOUS → **Selector**；其余模糊（无客户/无维度/意图不清）→ **Guide**。Selector 不消耗引导轮 |
| pending_selection 时突然换问题 | 解析门先试「字母/数字/第X个/名字/就选X」；命中恢复原任务；输入含新业务维度词或可解析新客户 → 清空 pending 当新问题处理；否则保留 pending 追问 |
| 多意图 + 多客户候选 | **顺序消歧**：一次只弹一个 Selector；`customer_slots` 持久化已解析槽位；pending 存完整 intent_codes，全部解析后恢复 `execute_multi` / compare 保真 |
| anchor vs 长期记忆 | LT 只参与候选**弱排序与展示**，永不写 anchor；新点名 / 点选确认才更新 anchor |
| 权限（defense-in-depth） | Resolver 前置过滤（路由/提示）；数据读取层（Repository）按 customer_id **二次校验** AccessScope；LT 读接口与 `allowed_customer_ids` 求交集防旧画像泄漏；模糊候选只展示有权限客户；compare 逐客户校验；调试面板按 user 隔离 |
| 越权/失败污染 | MemoryStore 记每轮（审计，带 user_id）；GlobalState 对 denied/not_found **不写 anchor、不加 answered_intents**；LT 仅成功更新 |
| 存量能力影响 | 多意图：pending 带 intent_codes 保真；历史回溯：referenced_turn_id 流程不变、会话按 user 归位；简称归一化：收敛进 CustomerRegistry（现有别名全保留）；引导中断：点选不碰 guide_state |

---

## 8. 交互设计（app.py）

- **点选**：对话区渲染候选按钮（A/B/C 标签）+ 文本兜底。按钮点击经 `selection` 参数传入 Pipeline；文本输入「A / 2 / 第X个 / 候选名 / 就选X」走 `_pending_interaction` 解析。多槽位歧义按顺序逐次弹出。
- **用户切换**：侧边栏 `st.selectbox` 切换 U1001 / U1002，演示行级隔离（U1002 只有 C003/C004）。
- **调试面板**：
  - 新增「长期记忆」tab：展示当前 user 画像与候选排序结果（含与 allowed 交集后的展示）。
  - 新增「菜单跳转」tab：展示 SceneJump 产出的 `scene_code + params` 链路与 LegacyAdapter 转换结果。
  - 全局状态 tab：新增 `customer_slots`、`pending_selection` 展示。
- **Session 管理**：`new_session_id()` 维持；按 `user_id` 归位会话。
- **范围边界（原则 12）**：以上为新增功能所需的**增量 UI**，不改写既有对话/调试交互；Response Contract 迁移（前端改用 `actions`/`interaction_state` 渲染）留待 Runtime 稳定后，当前前端继续消费 V1 兼容字段（`action_menu`/`recommend_questions`/`debug_info`）。

---

## 9. 分阶段实施步骤（每阶段可独立测试、可交付；总体顺序不变）

| 阶段 | 内容 | 验证 |
|---|---|---|
| P0 | **Mock Customer Domain Normalization**：新建 `CustomerRegistry`（customer_id 稳定主键、C001～C006 ID 不变）；银行客户改名（C003→中车 / C004→中远海运 / C006→一汽，仅实体资料）；Mock 业务数据改为按 `customer_id` 关联；`USER_PERMISSIONS` 只存 id；格力多法人歧义实体；既有测试按业务语义重设计（见 §10） | 现有测试按新语义回归绿 |
| P1 | 存储隔离：global_state/memory_store 加 user_id（删旧 db 重建，不做迁移）；PipelineResponse V2 + InteractionState 枚举（兼容字段）；`process()` 拆阶段骨架（行为不变） | 全量测试绿 |
| P2 | CustomerResolver（独立实现，**不依赖 LT**）+ `customer_slots` 落地改造（原则 6）；MISSING / ACCESS_DENIED / AMBIGUOUS 路由 | 新增 Resolver 单测 |
| P3 | CustomerSelector + `pending_selection` + **顺序消歧** + app.py 点选按钮/用户切换 | 点选场景测试 |
| P4 | LongTermMemory + 预置格力画像 + **Selector 注入 LT 弱排序** + 计数口径 + 调试 tab | LT 单测 |
| P5 | SceneJump + LegacyActionMenuAdapter + summarizer 去 URL + 数据读取层二次校验 + 菜单跳转调试 tab | 菜单跳转场景 |
| P6 | 演示脚本（三图对应）+ 新场景（点选/越权/长期记忆）+ 全量回归 | 全量测试绿 |

> 注：P5 把「数据读取层二次校验」与 SceneJump 同阶段，因两者都落在 execute/post 链路；Repository 访问校验若想更早，可前置到 P2。

---

## 10. 测试影响与新增清单

**原则（调整 5）**：银行客户改名**不做机械文本替换**（「农行→一汽、建行→中车」），保留各测试**原本的业务语义**，用新实体重新设计合理案例，覆盖：简称归一化、客户切换、实体纠正、多候选消歧。

**受影响既有测试（按语义重设计）**：

| 测试 | 原语义 | 重设计（保持语义） |
|---|---|---|
| `tests/test_assert_helpers.py` 归一化 | 建行↔建设银行 | 换用新企业简称↔全称（中车↔中国中车 / 一汽↔中国第一汽车 / 中远海运↔中国远洋海运） |
| `tests/test_orchestrator.py` grounding 别名兜底 | 「农行的存款」落地 | 「一汽的存款」落地（C006，有权） |
| `tests/test_orchestrator.py` 客户切换 | 「换建行看看」→ 建设银行 | 「换中车看看」→ 中国中车（归一化断言保留） |
| `tests/test_scenarios.py` 实体纠正 | 「农行」/「农商行」 | 「中车」/「中远海运」（同「中」前缀，保留纠正语义） |
| `tests/test_scenarios.py` 客户切换 | 「换建行看看」→ 建设银行 | 「换中车看看」→ 中国中车 |
| `scenarios.py` S9 | 「换建行看看」 | 「换中车看看」 |

**格力双实体影响的既有引用**：

| 位置 | 原语义 | 调整 |
|---|---|---|
| `tests/test_orchestrator.py` `test_specific_business_dimension_executes` | 「格力，合作金额」直接执行 | 期望触发点选（多法人歧义） |

**新增测试**：
- CustomerRegistry：别名归一（含多法人歧义）、`resolve_alias`、`CUSTOMER_TO_ID` 派生兼容、权限只存 id。
- CustomerResolver：RESOLVED / AMBIGUOUS / MISSING / NOT_FOUND / ACCESS_DENIED / 歧义候选为空降级 / 不依赖 LT。
- CustomerSelector：选择答案识别（ABC/数字/第X个/名字/就选X）；恢复执行不经过 rewriter；新提问清空 pending；模糊保留 pending；放弃点选；**顺序消歧**（多槽位逐次弹选）。
- LongTermMemory：成功才 touch；**计数口径**（单客户多意图 customer 只 +1、compare 多客户各 +1）；越权/失败/引导不写；跨会话累计；读接口与 allowed 求交集。
- SceneJump + LegacyActionMenuAdapter：intent→scene_code；多意图主场景；cooperation 概览/下钻区分；**不含 URL**；Adapter 转换旧字段。
- 数据读取层二次校验：绕过 Resolver 直接取数时越权数据不可读；compare 逐客户校验。
- 权限隔离：U1002 查 C003 正常、查 C001 拒绝；越权不写 anchor/LT/answered_intents。
- PipelineResponse V2 字段与 InteractionState 枚举完整性。

---

## 11. 演示脚本大纲（P6 交付物）

按三张流程图组织：

1. **岗位智能体**：开场 → 长期记忆画像展示（预置格力，含计数口径）→ 用户问「格力，合作金额」→ 点选（多法人候选，LT 弱排序珠海在前）→ 确认 → 客户洞察回答 → LT 计数+1（customer 一次）。
2. **客户洞察**：多意图合成（单客户多意图不重复计 LT）、历史回溯（S1 省略主语 / S3 代词指代）、客户切换（S9 换中车）、引导补全（S5）、顺序消歧（双客户对比含两个歧义槽位时逐次点选）。
3. **菜单跳转**：回答后 SceneJump 产出 `scene_code + params`（无 URL），调试面板展示全链路（场景码→优先级→标签→参数组装）与 LegacyAdapter 转换。
4. **权限隔离（defense-in-depth）**：U1001 查「中车的存款」→ Resolver 前置拒绝（无权限提示，不写 anchor/LT）；切换 U1002 可查中车、查华为被拒；调试面板展示 Repository 二次校验。

---

## 12. 修订记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v0.1 | 2026-08-17 | 初稿：基于 14 条原则 + 3 决策（格力双实体、银行客户改名、点选 ABC 文本兜底） |
| v0.2 | 2026-08-17 | 合并 8 项调整：customer_slots 多槽位+顺序消歧；Resolver/Selector 职责分离（LT 移出 Resolver）；defense-in-depth 权限；LegacyActionMenuAdapter；P0 改为 Mock Customer Domain Normalization（ID 稳定、customer_id 关联业务数据、CustomerEntity/OrganizationEntity 分层）；InteractionState 枚举；LT 计数口径；SQLite 不做迁移 |
