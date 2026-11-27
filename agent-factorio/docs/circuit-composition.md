# Compound Circuit Unit Design

## 1. Document Status

- 状态：Compound Circuit MVP implemented
- 目标版本：Compound Circuit MVP
- 适用范围：Circuit Subagent、unit catalog、tick simulator 和 blueprint compiler
- 实施原则：先建立层级设计与确定性展开，再进行 compound 物理布局优化

## 2. Purpose

Compound circuit unit 允许一个电路单元通过连接多个已验证子单元构成，并继续作为普通单元被
复用、嵌套、仿真和编译。例如：

- one-shot timer 与 SR latch 组成 delayed latch；
- edge detector 与 counter 组成 event counter；
- timer、counter 和 comparator 组成 clock divider；
- 多个控制单元组成 station、物流或生产线控制器。

Compound 不是单独的电路类型，也不是 behavior variant。一个行为 variant 的具体
implementation 可以使用 primitive body，也可以使用 compound body。调用方只依赖单元契约，
不需要知道内部由多少个组合器或子单元构成。

## 3. Goals and Non-goals

### 3.1 Goals

- 把已验证单元作为带类型端口的组件进行组合。
- 支持 compound 继续嵌套 compound。
- 保留层级结构，供 Agent 解释、修改、诊断和复用。
- 确定性展开为现有 combinator IR，复用 tick simulator。
- 在生成蓝图前验证端口、信号、反馈、时序和物理连线。
- 支持一个行为 variant 的多个物理 implementation。
- 让相同输入和 catalog 版本产生相同的 resolved design。

### 3.2 Non-goals

第一阶段不包含：

- 让 LLM 直接生成未经类型检查的 blueprint JSON；
- 从多个已经物理编译的 blueprint string 拼接 compound；
- 自动修改游戏中的已有电路；
- 对任意输入序列进行完整形式化证明；
- 在同一版本内静默改变 unit contract 或默认行为；
- 第一阶段就求解全局最优布局。

## 4. Core Concepts

电路单元的身份与实现必须分层表达：

| Dimension | Meaning | Example |
| --- | --- | --- |
| `kind` | 单元职责和主要接口 | `timer`, `counter`, `sr-flip-flop` |
| `variant` | 同一职责下不同的外部行为 | `repeating`, `one-shot`, `reset-priority` |
| `version` | contract 的兼容版本 | `timer/one-shot@1` |
| `implementation` | 满足同一 contract 的具体实现 | `compact-v1`, `readable-v1` |
| `body_kind` | 实现内部的表达形式 | `primitive`, `compound` |
| `parameters` | 不改变 contract 的配置值 | `duration_ticks=300`, `step=2` |

这些维度不能相互替代：

- `timer/repeating@1` 可以同时有 compact primitive 和 readable compound 实现。
- `timer/one-shot@1` 与 `timer/repeating@1` 行为不同，因此是不同 variant。
- D flip-flop 与 SR flip-flop 的端口职责不同，应使用不同 kind，而不是 layout variant。
- duration、signal name 和 counter step 是参数，不为每个值创建 variant。

## 5. Unit Contract and Implementation

### 5.1 Stable Unit Identity

```python
class CircuitUnitRef(FrozenModel):
    kind: str
    variant: str
    version: int = Field(ge=1)


class CircuitImplementationRef(FrozenModel):
    unit: CircuitUnitRef
    implementation_id: str
```

`CircuitUnitRef` 标识行为契约。`CircuitImplementationRef` 标识可编译的具体实现。Blueprint
artifact 必须记录后者，确保 catalog 后续增加实现时仍能复现原设计。

`kind` 使用经过 catalog 校验的稳定字符串，而不是封闭 enum，以便 Agent 创建和注册
`delayed-latch` 等 compound unit。现有 `CircuitUnitKind` 在迁移期继续作为 built-in kind 的兼容
入口。

### 5.2 Contract

