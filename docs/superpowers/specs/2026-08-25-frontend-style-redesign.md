# 前端样式改造设计文档

> **状态**：已定稿（两轮审阅反馈 + 2026-08-25 impeccable 审计 P1/P2 修正 #16 均已写入）
> **日期**：2026-08-25
> **需求来源**：《前端界面样式改造需求说明》（2026-08-25 会话重发）
> **参考图**：`参考资料/界面样式1.png`（对话界面结构参考）、`参考资料/界面样式2.jpeg`（指标看板结构 + 全局配色参考）
> **已确认前置决策**：导航采用方案A（顶部标题栏 + 纯 CSS 按钮组）；不换框架；不引入新依赖；不添加 Pipeline 拓扑图；CSS 统一在 `styles/theme.py` 管理

---

## 一、改造目标

将两个核心页面（**对话界面**、**指标看板**）从 Streamlit 默认浅色样式，统一改造为**深色科技风大屏视觉**：

- 页面底色 `#060d1a` 极深蓝近黑，主强调色青蓝 `#00d4ff`
- 两页共用同一套配色 Token，视觉一致
- 导航从侧边栏 radio 升级为固定顶部标题栏（方案A）
- **纯视觉/布局层改造**，不破坏任何现有功能

---

## 二、决策记录（需求文档 vs 本设计）

下表逐条标注需求文档条目在本设计中的处置。**「已确认」** = 此前会话用户拍板；**「设计决策」** = 本文档给出、待用户审阅时确认；**「沿用」** = 需求原文直接执行。

| # | 需求文档条目 | 本设计处置 | 类型 |
|---|------------|-----------|------|
| 1 | 3.2 左侧 220px 导航菜单（5 个工作台菜单项） | **取消**。导航采用方案A 顶部栏 + 「对话界面 / 指标看板」两按钮；那 5 个菜单项属于参考产品 Intent Studio 的功能集，本项目无对应页面，且已确认「导航只改样式不新增功能项」 | 已确认 |
| 2 | 3.2(4) 右列 Pipeline 流程拓扑图 | **不添加** | 已确认 |
| 3 | 5.2 CSS 放 `ui/styles.py` 或 `ui/theme.css` | 改为 `styles/theme.py` | 已确认 |
| 4 | 5.1.3 图表优先 `st.plotly_chart` | 改为 **altair**（Streamlit 自带依赖，venv 已有 6.2.2）。plotly 未安装，引入即违反「不引入新依赖」 | 约束推导 |
| 5 | 5.3 「必须保留侧边栏 radio 切换」 | radio **移除**，切换功能等价迁移到顶部导航栏按钮（功能保留，载体更换） | 已确认 |
| 6 | 3.5 聊天历史→右列、输入+场景→左列的映射 | **维持现有布局**：左列聊天窗口（3/5）、右列调试面板（2/5）。理由：本应用是对话式交互，`st.chat_input` 锚定主区底部，参考图的「左输入右拓扑」IDE 式映射不适用；需求 3.5 本身授权「根据 app.py 结构灵活调整」 | 设计决策 |
| 7 | 4.1 看板 25/50/25 三列 + 4.2(5) 左右辅助卡片 | 第一版**全宽纵向**：标题栏 → 4 卡片 → 兜底横幅 → 2x2 图表。左右辅助列（动态列表/告警动态）**延后**（需求标注「可选、优先级低」，且告警数据源不存在） | 设计决策 |
| 8 | 3.2(1) 顶栏右侧「重置 Session」「API 状态」按钮 | **不加**（不新增功能项；新建会话已在侧边栏存在） | 已确认 |
| 9 | 3.2(1) 顶栏中间副标题 | 现有 `st.caption` 文案（「验证问题重构 + 全局状态 + 记忆模块在多轮对话中的可行性」）移入顶栏作副标题 | 设计决策 |
| 10 | 4.2(3) 指标卡片迷你 Sparkline | **做**：内联 SVG 折线（零依赖），仅响应时间、Token 两张卡有逐轮数据；引导率/成功率卡片只保留对比标注 | 设计决策 |
| 11 | 4.2(1) 看板右上角时间「实时更新」 | 随 rerun 刷新（不注入 JS 定时器）；右侧同时显示 Session 短号 + 当前用户 | 设计决策 |
| 12 | 4.2(3) 兜底率横幅固定红色样式 | 保留**红绿灯语义**：阈值 <5% 绿 / <15% 黄 / 其余红，横幅结构（全宽、透明底、同色边框文字）按需求 | 设计决策 |
| 13 | 方案A 原「当前页按钮青蓝下划线发光」 | **无下划线**：激活按钮 = 青蓝实心（文字 `--bg-page`），未激活 = 透明 | 已确认（审阅反馈） |
| 14 | 4.2(4) 累积 Token 消耗对比双线图 | **去掉**；剩余 3 图（响应时间趋势 / 意图分布 / 阶段耗时分解）自上而下纵向排列 | 已确认（审阅反馈） |
| 15 | 第二轮审阅建议（执行顺序 / 选择器策略 / chat_input 全覆盖 / altair 六层深色骨架 / 可访问性与边界 / 截图对照验收） | **全部采纳**，落入 §3.2、§3.4、§3.5、§3.7、§4.2、§4.3、§6.2、§6.4、§9 | 已确认（审阅反馈） |
| 16 | impeccable 审计 P1/P2 六项：muted 提亮 #6d8db3 + 对比度档位列；顶栏「处理中…」chip；`page_title` 带当前页（AT 播报）；顶栏 min-height；`prefers-reduced-motion` 替代；TOKENS 单一 Python 色源 | **全部采纳**，落入 §3.1、§3.7、§4.1、§4.2、§6.4、§7、§9 | 已确认（审计反馈） |

