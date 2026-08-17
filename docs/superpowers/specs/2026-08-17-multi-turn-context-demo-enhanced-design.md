# 多轮上下文 Demo 增强设计

长期记忆（用户画像型） · 客户点选智能体 · 菜单跳转（静态/规则） · 行级权限隔离 · PipelineResponse V2

- 日期：2026-08-17
- 状态：已确认设计方向，待用户审阅规格
- 上游输入：`E:\工行实习相关\进展\第四周\菜单跳转.drawio` / `岗位智能体.drawio` / `客户洞察.drawio` 三张流程图
- 现有基线：`2026-07-30-multi-turn-context-demo-design.md`（V1 设计）、`参考资料\岗位智能体多轮上下文技术方案文档_V2.md`（生产 V2 参考）

---

## 1. 背景与目标

当前 demo 已验证：问题重构（Rewriter）、四级意图识别（IntentRecognizer）、全局状态（GlobalState）、短期记忆（MemoryStore）、引导补全（GuideAgent）、客户洞察（CustomerInsight）、多意图合成、代指逃逸校验、规则推荐。

本次升级对照三张生产流程图，**补充关键缺失机制**（非生产级复制），交付物为**汇报演示**：

1. **长期记忆**：用户画像型（跨会话），仅作客户候选排序依据。
2. **客户点选智能体**：意图与业务维度明确、客户名歧义时的候选展示与用户确认。
3. **菜单跳转机制**：静态/规则实现（场景码注册表 + 标签知识库 + 结构化 Action）。
4. **行级权限隔离**：`user_id + allowed_customer_ids`，全链路受控。
5. **PipelineResponse V2**：稳定的响应契约。
6. **演示脚本**：按三张图组织，逐条演示。

**明确不做**（YAGNI）：Planner + 并行请求、日志监控插件、复杂 RBAC、LLM 生成推荐问题、引入 LangGraph、前端大改。保留现有手动 Pipeline 编排。

---

## 2. 设计原则（14 条约束，实现须遵守）

1. **保留手动 Pipeline**，不引入 LangGraph，避免 Demo 过度工程。
2. **长期记忆只作客户候选排序依据**，永不自动写入 `anchor_customer`。`anchor_customer` 必须来自：本会话明确点名客户 / 用户点选确认 / 已有会话锚点。
3. **新增 `CustomerResolver`** 统一客户实体解析，输出 `RESOLVED / AMBIGUOUS / MISSING / NOT_FOUND / ACCESS_DENIED`，消歧逻辑不堆进 Orchestrator。
4. **`CustomerSelector` 只负责多候选展示与用户确认**。存在 `pending_selection` 时，下一轮优先解析「第二个 / 某某客户 / 点击事件 / ABC 字母」，不重新经过 Rewriter 与 IntentRecognizer；同时支持用户中途放弃点选、提出新问题。
5. **`pending_selection` 保存完整上下文**（原始 query、rewritten query、intent_codes、候选、目标槽位），确认客户后直接恢复并继续执行原任务。
6. **修复现有 customer grounding**：不再用 `bool(supplements)` 判断客户落地；客户、机构、业务维度等补充信息结构化（`customer_slot`）。
7. **数据权限只做最核心的行级隔离**，不做复杂 RBAC。所有客户查询、CustomerResolver、CustomerSelector、CustomerInsight、MemoryStore、GlobalState、LongTermMemory 均受 `user_id + allowed_customer_ids` 限制。模糊候选列表只返回有权限客户；明确查询无权限客户统一返回无权限提示。
8. **GlobalState 与 MemoryStore 升级为 `user_id + session_id` 隔离**，避免不同模拟客户经理读到彼此会话和记忆。
9. **LongTermMemory 只在「客户确定 + 意图确定 + CustomerInsight 成功回答」后更新**；引导、候选展示、失败、越权都不写入，避免画像污染。
10. **SceneJump 不让 CustomerInsight 生成 URL**，返回 `scene_code + params` 的结构化 Action。当前 Streamlit 负责解释，未来换 React/Vue 时 Runtime 无需改。
11. **`recommended_questions` 第一版规则生成**，不引入额外 LLM。
12. **设计稳定 `PipelineResponse V2`**：至少含 `interaction_state / answer / selection / actions / recommended_questions`。Streamlit 暂不大改，等 Runtime 与 Response Contract 稳定后再更新前端（保留兼容字段）。
13. **Orchestrator 拆阶段**：加载上下文 → pending 交互 → NLU → 客户解析 → 路由 → 执行 → 后处理 → 持久化；仍保持手动 Pipeline，不把逻辑堆进一个巨大的 `process()`。
14. **冲突边界**按第 8 节规则判定。

