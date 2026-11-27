# Circuit Subagent Design

## 1. Purpose

Circuit Subagent 是 Agent Factorio 中负责电路合成的确定性设计子系统。它把玩家对电路行为的
描述编译为组合器级中间表示，离线执行逐 tick 仿真，并在输出设计方案前检查行为不变量。

首批支持三个常用单元：

- reset-priority SR flip-flop；
- pulse counter；
- pausable repeating timer。

它可以把验证通过的设计编译为 Factorio 2.1 可导入蓝图，但不直接修改存档或替玩家放置实体。

## 2. Positioning

Circuit Subagent 不是一个自由操作游戏的 Agent。它是 Main Agent Graph 调用的领域编译器：

```text
Player intent + perceived circuit context
                    │
                    ▼
          CircuitUnitRequest
                    │
                    ▼
       Standard Unit Synthesizer
                    │
                    ▼
         CircuitUnitDesign (IR)
                    │
             ┌──────┴──────┐
             ▼             ▼
       Tick Simulator   Structural Checks
             └──────┬──────┘
                    ▼
       CircuitValidationResult
                    │
           valid ───┴─── invalid
             │              │
             ▼              ▼
       Blueprint IR     Revise/Reject
             │
             ▼
       Blueprint Compiler
             │
             ▼
    CircuitBlueprintArtifact
             │
             ▼
          Human import/review
```

LLM 可以理解玩家需求和解释方案，但单元构造、仿真与验证由类型化代码完成，不依赖自然语言
推断电路是否正确。

## 3. Public Contract

### 3.1 Request

`CircuitUnitRequest` 是标准单元的编译输入：

- `unit_kind`：`sr-flip-flop`、`counter` 或 `timer`；
- `name`：设计标识；
- `state_signal`、`set_signal`、`reset_signal` 等信号映射；
- `step`：counter 每个输入脉冲的增量；
- `duration_ticks`：timer 周期。

### 3.2 Intermediate Representation

`CircuitUnitDesign` 保存：

- 逻辑网络及输入/输出端口；
- arithmetic、decider 和 constant combinator；
- 多条件表达式；
- 单元参数、延迟、假设和不变量。

IR 中的网络是逻辑网络。Blueprint Compiler 负责把它们变成实际红/绿线、实体坐标、方向和
Factorio blueprint string。

### 3.3 Result

`CircuitDesignResult` 同时返回设计和 `CircuitValidationResult`。验证结果包含每项检查的布尔值
及失败消息，Main Agent 只能把 `valid=true` 的设计提升为 Proposal。

`CircuitBlueprintArtifact` 包含 blueprint JSON、可导入字符串、网络颜色、实体编号和结构验证
结果。行为验证失败的设计不会进入蓝图编译。

## 4. Standard Units

| Unit | Ports | Combinators | Behavior |
| --- | --- | ---: | --- |
| SR flip-flop | `set`, `reset`, `q` | 1 decider | set 后保存 `q=1`；reset 优先并清零 |
| Counter | `pulse`, `reset`, `count` | 1 arithmetic + 1 decider | 每 tick 累加 `pulse * step`；reset 清零 |
| Timer | `enable`, `reset`, `elapsed`, `done` | 3 deciders | enable 时计数，到期发出 done 并开始下一周期 |

第一版 `FF` 明确定义为 reset-priority SR flip-flop。D flip-flop、T flip-flop 和边沿触发器将作为
独立单元加入，避免用含糊的 `FF` 名称隐藏不同语义。

## 5. Simulation Semantics

离线仿真器使用以下执行顺序：

1. 应用当前 tick 的输入端口变化；未变化的输入保持上一电平。
2. 把上一 tick 的组合器输出加入对应逻辑网络。
3. 同名信号在网络上求和并执行 signed 32-bit wraparound。
4. 采样输出端口，保存该 tick 的网络 trace。
5. 计算组合器下一 tick 的输出。

这使反馈回路、流水延迟和计时边界可以被确定性复现。当前验证属于场景化行为验证，不是对任意
输入序列的形式化证明。

## 6. Subagent Graph

```text
normalize_request
  → select_standard_unit
  → synthesize_ir
  → simulate_reference_scenarios
  → check_invariants
      ├─ failed → reject_with_trace
      └─ passed → emit_design_result
```

后续接入实时上下文后，在 `normalize_request` 前增加：