---

## 三、全局视觉规范（两页共用）

### 3.1 配色 Token（需求原文，逐字执行）

```css
:root {
  /* 背景层 */
  --bg-page:        #060d1a;   /* 页面最底层背景，极深蓝近黑 */
  --bg-card:        #0c1a2e;   /* 卡片/面板背景 */
  --bg-card-hover:  #112240;   /* 卡片悬浮态 */
  --bg-input:       #0a1628;   /* 输入框背景 */

  /* 边框与分割 */
  --border-card:    #1e3a5f;   /* 卡片默认边框 */
  --border-accent:  #00d4ff;   /* 高亮/激活边框（青蓝） */
  --border-glow:    rgba(0, 212, 255, 0.3); /* 发光阴影 */

  /* 文字 */
  --text-primary:   #e8f4ff;   /* 主文字（近白） */
  --text-secondary: #8ba3c7;   /* 次要文字/说明 */
  --text-muted:     #6d8db3;   /* 弱化文字/占位符（审计反馈提亮，原 #5a7a9e 仅 3.9:1） */

  /* 强调色 */
  --accent-cyan:    #00d4ff;
  --accent-green:   #00e676;
  --accent-yellow:  #ffd600;
  --accent-red:     #ff5252;
  --accent-purple:  #b388ff;
  --accent-orange:  #ff9100;

  /* 图表专用色板（按顺序循环使用） */
  --chart-1: #00d4ff;
  --chart-2: #00e676;
  --chart-3: #ffd600;
  --chart-4: #ff5252;
  --chart-5: #b388ff;
  --chart-6: #ff9100;
}
```

所有组件引用变量，**禁止硬编码颜色**。

**文字 Token 对比度档位**（对两种背景实测，WCAG AA 正文需 ≥4.5:1）：

| Token | 对 `--bg-card` | 对 `--bg-page` | 适用 |
|-------|---------------|---------------|------|
| `--text-primary` | ≈15.8:1 | ≈17.4:1 | 不限 |
| `--text-secondary` | ≈6.8:1 | ≈7.6:1 | 不限 |
| `--text-muted`（#6d8db3） | ≈5.1:1 | ≈5.6:1 | 不限（提亮后达标） |
| `--accent-cyan`（作文字） | ≈9.9:1 | ≈11.0:1 | 不限 |