---

## 3. 数据与实体

### 3.1 客户实体注册表（新增 `data/customer_registry.py`）

以实体为中心的结构化注册表，替代扁平 `CUSTOMER_TO_ID` 的消歧用途（`CUSTOMER_TO_ID` 保留为「唯一候选别名」的派生映射，供既有消费者兼容）：

| entity_id | 名称 | 别名 | 备注 |
|---|---|---|---|
| C001 | 华为技术有限公司 | 华为 | 唯一候选 |
| C002 | 比亚迪股份有限公司 | 比亚迪 | 唯一候选 |
| C003 | 中国中车股份有限公司 | 中车 | **原「工商银行/工行」改名**；U1001 无权限 |
| C004 | 中国远洋海运集团有限公司 | 中远海运 | **原「建设银行/建行」改名**；U1001 无权限 |
| C005 | 腾讯科技 | 腾讯 | 唯一候选 |
| C006 | 中国第一汽车集团有限公司 | 一汽 | **原「农业银行/农行」改名**；U1001 有权 |
| C007 | 格力电器珠海 | 格力 / 珠海格力 / 格力电器珠海 | **新增**；「格力」歧义（双候选）；LT 预置常看 |
| C008 | 格力电器武汉 | 格力 / 武汉格力 / 格力电器武汉 | **新增**；「格力」歧义（双候选） |
| C099 | XX公司 | — | 保留占位 |

导出接口：
- `ALIAS_TO_CANDIDATES: dict[str, list[str]]` —— 每个别名 → 候选实体 id 列表（「格力」→ `[C007, C008]`）。
- `ENTITY_BY_ID: dict[str, CustomerEntity]` —— `CustomerEntity{customer_id, name, aliases, region}`。
- `CUSTOMER_TO_ID: dict[str, str]` —— 派生：仅含「唯一候选」别名（`格力` 因歧义不在其中），保持现有消费者（`tests/assert_helpers.py`、`utils/referent_check.py`、grounding 启发式）可用。
- `USER_PERMISSIONS: dict[str, set[str]]` —— `U1001: {C001, C002, C005, C006, C007, C008}`（中车 C003、中远海运 C004 无权限）；`U1002: {C003, C004}`（演示跨客户经理隔离，可选）。

> 银行客户改名：`MOCK_DATA_MAP` 通用业务数据（存款/贷款/授信/风险/合作）复用，不新增；仅替换 `CUSTOMER_TO_ID` 中的别名。语义上客户经理本就不该把自家/别家银行当客户查。

### 3.2 LongTermMemory 画像预置（U1001）

```json
{
  "frequent_customers": [{"customer_id": "C007", "customer_name": "格力电器珠海", "count": 8, "last_used_at": "..."}],
  "frequent_dimensions": [{"intent_code": "customer_insight.deposit", "count": 6},
                          {"intent_code": "customer_insight.cooperation", "count": 5}]
}
```

---

## 4. 模块职责

### 4.1 CustomerResolver（新增 `pipeline/customer_resolver.py`）—— 原则 3、6、7

- **职责**：客户实体解析唯一闸门。输入客户提及 + `user_id`，输出 `ResolutionResult`。不做引导、不写状态、不读业务数据。
- **输出状态**：
  - `RESOLVED` → `{customer_id, customer_name}`（唯一实体且有权）
  - `AMBIGUOUS` → 权限过滤后的候选列表（按 LongTermMemory 排序，展示 `rank_source`）
  - `MISSING` → 未提及客户
  - `NOT_FOUND` → 提及但无实体匹配
  - `ACCESS_DENIED` → 唯一命中但不在 `allowed_customer_ids`
