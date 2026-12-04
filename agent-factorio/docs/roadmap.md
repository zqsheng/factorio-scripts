# Agent Factorio Implementation Roadmap

## Current Status

Agent 编排已统一为 LangChain + LangGraph：不再使用 Google ADK。LangChain 提供消息、
模型适配和 Tool 协议，LangGraph 提供路由、状态、checkpoint、interrupt 和恢复。
电路编译器与布局优化器保持普通 Python 领域服务，由图节点通过白名单 Tool 调用。

已经完成通用 LangGraph 主循环：

- Goal、Plan、PlanStep、WorldObservation、SkillContext 和 SkillResult。
- Bridge、Planner、GoalEvaluator 和 Skill 扩展协议。
- Skill 白名单注册表。
- Observe、Assess、Plan、Dispatch、Execute、Refresh、Verify 主流程。
- Retry、Replan、Wait、Approval、checkpoint 和最大循环保护。
- 六条主循环行为测试。

已经实现角色时间/空间坐标的首个垂直切片：只读 Lua Mod 订阅角色原生事件，更新单人
JSON 状态；Runtime 通过原生文件系统事件实时接收变化，并形成类型化
`PlayerSpacetimeObservation`。链路不做周期性扫描，不需要服务器或密码。

已经补全第一阶段角色环境感知：背包、附近玩家实体、资源、实体详情、查询半径、字段裁剪、
数量限制与截断标记。Mod 在背包/世界事件和角色跨越 4 tiles 时重建环境快照；Runtime 将其
构建为带来源、新鲜度和未知项的 `GameContext`，并提供 CLI、LangChain Tool 和只读 Skill。

已经补全首个电路网络感知切片：Mod 读取红/绿 connector、物理连接、network ID 和信号快照，
Runtime 执行范围裁剪、边界标记、截断传播和确定性结构分析，并通过 Factorio 2.1 headless
场景验证真实红线连接。

已经实现 Circuit Subagent 的 compound MVP：versioned unit catalog、SR flip-flop、counter、
repeating/one-shot timer、delayed latch、层级 logical net、deterministic flattening、resolution lock、
逐 tick 仿真、signed 32-bit 信号语义、行为不变量验证和 CLI。

已经实现 Circuit Blueprint Compiler：逻辑网络红/绿二着色、端口 anchor、组合器实体布局、
wire connector、blueprint JSON、压缩字符串、解码回读和 Factorio 2.1 隔离进程导入验证。

已经落地工厂布局 v1（2026-12-04）：`runtime/quantify/` 量化包（反向求解机器数、
rated netlist、按需运输量化：带档位/车道数/爪数）、`runtime/layout/` 布线引擎移植与
统一流模型（belt/underground/pipe、闭环、inserter、分流器）、`LayoutPlanner` 可行模式
布局生成、`LayoutVerifier` 解析验证；助手新增 quantify 工具域与 `PlayerPreferences`
玩家偏好（机器/带档/爪，量化与布局两阶段生效）。

## 1. Delivery Strategy

实施顺序是：

```text
只读游戏连接
  → 角色环境感知
  → Game Context
  → 人类可读解释
  → 自动化设计分析
  → 结构化 Proposal
  → 可选的审批后执行
```

在只读感知稳定以前，不开发游戏写操作。

## 2. Milestone 0: Runtime Foundation

### 已完成

- 检查点主循环。
- 类型化运行时模型。
- Skill 注册与路由。
- 有界重试和重新规划。
- 人工审批暂停与恢复。
- 主循环自动测试。

- [x] `GameContext`、`ContextSource`、`Freshness` 和 `UnknownFact` 模型。
- [x] `GameContextBuilder`。
- [x] `FakeFactorioBridge` 通用模拟器。
- [x] 项目依赖配置和统一测试命令。

### 验收标准

- 不启动 Factorio 即可模拟不同观察结果。
- 原始 Observation 能生成带来源和新鲜度的 Game Context。
- 缺失与未知状态不会被表示为空集合或确定事实。

## 3. Milestone 1: Read-only Character Perception

这是当前优先级最高的阶段。

### 交付物

- [x] 最小只读 Factorio Bridge Mod。
- [x] Factorio 事件 + 原生文件系统通知的单人 Event Bridge。
- [x] `observe_player_spacetime`：游戏 tick、地表和 x/y 坐标。
- [x] 独立测试场景和启动配置。
- [x] `observe_inventory`。
- [x] `observe_area`。
- [x] `observe_entity`。
- [x] `find_nearby_resources`。
- [x] 查询范围、字段选择、数量限制和截断标记。
- [x] Mod/Python 协议契约测试与 Factorio 2.1 实机测试。

### 验收标准

- 能稳定读取角色位置、地表、背包和游戏 tick。
- 能读取指定半径内的资源和实体。
- 能获取目标实体的位置、方向和运行状态摘要。
- 每条结果包含来源、观察 tick 和查询范围。
- 重复感知不会改变任何游戏状态。
- 快照缺失、过期或协议不兼容时明确报错。
- 不使用任意 Lua 执行接口。

## 4. Milestone 2: Game Context and Human Explanation

### 交付物