```text
observe selected entities
  → reconstruct red/green networks
  → derive available space and signal constraints
```

上下文版本将进入 Proposal；相关实体或连线发生事件后，旧 Proposal 会被标记为需要重新验证。

## 7. Blueprint Compilation

Blueprint Compiler 使用以下步骤：

1. 根据组合器同时读取的逻辑网络构造冲突图，并进行红/绿二着色。
2. 为每个逻辑网络放置一个不输出信号的 constant combinator，作为玩家接线端口和网络锚点。
3. 放置 arithmetic/decider combinator，并编译条件、常量、输出和说明。
4. 使用 Factorio 2.1 connector ID 连接输入端、输出端和反馈回路。
5. 检查实体编号、坐标、wire endpoint、wire distance 和 IR 连接数量。
6. 将 JSON 编码为 `0 + base64(zlib(JSON))`，随后解码回读验证。

默认端口分配：

| Unit | Network colors | Import entities |
| --- | --- | ---: |
| SR flip-flop | control=red, state=green | 2 anchors + 1 decider |
| Counter | control=red, state=green | 2 anchors + 2 combinators |
| Timer | control=red, state=green, output=red | 3 anchors + 3 deciders |

每个 anchor 的游戏内 description 会列出逻辑网络、颜色和端口信号。把外部输入/消费者接到对应
anchor 即可；不要向 state feedback 网络额外发送同名状态信号。

## 8. Command

从仓库根目录生成一个三秒 timer（Factorio 默认每秒 60 ticks）：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  design-circuit-unit timer \
  --name three-second-timer \
  --duration-ticks 180 \
  --state-signal signal-T \
  --done-signal signal-D
```

命令输出组合器 IR 和逐项验证结果。返回码 `0` 表示验证通过，`2` 表示设计已生成但行为检查失败。

直接生成可粘贴到 Factorio 的三秒 timer 蓝图字符串：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  generate-circuit-blueprint timer \
  --name three-second-timer \
  --duration-ticks 180
```

检查完整 blueprint JSON、网络颜色和实体编号：

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  generate-circuit-blueprint counter --step 2 --format json
```

使用本机 Factorio 2.1 在隔离临时目录中验证三个标准单元的导入和重新导出：

```zsh
FACTORIO_INTEGRATION=1 PYTHONPATH=agent-factorio \
  .venv/bin/python -m pytest -q -s \
  agent-factorio/tests/integration/test_live_factorio_blueprint.py
```

## 9. Next Steps

1. Existing Circuit Reader：从实时感知上下文重建已有组合器和红/绿网络。
2. Unit catalog：edge detector、one-shot、pulse stretcher、clock divider、latch、rate meter、
   hysteresis、multiplexer 和 priority encoder。
3. Property testing：随机输入序列、边界值和 32-bit 溢出验证。
4. Composition：通过端口连接多个已验证单元，再对组合后的 graph 执行仿真和蓝图布局。
5. Layout optimization：减少 anchor、wire 和占地，并在超过单根线距离时自动插入 relay。

## 10. Current Boundary

- 已实现：标准单元合成、类型化 IR、tick 仿真、行为验证、红/绿线分配、物理布局、蓝图编码、
  解码回读和 Factorio 2.1 实机导入测试。
- 当前 signal type 推断规则：`signal-*` 为 virtual signal，其余默认为 item signal；fluid signal
  的显式类型配置尚未实现。
- 未实现：自动放置蓝图、已有网络感知、多单元组合布局和长距离 relay。
- 安全边界：生成蓝图是纯离线计算；导入和放置仍由玩家决定。

## 11. References

- [Circuit network](https://wiki.factorio.com/Circuit_network)：网络求和、signed 32-bit signal
  和 overflow 行为。
- [Decider combinator](https://wiki.factorio.com/Decider_combinator)：多条件优先级、多输出和
  one-tick latency。
- [Factorio runtime API](https://lua-api.factorio.com/latest/classes/LuaDeciderCombinatorControlBehavior.html)：
  条件、输出及上一 tick 信号接口。
- [BlueprintEntity](https://lua-api.factorio.com/latest/concepts/BlueprintEntity.html) 和
  [BlueprintWire](https://lua-api.factorio.com/latest/concepts/BlueprintWire.html)：实体与 wire tuple。
- [Blueprint string format](https://wiki.factorio.com/Blueprint_string_format)：JSON、zlib 和 base64
  编码格式。