- **判定顺序**：别名归一 → 候选命中 → 权限过滤 → 状态输出。候选列表**只含有权客户**（原则 7）；`ACCESS_DENIED` 仅出现在唯一命中但越权时。
- **边界：AMBIGUOUS 但权限过滤后候选为空**（如 U1002 说「格力」，双候选都无权）→ 视为 `ACCESS_DENIED`，返回统一无权限提示，不展示候选、不落 anchor/LT。
- 同时产出结构化 `customer_slot`（见 6.4），供 grounding 与写回使用。

### 4.2 CustomerSelector（新增 `pipeline/customer_selector.py`）—— 原则 4、5

- **触发条件**：`客户 AMBIGUOUS` **且** 业务维度已具体（`has_specific_business_dimension` 为真）。维度模糊（如仅「合作」）→ 交给 GuideAgent，不抢。
- **`open_selection(...)`**：把 `PendingSelection` 写入 GlobalState，返回候选 UI 载荷（`SelectionPrompt`，候选带 A/B/C 标签）。
- **`resolve_next(input, state)`**：下一轮入口，输入本轮用户文本，输出三选一：
  1. **命中选择** → 恢复原任务（跳执行，不过 Rewriter/IntentRecognizer）；
  2. **新提问** → 清空 pending，按新问题走正常流程；
  3. **模糊** → 保留 pending，返回「请选择或继续提问」。
- **选择答案识别**（规则，无 LLM）：`A/B/C` 字母、`1/2/3` 数字、`第X个`、候选名（含简称子串）、`就选X`。
- **恢复执行**：命中「选择答案」后，对 `pending_selection.rewritten_query` 重新做**确定性** Resolver 解析以补齐各客户槽位（不经过 Rewriter/IntentRecognizer），点选槽位强制使用已选实体；再带完整 intent_codes 走执行（多意图 `execute_multi` / compare 保真）。
- 不消耗 `guide_state.round`（点选与引导独立）。

### 4.3 LongTermMemory（新增 `storage/long_term_memory.py`）—— 原则 2、9

- **存储**：`long_term_memory(user_id TEXT PRIMARY KEY, profile_json TEXT)`。
- **画像结构**：`frequent_customers[{customer_id, customer_name, count, last_used_at}]` + `frequent_dimensions[{intent_code, count, last_used_at}]`。
- **接口**：`get_profile(user_id)`（读）、`touch_customer(user_id, customer_id, ...)`（写）、`touch_dimension(user_id, intent_code)`（写）、`rank_candidates(user_id, entity_ids)`（排序）。
- **写入口约束**：仅在「解析成功 + 意图确定 + CustomerInsight 成功返回」后由 persist 阶段调用。引导、候选展示、失败、越权一律不写（原则 9）。
- **读接口**：只供 CustomerResolver 排候选。

### 4.4 SceneJump（新增 `pipeline/scene_jump.py`）—— 原则 10、11

- **场景码注册表** `SCENE_REGISTRY`：`intent_code → scene_code`（如 `customer_insight.deposit → GS014 客户洞察-存款页`，其余同理）。
- **优先级判定**：多意图取主场景（`compare > risk > 主意图`）；cooperation 概览/下钻各一场景。
- **标签知识库** `TAG_KB`：`intent_code → tab 参数`。
- **`build_action(insight_result, ctx) → SceneAction{scene_code, params: {customer_id, tab, source_page}}`**，**不生成 URL**。
- **改造 summarizer prompt**：删除「Action Menu 格式」段，LLM 不再生成 `ACTION_MENU` URL；`action_menu`（V1 兼容字段）改由 SceneJump 规则产出。
- 当前 Streamlit 解释 `SceneAction` 为按钮/链接；未来 Runtime 换路由不改后端。

### 4.5 Orchestrator 重构（改造 `pipeline/orchestrator.py`）—— 原则 1、13

`process()` 拆为分步方法（保持单入口手动编排）：

```
process(user_id, session_id, raw_query, selection=None)
  ├─ _load_context(user_id, session_id)       所有权校验 + 状态加载 + LT 画像读取
  ├─ _pending_interaction(...)                存在 pending_selection 时先解析本轮输入
  ├─ _nlu(rewrite + intent)                   现有 Rewriter → IntentRecognizer
  ├─ _customer_resolution(...)                Resolver + LT 排序 → customer_slot
  ├─ _route(...)                              chat / guidance / selection / denied / execute
  ├─ _execute(...)                            ContextBridge → CustomerInsight
  ├─ _post_process(...)                       SceneJump.build_action + 规则推荐
  └─ _persist(...)                            MemoryStore + GlobalState + 成功时 LT.touch
```

