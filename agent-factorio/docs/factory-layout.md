# Factory Layout Planner Design

## 1. 文档状态

- 状态：v1 已实现并测试通过(2026-12-04;135 tests)。速率层 `runtime/quantify/`、布局层 `LayoutPlanner`(可行模式)与 `LayoutVerifier` 落地;`runtime/layout/` 已从 layout-optimizer 移植(布线层)
- 前置：电路链路与只读感知已实现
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
    position: Point  # 边界 tile + 朝向
    min_rate_per_second: float | None  # outputs 必填;inputs 可选(供应能力)


class FactorySpec(FrozenModel):
    area: Rectangle  # 设计区 + 固定实体(障碍)
    inputs: tuple[BoundaryPort, ...]
    outputs: tuple[BoundaryPort, ...]
    recipes: tuple[RecipeRequest, ...]  # 目标产物与速率,或机器数覆盖
    goal: LayoutGoal


class LayoutGoal(FrozenModel):
    mode: Literal["feasible", "compact"]
    weights: ObjectiveWeights  # area / belt_length / cost(L1 用)
    allow_mirror: bool = False  # 候选生成开关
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

独立包 `runtime/quantify/`,本身就是可单独使用的生产计算器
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
    from_group: str  # machine group | boundary port | bus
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

### 6.1 Problem formulation (min-cost)

The layout problem is a constrained min-cost problem. Given machine groups G,
boundary ports P, junctions J, and the rated netlist E — each edge
`e = (item, r(e), from, to)` with `r(e)` in items/s:

**Objective**

$$
\min \;\; \sum_{e \in E} r_e \, \mathrm{len}(e)
\; + \; \alpha \cdot \mathrm{Area}
\; + \; \gamma \sum_{e \in E} \mathrm{turns}(e)
$$

**Constraints** (hard, never soft costs):

- capacity: $\mathrm{cap}(\mathrm{path}_e) \geq r_e$ — lanes × tier ≥ rate
- footprints pairwise disjoint, within bounds
- flow conservation at junctions: $\sum \mathrm{in} = \sum \mathrm{out}$
- inserter supply ≥ machine input rate

- `r(e)`: items/s demanded on edge e — rate-weighted, NOT uniform wirelength
  (a 40 items/s edge outweighs a 0.5 items/s edge by 80× — the formal
  main-bus intuition).
```

- `r(e) · len(e)` is the classic facility-layout "flow × distance" term:
  rate-weighted, NOT uniform wirelength (a 40 items/s edge outweighs a
  0.5 items/s edge by 80× — the formal main-bus intuition).
- `len(e)` is the routed length in tiles (exact after routing; an HPWL
  proxy before routing). Hard constraints are never soft costs.
- The objective is **backend-independent**: every solver (greedy, CP-SAT,
  SA) minimizes the same function, so all candidates are comparable by a
  single number.

#### Solver backends and the problem IR

The problem is data (`LayoutProblem`: groups, nets, junctions, weights);
algorithms are pluggable backends behind one protocol:

```text
LayoutProblem ──▶ LayoutSolver(Protocol) ──▶ LayoutSolution
                     ├── greedy + A*        (default; feasible fast)
                     ├── CP-SAT placement   (min Σ r·dist + packing;
                     │     backend="cp-sat", available via OR-Tools)
                     ├── per-net min-cost routing + junction conservation
                     └── SA                 (mirror/replication candidates)
