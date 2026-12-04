# 基于 LLM 推理的 Meta-resolver：顶层设计

## 定位

本设计是一条独立的求解路径：针对具体问题，由 LLM 推理如何求解，构造该问题的专用求解方案。它不是从预先登记的 solver 中选择，也不要求所有问题事先拥有固定算法。

目标是扩大系统能够表达和探索的问题范围，同时维持可信边界：**LLM 提出的模型、算法和候选解都是待验证的提案；游戏事实来自导出原型，结果的保证来自确定性检查和实际求解证据。** 本文是顶层设计；`runtime/meta_resolver/` 实现了有限的首个原型。

当前 assistant 图中有 `meta_resolver` 专家节点：规则路由识别显式名称及部分复杂建模请求，专家 LLM 可推理并调用生产、原型查询、布局和整数模型工具。整数工具接受 LLM 规范化的有界整数线性问题，经契约检查后有预算地枚举，并对照所提交的约束验证候选。验证器不能证明 LLM 的模型完整表达了用户需求或游戏事实；未覆盖要求必须明确报告。此版本不支持自由合成算法，且规则路由无法识别所有抽象问题。整数执行预算为每次尝试的赋值数，不是墙钟时间限制。独立模块也提供注入式结构化输出 LLM adapter。

## 核心流程

```text
用户目标 + 游戏原型 + 已知约束
              │
              ▼
      LLM 理解与澄清问题
              │
              ▼
      LLM 构造问题模型与求解策略
              │
              ▼
      可检查的求解方案（中间表示）
              │
              ▼
      确定性检查 → 受限执行 → 候选解
              │                    │
              └── 诊断 ← 验证 ←───┘
                     │
             LLM 修正方案（有界循环）
                     │
                     ▼
           结果 + 证据 + 未解决项
```

LLM 提出问题分解、变量、约束、目标函数及算法步骤；确定性组件提供事实、执行语义和可复现的检查。系统允许探索新策略，但不把推理过程本身当成正确性证明。

## 类图

以下是逻辑类图，表达职责和数据关系，并非已经实现的 Python 接口。虚线表示依赖，实线表示持有或关联；一次求解可产生多轮方案与执行记录。

```mermaid
classDiagram
    class MetaResolver {
        +resolve(request) Resolution
    }
    class ProblemInterpreter {
        +interpret(request, facts) ProblemSpec
    }
    class SolverDesigner {
        +propose(problem, facts, feedback) SolverSpec
    }
    class SpecChecker {
        +check(problem, solver) CheckReport
    }
    class SolverExecutor {
        +execute(solver, facts, budget) SolverRun
    }
    class SolutionVerifier {
        +verify(problem, run, facts) VerificationReport
    }
    class PrototypeProvider {
        +get_facts(references) PrototypeFacts
    }
    class ProblemSpec {
        +goals
        +constraints
        +assumptions
        +unknowns
    }
    class SolverSpec {
        +variables
        +constraints
        +objectives
        +strategy
        +verification_plan
    }
    class SolverRun {
        +status
        +candidates
        +diagnostics
        +data_version
    }
    class VerificationReport {
        +checks
        +uncovered_requirements
        +evidence
    }
    class Resolution {
        +status
        +attempts
        +verification
        +unresolved
    }

    MetaResolver --> ProblemInterpreter : 提取需求
    MetaResolver --> SolverDesigner : 生成或修正方案
    MetaResolver --> SpecChecker : 检查方案
    MetaResolver --> SolverExecutor : 执行方案
    MetaResolver --> SolutionVerifier : 验证候选
    MetaResolver --> PrototypeProvider : 获取事实
    ProblemInterpreter ..> ProblemSpec : 生成
    SolverDesigner ..> ProblemSpec : 读取
    SolverDesigner ..> SolverSpec : 生成
    SpecChecker ..> SolverSpec : 检查
    SolverExecutor ..> SolverSpec : 执行
    SolverExecutor ..> SolverRun : 生成
    SolutionVerifier ..> ProblemSpec : 对照原需求
    SolutionVerifier ..> SolverRun : 检查候选
    SolutionVerifier ..> VerificationReport : 生成
    Resolution o-- "0..*" SolverRun : 尝试记录
    Resolution o-- "0..1" VerificationReport : 最终验证
```

`ProblemInterpreter` 和 `SolverDesigner` 使用 LLM；`SpecChecker`、`SolverExecutor` 和 `SolutionVerifier` 是确定性组件。`MetaResolver` 控制依赖、预算和反馈循环，并汇总结果；它不负责自行判定游戏事实。类图省略底层求解原语及原型模型，后续实现时再细化。

## 核心对象

### 问题描述 `ProblemSpec`

记录用户的目标、输入、硬约束、偏好、交付物、假设和未知项。产率和时间等量必须带单位；供应未知不等于无限供应。LLM 从自然语言提取需求，原型名称及属性由导出数据校验。缺少求解必需的信息时澄清，其他假设必须明示。

