# Agent Factorio System Design

## 1. Document Status

- 状态：Draft
- 目标版本：Context Perception MVP
- 默认游戏环境：Factorio 2.0.x + Space Age 本地游戏或独立测试存档（与 instruction.md 一致）
- 默认交互模式：人类主导、Agent 辅助、只读感知优先

## 2. Product Positioning

### 2.1 核心定位

Agent Factorio 是一个辅助人类完成 Factorio 自动化系统设计的上下文感知 Agent。

它不是以独立通关为首要目标，而是帮助玩家理解当前工厂、分析问题并设计自动化方案，
重点覆盖：

- 信号网络与组合器逻辑。
- 物流系统、传送带、机械臂和物流机器人。
- 生产线、配方依赖、产能与瓶颈。
- 电力系统、燃料供给和能源冗余。
- 铁路、车站、列车条件和调度。
- 蓝图、模块化布局和扩建方案。
- 已有工厂的故障诊断与改造建议。

### 2.2 Agent 的角色

Agent 同时承担三个协作角色：

- 游戏环境观察员：感知角色周围环境并形成结构化上下文。
- 自动化设计助手：根据玩家目标提出可解释、可验证的设计方案。
- 工厂诊断工程师：定位断料、堵塞、断电、信号错误和产能不足等问题。

人类始终拥有目标定义、方案选择和游戏写操作的最终决定权。

### 2.3 长期目标

玩家可以在游戏过程中向 Agent 提问：

```text
我附近有哪些机器和物流连接？
为什么这条铁板生产线停了？
怎样用电路网络限制机器人仓储数量？
帮我设计一个可扩展的物流系统。
根据现有空间给出一套车站改造方案。
```

Agent 能读取与问题相关的真实游戏上下文，解释当前状态，给出一个或多个设计方案，比较
取舍，并在玩家明确批准后生成蓝图或执行受限修改。

## 3. First Milestone

### 3.1 目标

第一阶段只实现一项核心能力：

> Agent 能够只读感知游戏角色的环境，并向人类准确描述当前上下文。

感知范围包括：

- 当前角色、位置、地表和游戏 tick。
- 背包、手持物、制作状态和可用能力。
- 指定半径内的资源、地形、障碍和可建造空间。
- 附近实体的类型、位置、方向、配方和运行状态。
- 容器、机器和燃料库存的任务相关摘要。
- 电力、物流和信号连接的可用摘要。
- 数据来源、观察范围、新鲜度、缺失字段和未知项。

### 3.2 第一阶段输出

Agent 输出结构化 `GameContext`，并可以生成面向玩家的环境说明：

```text
角色位于 nauvis (12.5, -8.0)。
附近 20 格内有 4 座石炉、2 台热能采矿机和 1 个木箱。
两座石炉缺少燃料；东侧石炉的输出已满。
当前区域没有检测到电力网络。
信号网络信息尚未读取，需要进一步观察目标实体。
```

### 3.3 验收边界

第一阶段：

- 不移动角色。
- 不制作、放置、拆除或配置实体。
- 不修改库存、配方、信号和科技。
- 不读取与当前感知请求无关的整张地图。
- 不把未知状态推断成已知事实。

## 4. Non-goals

当前阶段不追求：

- Agent 独立完成游戏或自动通关。
- 无人监督地持续修改工厂。
- 代替人类决定最终设计方案。
- 完全依赖截图与键鼠模拟的视觉 Agent。
- 一次性读取整张地图或完整存档。
- 多个执行 Agent 同时修改游戏世界。

未来可以增加经过审批的执行能力，但它属于设计协作之后的独立能力层。

## 5. Design Principles

### 5.1 Human-led

Agent 提供事实、分析和设计选项；玩家负责确定目标、约束和最终选择。生成建议与修改游戏
必须是两个不同阶段。

### 5.2 Perception before reasoning

规划和诊断只能引用具有来源与时间信息的游戏上下文。上下文不足或过期时，Agent 应先
发起补充感知，不能根据 Factorio 常识猜测当前存档状态。

