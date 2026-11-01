# Kotaemon 项目解析：目标、定位与模块

> 基于本地源码：`~/kotaemon`（上游 commit `9ad3e4e`，2026-05-30）
>
> 上游仓库：<https://github.com/Cinnamon/kotaemon>
>
> 许可证：Apache-2.0
>
> 本机环境说明：`~/kotaemon/STUDY-SETUP.md`
>
> 记录日期：2026-11-01

---

## 一句话定位

**Kotaemon 是一个“可以直接用的 RAG 文档问答应用”，同时把内部 RAG 链路拆成了可替换的组件库。**

它不是 RAGFlow / Dify 那种重型平台，而是一个干净、可读、可本地运行、可二次开发的 **RAG 参考实现**。

```text
LangChain / LlamaIndex  = 乐高积木
Kotaemon                = 用积木搭好的、带 UI 的参考房子
RAGFlow / Dify          = 带物业、停车场、管理后台的园区
```

社区规模：截至 2026-11-01 查询，GitHub 约 25.8k stars。上游最近一次提交是 2026-05-30，
更新节奏偏慢，但代码结构稳定，适合作为学习蓝本。

---

## 项目目标

1. **给最终用户一个开箱即用的文档问答 UI**：上传文件、建立知识库、带引用地聊天。
2. **给开发者一套干净的 RAG 积木**：可以 `import kotaemon`，也可以直接改它的管线。
3. **默认把检索质量做好**：混合检索（向量 + 全文）、重排、引用高亮、低相关度警告。
4. **所有关键组件都可替换**：LLM、embedding、向量库、文档库、切块方式、推理管线。
5. **本地优先 / 私有化**：支持 Ollama、llama.cpp、本地 embedding，数据落在本地 `ktem_app_data`。
6. **可扩展**：基于 TheFlow 组件模型，可以加自己的 loader、retriever、reranker、reasoning pipeline。

---

## 整体分层

```text
app.py
└── ktem（应用层）
    ├── Gradio UI：Chat / Resources / Settings / Setup / Login
    ├── FileIndex：文件索引、检索设置、GraphRAG 集合
    ├── Reasoning：简单问答 / 问题分解 / ReAct / ReWOO
    └── 模型管理器：LLM / Embedding / Reranking 存进 SQLite

    └── kotaemon（框架层）
        ├── loaders / parsers        文档读取
        ├── splitters                切块
        ├── embeddings               向量化
        ├── storages                 向量库 + 文档库
        ├── indices                  索引、检索、重排、QA
        ├── llms                     对话模型、Prompt
        └── agents / retrievers      工具调用、联网检索

flowsettings.py + .env + ktem_app_data/
```

---

## 框架层：`libs/kotaemon/kotaemon`

| 模块 | 作用 |
|---|---|
| `base/` | 组件模型。`BaseComponent`、`Node`、`Param` 让每个 RAG 步骤都能像积木一样拼装、序列化、替换。`Document` / `RetrievedDocument` 是贯穿全流程的数据结构。 |
| `loaders/` + `indices/ingests/` | 文档读取。PDF、HTML、DOCX、Excel、OCR、Docling、Unstructured、网页等。`indices/ingests/files.py` 把文件类型映射到对应 loader。 |
| `indices/splitters/` | 切块策略，默认基于 token 的 splitter，决定 chunk size / overlap。 |
| `embeddings/` | Embedding 适配层：OpenAI、Azure、FastEmbed、LangChain、TEI、VoyageAI 等。 |
| `storages/vectorstores/` | 向量库适配：Chroma、Milvus、Qdrant、LanceDB、内存、文件版。 |
| `storages/docstores/` | **文档内容库**，和向量库分开：存原文、metadata，用于全文检索。默认 LanceDB。向量库负责“相似度”，文档库负责“原文和过滤”。 |
| `indices/vectorindex.py` | 核心管线：`VectorIndexing` 负责 embedding + 写库；`VectorRetrieval` 负责 `vector / text / hybrid` 三种检索、top-k 扩展、调用 reranker。 |
| `indices/rankings/` + `rerankings/` | 重排和相关性打分：LLM rerank、TruLens、Cohere、VoyageAI、TEI。 |
| `indices/qa/` | 生成阶段：上下文拼装、Prompt、引用生成。`AnswerWithContextPipeline` 明确要求“不知道就说不知道”。 |
| `llms/` | 对话模型与 Prompt 封装：ChatOpenAI、Azure、Anthropic、Gemini、Cohere、Mistral、Ollama、llama.cpp。 |
| `agents/` | ReAct、ReWOO、工具调用（Google、Wikipedia、LLM、MCP）。 |
| `indices/retrievers/` | 联网检索：Tavily、Jina。 |
| `chatbot/` | 简易对话接口，应用层用得不多。 |

