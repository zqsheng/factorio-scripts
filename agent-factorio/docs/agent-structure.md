# Agent 结构与指令

本文描述当前 LangGraph assistant 的实现，不是未来的多 agent 调度设计。图由 [agent.py](../agent.py) 的 `build_assistant_graph` 创建，入口为 [assistant_cli.py](../assistant_cli.py)。

## 当前图

```mermaid
flowchart TD
    Start([用户消息]) --> Route[route：关键词规则]
    Route --> G[general]
    Route --> L[layout]
    Route --> B[blueprint]
    Route --> C[circuit]
    Route --> Q[quantify]
    Route --> M[meta_resolver]
    G -->|tool calls| GT[general_tools]
    GT --> G
    L -->|tool calls| LT[layout_tools]
    LT --> L
    B -->|tool calls| BT[blueprint_tools]
    BT --> B
    C -->|tool calls| CT[circuit_tools]
    CT --> C
    Q -->|tool calls| QT[quantify_tools]
    QT --> Q
    M -->|tool calls| MT[meta_resolver_tools]
    MT --> M
    G -->|无工具调用| End([结束])
    L -->|无工具调用| End
    B -->|无工具调用| End
    C -->|无工具调用| End
    Q -->|无工具调用| End
    M -->|无工具调用| End
```

图的共享状态是 LangGraph `MessagesState` 加 `domain`。每轮开始从 `START` 进入 `route`；选中的专家收到共享系统指令、该专家的指令和消息历史。专家发出工具调用时，`ToolNode` 执行其允许的工具并返回同一个专家；没有工具调用时结束。专家共用配置的聊天模型，但各自绑定不同工具列表。图使用 checkpointer 保存会话状态；CLI 支持按 session ID 恢复。

**当前没有一个先推理再委派的 main agent。** `general` 与其他专家并列；`meta_resolver` 也是直接路由到的专家节点，不是由 `general` 调用的子图。不同专家不会在一次工具循环中自动互相调用，专家答案直接作为本轮结果。

## 路由与工具

`route_request` 只检查最新的 `HumanMessage`，将内容转为小写后匹配关键词，不使用 LLM 判断意图。首先识别部分复杂、抽象或开放式问题与建模、推理、求解等词的组合；随后依次匹配 `meta_resolver`、`circuit`、`blueprint`、`quantify`、`layout`，都不匹配则使用 `general`。优先级可能让含多个领域关键词的请求进入较早匹配的节点；跟进消息也会重新路由。不能保证所有抽象问题都被识别，用户可以显式使用 `meta-resolver`。

| 节点 | 主要职责 | 默认工具 |
| --- | --- | --- |
| `general` | 一般设计和脚本问题 | 角色环境、附近实体、电路网络观察；可选搜索 |
| `layout` | 布局和物流 | 带路径规划、建筑查询、配方查询、生产量化；观察和可选搜索 |
| `blueprint` | 蓝图相关问题 | 电路单元列表和蓝图生成；观察和可选搜索 |
| `circuit` | 电路设计 | 电路单元列表和蓝图生成；观察和可选搜索 |
| `quantify` | 生产速率、机器数和原料 | 配方查询、生产量化；可选搜索 |
| `meta_resolver` | 抽象问题分解、建模和计算 | 有界整数模型、布局与生产工具；观察和可选搜索 |

实际白名单以 `build_default_tools` 为准，也可在构图时通过 `tools_by_domain` 注入。搜索默认受 `ENABLE_TAVILY_SEARCH` 控制；工具可用不代表数据、凭据或游戏连接必然可用。

## 系统指令如何组成

每个专家的系统消息是：`instruction.md` 的共享内容，加 `Specialist mode:` 和该领域的指令。共享指令规定 Factorio 版本假设、原型数据优先、确定性工具权威性、观察信息和未知项的处理；专家指令补充领域职责和工具使用方法。

| 指令 | 位置 |
| --- | --- |
| 共享 | [instruction.md](../instruction.md) |
| 一般、生产量化、电路 | [agent.py](../agent.py) 的 `instructions`、`QUANTIFY_SPECIALIST_INSTRUCTION`、`CIRCUIT_SPECIALIST_INSTRUCTION` |
| 布局 | [layout_optimizer_agent.py](../layout_optimizer_agent.py) |
| 蓝图 | [blueprint_agent.py](../blueprint_agent.py) |
| Meta-resolver | [meta_resolver_agent.py](../meta_resolver_agent.py) |

共享指令在 `agent.py` 导入时读取，专家常量也在模块导入时加载。修改提示词后应重启进程；修改指令本身不会改变路由规则、工具权限或工具的确定性能力。新增专家需要同时更新 domain 类型、路由、指令表、工具白名单和测试。

## Meta-resolver 的边界

专家 LLM 根据问题推理、拆解并构造计算输入，可调用确定性工具并根据反馈继续推理。`solve_integer_model` 支持有界整数线性模型，通过枚举求解并对提交的模型检查候选。它不确认 LLM 的模型完整表达了用户意图，也不自行验证所用游戏事实；无法表达或验证的要求应进入 `unresolved`。它的最优或不可行结论只针对提交的模型及其边界。完整设计和当前限制见 [meta-resolver.md](meta-resolver.md)。

## 如何验证修改

修改路由、白名单或图结构时，运行 `../.venv/bin/python -m pytest -q tests/test_assistant_graph.py`；涉及 meta-resolver 时同时运行 `tests/test_meta_resolver.py`。测试使用 fake 模型和 `MemorySaver`，用于验证图连接、工具调用和结果传播，不证明真实模型一定会选对工具或正确建模。涉及更广泛运行时变更时运行完整测试套件。