### 5.3 Read-first

感知 Tool 与写操作 Tool 分开注册。第一阶段运行时只加载只读 Tool，从能力层面保证不会
修改游戏。

### 5.4 Task-scoped context

Agent 按玩家问题获取最小必要上下文。例如分析信号网络时读取相关实体和连接，不把远处
矿区、敌人和无关库存放入模型上下文。

### 5.5 Structured facts

原始游戏事实使用类型化数据保存。自然语言解释由事实生成，聊天历史不是世界状态的事实
来源。

### 5.6 Proposal is not action

设计建议、蓝图草案、执行计划和真实游戏修改必须使用不同的数据类型和状态。任何写操作
都需要显式审批、权限校验和执行后验证。

## 6. System Architecture

```text
玩家问题 / 设计目标
        │
        ▼
┌──────────────────────────────┐
│ Main Agent Graph             │
│ Perceive → Context → Analyze │
│ → Design → Explain → Review  │
└──────────────┬───────────────┘
               │
       ┌───────┴────────┐
       ▼                ▼
┌─────────────┐   ┌─────────────┐
│ Design      │   │ Memory &    │
│ Subgraphs   │   │ Checkpoint  │
└──────┬──────┘   └─────────────┘
       ▼
┌──────────────────────────────┐
│ Game Context Layer           │
│ Query → Normalize → Fuse     │
│ → Scope → Mark uncertainty   │
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│ Read-only Perception Tools   │
│ Player / Area / Entity / Net │
└──────────────┬───────────────┘
               ▼
┌──────────────────────────────┐
│ On-demand Snapshot → Runtime│
└──────────────┬───────────────┘
               ▼
          Factorio World
```

未来的受限执行层位于 Proposal Review 之后，不与只读感知 Tool 混合：

```text
Approved Proposal → Policy → Action Scheduler → Write Tools → Verify
```

## 7. Main Agent Graph

```text
START
  ↓
load_session
  ↓
understand_request
  ↓
plan_perception
  ↓
observe_game
  ↓
build_game_context
  ├─ context_missing → plan_perception
  └─ context_ready
         ↓
route_design_domain
  ↓
analyze_or_design
  ↓
validate_proposal
  ↓
explain_to_human
  ├─ request_more_context → plan_perception
  ├─ revise              → analyze_or_design
  ├─ approved_action     → approval_execution_graph（未来）
  └─ complete            → END
```

### 7.1 当前已实现的运行时主循环

当前代码已经实现通用的：

```text
Observe → Assess → Plan → Dispatch → Execute → Refresh → Verify
```

并支持 Retry、Replan、Wait、Approval 和 checkpoint。`GameContextBuilder`、只读感知
Skill 和类型化 `AgentState.game_context` 已接入；第一阶段 Execute 只执行查询，不执行游戏
写操作。

### 7.2 Circuit Subagent

电路设计使用独立的确定性子图：

```text
CircuitUnitRequest
  → Standard Unit Synthesizer
  → Combinator IR
  → Tick Simulator
  → Invariant Checks
  → CircuitDesignResult
```

当前已实现 SR flip-flop、counter、repeating/one-shot timer 和 delayed latch compound。它们通过
versioned catalog、层级 logical net 和组合器 IR 表达，并在生成 Proposal 前执行逐 tick 行为验证。
Compound 会确定性展开并记录 resolution lock 与 source map。验证通过后，Blueprint Compiler 会
分配物理坐标和红/绿线，
生成经过解码回读及 Factorio 2.1 实机导入验证的 blueprint string。详细设计见
[Circuit Subagent Design](circuit-subagent.md)。多 variant、compound unit、层级展开和组合布局见
[Compound Circuit Unit Design](circuit-composition.md)。

## 8. Game Context Model

### 8.1 Observation 与 Context

`WorldObservation` 是一次游戏查询得到的原始快照；`GameContext` 是 Agent 针对当前问题
可以使用的上下文。两者不能混为一谈。