### 3.2 字体

- 全局无衬线：`system-ui, -apple-system, "Segoe UI", sans-serif`
- 数字指标等宽：`"JetBrains Mono", "Consolas", "Menlo", monospace`（不下载网络字体；Windows 回退 Consolas、macOS 回退 Menlo）

### 3.3 卡片 / 滚动条

- 通用卡片：背景 `--bg-card`，边框 `1px solid var(--border-card)`，圆角 `6px`，标题栏 `2px` 青蓝顶部装饰线（或左竖条），hover 边框 `--border-accent` + `box-shadow: 0 0 12px var(--border-glow)`
- 看板卡片加强版（对照界面样式2）：霓虹边框 `1px solid var(--border-accent)` + `box-shadow: inset 0 0 20px rgba(0,212,255,0.05), 0 0 8px var(--border-glow)`，四角 L 型装饰（CSS 伪元素），标题前小青色方块
- 滚动条：深色细滚动条，滑块 `--border-accent`，轨道透明（`::-webkit-scrollbar` 覆盖主区、侧边栏、代码块）

### 3.4 Streamlit 原生组件覆盖清单

| 组件 | 覆盖要点 |
|------|---------|
| `st.text_input` / `st.text_area` | 背景 `--bg-input`，边框 `--border-card`，聚焦边框 `--accent-cyan` + 发光 |
| `st.chat_input` | 三层覆盖：容器 `[data-testid="stChatInput"]` 背景透明、去默认边框；内层 textarea 背景 `--bg-input`、边框 `--border-card`、聚焦青蓝 + 发光；发送按钮背景 `--bg-card`、图标 `--text-secondary`、hover 青蓝 |
| `st.button` | 主按钮：背景 `--accent-cyan`、文字 `--bg-page`、hover 提亮；次按钮：透明底描边 `--border-card`、文字 `--text-secondary`、hover 边框青蓝 |
| `st.selectbox` / `st.number_input` | 选项背景 `--bg-card`，选中项青蓝高亮 |
| `st.expander` | 头部背景 `--bg-card`，边框 `--border-card` |
| `st.tabs` | 标签栏背景 `--bg-card`，激活标签青蓝下划线 |
| `st.chat_message` | 用户气泡 `--bg-card-hover`、助手气泡 `--bg-card`，边框 `--border-card` |
| `st.sidebar` | 背景 `--bg-card`，右缘 `1px solid var(--border-card)`，分组标题 `11px` `--text-muted` 字间距 `1px` |
| `st.json` / `st.code` | 背景 `--bg-input`，边框 `--border-card` |
| 图表 | 深色背景 + 3.1 图表色板（经 altair，见 §六） |

### 3.5 Streamlit 主题基底（`.streamlit/config.toml`）

用原生主题机制打底，所有原生组件（含 `st.*_chart` 默认渲染）先变深色，CSS 再做品牌化精修：

```toml
[theme]
base = "dark"
primaryColor = "#00d4ff"
backgroundColor = "#060d1a"
secondaryBackgroundColor = "#0c1a2e"
textColor = "#e8f4ff"
```

**职责分工**：`[theme]` 块只做**兜底底色**——消灭白闪、给原生组件与默认图表一个深色基线；**组件级精修全部走 `styles/theme.py` CSS**，不依赖 config.toml 解决任何组件细节。

### 3.6 响应式

最小支持 `1280px` 宽度；更窄时允许 `st.columns` 自然堆叠，不做移动端适配。指标大数字 `white-space: nowrap`，保证 1280px 下不折行。

### 3.7 可访问性与边界