### 求解方案 `SolverSpec`

由 LLM 根据问题提出，包括：

- **问题模型**：决策变量、定义域、约束、目标函数，以及每项与原始需求的对应关系。
- **求解策略**：问题分解、步骤及依赖、算法选择、停止条件、时间和搜索预算。
- **数据依赖**：需要读取的原型、配方、设施和场景数据及其来源。
- **验证计划**：哪些结果要由哪些确定性检查验证，哪些要求目前无法验证。
- **假设与边界**：近似、未建模因素，以及允许得出何种结论。

初期用有限的声明式中间表示承载数据引用、变量、约束、目标及受限运算。它定义可执行的表达范围，而不是一份待选择的完整 solver 清单。LLM 可以为不同问题组合表达式和步骤；无法表达的策略应报告能力缺口，不能静默降级为貌似等价的模型。

### 执行结果 `SolverRun`

记录实际模型、数据版本、执行参数、资源预算、求解状态、候选和诊断。使用数学后端时，要区分后端证明的最优、找到可行解、证明模型不可行、超时和执行错误。模型不可行只说明该模型及假设下不可行，并不自动证明原问题无解。

### 验证报告 `VerificationReport`

对照原始问题逐条列出约束与检查结果：通过、失败、未覆盖或无法验证，并记录证据和检查范围。验证器独立于 LLM 生成的模型；仅验证模型内部一致性不足以证明模型完整表达了用户需求。对于当前无法独立检查的条件，应标记未覆盖，不得宣称完整成功。

## 执行与反馈

1. **理解问题**：解析目标与约束，读取相关原型数据，消除必要歧义。
2. **构造方案**：LLM 提出模型、算法、验证方式和假设；将每项硬约束映射到模型及验证计划。
3. **检查方案**：确定性程序检查中间表示的类型、单位、数据引用、变量边界、执行预算和约束覆盖。通过结构检查不等于证明模型正确。
4. **执行与验证**：受限执行器根据方案计算候选；独立检查器针对原始需求验证结果，区分失败和未覆盖。
5. **反馈修正**：将结构错误、求解状态或验证失败反馈给 LLM，允许其调整模型和策略。修正次数与资源有限，保留每次尝试及证据；达到预算后返回当前结果和未解决项。

第一版不直接运行 LLM 生成的任意代码。若未来引入代码生成，需要单独设计隔离执行、资源控制、可审计性及测试机制，且仍须经过独立验证；它不是本设计的前提。

## 与现有系统的关系

现有 `runtime/quantify/`、`runtime/layout/`、原型数据和验证器是可复用的确定性能力，也可以用于交叉检查；它们不决定 LLM 必须如何构造问题。两条路径可以对同一输入独立求解和比较，但结果不一致时应保留证据并调查，不能由 LLM 任意裁决。

布局目标、硬约束及术语以 [factory-layout.md](factory-layout.md) 为准。当前布局验证器仅覆盖已实现的检查；电力、燃料、插入器、流体或游戏内行为等是否覆盖，以实际检查结果为准。LLM 提出的新约束若没有对应检查器，只能报告未验证。

## 示例：受限区域内的生产布局

用户要求在给定区域生产某个目标产物，满足指定速率并尽量缩短物流距离。LLM 从原型数据识别配方、机器与流量，提出变量：机器数量和位置、物流路径，以及必要的容量；提出不重叠、区域边界、流量和产率等约束，并定义优化目标。

若中间表示及执行器能够表达该方案，则运行并生成候选，再分别检查原始需求的产率、几何和运输约束。若执行器不能表达某种运输或验证器不能检查某项供给，则报告对应缺口。即使数学后端证明模型最优，也只能称为**所建模型下的最优**；只有模型与验证范围足以覆盖原问题，才可进一步说明其对原问题的意义。

## 分阶段落地

1. **定义契约**：建立 `ProblemSpec`、`SolverSpec`、`SolverRun`、`VerificationReport`，确定单位、数据来源、状态与证据格式。
2. **建立最小执行闭环**：选一个可独立验证的窄问题，支持有限声明式表达，完成生成、检查、执行、验证和有界修正。
3. **建立评测集**：覆盖已知答案、不可行、约束遗漏、错误原型、超时和验证能力不足；衡量需求覆盖、可行解率、验证通过率、成本和复现性，而不仅是 LLM 输出是否看起来合理。
4. **扩展表达能力**：依据真实失败案例逐步加入更多变量、约束和算法原语，并同步建设独立验证能力。
5. **探索更开放的程序合成**：仅在前述信任边界和评测成熟后单独设计，不将其作为第一版的依赖。

尚需通过原型验证的关键问题包括：声明式中间表示的表达力与安全边界、需求到模型的遗漏如何检测、不同问题的独立验证方式，以及有界修正的成本和收敛率。