```

Two-stage decomposition keeps each backend tractable: placement is a
discrete packing/min-cost assignment (CP-SAT territory, tens of groups);
routing then solves per-net min-cost paths — A* with unit costs IS a
single-net min-cost path solver, and junction flow conservation expresses
the splitter semantics.
中文补充:问题的"值"全部是数据(`LayoutProblem`),算法可插拔;分流器 = 流守恒,
布线 = 逐网最小费用路,摆放 = CP 打包 + 最小费用。

### 6.2 Lane sizing; belts vs pipes

$$
\text{belts: } \mathrm{lanes}_e = \left\lceil \frac{r_e}{\tau_t} \right\rceil
$$
belt length affects fill latency and entity cost only — not throughput.

$$
\text{pipes: } \mathrm{throughput}(e) = g\big(r_e, \mathrm{len}(e)\big)
$$
pipe throughput decays with run length; pump cadence follows — the only
length-coupled mode.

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

## 8. Worked Example: 30 iron plates/s smelting block (modeling draft)

> Status: discussion draft — clarifies the mathematical model; not final,
> drives no implementation.

### 8.1 Case instantiation

Requirement: output 30 iron plates/s. One machine group = the furnace row;
iron ore 30/s enters from the boundary.

```text
Sets and parameters (from quantifier output + prototype export):
  G = {furnace}                         # one machine group
  P = {in:iron-ore, in:coal, out:iron-plate}
  E = {e1: (iron-ore, 30, in → group),
       e2: (iron-plate, 30, group → out),
       e3: (coal, 2.16, in → group)}    # stone-furnace variant only: fuel flow

Parameters:
  stone furnace    footprint 2×2, 0.3125 plates/s, 90 kW  → 96 furnaces, coal 2.16/s
  electric furnace footprint 3×3, 0.625 plates/s, 180 kW  → 48 furnaces, 8.64 MW
  belt tier throughput: yellow 15 / red 30 / blue 45

Machine input taxonomy (three classes, modeled differently):
  main material flow → flow edge (belt/lane sizing, rate-coupled)
  fuel flow          → flow edge (second belt, typically on the far side of
                       the row; rate = energy draw ÷ fuel heating value)
  electricity        → coverage constraint (pole reach) + power aggregate
                       (8.64 MW affects upstream power planning)
  # fuel rate derivation: coal 4 MJ/unit → 90 kJ/s ÷ 4000 kJ/unit = 0.0225 u/s