签名保持向后兼容：`process(self, session_id, raw_query, user_id="U1001", selection=None)`。

### 4.6 存储隔离迁移（改造 `storage/global_state.py`、`storage/memory_store.py`）—— 原则 8

```sql
global_state:  PRIMARY KEY (user_id, session_id)             -- 新增 user_id 列
memory_store:  PRIMARY KEY (user_id, session_id, turn_id)    -- 新增 user_id 列
long_term_memory: PRIMARY KEY (user_id)                      -- 新表
```

`GlobalState.get/update/delete`、`MemoryStore.save/get_*` 增加 `user_id` 入参；`get` 执行所有权校验（无该 user 的记录即视为新会话）。

---

## 5. 状态 / Schema

### 5.1 PipelineResponse V2（原则 12，保留兼容字段）

```python
@dataclass
class PipelineResponse:
    interaction_state: str                  # answered|guidance|selection|exhausted|denied|not_found|chat
    answer_text: str
    selection: SelectionPrompt | None = None
    actions: list[SceneAction] = field(default_factory=list)
    recommended_questions: list[str] = field(default_factory=list)
    action_menu: dict = field(default_factory=dict)   # V1 兼容，改由 SceneJump 填充
    debug_info: dict = field(default_factory=dict)
```

### 5.2 相关 dataclass（`utils/schemas.py`）

```python
@dataclass
class ResolutionResult:
    status: str            # RESOLVED|AMBIGUOUS|MISSING|NOT_FOUND|ACCESS_DENIED
    customer_id: str | None = None
    customer_name: str | None = None
    candidates: list[dict] = field(default_factory=list)   # [{customer_id, customer_name, display_name}]
    rank_source: str | None = None                         # long_term_memory | rule

@dataclass
class SelectionPrompt:
    selection_id: str
    candidates: list[dict]              # [{label:"A", customer_id, customer_name, display_name}]
    message: str                        # 引导用户选择的文案

@dataclass
class SceneAction:
    scene_code: str                     # e.g. "GS014"
    params: dict                        # {"customer_id": "C001", "tab": "deposit", "source_page": "..."}

@dataclass
class PendingSelection:                 # 存入 GlobalState.pending_selection
    selection_id: str
    candidates: list[dict]              # [{label, customer_id, customer_name, display_name}]
    original_query: str
    rewritten_query: str
    intent_code: str
    intent_codes: list[str]
    target_slot: int
```

### 5.3 GlobalState 新增字段

```json
{
  "customer_slot": {
    "status": "RESOLVED|AMBIGUOUS|MISSING|NOT_FOUND|ACCESS_DENIED",
    "customer_id": "C001",
    "customer_name": "华为",
    "confirmed_at_turn": 3,
    "source": "explicit|selection|anchor|guide"
  },
  "pending_selection": { "selection_id": "...", "candidates": [...], "original_query": "...",
                          "rewritten_query": "...", "intent_code": "...", "intent_codes": [...],
                          "target_slot": 0 }
}
```

`guide_state.supplements` 保留（既有 prompt/测试兼容），但 **grounding 判定改用 `customer_slot`**（原则 6）。

---

## 6. Pipeline 时序（原则 13）

```
process(user_id, session_id, raw_query, selection=None)
  ├─ ① _load_context        所有权校验 + 状态 + LT 画像
  ├─ ② _pending_interaction 有 pending → 解析本轮输入
  │     ├─ 命中选择答案(ABC/数字/第X个/名字/就选X) → 恢复原任务，跳 ⑤
  │     ├─ 判定新提问（含新业务维度词/可解析新客户）→ 清空 pending，继续
  │     └─ 模糊 → 保留 pending，返回“请选择或继续提问”
  ├─ ③ _nlu                 Rewriter → IntentRecognizer（现状不变）
  ├─ ④ _customer_resolution Resolver + LT 排序 → customer_slot
  │     ├─ AMBIGUOUS + 维度具体 → 开点选（返回 selection，不进引导）
  │     ├─ ACCESS_DENIED       → 返回 denied 提示（不落 anchor/LT）
  │     ├─ MISSING / NOT_FOUND → 走引导
  │     └─ RESOLVED            → 继续
  ├─ ⑤ _execute              ContextBridge → CustomerInsight（现状不变）
  ├─ ⑥ _post_process         SceneJump.build_action + 规则推荐
  └─ ⑦ _persist              MemoryStore(user+session) + GlobalState
                             + 仅成功时 LT.touch（原则 9）
```