- **WCAG AA 对比度**：实施时校验全部文字/背景组合（正文 ≥4.5:1）。`--text-muted` 已按审计反馈提亮为 `#6d8db3`（对 card 5.1:1、对 page 5.6:1），全部字号档可用；若校验发现新不达标项，同族提亮并回写 §3.1
- **焦点可见**：全局 `:focus-visible { outline: 2px solid var(--accent-cyan); outline-offset: 2px }`，覆盖按钮/输入框/tab/selectbox
- **动效敏感**：`@media (prefers-reduced-motion: reduce)` 关闭全部 `transition`/`animation`（发光、hover 过渡），状态变化仍以颜色/边框传达
- **侧边栏 toggle 与遮罩深色化**：`[data-testid="stSidebarCollapseButton"]`、`[data-testid="stSidebarCollapsedControl"]` 及展开遮罩层，背景/图标换深色系，实测确认无白色残块

---

## 四、全局顶部导航栏（方案A）

### 4.1 结构

```
┌───────────────────────────────────────────────────────────────┐
│ ◈ 岗位智能体多轮上下文模块设计        [对话界面] [指标看板·激活青蓝] │ ← min-height 56px 固定
│   验证问题重构 + 全局状态 + 记忆模块在多轮对话中的可行性            │
└───────────────────────────────────────────────────────────────┘
```

- 全宽固定顶部，`min-height: 56px`（允许放大字体/缩放时撑高，不裁切），背景 `--bg-card`，底边 `1px solid var(--border-card)`
- 左：青蓝色块 glyph（CSS 绘制，无图片资源）+ 标题 `16px` 加粗 `--text-primary` + 副标题 `12px` `--text-muted`
- 右：两个按钮「对话界面」「指标看板」，**均无下划线**：激活 = `--accent-cyan` 实心背景、文字 `--bg-page`（同主按钮规格）；未激活 = 透明背景、文字 `--text-secondary`，hover 变 `--text-primary`

### 4.2 交互与技术机制

- **app.py 执行顺序**：`set_page_config` → `inject_theme()` → `render_top_bar()` → 页面路由与内容渲染
- 按钮为真实 `st.button`（原生 rerun，session_state 零风险，无整页刷新），`on_click` 写 `st.session_state.page`（沿用现有路由 key）
- 顶栏是页面第一个 `st.container`（`key="topbar"`，内部渲染带标记的 div）；注入 CSS 使其 `position: sticky; top: 0; z-index: 999990`，实现「固定顶部」
- **全宽方案**：wide 布局下 `block-container` 仍有内边距，顶栏容器用左右负 margin + `width: calc(100% + 2×padding)` 撑至视觉全宽
- **z-index 层级**：顶栏 `999990` > 侧边栏折叠按钮 > 内容；顶栏背景必须**不透明** `--bg-card`，滚动时内容不透出；`st.chat_input` 锚底、与顶栏不重叠，各自独立成层
- **运行反馈 chip**（审计 P2）：隐藏默认 header 会连带移除 Streamlit「Running」指示；顶栏右侧在 `st.session_state.processing` 为真时渲染「处理中…」chip（青蓝描边、`--text-secondary` 文字），复用现有 flag，零新增逻辑
- **AT 页面播报**（审计 P2）：`st.button` 无法设 `aria-current`，改用每次 rerun 调 `st.set_page_config(page_title=f"岗位智能体多轮上下文模块设计 · {当前页}")`，浏览器标签标题即辅助技术播报
- 同时隐藏 Streamlit 默认 header / 页脚留白（`#MainMenu`、`header` 装饰），`block-container` 顶部 padding 归零
- 现有 `st.title("多轮上下文对话 Demo")` + `st.caption(...)` **删除**（标题迁入顶栏）；`set_page_config(page_title=...)` 改为「岗位智能体多轮上下文模块设计」
- 现有 `st.sidebar.radio("导航", ...)`（app.py:183）**删除**

### 4.3 选择器策略

Streamlit DOM 无自定义 class 入口，选择器一律以 `[data-testid]` 链 + 自置标记 div 锚定，**弃用 `:first-child` 等裸位置选择器**（将来任何前置元素都会使其失效）：