```
中文补充:机器输入分三类 — 主原料、燃料(可推导的物流边)、电力(覆盖约束),建模方式各不相同。

### 8.2 Decision variables (layered model — placement stage)

$$
n_c, n_r \in \mathbb{Z}_{\geq 0}, \quad
(x_g, y_g) \in \mathbb{Z}_{\geq 0}^2, \quad
L_e \in \mathbb{Z}_{\geq 1}, \quad
\mathrm{path}_e \in \text{tile sequences}
$$

- $n_c, n_r$: columns/rows inside the group
- $(x_g, y_g)$: group anchor
- $L_e$: belt lanes per flow edge
- $\mathrm{path}_e$: solved by the router (proxy length at placement)

### 8.3 Constraints (instantiated)

- capacity: $n_c \cdot n_r \geq \lceil \text{machines} \rceil$ — 96 (stone) / 48 (electric)
- collision: machine footprints pairwise disjoint, within bounds
- $L_{e_1} \cdot 15 \geq 30 \Rightarrow L_{e_1} \geq 2$ (yellow); $L_{e_2} \geq \lceil 30 / \tau \rceil$; $L_{e_3} \geq 1$ (coal 2.16/s, yellow suffices)
- coverage (electric only): every furnace within pole reach, 8.64 MW total
- inserters: $0.3125 < 0.83 \Rightarrow$ 1 per furnace

### 8.4 Objective (instantiated)

Stone variant:

$$
\min \;\; 30\,\mathrm{len}(e_1) + 30\,\mathrm{len}(e_2)
+ 2.16\,\mathrm{len}(e_3) + \alpha \cdot \mathrm{Area}
$$

Electric variant:

$$
\min \;\; 30\,\mathrm{len}(e_1) + 30\,\mathrm{len}(e_2)
+ \alpha \cdot \mathrm{Area} + \lambda \cdot \text{uncovered}
$$

Both main edges share rate 30; the stone variant adds a low-weight fuel term
(2.16/s) that still decides whether a second belt channel exists. For the
electric variant, coverage enters either as a penalty (λ) or as a hard
constraint — undecided.
中文补充:石炉方案多一条煤流;电炉方案电力进目标(罚项)或作硬约束,待定。

### 8.5 Modeling questions raised by this example

1. **Row/column ratio vs belt length**: 96 furnaces as 2×48 or 4×24? Flatter
   means longer port distances; squarer means more Area. What proxy for
   `len(e)` at placement time (anchor manhattan, port-to-port)?
2. **Tier-space trade-off**: 30/s via 1 blue belt (narrow channel) or 2 red
   (channel +1 wide)? Lane count is not a free parameter — it changes Area.
3. **Port geometry**: fixed y on the boundary, or sliding (variable)?
4. **Inserter-to-furnace side**: which side of the belt? Pattern choice
   constrains group row height (the belt channel must hug the furnace row).
5. **Dual-input geometry (stone)**: ore and coal belts on opposite sides of
   the row (classic) or same-side double belt? Coal's 2.16/s weight is low,
   but its channel geometry is decided by the inserter pattern, not by rate.
6. **Electricity as a constraint class**: pole reach is a disk-coverage
   constraint — a different class from flow edges. Requires exporting pole
   reach (not in game-data.json yet), or v1 assumes "power access is
   guaranteed by the player".
中文补充:以上六条即本案例暴露的建模决策点,逐条讨论定稿后 §8 转为正式模型。

### 8.6 Mathematical model (formal, MILP)

The placement stage (layered model) is a mixed-integer linear program.
Routing is solved post-hoc per net (A* = single-net min-cost path); the
model uses a linear proxy length per edge.

**Sets**

$$
G = \{F\} \text{ (furnace group)}, \quad
E = \{e_1\, (in \to F),\ e_2\, (F \to out)\}, \quad
T = \{\text{yellow}, \text{red}, \text{blue}\}
$$

**Parameters**

$$
r_{e_1} = r_{e_2} = 30, \quad
W_F = 48,\ H_F = 8, \quad
\tau_{\text{yellow}} = 15,\ \tau_{\text{red}} = 30,\ \tau_{\text{blue}} = 45
$$

with canvas bounds $W, H$, area weight $\alpha \in \mathbb{R}_{> 0}$, and
fixed boundary ports $p_{in} = (0, y_{in})$, $p_{out} = (W-1, y_{out})$.

**Decision variables**

$$
(x_F, y_F) \in \mathbb{Z}_{\geq 0}^2, \quad
L_{e} \in \mathbb{Z}_{\geq 1}, \quad
d_e \in \mathbb{Z}_{\geq 0}, \quad
b_{gh} \in \{0,1\}, \quad
A \in \mathbb{Z}_{\geq 0}
$$

- $(x_F, y_F)$: group anchor (top-left corner)
- $L_e$: belt lanes assigned to edge $e$
- $d_e$: proxy routed length of edge $e$ (manhattan, linearized via $|\cdot|$ aux vars)
- $b_{gh}$: separation selector between boxes $g$ and $h$ (4-way)
- $A$: used canvas area (bounding box of all groups)

**Model**

Objective:

$$
\min \quad \sum_{e \in E} r_e \, d_e + \alpha A
$$

Capacity and lane bounds:

$$
\tau_{t(e)} L_e \geq r_e, \quad L_e \geq 1 \quad \forall e \in E
$$

Placement bounds:

$$
0 \leq x_F \leq W - W_F, \quad 0 \leq y_F \leq H - H_F
$$

Non-overlap (one of four separations holds; linearized by $b_{gh}$):

$$
(x_F + W_F \leq x') \lor (x' + W' \leq x_F) \lor
(y_F + H_F \leq y') \lor (y' + H' \leq y_F)
$$

Proxy routed length:

$$
d_e = |x_{u_e} - x_{v_e}| + |y_{u_e} - y_{v_e}| \quad \forall e \in E
$$

Area:

$$
A = \Big(\max_g(x_g{+}W_g) - \min_g x_g\Big)
\cdot \Big(\max_g(y_g{+}H_g) - \min_g y_g\Big)
$$

The area product above is nonlinear, so this is not a MILP as written. The
current CP-SAT backend instead uses the linear proxy `span_x + span_y` for
compactness. Placement is only a candidate: routing and verification can still
reject it, and the current implementation does not retry failed candidates.

**Instantiation on this example** (stone variant, q = 24 per row, yellow tier):

```text
G = {F}:  W_F = 24·2 = 48, H_F = 4·2 = 8, M_F = 96
E:  r_{e1} = r_{e2} = 30
capacity:  15·L_{e1} ≥ 30 → L_{e1} ≥ 2 ;  L_{e2} ≥ 2
objective: min 30·(d_{e1} + d_{e2}) + α·A
```

**Degeneracy note (why this case is instructive):** with a single group
between a left input port and a right output port, the manhattan proxy
yields `d_{e1} + d_{e2} = (W − W_F) + (y_out − y_in) − H_F` — all anchor
coordinates cancel. The flow term is constant; only the α·A term retains
geometric preference (squarer = smaller A). The objective becomes genuinely
position-sensitive only with **two or more groups** (relative placement
matters) or **sliding ports** (variable y_in/y_out). This is the formal
argument for making multi-group, sliding-port cases the first real test of
the CP-SAT backend.
中文补充:形式化为 MILP;单组案例中锚点坐标在目标里相消,退化为"选行列比最小化面积"
— 这正是需要多组/滑动端口的正式论证。

## 9. v1 实现状态

已实现(2026-12-04,135 tests 守护):

- 速率层 `runtime/quantify/`:配方解析 DFS(判环/歧义记录)+ 拓扑需求传播;
  机器数、rated netlist(`flows`)、原料/能耗、unresolved 诚实上报
- 运输量化 `size_transport`(**按需求解**):每条流量边的带档位/车道数/
  全档位对照;爪数按机器分摊(单爪吞吐由玩家申报)
- 原型导出:桥接 mod 写 `game-data.json`(机器含脚印、配方、建筑脚印、带档位)
- CLI `plan-production`;助手工具 `plan_production` / `search_production_recipes`
  / `search_buildings` / `plan_belt_layout`
- 布局层 v1:`LayoutPlanner`(可行模式,含镜像/垂直候选)+ `LayoutVerifier`
  (界内/重叠/交叉/容量/连通等命名检查),无效计划直接拒绝

后续切片(显式不做):

- 插件/beacon 效应、循环配方求解、跨线副产物抵扣
- 摆放搜索进阶(模拟退火/镜像/复制候选 — §6 的进阶切片)、
  inserter 摆放模式库、逐 tick 带仿真、CP-SAT

## 10. Recursive unit-cell layout (v2 design)

> Status: design draft (2026-12-25). Not implemented. Supersedes the
> candidate-generator framing of §6.4 — replication becomes the *primary*
> architecture rather than one candidate strategy among several.

### 10.1 Why recursion

v1 places groups by stacking them in dependency order and routes each flow
edge independently. The search space is a tile coordinate per entity, which
is why CP-SAT is restricted to group anchors (§6.5) and why nothing currently
minimizes the §6.1 objective — `LayoutSolution.transport_cost` is measured but
never optimized, and `LayoutProposal.candidates` is never ranked.

A recursive grammar inverts the problem: **solve one unit cell exactly, then
expand it by transformation.** Search moves from $\mathbb{Z}^{2n}$ tile
coordinates to a small combinatorial space of tree parameters — which cell,
how many, what orientation, how blocks arrange. This matches the domain
instead of fighting it: a smelting column *is* $N$ copies of a two-furnace
cell, a main-bus factory *is* $M$ copies of a bus slice, a mall *is*
recursive by construction.

It also relocates CP-SAT to where it is strong. `solve_group_anchors`
optimizes global placement, which §6.5 notes blows up beyond ~20 groups. A
cell is 5–15 entities; CP-SAT solves that to proven optimality, and the
answer tiles for free.

### 10.2 What already survives

The unified flow models are closed under the grid symmetry group $D_4$
(4 rotations × 2 reflections), because $D_4$ acts by permuting and negating
coordinates — so adjacency, L1 span, path length, and turn count are all
invariant. Verified 2026-12-25:

| Model | Invariant | Survives $D_4$ |
| --- | --- | --- |
| `FlowSegment` | path tiles pairwise adjacent; `length` | yes |
| `FlowPath` | `turns`, `length`, `capacity`, single-medium | yes |
| `Inserter` | `position` = midpoint(`source`, `target`); span ∈ {2, 4} | yes |
| `Building` | `footprint()` = position + dimensions | yes, with dimension swap under 90°/270° |

No new geometry primitive is required. `planner._transpose` already swaps
dimensions correctly; it is the special case of this algebra.

### 10.3 The transformation algebra

A transform is an affine map on $\mathbb{Z}^2$:

$$
T = (R, \mathbf{t}), \quad R \in D_4, \quad \mathbf{t} \in \mathbb{Z}^2,
\qquad T(\mathbf{p}) = R\mathbf{p} + \mathbf{t}
$$

$$
T_2 \circ T_1 = (R_2 R_1,\; R_2 \mathbf{t}_1 + \mathbf{t}_2)
\qquad
T^{-1} = (R^{\top},\; -R^{\top}\mathbf{t})
$$

$R$ is a $2\times 2$ integer matrix, so composition is exact — no floating
point, no accumulated drift, and nested rotation is correct by construction.

**Normalization.** Rotation moves a shape's minimum corner off the origin, so
every node's expansion is re-normalized: translate so $\min(\text{bbox}) =
(0,0)$. Anchors are then stable under composition.

**Transforms act on contracts, not just geometry.** A cell declares ports
with an outward direction. $T$ rotates those directions with the tiles. A
cell whose contract is "ore in from west, plates out east" becomes, after
`rot180`, a valid cell with the contract "ore in from east, plates out west".
Mirror is therefore *legal* for belts — the flow still runs `path[0] →
path[-1]` through reflected geometry, and the ports move with it. §6.4's
warning that "a mirrored layout may be invalid" is real but narrower than it
reads: the invalidity is in the *composition* (ports no longer matching), not
in the transform. The verifier still vetoes, per §6.4.

### 10.4 Cells and ports

```python
class Port(FrozenModel):
    item: str
    tile: Point                      # on the cell boundary
    direction: Point                 # outward normal; transforms with R
    role: Literal["in", "out"]
    rate_per_second: float
    medium: Literal["belt", "pipe"] = "belt"