---

## 应用层：`libs/ktem/ktem`

| 模块 | 作用 |
|---|---|
| `main.py` + `app.py` | 组装整个 Gradio 应用：Tab、登录、首次设置、生命周期。 |
| `pages/` | UI 页面：`chat` 聊天、`resources` 模型管理、`settings` 设置、`setup` 首次配置、`login` 登录、`help` 帮助。 |
| `index/file/` | 文件知识库核心：`index.py` 处理上传/删除/重建，`pipelines.py` 定义索引与检索管线，`ui.py` 是文件管理界面，`graph/` 是可选 GraphRAG。 |
| `reasoning/` | 四种问答策略：`simple.py`（普通 RAG）、`FullDecomposeQAPipeline`（复杂问题分解）、`react.py`、`rewoo.py`；`prompt_optimization/` 负责问题改写、分解、思维导图、追问建议。 |
| `llms/`、`embeddings/`、`rerankings/` | 每个目录都有 `manager.py` + `db.py` + `ui.py`：模型配置存 SQLite，UI 里添加/切换，运行时由 manager 提供默认模型。 |
| `db/` | SQLAlchemy 模型和 SQLite 引擎：用户、会话、索引、设置、模型配置。 |
| `utils/` | 渲染、引用高亮、语言映射（支持中文）、限流、文件工具等。 |
| `mcp/` | MCP 服务/工具管理，可选。 |
| `assets/` | CSS、JS、图标等 UI 资源。 |
| `flowsettings.py`（根目录） | **总装配文件**：LLM、embedding、向量库、文档库、索引类型、reasoning 列表、UI 默认值都在这里接起来。 |
| `.env` | 密钥和模型端点；不提交。 |
| `ktem_app_data/` | 运行时数据：SQLite、上传文件、Milvus 文件、LanceDB、缓存。 |

---

## 一次请求的生命周期

### 建索引

```text
上传文件
→ loaders 解析
→ splitters 切块
→ embeddings 向量化
→ 向量写入 Milvus
→ 原文 + metadata 写入 docstore
```

### 提问

```text
Chat
→ FileIndex 选择知识库
→ VectorRetrieval（vector / text / hybrid）
→ 可选 reranker
→ PrepareEvidencePipeline 拼上下文
→ AnswerWithContextPipeline 生成 Prompt
→ LLM 回答
→ CitationPipeline 生成引用 + 前端高亮
```

### 配置的三层来源

```text
flowsettings.py 决定“用哪些组件”
.env 提供密钥
SQLite 保存“用户实际选了哪个模型/索引”
UI 的 Resources / Settings 改的是 SQLite 里的配置
```

---

## 与 “Robust RAG” 概念图的对应关系

| 概念图层 | Kotaemon 里对应什么 |
|---|---|
| Query construction | `reasoning/prompt_optimization/rewrite_question.py`、`decompose_question.py` |
| Routing | **没有独立的 semantic router**。路由靠选哪个 index、`retrieval_mode`、`reasoning` 管线、模型配置。 |
| Indexing | `loaders` → `splitters` → `embeddings` → `vectorstores` / `docstores` |
| Retrieval | `VectorRetrieval` 的 hybrid 模式 + `rerankings` |
| Generation | `indices/qa/citation_qa.py` + `reasoning/simple.py` |
| Evaluation | **没有完整 eval 模块**。只有 LLM 相关性打分/重排，不是 ragas/DeepEval 那种评测体系。 |
| GraphRAG | 可选：`index/file/graph/`，需要额外安装 MS GraphRAG / LightRAG / NanoGraphRAG。 |
| Agentic | `reasoning/react.py`、`rewoo.py`，以及 `agents/`。 |