- 顶栏容器：`div:has(> div [data-marker="topbar"])`（`:has()` 需 Chrome/Edge 105+、Safari 15.4+，演示环境为现代浏览器；若实测兼容性问题，回退基于 `key` 的属性链）
- 组件用官方 testid：`stChatInput`、`stSidebar`、`stSidebarCollapseButton`、`stTabs`、`stExpander`、`stButton` 等
- 全部选择器集中 `styles/theme.py`，带版本注释。在 Streamlit **1.60.0**（当前 venv）验证一次并记录

---

## 五、对话界面

### 5.1 布局（设计决策 #6）

维持现有 `st.columns([3, 2])`：

- **左列「对话窗口」卡片**：聊天历史（`st.chat_message`）→ 待点选候选按钮 → `st.chat_input`（锚底）
- **右列「调试面板」卡片**：现有 4 个 tab（全局状态 / 记忆模块 / 处理历史 / 长期记忆）原样保留，套用 `st.tabs` 深色覆盖

不采用需求 3.5 的左右映射翻转（理由见决策 #6）。

### 5.2 组件样式要点

- 聊天气泡：用户 `--bg-card-hover`、助手 `--bg-card`，圆角 `6px`，边框 `--border-card`
- 待点选按钮（A./B./C. 候选）：次按钮描边样式，hover 青蓝
- 推荐问题行（💡）：`--text-secondary` 斜体保持
- 调试 expander / `st.json`：按 §3.4 覆盖
- 列标题（「对话窗口」「调试面板」）：`--text-secondary` + 左青蓝竖条装饰

### 5.3 侧边栏

功能**原样保留**三组，仅换肤：

1. 当前用户 selectbox（U1001 / U1002）
2. 会话管理：Session ID `st.code` + 「新建会话」主按钮（青蓝实心）
3. 场景快速测试：7 个场景按钮，次按钮描边样式

分组标题（「会话管理」「场景快速测试」）样式化为 `11px` `--text-muted` 字间距 `1px`。

---

## 六、指标看板

### 6.1 标题栏（对照界面样式2 顶部）

- 居中大标题「指标看板」`24px` `--accent-cyan` + `text-shadow: 0 0 10px var(--border-glow)`，两侧 CSS 伪元素画渐隐装饰线
- 右上角：时间戳（rerun 时刷新，格式 `YYYY-MM-DD HH:MM:SS`）+ `Session: xxxx` 短号 + 当前用户，`--text-muted` 小字
- 标题栏位于全局顶栏（§四）之下的看板内容首行

### 6.2 四个核心指标卡片

沿用现有 `_metric_card` 结构升级视觉：

- 卡片容器：§3.3 加强版霓虹卡（含四角 L 装饰）
- 指标名 `13px` `--text-secondary`；大数字 `32px` 等宽加粗 `--accent-cyan`
- 底部：**Sparkline**（决策 #10）—— 响应时间、Token 两卡渲染近 ≤10 轮的内联 SVG 折线（`<polyline>`，stroke `--chart-1`，高 `24px`，零依赖纯字符串拼接）；**数据点 <2 时隐藏 SVG**（单点不成线），卡片仅保留对比标注；对比标注「↓N% vs 传统方案」下降绿 / 上升红
- 等宽 4 列 `st.columns(4)`

### 6.3 兜底率横幅（决策 #12）

全宽横幅，结构按需求（背景同色 `0.08` 透明、边框 `1px` 同色、文字同色），颜色按现有阈值逻辑红绿灯三态：`--accent-green`（<5%）/ `--accent-yellow`（<15%）/ `--accent-red`。文案保留现有「极低 / 合理 / 偏高」描述。

### 6.4 三图纵向排列（altair，决策 #4、#14）

**去掉「累积 Token 消耗对比」图**；现有 3 张图从 `st.line_chart` / `st.bar_chart` 迁移为显式 **altair** 图表（altair 6.2.2 已随 Streamlit 安装，非新依赖），`st.altair_chart(use_container_width=True)` 渲染。数据查询逻辑（`MetricsStore` 各 getter，含 `get_session_cumulative_tokens`）**原样不动**——仅移除该图的渲染代码，数据层保留。

三张图全宽、自上而下依次排列（不做 2 列网格），每图高度约 `260px`：

