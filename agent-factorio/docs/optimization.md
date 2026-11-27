# Factory Layout and Circuit Optimization

## Product Objective

Agent Factorio 面向单人游戏，为玩家计算最终工厂布局和电路控制方案。Agent 不代替玩家
操作角色，而是将真实游戏上下文、玩家目标和工程约束转换为可解释、可验证、可导入的
设计 Proposal。

“最优”不是固定含义。玩家需要指定目标或接受默认权重：

| Objective | Meaning |
| --- | --- |
| Throughput | 达到或最大化单位时间产量 |
| Area | 最小化布局占地 |
| Build cost | 最小化实体和材料成本 |
| Power | 最小化持续功耗或峰值功耗 |
| Expandability | 保留升级、复制和扩建空间 |
| Robustness | 减少堵塞、断料和时序敏感点 |
| Simplicity | 减少不同实体种类和复杂连接 |

系统默认输出 2–3 个 Pareto 候选方案，让玩家在紧凑、低成本和可扩展之间选择，而不是
伪造一个脱离偏好的“绝对最优”。

## Input Model

```python
class OptimizationRequest:
    context_tick: int
    surface_name: str
    design_area: Polygon
    fixed_entities: list[Entity]
    obstacles: list[Obstacle]
    input_ports: list[MaterialPort]
    output_ports: list[MaterialPort]
    target_products: dict[str, float]
    available_technologies: set[str]
    allowed_entities: set[str]
    objective_weights: ObjectiveWeights
    user_constraints: list[DesignConstraint]
```

设计区域、固定实体和网络来自一个全量基线，之后由 Factorio 领域事件增量维护。基线 tick
和最新 event revision 共同构成 Proposal 版本；区域发生关键变化后自动将旧方案标记为
过期并触发局部重算，事件序列不连续时才请求重建全量基线。

## Layout Solver Pipeline

```text
Recipe graph
  → rate calculation
  → machine/module/beacon selection
  → placement constraint model
  → belt/pipe/inserter routing
  → throughput and collision verification
  → Pareto ranking
  → blueprint proposal
```

求解器分层：

1. 配方与速率层使用线性规划或 MILP，确定生产链流量和设备数量。
2. 放置层使用 OR-Tools CP-SAT，处理尺寸、方向、碰撞、相邻和对齐约束。
3. 路由层使用网格寻路、最小费用流和领域规则生成传送带、管道及连接。
4. 验证层重新计算吞吐、功耗、材料、占地和瓶颈，并拒绝违反硬约束的方案。

大规模工厂采用分层求解：先优化可复用生产模块，再优化模块间总线、列车或物流机器人
连接，避免一次性对整张地图做不可控的组合搜索。

## Circuit Synthesis Pipeline

```text
Human control goal
  → typed signal specification
  → signal-flow graph
  → combinator synthesis
  → tick simulation
  → invariant and edge-case checks
  → circuit blueprint proposal
```

电路请求必须定义：

- 输入信号及其来源。
- 输出信号和连接目标。
- 控制规则、阈值、迟滞和优先级。
- 初始化状态、负数、溢出和信号缺失的处理。
- 是否允许一个或多个 tick 的延迟。

输出不是只有说明文字，还包括：

- 红线/绿线信号图。
- 每个算术、判断和选择组合器的配置。
- 输入场景与逐 tick 预期结果。
- 必须保持的不变量。
- 可导入的蓝图字符串和人类可读解释。

## Agent Graph

```text
understand_design_goal
  → request_context_export
  → load_single_snapshot
  → validate_context_scope
  → formulate_constraints
  → solve_layout_or_circuit
  → simulate_and_verify
  → compare_candidates
  → explain_tradeoffs
  → human_review
  → generate_blueprint
```

Agent 不在后台周期扫描游戏。它订阅与当前设计区域相关的建造、拆除、设置、库存和网络
事件，增量更新约束并决定局部重算；只有事件丢失或上下文范围不足时才重建全量基线。

## Acceptance Criteria

- 所有实体位于设计区域内且不存在碰撞。
- 设备、配方、模块和信标在当前科技条件下可用。
- 物料流满足目标吞吐，或明确报告无法满足及瓶颈位置。
- 电路方案在测试场景中满足定义的不变量。
- Blueprint 与解释引用同一个上下文 tick 和优化结果版本。
- 每个候选方案列出目标评分、假设、未知项和取舍。
- 未经玩家导入或批准，Agent 不改变单人存档。