```python
class CircuitUnitContract(FrozenModel):
    ref: CircuitUnitRef
    ports: tuple[CircuitPortContract, ...]
    parameters: tuple[CircuitParameterDefinition, ...]
    assumptions: tuple[str, ...]
    invariants: tuple[str, ...]
    default_implementation: str
```

端口契约至少描述：

- 端口名称和方向；
- 值语义：level、pulse、count、value 或 signal bus；
- 默认 Factorio signal 及是否允许调用方重新绑定；
- 允许的值域或布尔约束；
- 时序语义，例如输入采样和输出可见延迟。

参数必须由对应 variant 的 schema 验证。未知参数、错误类型和越界值在进入 builder 前被拒绝。

### 5.3 Implementation Body

```python
class PrimitiveCircuitBody(FrozenModel):
    kind: Literal["primitive"] = "primitive"
    networks: tuple[str, ...]
    combinators: tuple[Combinator, ...]


class CompoundCircuitBody(FrozenModel):
    kind: Literal["compound"] = "compound"
    instances: tuple["CircuitUnitInstance", ...]
    nets: tuple["CircuitNet", ...]
    layout_hints: tuple["CircuitLayoutHint", ...] = ()


CircuitUnitBody = Annotated[
    PrimitiveCircuitBody | CompoundCircuitBody,
    Field(discriminator="kind"),
]


class CircuitUnitImplementation(FrozenModel):
    ref: CircuitImplementationRef
    body: CircuitUnitBody
    optimization_tags: tuple[str, ...] = ()
```

Primitive 表示内部直接由 combinator IR 构成，并不表示只能有一个组合器。当前 counter 和 timer
都属于 primitive。Compound body 只声明子单元实例和它们之间的逻辑连接。

## 6. Instances and Resolution

### 6.1 Authoring Instance

```python
class CircuitUnitSelector(FrozenModel):
    kind: str
    variant: str | None = None
    version: int | None = None
    implementation_id: str | None = None
    objective: str = "balanced"


class CircuitUnitInstance(FrozenModel):
    id: str
    unit: CircuitUnitSelector
    parameters: dict[str, str | int | bool]
    signal_bindings: dict[str, str] = Field(default_factory=dict)
```

Authoring design 可以只指定能力和目标，让 catalog resolver 选择兼容实现。`signal_bindings` 的 key
是端口名，value 是实际 Factorio signal，用于把不同子单元的语义端口绑定到同一逻辑信号。

### 6.2 Resolved Instance

进入 flatten 和 blueprint compilation 前，每个 instance 都必须解析为：

```python
class ResolvedCircuitUnitInstance(FrozenModel):
    id: str
    implementation: CircuitImplementationRef
    parameters: dict[str, str | int | bool]
    signal_bindings: dict[str, str]
```

解析结果保存在 `CircuitResolutionLock` 中。相同 authoring design、catalog revision 和 constraints
必须产生相同 lock。运行时不得在 flatten 过程中再次选择 variant。

旧版未指定 variant 的请求按以下默认值迁移：

```text
sr-flip-flop → reset-priority@1
counter       → up-wrap@1
timer         → repeating@1
```

## 7. Logical Nets

### 7.1 Net Is a Hyperedge

Factorio circuit wire 是多端点共享网络，因此 compound 连接使用 net，而不是一组普通的单向
edge：

```python
class CircuitPortRef(FrozenModel):
    instance_id: str | None
    port_name: str


class CircuitNet(FrozenModel):
    id: str
    signal: str
    endpoints: tuple[CircuitPortRef, ...] = Field(min_length=2)
    drive_policy: Literal["single", "sum"] = "single"
```

`instance_id=None` 表示 compound 自身的公开端口。对 compound 内部而言：

- compound input 是网络的外部 driver；
- compound output 是网络的 sink；
- child output 是 driver；
- child input 是 sink。