**点选恢复路径**：第 ② 步命中「选择答案」→ 从 `pending_selection` 取出 rewritten_query/intent_codes → 重新过**确定性** Resolver 补齐各客户槽位（点选槽位用已选实体）→ 构建执行上下文执行，不再过 Rewriter/IntentRecognizer；执行成功后写回（anchor=所选客户，source=selection）并 LT.touch。

---

## 7. 冲突边界判定规则（原则 14）

| 边界 | 规则 |
|---|---|
| Guide vs Selector 优先级 | 维度已具体 + 客户 AMBIGUOUS → **Selector**；其余模糊（无客户/无维度/意图不清）→ **Guide**。Selector 不消耗引导轮 |
| pending_selection 时突然换问题 | 解析门先试「字母/数字/第X个/名字/就选X」；命中恢复原任务；输入含新业务维度词或可解析新客户 → 清空 pending 当新问题处理；否则保留 pending 追问 |
| 多意图 + 多客户候选 | 每槽位独立解析；候选列表按槽位合并展示；pending 存全部 intent_codes，确认后恢复 `execute_multi` |
| anchor vs 长期记忆 | LT 只参与候选**排序与展示**，永不写 anchor；新点名 / 点选确认才更新 anchor |
| 权限绕过路径 | Resolver 是唯一数据闸门；`_customer_grounded` 别名扫描仅为路由启发式（引到引导/拒绝），不读数据；compare 逐客户校验；调试面板按 user 隔离 |
| 越权/失败污染 | MemoryStore 记每轮（审计，带 user_id）；GlobalState 对 denied/not_found **不写 anchor、不加 answered_intents**；LT 仅成功更新 |
| 存量能力影响 | 多意图：pending 带 intent_codes 保真；历史回溯：referenced_turn_id 流程不变、会话按 user 归位；简称归一化：收敛进 Resolver（现有别名全保留）；引导中断：点选不碰 guide_state |

---

## 8. 交互设计（app.py）

- **点选**：对话区渲染候选按钮（A/B/C 标签）+ 文本兜底。按钮点击经 `selection` 参数传入 Pipeline；文本输入「A / 2 / 第X个 / 候选名 / 就选X」走 `_pending_interaction` 解析。
- **用户切换**：侧边栏 `st.selectbox` 切换 U1001 / U1002，演示行级隔离（U1002 只有 C003/C004）。
- **调试面板**：
  - 新增「长期记忆」tab：展示 U1001 画像与候选排序结果。
  - 新增「菜单跳转」tab：展示 SceneJump 产出的 `scene_code + params` 链路。
  - 全局状态 tab：新增 `customer_slot`、`pending_selection` 展示。
- **Session 管理**：`new_session_id()` 维持；按 `user_id` 归位会话。
- **范围边界（原则 12）**：以上为新增功能所需的**增量 UI**，不改写既有对话/调试交互；Response Contract 迁移（前端改用 `actions`/`interaction_state` 渲染）留待 Runtime 稳定后，当前前端继续消费 V1 兼容字段（`action_menu`/`recommend_questions`/`debug_info`）。

---

## 9. 分阶段实施步骤（每阶段可独立测试、可交付）