| 顺序 | 图表 | altair 形态 | 配色 |
|------|------|------------|------|
| 上 | 响应时间趋势 | line + area | 线 `--chart-1`，area 半透明青渐变 |
| 中 | 意图分布 | 环形图 | `--chart-1`~`--chart-6` 循环，图例右侧 |
| 下 | 各阶段耗时分解 | 堆叠柱状 | Rewriter=`--chart-1`，Intent=`--chart-2`，Insight=`--chart-3`，Persist=`--chart-4` |

深色化分三层，`styles/theme.py` 导出 `apply_dark_theme(chart)`，**所有图表必过**：

```python
def apply_dark_theme(chart):
    """六层覆盖：view / axis / legend / title / mark / tooltip(见 CSS 层)。色值全部取自 TOKENS 单一源。"""
    T = TOKENS
    return (
        chart.configure_view(stroke="transparent", fill="transparent")  # 背景透明，透出卡片底
             .configure_axis(labelColor=T["text-muted"], titleColor=T["text-secondary"],
                             domainColor=T["border-card"], tickColor=T["border-card"],
                             gridColor="rgba(255,255,255,0.05)")
             .configure_legend(labelColor=T["text-secondary"], titleColor=T["text-secondary"],
                               fillColor="transparent", strokeColor="transparent",  # 环形图图例无白底
                               orient="right")
             .configure_title(color=T["text-primary"])
             .configure_mark(color=T["accent-cyan"])  # 默认色；各图实际颜色由 encode 指定
    )
```

- 渲染基线：`st.altair_chart(chart, use_container_width=True, theme="streamlit")` 继承 config.toml 深色主题
- tooltip 层：Vega-Lite config 无 tooltip 样式入口，走注入 CSS 覆盖：`.vg-tooltip { background: var(--bg-card); color: var(--text-primary); border: 1px solid var(--border-card); }`

### 6.5 空状态

0 轮时保持现有「📊 暂无数据，请先进行对话」占位（样式化：居中、`--text-muted`），不渲染空图表 —— 与现有逻辑一致。

### 6.6 延后项（决策 #7）

界面样式2 的左右辅助列（最近对话动态列表、告警动态）本版不做；核心验收不依赖它们。如演示效果需要，作为后续独立小任务追加。

---

## 七、代码组织

| 文件 | 动作 | 职责 |
|------|------|------|
| `styles/__init__.py` | 新建 | 包初始化（空） |
| `styles/theme.py` | 新建 | `TOKENS` Python dict 为**唯一颜色源**（审计 P2）；`THEME_CSS` 由 TOKENS 拼接生成（Token + 全部覆盖 CSS + 选择器版本注释）；`inject_theme()`；`render_top_bar()`（顶栏容器 + 导航按钮 + 标记 div + 处理中 chip）；`apply_dark_theme()` altair 深色配置（取自 TOKENS） |
| `ui/__init__.py` | 新建 | 包初始化（空） |
| `ui/chat_view.py` | 新建 | `render_chat_page(pipeline, session_id)` —— 将 app.py 现有对话窗口 + 调试面板 + 点选按钮渲染**原样搬迁**（含 `_render_selection`） |
| `app.py` | 修改 | `set_page_config` 标题更新；session_state 初始化；`inject_theme()`；`render_top_bar()`；页面路由；侧边栏三组功能（样式自动来自 CSS）；删除 `st.title`/`st.caption`/`sidebar.radio` |
| `metrics/metrics_dashboard.py` | 修改 | 标题栏、霓虹卡片、Sparkline SVG、横幅红绿灯、3 图迁 altair（删累积 Token 对比渲染）；**数据计算逻辑不变** |
| `.streamlit/config.toml` | 修改 | 追加 `[theme]` 块（§3.5） |
| `tests/test_theme.py` | 新建 | ① `THEME_CSS` 包含全部 22 个 CSS 变量定义（防 Token 遗漏）；② `streamlit.testing.v1.AppTest` 冒烟：app.py 运行无异常、顶栏按钮可切换两页、侧边栏元素齐全（AppTest 为 Streamlit 自带，非新依赖） |