- [x] `GameContextBuilder`。
- [x] 上下文来源、新鲜度、未知项和截断标记。
- [x] 面向任务的半径、数量和字段裁剪。
- [x] `perceive_character_environment` Skill。
- [x] `inspect_selected_entity` Skill。
- [x] `describe_local_factory` Skill。
- [x] CLI 与 LangChain Tool 中的上下文读取。
- [x] 同 tick 冲突与 revision 倒退检测；新 tick 变化视为正常世界演进。

### 验收标准

- 玩家可以询问“我周围有什么”。
- Agent 的回答能对应真实实体、位置和状态。
- 上下文不足时会请求补充感知。
- 过期数据会明确标记或刷新。
- Agent 不会把未读取的信号、电力或库存状态编造成事实。

## 5. Milestone 3: Factory Layout and Circuit Optimization

这是产品的核心阶段。Agent 根据玩家导出的设计区域、目标产率和可用技术计算候选方案，
而不是直接控制角色建设。

### 5.1 Circuit Network

- [x] 读取目标实体和红/绿线连接。
- [x] 读取 network ID、连接规模和有界信号快照。
- [x] 标记跨范围连接、缺失网络元数据和截断。
- [x] 提供 CLI、LangChain Tool 和只读分析 Skill。
- 解释现有信号流和组合器条件。
- 发现常见配置错误。
- [x] 根据玩家目标合成首批结构化标准电路单元。
- [x] 用离线 tick 仿真验证 SR flip-flop、counter 和 timer 行为。
- [x] 支持 versioned behavior variant 与 implementation catalog。
- [x] 支持 typed compound unit、嵌套展开、driver/signal 检查和 resolution lock。
- [x] 生成并验证 one-shot timer 与 delayed latch compound。
- 验证蓝图中的信号名称、连接方向和条件一致性。
- [x] 将已验证逻辑网络编译为物理组合器布局和 blueprint string。
- 保留 child bounding box，优化长距离 relay 和更紧凑的层级布局。

### 5.2 Factory Layout

- 根据目标产物和速率计算配方图、机器数、模块和信标需求。
- 在玩家选择的区域内处理固定实体、障碍、输入点和输出点。
- 联合优化机器放置、传送带、机械臂、管道和物流连接。
- 支持吞吐、占地、建造成本、功耗、扩展性等可配置目标。
- 输出 Pareto 候选方案，不声称不同偏好下存在唯一“绝对最优”。

### 5.3 Logistics System

- 读取传送带、机械臂、容器和物流网络上下文。
- 分析输入、输出、吞吐和潜在堵塞。
- 提出传送带或机器人物流方案。
- 比较占地、吞吐、能耗和扩展性。

### 交付物

- `circuit_network` Subgraph。
- `factory_layout` Subgraph。
- `logistics` Subgraph。
- `OptimizationRequest`、`ObjectiveWeights` 和 `OptimizationResult` Schema。
- `DesignProposal` Schema。
- 多方案比较和假设列表。
- Proposal 上下文版本校验。

### 验收标准

- 所有设计引用真实 Game Context。
- 布局满足碰撞、配方、输入输出、连接和目标吞吐硬约束。
- 电路方案通过离线 tick 仿真和不变量检查。
- Proposal 明确列出假设、约束、未知项和验证步骤。
- 上下文变化后，旧 Proposal 会被标记为需要重新验证。
- 设计输出不会自动修改游戏。

## 6. Milestone 4: Blueprint and Design Validation

### 交付物

- 将批准的 Proposal 转为蓝图草案。
- 实体编号、位置、方向和连接校验。
- 材料、占地和关键吞吐估算。
- 设计前后差异预览。
- 玩家反馈驱动的方案修订。

### 验收标准

- 蓝图草案可以离线解析和验证。
- Agent 不声称未经游戏测试的蓝图已经可用。
- 玩家可以在导入前审查完整变更。

## 7. Milestone 5: Optional Approved Execution

该阶段默认关闭，仅在感知和 Proposal 验证稳定后开展。

### 交付物

- 独立写操作 Tool 白名单。
- Policy 和 Action Scheduler。
- 影响范围、材料和风险预览。
- 人工审批中断。
- 幂等动作 ID、动作日志和结果验证。

### 验收标准

- 未经批准不会产生游戏写操作。
- 写操作串行执行。
- 网络超时时不会盲目重放副作用动作。
- 执行后重新感知并验证结果。

## 8. Evaluation Scenarios

第一阶段至少覆盖：

1. 角色位于空旷出生区。
2. 角色靠近资源和手工生产设施。
3. 角色位于密集工厂中。
4. 查询半径内实体数量超过限制。
5. 目标实体在查询期间被移除。
6. 快照不存在、过期或导出后工厂发生变化。
7. 上下文包含新观察与旧记忆冲突。
8. Agent 被问及尚未观察的信号网络状态。

## 9. Priority

下一优先级是读取实体连接与红/绿电路网络，并把观察结果接入 Circuit Subagent；同时扩展
Circuit Unit Catalog，支持多个已验证单元的组合布局。两条链路都保持 Proposal 与真实游戏
写操作分离。
