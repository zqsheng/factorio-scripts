# Live Character Environment Perception

## Status

角色环境感知已经在 Factorio 2.1 隔离场景中通过端到端测试。当前只读能力包括：

- 游戏 tick、地表和角色 x/y 坐标；
- 角色身份、连接状态和角色实体状态；
- 主背包物品、品质、数量与槽位摘要；
- 玩家附近的玩家势力实体；
- 附近资源的位置和数量；
- 指定实体的方向、势力、状态码、生命值和配方；
- 红/绿线物理连接、网络 ID、网络规模和该 tick 的信号值；
- 查询范围、数量限制、字段选择、截断、新鲜度和未知项。

它不会移动角色、修改库存、建造实体或执行任意 Lua。

## Event-driven Data Path

```text
Factorio native player event
  → player-spacetime.json
  → native filesystem notification
  → PlayerSpacetimeObservation
```

```text
Inventory / nearby world event / linked build-wire input / 4-tile movement boundary
  → bounded environment scan
  → inventory + entities + resources + circuit topology
  → player-environment.json
  → native filesystem notification
  → PlayerEnvironmentObservation
  → GameContextBuilder
  → GameContext(source + freshness + unknowns)
```

坐标文件跟随角色移动轻量更新。环境文件只在背包变化、附近实体或资源变化、角色生命周期
事件、build/remove-wire 游戏控制、主动刷新，或角色距离上次环境中心超过 4 tiles 时重建。
世界事件和输入事件使用延迟一 tick 的 pending queue 合并变化，使接线动作先完成再读取；
没有事件时不会扫描世界。

Runtime 使用操作系统文件通知，不轮询状态文件。不需要服务器、RCON、端口或密码。

## Data Contracts

`PlayerSpacetimeResponse` 和 `PlayerEnvironmentResponse` 使用独立的 versioned envelope。
两者都要求响应 tick 与内部观察 tick 一致，并使用稳定错误码。环境快照还包含单调递增的
`revision`：tick 表示游戏仿真时间，revision 表示同一 tick 内的事件导出顺序。

环境观察包含：

- `inventory.available`：区分“已观察且为空”和“库存不可用”；
- `scope`：地表、中心、半径、实体/资源上限和已选择字段；
- `entities`：稳定 `unit_number`、类型、位置、距离与已选择详情；
- `resources`：资源名称、位置、距离和数量；
- `circuit.networks`：按红/绿线区分的 network ID、连接规模和上一 tick 信号；
- `circuit.connections`：去重后的物理线、两端实体和 connector ID；
- `circuit.*_truncated`：网络、连线或单网络信号是否触及固定上限；
- `completeness`：实体和资源是否被截断。

电路导出固定上限为 256 个网络、512 条物理线、每个网络 128 个信号。跨越查询边界的线仍
保留，但端点标记为 `in_scope=false`。`CircuitNetworkAnalyzer` 只报告网络数、连线数、信号数、
边界连接和截断；没有用户目标时不会猜测电路是否“正确”。

`GameContext` 进一步记录 `ContextSource`、按字段的 `Freshness` 和 `UnknownFact`。因此：

- `[]` 表示已经观察且结果为空；
- `not_available` 表示游戏对象不存在或不可读；
- `truncated` 表示范围内数据超过限制；
- `stale` 表示观察 tick 超过任务允许的新鲜度。

Mod 使用 Factorio 2.1 官方运行时 API：

- [`LuaPlayer.get_main_inventory`](https://lua-api.factorio.com/latest/classes/LuaPlayer.html)
- [`LuaInventory.get_contents`](https://lua-api.factorio.com/latest/classes/LuaInventory.html)
- [`LuaSurface.find_entities_filtered`](https://lua-api.factorio.com/latest/classes/LuaSurface.html)
- [`LuaEntity.get_wire_connectors`](https://lua-api.factorio.com/latest/classes/LuaEntity.html)
- [`LuaWireConnector.real_connections`](https://lua-api.factorio.com/latest/classes/LuaWireConnector.html)
- [`LuaCircuitNetwork.signals`](https://lua-api.factorio.com/latest/classes/LuaCircuitNetwork.html)
- [`CustomInputPrototype.linked_game_control`](https://lua-api.factorio.com/latest/prototypes/CustomInputPrototype.html)
- [Runtime events](https://lua-api.factorio.com/latest/events.html)

## Setup

- Factorio 2.1.x；
- 启用 `agent-factorio-bridge` Mod；
- 普通 Steam 单人游戏。

Mod 源码位于 `factorio-mod/agent-factorio-bridge_0.1.0`。需要强制重建基线时，按
`Ctrl+Shift+E`，或执行：

```text
/agent-export-context
```

## Commands

读取坐标：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime player-coordinates
```

读取任务范围内的 Game Context：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  player-context --radius 16 --entity-limit 64 --resource-limit 64
```

选择实体字段：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  player-environment --radius 12 --entity-limit 32 \
  --entity-fields direction force health max_health status_code
```

使用环境结果中的稳定 unit number 查看实体：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime inspect-entity 12345
```

持续接收环境变化：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime watch-player-environment
```

读取红/绿线拓扑与信号快照：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  circuit-network --radius 16
```

运行不猜测意图的结构分析：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  analyze-circuit-network --radius 16
```

调试隔离目录时，可使用 `--state-path` 和 `--environment-state-path` 覆盖默认位置。

## Verification

普通测试不会启动游戏：

```zsh
.venv/bin/python -m pytest -q agent-factorio/tests
```

真实测试在临时目录创建场景并短暂启动 Factorio，不读取或覆盖现有存档：

```zsh
FACTORIO_INTEGRATION=1 .venv/bin/python -m pytest -q \
  agent-factorio/tests/integration/test_live_factorio_coordinates.py
```

测试使用 Factorio 的 headless test scenario，验证坐标、42 个铁板、附近石炉、铁矿资源以及
两个 constant combinator 之间的红线网络都能通过 Mod → JSON → Pydantic 链路读取。