class Cell(FrozenModel):
    name: str
    dimensions: tuple[int, int]
    buildings: tuple[Building, ...]
    flows: tuple[FlowPath, ...]
    inserters: tuple[Inserter, ...]
    junctions: tuple[FlowJunction, ...]
    ports: tuple[Port, ...]
    throughput: dict[str, float]     # item -> items/s this cell handles
    mirror_safe: bool = True         # False when lane chirality matters (§10.9)
```

A cell is verified **once** on entry to the library and trusted thereafter.
Verification cost becomes $O(|\text{library}|)$ rather than
$O(|\text{layout}|)$ — the decisive scaling argument for this design.

This is §6.3's "pattern library, zero search" extended from inserters to
whole cells. v2 populates it by hand (smelting cell, assembler cell, mall
cell); CP-SAT cell *synthesis* is a later slice (§10.10).

### 10.5 The composition tree

```text
Node :=
  | CellRef(cell)                     # leaf from the library
  | Orient(transform, child)          # re-orient a whole subtree
  | Array(child, count, step, mode)   # repeat along step
  | Stack(children)                   # union, no transform
  | Spine(trunk, taps)                # main bus + junction taps  (later slice)
```

Expansion walks the tree carrying an accumulated transform:

```text
expand(CellRef(c),      T) = T ∘ normalize  applied to every primitive of c
expand(Orient(t, n),    T) = expand(n, T ∘ t)
expand(Array(n, k, s),  T) = ⋃_{i<k} expand(n, T ∘ Trans(i·s))
expand(Stack(cs),       T) = ⋃ expand(c, T)
```

Bounding boxes compose analytically, so **area and feasibility are known
before any geometry is materialized** — a tree that cannot fit the design
area is rejected without expanding it.

### 10.6 Arrays: abutting vs spaced

$$
\mathrm{Array}(c, n, \mathbf{s}) \;=\; \bigcup_{k=0}^{n-1} \mathrm{Trans}_{k\mathbf{s}}(c)
$$

Two modes, distinguished by the step vector:

- **Abutting** ($\mathbf{s}$ = cell extent along the array axis): adjacent
  cells' boundary ports land on coincident tiles, so their belt runs join
  into one continuous trunk with no router involvement. This is how a
  smelting row is built.
- **Spaced** ($|\mathbf{s}|$ > extent): a gap the trunk router must fill.
  This is how blocks attach along a bus.

**Collision by construction.** If $\mathbf{s} \geq \mathrm{extent}(c)$
componentwise along the array axis, copies are pairwise disjoint. This is a
*precondition on the rule*, checked once — not an $O(n^2)$ per-instance
overlap test. Same for **port coincidence** in abutting mode: the cell's
east port must lie exactly on the tile the next cell's west port occupies.
Both are analytic and cheap, and both must be enforced, because a silently
non-coincident port yields a disconnected belt that today's verifier would
not catch (§10.9).

### 10.7 Rate drives count

Each node carries rated throughput; an array multiplies it:

$$
r\big(\mathrm{Array}(c, n, \mathbf{s})\big) = n \cdot r(c)
\qquad\Longrightarrow\qquad
n = \left\lceil \frac{r_{\text{target}}}{r(c)} \right\rceil
$$

So expansion count is **derived from the quantifier, not chosen** — this is
§5.4's "geometry is a function of rate" made literal. `ProductionPlan.lines`
already supplies `machine_count`; dividing by machines-per-cell gives $n$
with no new input.

The ceiling overbuilds. Same convention as the quantifier's
`exact_machine_count` vs `machine_count`: record the surplus in
`assumptions`, never silently.

### 10.8 The objective in tree space

§6.1's objective is unchanged and still backend-independent:

$$
\min \;\; \sum_{e \in E} r_e \, \mathrm{len}(e) \;+\; \alpha \cdot \mathrm{Area} \;+\; \gamma \sum_{e} \mathrm{turns}(e)
$$

but intra-cell terms are **constant** for a given cell choice. Only trunk
edges between blocks and the array's own extent vary. The objective
therefore discriminates on tree shape and block arrangement — a space of
perhaps $10^2$–$10^4$ states rather than $10^{2n}$. Local search and SA
become tractable without a cheap proxy cost, and CP-SAT can be used exactly:
on the cell (§10.10) and on block arrangement (a small packing problem).

`span_x + span_y` remains the linear Area proxy, per §8.6.

### 10.9 Prerequisites and honest limits

**Geometric connectivity is not currently checked.** `LayoutVerifier` builds
adjacency from `flow.from_group` / `flow.to_group` strings, so
`outputs_reachable` fails only when an edge went unrouted — it is largely
implied by `flows_fully_routed`, and never inspects tiles. Nothing verifies
that a belt endpoint is adjacent to the machine it feeds. A recursive planner
depends entirely on port coincidence, so **this check must become geometric
before the grammar can be trusted.** It is a prerequisite, not a nice-to-have.

**Lane chirality.** Factorio belts carry two lanes. Mirroring swaps them, so
a cell that assigns ore to the left lane and coal to the right is *not*
mirror-equivalent. `FlowSegment` has no lane concept, so this cannot even be
expressed today. Until lanes are modeled, cells declare `mirror_safe` and the
expander refuses to mirror unsafe cells — an explicit refusal, not a guess.

**Not every layout is a tiling.** Bus-fed megafactories, train yards, and
irregular terrain residue are not expressible as cell arrays. The grammar is
therefore a **backend behind the §6.1 `LayoutProblem → Solver →
LayoutSolution` protocol**, alongside greedy and CP-SAT — not a replacement.
Specs the library cannot express fall through to the v1 router.

**Obstacles.** bbox analytics decide *fit*; they cannot decide *placeability*
around fixed entities. v2 assumes an obstacle-free rectangle and reports
obstacles as `unresolved`, consistent with the quantifier's honesty rules.

### 10.10 Worked example: the §8 smelting block, recursively

Target 30 iron plates/s, stone furnaces (0.3125 plates/s) → 96 furnaces.

```text
Cell  smelt-stone-pair   2 stone furnaces (2×2), ore channel north,
                         plate channel south, 4 inserters
      throughput         iron-plate 0.625/s, iron-ore 0.625/s, coal 0.045/s
      ports              in:iron-ore (west), out:iron-plate (east)

