# Factory Layout Planner Design

## 1. 文档状态

- 状态：v1 设计定稿(目标与顶层设计已确认)
- 前置：电路链路与只读感知已实现;`runtime/layout/` 已从 layout-optimizer 移植(布线层)
- 参考：[Helmod](https://mods.factorio.com/mod/Helmod)(速率层量化模型蓝本)、[optimization.md](optimization.md)

## 2. 目标阶梯

布局目标不是开关,而是阶梯;每层共用同一条验证管线:

| 层级 | 含义 | 本质 | 求解策略 |
| --- | --- | --- | --- |
| L0 feasible | 满足全部硬约束的任意布局 | 约束满足 | 配方数学 + 成排贪心摆放 + A* 布带 |
| L1 compact | 满足硬约束下占地/带长更优 | 启发式优化 | 候选生成(平移/镜像/复制)+ 局部搜索 + 评分 |
| L2 optimal | tile 数最小 | NP-hard 几何优化 | 局部搜索逼近;CP-SAT 无限期推迟 |

**硬约束**(不可谈判,写入输入契约):

- 每个输出端口的 `min_rate_per_second`(单位时间至少输出多少);
- 区域碰撞、I/O 连通;
- 已有固定实体不可覆盖。

优化目标(占地、带长、成本)永远排在硬约束之后。目标只改变"候选生成 + 评分",
验证器与 Proposal 结构不变 —— 加目标不欠架构债。

## 3. 输入契约

```python
class BoundaryPort(FrozenModel):
    item: str
    position: Point                     # 边界 tile + 朝向
    min_rate_per_second: float | None   # outputs 必填;inputs 可选(供应能力)

class FactorySpec(FrozenModel):
    area: Rectangle                     # 设计区 + 固定实体(障碍)
    inputs: tuple[BoundaryPort, ...]
    outputs: tuple[BoundaryPort, ...]
    recipes: tuple[RecipeRequest, ...]  # 目标产物与速率,或机器数覆盖
    goal: LayoutGoal

class LayoutGoal(FrozenModel):
    mode: Literal["feasible", "compact"]
    weights: ObjectiveWeights           # area / belt_length / cost(L1 用)
    allow_mirror: bool = False          # 候选生成开关
    allow_module_replication: bool = False
```

平移、镜像、复制是三个不同的抽象:

- **平移**是解的后处理(贴齐区域原点),免费;
- **镜像/旋转**是候选生成器,每个变体必须过验证器(带有方向性,镜像不一定合法);
- **复制(module replication)**把大工厂设计降维成"单元设计 × 平铺",是一等公民,
  熔炉列/生产块场景的首选表达。

## 4. 顶层管线(四层)

```text
FactorySpec (input, output, recipes, goal)
  ▼ ①速率层 ProductionPlan —— Helmod 式量化,纯数学,无搜索
  ▼ ②摆放层 PlacementSolution —— goal 决定候选生成策略
  ▼ ③布线层 BeltNetwork —— runtime/layout 现有 A* 引擎
  ▼ ④验证层 LayoutProposal —— 永远不变,信任的来源
```

## 5. 速率层(Helmod 式量化)

独立包 `runtime/production/`,本身就是可单独使用的生产计算器
(回答"30 铁板/s 需要多少炉子"),layout 摆放层消费它的结果。

### 5.1 数据来源(方案 A:桥接 mod 导出原型)

- Mod 在 `on_init` 与手动导出时写 `script-output/agent-factorio/game-data.json`
  (机器 crafting speed / 功率 / 插件槽,配方时间 / 原料 / 产物 / 允许机器类别),
  依旧只读、走同一条 JSON 通知管道;
- Python 侧 `PrototypeData` 加载并校验;测试使用手工夹具数据,不依赖游戏;
- 运行时若文件缺失/过期,明确报错,不用旧数据猜。

### 5.2 求解:反向传播

```text
queue = outputs 的 (item, min_rate)
每项:
  外界供应(FactorySpec.inputs)→ 记 raw_inputs,校验供应 ≥ 需求
  已解中间品 → 汇总需求,合并到同一条 line
  否则选配方 → machine_count = ceil(rate / (单次产出 × 机器速度 / 配方时间))
  原料需求按精确计数(exact count)向下传播,继续入队
```

- 机器数存两份:`exact_machine_count`(流量计算用)与 `machine_count`(向上取整,
  实际摆放用);取整带来的少量超产不做跨级抵扣,写入 assumptions;
- 机器选择:配方声明的 crafting 类别 ∩ 导出的机器,默认取名称排序第一个,
  可被请求覆盖(记入 resolution);
- 副产物:记入 `net_outputs` 盈余,v1 不做跨线抵扣。

### 5.3 诚实边界

| 情形 | 处理 |
| --- | --- |
| 歧义配方(同一产物多条配方) | 确定性默认 + `RecipeResolution` 记录选择与备选,Proposal 列为假设 |
| 循环配方(如 Kovarex) | 标记 `unresolved(cycle)`,不求解不动点 |
| 依赖链上有未解项 | 上游标记 `unresolved(blocked)`,不编造数量 |
| 无配方物品 | `unresolved(no_recipe)` |
| 输入端供应在设计区外 | 无法验证;声明了速率则校验,未声明记 `unknown` 假设 |
| 插件/beacon | v1 不建模(speed=1.0, productivity=0),写入 assumptions |

`plan.valid = True` 当且仅当无 unresolved 且全部输出达标。

### 5.4 Rated netlist output

The rate layer emits a **rated netlist** — the true input of placement and routing:

```python
class FlowEdge(FrozenModel):
    item: str
    rate_per_second: float
    from_group: str   # machine group | boundary port | bus
    to_group: str

class ProductionPlan(...):
    ...
    flows: tuple[FlowEdge, ...]
```

Machine-group footprints are themselves rate functions, not free placement
parameters: `group_footprint = machine_count × machine_footprint`.

中文补充:摆放的矩形尺寸由机器数决定;`flows`(谁供给谁、每秒多少)是摆放层
和布线层的真实输入 — 布局与输入/输出速率强相关,几何是速率的因变量。

## 6. Geometric optimization (rate-driven placement)

Placement, belts, pipes, and inserters form a geometric optimization problem
isomorphic to VLSI floorplanning / facility layout (FLP). Use the established
methodology, decomposed into three layers of different nature:

| Layer | Nature | Method |
| --- | --- | --- |
| Global placement | geometric optimization | raster + greedy constructive seed → simulated annealing / local search; move set: swap, translate, mirror, rotate, row reorder |
| Trunk structure | semi-structured | bus lane count derived from `Σ lanes`; groups attach by flow affinity |
| Local connection | pattern library (zero search) | inserter / pump snap patterns selected by rate |

### 6.1 Objective (FLP formulation)

Classic facility-layout objective — flow × distance:

```text
minimize  Cost = α·Area + β·Σ_ij ( rate_ij × distance_ij ) + γ·LaneUsage
```

- `rate_ij`: items/s on flow edge ij (rate-weighted, NOT uniform wirelength;
  a 40 items/s edge outweighs a 0.5 items/s edge by 80×, which pulls
  high-flow groups together — the formal version of the main-bus intuition).
- `distance_ij`: estimated rectilinear distance between group anchors
  (rate-weighted HPWL proxy, computable before routing).
- Hard constraints (never soft costs):
  - `capacity(route_ij) = lanes_ij × belt_tier_capacity ≥ rate_ij`
  - `inserter_supply(machine) ≥ machine_input_rate` per machine
  - no footprint overlap; boundary ports fixed.

### 6.2 Lane sizing; belts vs pipes

```text
belts: lanes_ij = ceil( rate_ij / belt_tier_capacity )
       length affects fill latency and entity cost only — not throughput.
pipes: throughput decays with run length
       pump_cadence = f(rate, length) — the only length-coupled mode.
```

Two different constraint classes in the router: belts are checked against
capacity, pipes against the pump-distance table.
中文补充:带查容量,管查泵距 — 布线层把两者作为不同约束类处理。

### 6.3 Inserters are a pattern library, not a search problem

An inserter swings at a known constant rate (≈1–3 items/s depending on type and
stack bonus). Feeding a 30 items/s machine is a *local pattern selection*
problem — belt-in-reach, multi-inserter, direct-insert — snapped by rate,
outside the global optimizer.
中文补充:inserter 活动范围只有 1–2 格,按速率从验证过的模式库里选,不进全局搜索。

### 6.4 Search, symmetry, and replication

- Cheap proxy cost during simulated annealing; expensive A* routing runs only
  on top candidates.
- Translation is post-processing (anchor to area origin), free.
- Mirror/rotate are **candidate generators**; each variant must pass the
  verifier (belts are directional — a mirrored layout may be invalid). The
  verifier vetoes; legal candidates form the Pareto set.
- `module replication` shrinks the search from O(global) to O(unit cell):
  optimize one cell, tile N copies. First-class for smelting columns and
  production blocks.

### 6.5 Why not MILP/CP-SAT as the backbone

Routing is inherently graph-flow; MILP blows up beyond ~20 machine groups.
CP-SAT is reserved for small subproblems (e.g. tile-minimal single-row ordering
with a fixed topology).
中文补充:主干用模拟退火/局部搜索,CP-SAT 只做小而硬的子问题。

## 7. 验证层诚实度分级

| 级别 | 检查 | 结论措辞 |
| --- | --- | --- |
| 解析校验(v1) | 机器产能 ≥ 需求;每条物流边速率 ≤ 带容量(`BeltPath.capacity`) | "按 belt 物理上限应当满足" |
| 逐 tick 仿真(后续) | 真实物品流、饱和、堵头 | "仿真验证满足" |

Proposal 必须写明验证级别,不冒充;边失败时报瓶颈位置(哪条边/哪个机器组)。

## 8. v1 范围

做:速率层(Helmod 式)+ rated netlist(`flows`)+ 原型导出 + CLI
(`plan-production`)+ 夹具测试;游戏数据对接与摆放/布线/Proposal 的串联为
后续切片。

不做(显式):插件/beacon 效应、循环配方求解、跨线副产物抵扣、几何优化搜索
(模拟退火/镜像/复制候选 — §6 的进阶切片)、CP-SAT、逐 tick 带仿真。