一个 driver 可以连接多个 sink。`single` net 只允许一个 driver；`sum` net 显式采用 Factorio
同名信号求和语义。多 driver 不得因为“通常能工作”而被隐式接受。

### 7.2 Signal Binding

每条逻辑 net 在 MVP 中只表达一个语义信号。物理编译器以后可以把多个互不冲突的逻辑 net
打包到同一红线或绿线上，但只有 concrete signal 不同、没有 wildcard reader 且不会产生串扰时
才能这样优化。这种优化不能改变逻辑 IR。Signal bus 端口保留在 contract model 中，但不属于
Compound Circuit MVP；MVP 遇到 bus connection 时应明确拒绝。

连接的所有端口必须能够绑定到 `CircuitNet.signal`。如果一个端口使用固定且不兼容的信号，
composition validator 应拒绝连接；不得假设 `signal-D` 会自动变成 `signal-P`。需要转换时必须插入
显式 adapter unit。

### 7.3 Network Identity

网络身份由层级路径和 net ID 决定，不由显示名称或 signal name 决定：

```text
factory-controller/delay/state
factory-controller/memory/state
factory-controller/reset
```

两个子单元都使用 `signal-C` 并不意味着它们相连。只有 compound net 显式连接的端口才会合并。

## 8. Hierarchy and Flattening

Compiler 同时保留两种表示：

- `hierarchical_design`：供 Agent 解释、修改、复用和定位错误；
- `flat_design`：供 tick simulator、physical compiler 和现有验证逻辑使用。

确定性展开步骤：

1. 根据 catalog revision 解析所有 selector。
2. 验证参数、端口和 signal binding。
3. 检测 unit definition dependency recursion。
4. 为 instance、combinator、network 和内部 signal 分配层级 namespace。
5. 递归展开 compound child。
6. 把 child boundary port 与 parent net 合并。
7. 归一化纯 wire 等价网络。
8. 输出 flat `CircuitUnitDesign` 和 source map。

Source map 保存 flat node 到层级路径的映射：

```text
node:memory
  ← controller/memory
  ← sr-flip-flop/reset-priority@1
  ← compact-v1
```

仿真、布局或 blueprint validation 失败时，错误消息必须引用层级路径，而不是只报告展开后的临时
ID。

### 8.1 Recursion and Feedback

需要区分两类环：

- definition dependency recursion：`A` 包含 `B`，`B` 又包含 `A`，必须拒绝；
- circuit feedback：输出通过网络返回输入，可以合法存在。

纯 wire 环会在归一化阶段合并为同一网络。具有状态意义的反馈必须经过至少一个 combinator
输出，因此具有至少一个 tick 的延迟，并由 flat simulator 验证。

## 9. Validation Pipeline

Compound design 必须按以下顺序验证：

```text
Schema validation
  → Catalog resolution
  → Definition recursion check
  → Port and parameter validation
  → Driver and signal compatibility
  → Assumption propagation
  → Deterministic flattening
  → Tick simulation
  → Compound invariant checks
  → Physical placement and routing
  → Blueprint structural validation
```

### 9.1 Structural Checks

- instance、net 和公开 port ID 唯一；
- 引用的 unit、variant、version、implementation 和 port 存在；
- 每条 net 至少有两个 endpoint；
- 端口方向和 value semantics 兼容；
- `single` net 不存在多个 driver；
- 所有必需 input 都已连接或具有显式 default；
- 不允许悬空的内部 output，除非 contract 标记为 optional；
- 不存在 definition dependency recursion。

### 9.2 Behavioral Checks

子单元已经通过验证并不等于 compound 自动正确。Compound 必须定义自己的外部场景和
invariants，并对展开后的整体 graph 进行逐 tick 仿真。

Child assumptions 在组合后形成 parent obligations。例如 counter 要求 reset 与 pulse 不在同一 tick
触发，compound 必须证明、约束或向上暴露这项条件。未解除的 obligation 会保留在 artifact 中，
不能静默丢失。