n = ceil(30 / 0.625) = 48 cells

naive:  Array(cell, 48, step=(4,0), abutting)  → 192 × 6 tiles   # too long
better: inner = Array(cell, 8, (4,0), abutting)        → 32 × 6 block
        rows  = [Orient(rot0 if k even else rot180, inner) for k in 0..5]
        Stack(rows spaced vertically, trunk router fills the U-turns)
                                                      → 32 × ~42
```

The serpentine is the case that proves the algebra: alternating rows need
`rot180` so belt direction continues, and the vertical U-turn between rows is
a **spaced** gap filled by the trunk router. Whether `rot180` is legal for a
given cell is decided by its port layout, and whether `mirror` is legal by
`mirror_safe` — the expander checks both rather than assuming.

Note this example resolves three of §8.5's six open questions: row/column
ratio becomes a tree-shape choice with an analytic area cost (Q1), lane count
is inherited from the cell's channel width so it is no longer a free
parameter (Q2), and dual-input geometry is fixed inside the verified cell
rather than re-decided per layout (Q5).

### 10.11 Slices

1. **Geometric connectivity in `LayoutVerifier`** — port/tile adjacency.
   Prerequisite for everything below.
2. **`Transform`, `Port`, `Cell`, `Node` models + expander + bbox analytics.**
   Hand-author two cells (smelting pair, assembler).
3. **Rate-driven $n$** from `ProductionPlan` → expand → verify; compare
   against v1 on the §8 example.
4. **Nested arrays and serpentine** — the rotation-composition test.
5. **`Spine`** (main bus) with `FlowJunction` taps — first real use of the
   currently dead junction models.
6. **CP-SAT cell synthesis** and tree-parameter search (SA over cell choice,
   orientation, block arrangement).

中文补充:v2 把布局从"逐 tile 搜索"改成"单元 + 变换递归展开"。$D_4$ 变换群
(旋转/镜像)作用在带方向契约的 cell 上,组合是精确整数矩阵运算;array 的步长
决定碰撞与端口重合,可在规则层一次性证明而不必逐实例检查;展开数量由量化层的
速率整除得出,几何仍是速率的因变量。现有 flow 模型已验证在该群下封闭,无需新
几何原语。前置条件是把验证器的连通检查从"netlist 名义连通"改成"tile 几何
连通",否则端口错位不会被发现。