`requirements.txt` **零改动**。

---

## 八、必须保留的功能（改造后逐条验证）

- 页面切换（载体换为顶栏按钮，行为等价）
- 对话输入、发送、待点选 A/B 按钮、场景按钮批量执行（含点选状态中断逻辑）
- 调试面板 4 个 tab 全部信息展示
- 用户切换清空历史 + 提示消息
- 新建会话重置（含看板数据重置）
- 看板全部数据计算逻辑与数据来源（MetricsStore 查询不动）

---

## 九、验收标准

需求 5.4 清单按本设计更新：

- [ ] 两页背景均深色，无 Streamlit 默认白色区域残留
- [ ] 卡片统一青蓝边框 + 发光；看板卡片有四角 L 装饰
- [ ] 对话界面：固定顶部导航栏（方案A，激活按钮青蓝实心、无下划线）+ 3:2 双列 + 深色侧边栏
- [ ] 指标看板：发光标题栏 + 4 指标卡片（含 Sparkline）+ 兜底横幅 + 3 图纵向深色
- [ ] 文字颜色符合 Token 规范，无默认黑字
- [ ] 输入框 / 按钮 / 下拉框 / tabs / expander 均适配深色
- [ ] 图表统一使用 §3.1 色板，无默认亮色
- [ ] 焦点态（按钮/输入框/tab）有青蓝 `:focus-visible` 轮廓；文字对比度达 WCAG AA（正文 ≥4.5:1，含 placeholder/11px 组标题/轴文字）
- [ ] 长耗时 Pipeline 调用期间顶栏「处理中…」chip 可见；浏览器标签标题含当前页名
- [ ] `prefers-reduced-motion: reduce` 下发光/过渡全部关闭
- [ ] vega tooltip / 图例无白底残留；侧边栏 toggle 与遮罩无白色残块
- [ ] 两页截图逐区域对照参考图（结构对照图1/图2，配色对照 Token 表）
- [ ] `pytest` 全绿（含新增 test_theme.py）
- [ ] `streamlit run app.py` 手工自检：第八节功能清单逐条通过，无报错

---

## 十、风险与对策

| 风险 | 对策 |
|------|------|
| Streamlit DOM 选择器随版本漂移 | 选择器以 `[data-testid]` 锚点；集中 theme.py 带版本注释；在 1.60.0 验证并写入验收 |
| `:has()` 选择器浏览器兼容 | 需 Chrome/Edge 105+、Safari 15.4+；演示环境为现代浏览器可接受；实测不兼容则回退基于 key 的属性链 |
| sticky 顶栏与 `st.chat_input` 锚底的层叠冲突 | z-index 分级：顶栏 > 内容；chat_input 保持默认锚底；浏览器实测 |
| altair 图表浅色残留 | 图表级 `configure` 全量覆盖 + 透明背景；逐图目检 |
| 顶栏按钮 rerun 与 sticky CSS 叠加的闪烁 | 首容器 sticky（非 fixed），不触发重排；实测观察 |
| 搬迁 chat 渲染到 `ui/chat_view.py` 引入回归 | 原样搬迁不改逻辑 + AppTest 冒烟 + pytest 全量 |

---

## 十一、实施顺序

1. **全局主题基底**：config.toml `[theme]` + `styles/theme.py` + app.py 注入，删除 `st.title/caption` → 两页基础深色跑通
2. **顶部导航栏**：`render_top_bar()` + sticky CSS + 删除 sidebar radio → 方案A 切换可用
3. **指标看板**：标题栏 → 霓虹卡片 + Sparkline → 横幅 → 3 图 altair 纵向
4. **对话界面**：`ui/chat_view.py` 搬迁 + 双列卡片化 + 侧边栏换肤
5. **测试与自检**：test_theme.py + pytest 全量 + 浏览器逐页目检（对照两张参考图）

每步完成后 `streamlit run app.py` 自检，确保无功能回归。