```python
class GameContext:
    observed_at_tick: int
    world_revision: int
    request_scope: str

    player: PlayerContext
    spatial: SpatialContext
    nearby_entities: list[EntityContext]
    networks: NetworkContext
    factory: FactoryContext
    progression: ProgressionContext
    risks: RiskContext

    recent_changes: list[WorldChange]
    relevant_memory: list[WorldMemory]
    unknowns: list[UnknownFact]
    freshness: dict[str, Freshness]
    sources: list[ContextSource]
```

### 8.2 上下文层次

| 层次 | 内容 | 典型查询 |
| --- | --- | --- |
| Character | 位置、背包、手持物、制作状态 | `observe_player` |
| Local space | 地形、资源、障碍、附近实体 | `observe_area` |
| Entity detail | 配方、库存、燃料、状态 | `observe_entity` |
| Network | 电力、物流、信号连接 | `observe_network` |
| Factory | 输入、输出、产率、瓶颈 | `inspect_production` |
| Task | 玩家问题、约束、候选方案 | Graph state |
| Temporal | tick、变化、过期程度 | Context Builder |

### 8.3 新鲜度和不确定性

每项上下文至少记录：

- 来源 Tool 或记忆记录。
- 观察 tick。
- 空间范围或目标实体。
- 是否为直接事实或推断。
- 是否过期、缺失或冲突。

模型不得把 `unknown`、`not_observed` 和 `empty` 当作同一个状态。

## 9. Perception Tools

第一阶段只注册：

- `observe_player_spacetime`（已实现）
- `observe_inventory`（已实现）
- `observe_area`（已实现）
- `observe_entity`（已实现）
- `find_nearby_resources`（已实现）
- `observe_entity_connections`
- `observe_power_network`
- `observe_logistic_network`
- `observe_circuit_network`
- `inspect_production`
- `inspect_research`

Tool 约束：

- 只读，不产生游戏副作用。
- 输入和输出通过 Pydantic 校验。
- 必须返回观察 tick、范围和数据完整性。
- 返回稳定错误码，不能只返回自然语言。
- 支持限制半径、实体数量和字段集合。
- Tool 不自行调用 LLM。

写操作 Tool 不进入第一阶段运行时白名单。

## 10. Skills and Domain Subgraphs

### 10.1 Perception Skills

- `perceive_character_environment`
- `inspect_selected_entity`
- `trace_nearby_connections`
- `refresh_stale_context`
- `describe_local_factory`

### 10.2 Design Skills

- `analyze_circuit_network`
- `design_circuit_condition`
- `analyze_logistic_flow`
- `design_logistic_system`
- `diagnose_production_bottleneck`
- `design_production_module`
- `analyze_power_capacity`
- `design_train_station`
- `generate_blueprint_proposal`
- `compare_design_options`

### 10.3 Domain Subgraphs

```text
subgraphs/
├── perception
├── circuit_network
├── logistics
├── production_design
├── power
├── rail
├── blueprint
├── diagnosis
└── approved_execution    # future, disabled by default
```

第一阶段只实现 `perception`。

## 11. Design Proposal Model

设计输出不是一段无约束文本，而是结构化 Proposal：

```python
class DesignProposal:
    id: str
    title: str
    problem: str
    context_revision: int
    assumptions: list[str]
    constraints: list[str]
    components: list[DesignComponent]
    connections: list[DesignConnection]
    alternatives: list[DesignAlternative]
    validation_checks: list[ValidationCheck]
    unknowns: list[str]
    requires_more_context: bool
```

人类可以接受、拒绝、修改约束或要求另一个方案。Proposal 在上下文发生关键变化后必须
重新验证，不能直接作为执行指令。

## 12. Graph State

```python
class AgentState:
    session_id: str
    user_request: str
    design_goal: Goal

    perception_plan: PerceptionPlan | None
    observation: WorldObservation | None
    game_context: GameContext | None

    active_domain: str | None
    design_plan: Plan | None
    proposal: DesignProposal | None
    human_decision: HumanDecision | None

    last_result: SkillResult | None
    route: str
    retry_count: int
    terminal_reason: str | None
```