这也划出了它的边界：

- **强在**：完整可读的 RAG 应用、可替换组件、引用体验、本地化。
- **弱在**：自动路由、系统化评测、企业级文档解析、可视化工作流、超大规模多租户。

---

## 本机这套配置的落点

| 配置 | 落在哪里 |
|---|---|
| DeepSeek | `kotaemon.llms.ChatOpenAI`，在 `flowsettings.py` 里注册为默认 LLM |
| FastEmbed | `embeddings/fastembed.py`，本地加载 `BAAI/bge-small-en-v1.5`（384 维） |
| Milvus | `storages/vectorstores/milvus.py`，Milvus Lite 文件在 `ktem_app_data/user_data/vectorstore/milvus.db` |
| 文档库 | `LanceDBDocumentStore`（默认） |
| 文件知识库 | `ktem.index.file.FileIndex` |
| 问答主流程 | `FullQAPipeline` + `AnswerWithContextPipeline` + `CitationPipeline` |

本机验证结果：

- DeepSeek 对话接口返回正常。
- Milvus 写入、`count()`、余弦查询通过。
- 端到端索引 + 检索：查询 “How does RAG improve answers?” 正确召回 RAG 文档，相似度 **0.8365**。
- 应用 `http://127.0.0.1:7860` 返回 HTTP 200。

本机相对上游的改动：

- `flowsettings.py`：DeepSeek、Milvus、本地 FastEmbed、关闭 GraphRAG 索引、Cohere reranker 非默认。
- `libs/kotaemon/kotaemon/embeddings/fastembed.py`：新增 `specific_model_path`，支持加载手动下载的 ONNX 模型。
- `libs/ktem/ktem/index/file/pipelines.py`：`use_reranking` 默认改为 `False`（精简环境没有 reranker Key）。
- `.env`：本机密钥与模型配置，权限 600，被 `.gitignore` 忽略。
- 环境使用 Python 3.13.15，依赖按 `uv.lock` 手工对齐。细节见 `~/kotaemon/STUDY-SETUP.md`。

---

## 建议阅读顺序

1. `libs/ktem/ktem/reasoning/simple.py` — 一次问答的总调度。
2. `libs/ktem/ktem/index/file/pipelines.py` — 索引/检索怎么接到 UI。
3. `libs/kotaemon/kotaemon/indices/vectorindex.py` — embedding、检索模式、rerank。
4. `libs/kotaemon/kotaemon/indices/qa/citation_qa.py` — Prompt 与引用。
5. `libs/kotaemon/kotaemon/storages/vectorstores/milvus.py` — Milvus 适配层。
6. `flowsettings.py` — 最后回来看总装配。
7. `libs/ktem/ktem/reasoning/react.py`、`rewoo.py`、`prompt_optimization/` — 进阶。

---

## 关键文件索引

| 文件 | 作用 |
|---|---|
| `app.py` | 启动入口。 |
| `flowsettings.py` | 全局组件装配。 |
| `libs/ktem/ktem/main.py` | Gradio 应用组装。 |
| `libs/ktem/ktem/reasoning/simple.py` | `FullQAPipeline` 主问答流程。 |
| `libs/ktem/ktem/index/file/pipelines.py` | 文件索引管线、检索设置。 |
| `libs/kotaemon/kotaemon/indices/vectorindex.py` | 向量索引与检索。 |
| `libs/kotaemon/kotaemon/indices/qa/citation_qa.py` | 回答 Prompt、引用。 |
| `libs/kotaemon/kotaemon/storages/vectorstores/milvus.py` | Milvus 适配。 |
| `libs/kotaemon/kotaemon/embeddings/fastembed.py` | 本地 FastEmbed。 |
| `libs/ktem/ktem/index/file/graph/` | GraphRAG 可选实现。 |

---

## 版本管理

- 仓库：`factorio-scripts`（本地）
- 文件：`rag/kotaemon-architecture.md`
- 仅本地 commit，不 push 到云端。
- 仓库 `.gitignore` 使用“全量忽略 + 白名单”策略（`**/` + `!`），因此本文档通过 `git add -f` 纳入版本管理。