### 9.3 Timing Checks

单个 `latency_ticks` 不足以描述 compound。设计结果需要记录关键端口路径：

```python
class CircuitLatencyPath(FrozenModel):
    input_port: str
    output_port: str
    minimum_ticks: int
    maximum_ticks: int | None
```

状态单元或数据相关路径可以没有固定 maximum。关键 timing contract 必须由 trace 或专用 validator
验证。

## 10. Physical Compilation

Compound 不能通过拼接已经完成红绿线分配的 blueprint 生成。子单元独立编译时的 wire color、
anchor 和坐标选择可能在父级连接后冲突。物理编译必须从 resolved logical hierarchy 开始：

```text
Resolved hierarchy
  → Flat logical graph
  → Network conflict analysis
  → Child floorplanning
  → Global red/green assignment
  → Port placement
  → Wire routing
  → Relay insertion
  → Blueprint encoding
```

布局器应保留 child bounding box 和端口位置，但允许平移、旋转和选择兼容 implementation。
`layout_hints` 只影响物理结果，不得改变行为语义。

当前“每个 logical network 一个全局 anchor”的策略只适合小型 primitive。Compound compiler 应使用
局部端口 anchor 和分段 routing；超过单根 circuit wire 距离时，由 routing policy 插入 relay 或返回
明确的不可布线错误。

物理候选至少记录：

- combinator 和 relay 数量；
- width、height 和 area；
- 最大及总 wire length；
- latency；
- 未满足的 placement constraints。

只有行为验证和物理验证都通过的候选才能生成 blueprint string。

## 11. Agent and Tool Boundary

LLM 负责把玩家意图转换为结构化 composition request，并解释候选方案。Catalog resolution、
flatten、simulation、placement 和 blueprint generation 都由确定性代码完成。

建议的工具边界：

```text
list_circuit_units
describe_circuit_unit
list_circuit_variants
compose_circuit_unit
validate_circuit_composition
generate_circuit_blueprint
```

`compose_circuit_unit` 返回 authoring design，不直接返回未经验证的 blueprint。Agent 只能把通过完整
pipeline 的 artifact 提升为可供玩家导入的 Proposal。

## 12. Example: Delayed Latch

`delayed-latch@1` 在收到 start pulse 后等待指定时间，把 `q` 置为 1；reset 会清除 timer 和 latch。

```text
                  ┌─────────────────┐
start ───────────▶│ one-shot timer  │
                  │            done ├──────┐
reset ───────┬───▶│ reset           │      │
             │    └─────────────────┘      ▼
             │                      ┌──────────────┐
             └─────────────────────▶│ reset        │
                                    │ SR latch   q ├───▶ q
                                    │ set          │
                                    └──────────────┘
```

层级 body：

```python
CompoundCircuitBody(
    instances=(
        CircuitUnitInstance(
            id="delay",
            unit=CircuitUnitSelector(
                kind="timer",
                variant="one-shot",
                version=1,
            ),
            parameters={"duration_ticks": 300},
        ),
        CircuitUnitInstance(
            id="memory",
            unit=CircuitUnitSelector(
                kind="sr-flip-flop",
                variant="reset-priority",
                version=1,
            ),
            parameters={},
            signal_bindings={"set": "signal-D"},
        ),
    ),
    nets=(
        CircuitNet(
            id="start",
            signal="signal-S",
            endpoints=(self_port("start"), port("delay", "trigger")),
        ),
        CircuitNet(
            id="reset",
            signal="signal-R",
            endpoints=(
                self_port("reset"),
                port("delay", "reset"),
                port("memory", "reset"),
            ),
        ),
        CircuitNet(
            id="expired",
            signal="signal-D",
            endpoints=(port("delay", "done"), port("memory", "set")),
        ),
        CircuitNet(
            id="state",
            signal="signal-Q",
            endpoints=(port("memory", "q"), self_port("q")),
        ),
    ),
)
```