状态保存结构化事实和决策，不保存已经拼接完成的 Prompt。

## 13. Factorio Bridge

### 13.1 Python Bridge

负责：

- 读取玩家显式导出的单人快照。
- 响应反序列化和协议版本检查。
- 将原始响应转换为 Pydantic Observation。
- 按半径、实体、网络和字段提供感知查询。
- 限制单次返回规模并标记截断。

### 13.2 Factorio Mod

第一阶段只负责读取：

- 玩家和角色状态。
- 指定范围内地形、资源和实体。
- 目标实体的公开运行状态与库存摘要。
- 电力、物流和信号网络的任务相关信息。
- 游戏 tick、地表和查询范围。

Mod 不保存 Agent 计划，不开放任意 Lua，不执行建造或作弊操作。

Mod 不做周期性同步。它订阅角色、实体、网络和设计区域相关的原生事件，只更新发生变化的
上下文域。Runtime 通过操作系统文件通知接收更新，不常驻轮询文件；快捷键和游戏内命令
仅用于强制重建基线。

### 13.3 Context Builder

负责：

- 标准化 Bridge 返回的原始 Observation。
- 合并当前任务、最近变化和相关世界记忆。
- 裁剪无关信息。
- 标注来源、新鲜度、截断和未知项。
- 判断是否需要补充感知。

### 13.4 Implemented Character Environment Slice

第一条真实链路已经实现：

```text
Factorio on_player_changed_position (or related player event)
  → game.tick + LuaPlayer.physical_surface + LuaPlayer.physical_position
  → protocol v1 JSON
  → script-output/agent-factorio/player-spacetime.json
  → native filesystem notification
  → SinglePlayerEventBridge.iter_player_spacetime_changes
  → PlayerSpacetimeResponse
  → PlayerSpacetimeObservation
  → AgentState revision update
```

其中“时间坐标”是确定性仿真的游戏 tick；“空间坐标”是 `surface + x/y`，不能只保存 x/y。
坐标响应 tick 与内部观察 tick 保持一致，使后续 Game Context 可以判断坐标是否过期。
仅坐标回退路径把 tick 用作 `WorldObservation.revision`。当前 Mod 面向 Factorio 2.1.x。

环境快照额外使用单调递增 `revision`。tick 是仿真时间坐标；revision 是事件导出顺序，避免
把同一 tick 内多个合法变化误判为冲突。主循环的 `WorldObservation.revision` 使用该值。

环境链路在此基础上增加：

```text
Inventory / nearby-world event / 4-tile movement boundary
  → bounded Lua inventory + entity + resource + circuit observation
  → player-environment.json
  → native filesystem notification
  → PlayerEnvironmentResponse
  → PlayerEnvironmentObservation
  → GameContextBuilder
  → AgentState.game_context
```

Mod 的固定导出上限为半径 32 tiles、256 个实体、256 个资源节点、256 个电路网络、512 条
物理线和每网络 128 个信号。Runtime 只能将其裁剪为更小任务范围，不能声称已观察超出导出
范围的数据；超范围请求返回 `SCOPE_NOT_AVAILABLE`。

电路数据链路是：

```text
Factorio entity/build/settings/wire-control event
  → LuaEntity.get_wire_connectors(false)
  → LuaWireConnector.real_connections + network_id
  → LuaCircuitNetwork.signals
  → player-environment.json (tick + monotonic revision)
  → native filesystem notification
  → PlayerEnvironmentObservation.circuit
  → GameContext.circuit_networks
  ├── observe_circuit_network LangChain Tool
  └── CircuitNetworkAnalyzer / analyze_circuit_network Skill
```

读取使用 `get_wire_connectors(false)`，不会为了观察而创建 connector。Factorio 没有独立的
接线/断线 runtime event，因此 Mod 用 linked `build` 与 `remove-pole-cables` 游戏控制作为
事件源，并在下一 tick 合并刷新；没有输入或领域事件时不扫描。