| 阶段 | 内容 | 验证 |
|---|---|---|
| P0 | `customer_registry.py`（实体表+格力双实体+权限种子）；`mock_data.py` 银行改名；更新受影响测试/场景（见 §10） | 现有测试回归绿 |
| P1 | 存储隔离：global_state/memory_store 加 user_id；PipelineResponse V2（兼容字段）；`process()` 拆阶段骨架（行为不变） | 全量测试绿 |
| P2 | CustomerResolver + `customer_slot` 落地改造（原则 6）；MISSING / ACCESS_DENIED / AMBIGUOUS 路由 | 新增 Resolver 单测 |
| P3 | CustomerSelector + `pending_selection` + app.py 点选按钮/用户切换 | 点选场景测试 |
| P4 | LongTermMemory + 预置格力画像 + 候选排序/触达 + 调试 tab | LT 单测 |
| P5 | SceneJump + 结构化 actions + summarizer 去 URL + 菜单跳转调试 tab | 菜单跳转场景 |
| P6 | 演示脚本（三图对应）+ 新场景（点选/越权/长期记忆）+ 全量回归 | 全量测试绿 |

---

## 10. 测试影响与新增清单

**银行改名影响的既有引用**（改为新公司名，`打包输出/` 与历史 plan/设计文档不改）：

| 位置 | 现值 | 改为 |
|---|---|---|
| `data/mock_data.py` CUSTOMER_TO_ID | 工行/工商银行/中国工商银行→C003；建行/建设银行/中国建设银行→C004；农行/农业银行/中国农业银行→C006 | 中车/中国中车→C003；中远海运/中国远洋海运→C004；一汽/中国第一汽车→C006 |
| `tests/test_assert_helpers.py` | 建行/农行/工行 ↔ 全称示例 | 改新别名示例（中车/一汽/中远海运） |
| `tests/test_orchestrator.py` grounding | 「农行的存款」 | 「一汽的存款」 |
| `tests/test_orchestrator.py` 客户切换 | 「换建行看看」→ 建设银行 | 「换中车看看」→ 中国中车 |
| `tests/test_scenarios.py` 实体纠正 | 「农行」/「农商行」 | 「中车」/「中远海运」（同「中」前缀，保留纠错语义） |
| `tests/test_scenarios.py` 客户切换 | 「换建行看看」→ 建设银行 | 「换中车看看」→ 中国中车 |
| `scenarios.py` S9 | 「换建行看看」 | 「换中车看看」 |

**格力双实体影响的既有引用**：

| 位置 | 现值 | 改为 |
|---|---|---|
| `tests/test_orchestrator.py` `test_specific_business_dimension_executes` | 「格力，合作金额」直接执行 | 期望触发点选（selection 交互） |

**prompts/rewriter.md 的「工商银行上海分行」示例、历史文档、参考资料**：不改（纯指令示例/存档）。

**新增测试**：
- CustomerResolver：RESOLVED / AMBIGUOUS（格力双候选、LT 排序在前）/ MISSING / NOT_FOUND / ACCESS_DENIED / 候选列表不含越权客户。
- CustomerSelector：选择答案识别（ABC/数字/第X个/名字/就选X）；恢复执行不经过 rewriter；新提问清空 pending；模糊保留 pending；放弃点选。
- LongTermMemory：成功才 touch；越权/失败/引导不写；跨会话累计。
- SceneJump：intent→scene_code 映射；多意图主场景；cooperation 概览/下钻场景区分；返回不含 URL。
- 权限隔离：U1002 查 C003 正常、查 C001 拒绝；越权不写 anchor/LT/answered_intents。
- PipelineResponse V2 字段完整性。

---

## 11. 演示脚本大纲（P6 交付物）

按三张流程图组织：

1. **岗位智能体**：开场→长期记忆画像展示（预置格力）→ 用户问「格力，合作金额」→ 点选（珠海格力排前，演示 LT 排序）→ 确认 → 客户洞察回答 → 长期记忆计数+1。
2. **客户洞察**：多意图合成、历史回溯（S1 省略主语 / S3 代词指代）、客户切换（S9 换中车）、引导补全（S5）。
3. **菜单跳转**：回答后附带 SceneJump 结构化 Action（scene_code + params），调试面板展示全链路（场景码→优先级→标签→参数组装）。
4. **权限隔离**：U1001 查「中车的存款」→ 无权限提示（不写 anchor/LT）；切换 U1002 可查中车、查华为被拒。

---

## 12. 修订记录

| 版本 | 日期 | 变更 |
|---|---|---|
| v0.1 | 2026-08-17 | 初稿：基于 14 条原则 + 3 个决策（格力双实体、银行客户改名、点选 ABC 文本兜底）成稿 |