这个示例覆盖 MVP 的关键能力：child variant resolution、参数传递、reset fan-out、signal binding、
层级展开、跨单元时序和 compound invariant validation。

## 13. Artifact

```python
class CompoundCircuitArtifact(FrozenModel):
    contract: CircuitUnitContract
    hierarchical_design: CompoundCircuitBody
    resolution_lock: CircuitResolutionLock
    flat_design: CircuitUnitDesign
    source_map: dict[str, str]
    validation: CircuitValidationResult
    metrics: CircuitPhysicalMetrics | None
    blueprint: CircuitBlueprintArtifact | None
```

`hierarchical_design` 是可编辑来源，`flat_design` 是编译产物。不得根据 flat design 反向猜测原始
层级。验证失败时仍可以返回 hierarchy、trace 和 source map，但 `blueprint` 必须为空。

## 14. Implementation Phases

### Phase 1: Catalog and Versioned Contracts

- 引入 kind、variant、version 和 implementation identity。
- 把当前三个单元注册到 catalog。
- 保留旧请求的默认映射和当前 blueprint 输出。
- 用 registry dispatch 替换 `CircuitSubagent` 的硬编码 kind 分支。

### Phase 2: Composition IR and Flattening

- 实现 instance、port ref、net、resolution lock 和 source map。
- 实现 recursion、port、driver 和 signal validation。
- 递归展开 compound 为现有 flat IR。
- 使用 delayed latch 完成第一条端到端行为测试。

### Phase 3: Hierarchical Placement and Routing

- 为 child implementation 添加 bounding box 和 port anchors。
- 实现 floorplanning、全局 wire color assignment 和 routing。
- 支持 wire distance 检查及 relay insertion。
- 输出 compound blueprint 和物理 metrics。

### Phase 4: Candidate Optimization

- 针对 compact、low-latency、readable 和 balanced 目标生成候选。
- 对合法候选执行 Pareto 排序。
- 返回选择原因和可比较的备选方案。

## 15. Acceptance Criteria

Compound Circuit MVP 完成时应满足：

1. 当前 SR flip-flop、counter 和 timer 的请求及蓝图测试继续通过。
2. Catalog 可以列出默认 variant、contract 和可用 implementation。
3. delayed latch 能被建模为两个 child unit 和四条 logical net。
4. 两层 nested compound 可以确定性展开，所有 ID 都具有稳定 namespace。
5. definition recursion、未知端口、信号不兼容和非法多 driver 会被拒绝。
6. 合法 fan-out 和显式 `sum` net 可以通过验证。
7. Compound 外部场景能在 flat simulator 中得到预期 tick trace。
8. 错误消息可以从 flat node 映射回 compound instance path。
9. 相同 resolution lock 可以复现相同 flat IR 和 blueprint JSON。
10. 线路超过物理距离时会插入合法 relay，或返回明确的 routing failure。
11. 未通过行为或物理验证的设计不会输出 blueprint string。

## 16. Current Boundary

当前已经实现：

- versioned unit catalog、默认 variant 和 implementation resolution；
- repeating 与 one-shot timer variant；
- compound instance、port ref、single/sum logical net 和 signal binding；
- definition recursion、required input、driver、value kind 和 signal collision 检查；
- nested compound 的 deterministic flattening、stable namespace、source map 和 resolution lock；
- delayed latch 的整体 tick invariant validation 和 blueprint generation；
- CLI catalog discovery、variant 选择和 compound blueprint 输出。

当前 compound 在行为验证前展开为 flat `CircuitUnitDesign`，继续复用现有 simulator 和 blueprint
compiler。尚未实现保留 child bounding box 的 hierarchical floorplanning、自动 relay insertion、
physical candidate metrics、Pareto optimization，以及允许 Main Agent 创建任意 composition 的结构化
authoring tool。