## 14. Human Review and Action Boundary

默认工作流到“解释和 Proposal”结束。未来如需应用方案：

1. Agent 将 Proposal 转换为可审查的 Action Plan。
2. 玩家查看影响范围、材料、风险和回滚方式。
3. 玩家明确批准。
4. Policy 校验动作白名单与空间范围。
5. Scheduler 串行执行。
6. Agent 重新感知并验证结果。

批量拆除、覆盖现有网络、攻击实体和大范围修改始终需要单独审批。

## 15. Memory

长期记忆只保存有复用价值的信息：

- 玩家命名的工厂区域和用途。
- 已确认的资源区、生产线和网络。
- 玩家采用过的设计约束与偏好。
- Proposal、审批结果和验证结果。
- 已确认的故障模式和解决方法。

记忆必须标记来源和最后确认 tick；旧记忆不能覆盖新的直接观察。

## 16. Safety

- 第一阶段只注册只读 Tool。
- 不向模型暴露任意 Lua 执行。
- 感知请求限制范围、数量和返回大小。
- 单人链路不需要网络端口或控制密码。
- 推断内容必须与直接观察分开。
- 没有玩家批准时不改变游戏状态。

## 17. Observability and Evaluation

每次运行记录：

- 玩家问题和感知计划。
- 调用的感知 Tool、范围、tick、耗时和截断情况。
- Game Context 的来源、新鲜度和未知项。
- 设计推理使用了哪些事实。
- Proposal、假设、替代方案和验证条件。
- 玩家接受、拒绝或修改的结果。

第一阶段核心指标：

| 指标 | 目标 |
| --- | --- |
| 角色位置读取准确率 | 100% |
| 已返回实体字段的协议校验率 | 100% |
| 只读感知产生游戏写操作 | 0 |
| 过期数据被标记 | 100% |
| 未知状态被虚构为事实 | 0 |
| 相同上下文的描述可复现 | ≥ 95% |

## 18. Technology Stack

| 模块 | 技术 |
| --- | --- |
| 语言 | Python、Factorio Lua |
| Agent 框架 | LangChain + LangGraph（唯一框架栈） |
| 主编排 | LangGraph StateGraph、checkpoint、interrupt |
| 模型与 Tool | LangChain Model API、Tool API |
| 数据校验 | Pydantic v2 |
| 游戏通信 | Factorio 领域事件 + `script-output` JSON 状态 + OS 文件通知 |
| 开发存储 | SQLite |
| 生产存储 | PostgreSQL |
| 服务接口 | FastAPI |
| 测试 | pytest + FakeFactorioBridge |
| 观测 | OpenTelemetry；LangSmith 可选 |
| 设计优化 | OR-Tools CP-SAT / MILP，电路仿真与约束验证 |

MCP 可以作为未来的外部适配器，但不作为第一阶段感知链路的核心依赖。

项目不混用 Google ADK 或其他 Agent runtime。Circuit Subagent、布局优化器、
蓝图编译器属于确定性领域服务；它们可以成为 LangGraph 节点或 LangChain Tool，
但不拥有第二套会话、调度或 checkpoint 机制。

## 19. Architecture Decisions

1. Agent 的核心定位是人类自动化设计助手，不是无人监督的自主玩家。
2. 第一能力是只读感知游戏角色环境。
3. 原始 Observation 与面向任务的 Game Context 分离。
4. 上下文不足或过期时先补充感知，不允许模型猜测世界事实。
5. 设计 Proposal 与真实游戏 Action 分离。
6. Tool、Skill、Subgraph 和 Main Graph 分层。
7. 写操作作为未来独立能力，默认关闭并要求人工审批。
8. 检查点恢复后必须与真实游戏状态对账。
9. 产品只面向单人游戏，不引入服务器或 RCON 依赖。
10. 感知由 Factorio 领域事件驱动，不进行周期性全量同步或文件轮询。
