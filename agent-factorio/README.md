# Agent Factorio

Agent Factorio is a single-player design assistant for computing optimized factory
layouts and circuit-control systems. It uses the player's real design area and
factory constraints, then returns explainable alternatives and importable blueprint
proposals for human review.

Its first capability is read-only perception of the game character's environment:
player state, inventory, nearby resources and entities, selected machine details,
red/green circuit networks, current circuit signals, observation freshness,
truncation, and known unknowns. The agent requests only the context needed for
the current design question; it is context-aware, not omniscient.

The runtime uses an event-driven Factorio bridge mod, typed perception tools,
optimization solvers, reusable design skills, and a checkpointed agent graph.
Factorio events update only the affected context, and the runtime receives native
filesystem notifications. There is no periodic world scan, server, port, or password.

- [System design](docs/design.md): goals, architecture, agent graph, tools,
  skills, state, bridge protocol, safety, and observability.
- [Implementation roadmap](docs/roadmap.md): milestones, deliverables, tests,
  and acceptance criteria.
- [Live environment perception](docs/live-perception.md): data contract, runtime
  path, setup, command, and verification.
- [Optimization design](docs/optimization.md): layout objectives, circuit synthesis,
  solver pipeline, outputs, and acceptance criteria.
- [Factory layout planner](docs/factory-layout.md): goal ladder, input contract,
  four-layer pipeline, and the Helmod-style production quantification design.
- [Circuit subagent](docs/circuit-subagent.md): standard circuit units, typed IR,
  tick simulation, behavioral validation, and the blueprint boundary.
- [Circuit composition](docs/circuit-composition.md): versioned unit variants,
  compound units, logical nets, deterministic flattening, and hierarchical layout.

The live bridge retrieves the character's spacetime coordinate and bounded local
environment without changing the game world:

```json
{
  "time": {"tick": 900, "ticks_per_second": 60},
  "space": {
    "surface_name": "nauvis",
    "surface_index": 1,
    "position": {"x": 12.5, "y": -8.25}
  }
}
```

The checkpointed main loop is now implemented. It supports observation, goal
evaluation, structured planning, skill dispatch, result verification, bounded
retry and replanning, waiting, and resumable human approval. A read-only Factorio
mod and single-player snapshot bridge now implement event-driven character
environment perception.

Read task-scoped character context:

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  player-context --radius 16 --entity-limit 64 --resource-limit 64
```

Stream environment changes:

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  watch-player-environment
```

Read or analyze nearby circuit networks:

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime circuit-network --radius 16
PYTHONPATH=agent-factorio .venv/bin/python -m runtime analyze-circuit-network --radius 16
```

The environment snapshot distinguishes an observed empty result from unavailable,
stale, or truncated data. It is refreshed by inventory and nearby-world events,
linked build/wire-removal controls, or after the player moves four tiles; it is
not rebuilt on a timer.

Run the main-loop tests from the repository root:

```zsh
.venv/bin/python -m pytest -q agent-factorio/tests
```

Generate and validate a reusable circuit unit:

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  design-circuit-unit timer --duration-ticks 180
```

List the versioned unit catalog and available variants:

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime list-circuit-units
```

Generate a one-shot timer or a compound delayed latch:

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  design-circuit-unit timer --variant one-shot --duration-ticks 180

PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  design-circuit-unit delayed-latch --duration-ticks 180
```

Generate a Factorio 2.1 importable circuit blueprint string:

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  generate-circuit-blueprint timer --duration-ticks 180
```

Compute a production plan from the mod's exported prototype data:

```zsh
PYTHONPATH=agent-factorio .venv/bin/python -m runtime \
  plan-production --output iron-plate=30 --input iron-ore=60
```

The agent uses the project-root `game-data.json` by default. The bridge mod writes
a fresh export to Factorio’s `script-output/agent-factorio/game-data.json` on init
and on `/agent-export-context`; copy it to the project root to refresh the default,
or set `FACTORIO_GAME_DATA` to use another path directly.

## Knowledge Assistant

The knowledge assistant uses the same framework stack as the game runtime:
LangChain supplies messages, chat-model adapters, and tools; LangGraph owns
routing, tool loops, checkpoints, and resumable state. Google ADK is not used.

One graph routes requests to `general`, `layout`, `blueprint`, `circuit`, or
`quantify` specialist nodes. These nodes share one configured chat model.
Circuit generation, production quantification, and belt routing are
allowlisted deterministic tools backed by `CircuitSubagent`,
`ProductionCalculator`, and the ported `LayoutOptimizer` — not a second
agent framework.

```text
User message
    │
    ▼
LangGraph router
    ├── general specialist ─────┐
    ├── layout specialist ──────┤
    ├── blueprint specialist ───┼──► allowlisted tool ─► same specialist
    └── circuit specialist ─────┘
                    │
                    ▼
             checkpointed reply
```

## Knowledge Assistant Requirements

- Game target: Factorio 2.0.x with Space Age
- Python 3.13+
- An API key for the selected LLM provider
- Tavily API key for web search (enabled by default)

The project environment is located at `../.venv`.

Install or refresh the dependencies from the repository root:

```zsh
.venv/bin/pip install -r agent-factorio/requirements.txt
```

`socksio` is included so the LangChain OpenAI-compatible client can use a local
SOCKS proxy when one is configured.

## Configure the Knowledge Assistant

The current shell can configure the default DeepSeek model directly:

```zsh
export LLM_MODEL="deepseek/deepseek-chat"
export DEEPSEEK_API_KEY="your-deepseek-api-key"
export TAVILY_API_KEY="your-tavily-api-key"
```

For persistent local configuration, copy the ignored environment template:

```zsh
cp agent-factorio/.env.example agent-factorio/.env
```

Then edit `agent-factorio/.env`. The loader does not override variables already
exported by the shell. Do not commit `.env` or API keys.

Available LLM settings:

| Variable | Default | Meaning |
| --- | --- | --- |
| `LLM_MODEL` | `deepseek/deepseek-chat` | Provider/model identifier |
| `LLM_API_KEY` | provider-specific key | Generic key, useful for compatible endpoints |
| `LLM_API_BASE` | provider default | Optional custom HTTP(S) API base URL |
| `LLM_TEMPERATURE` | `0.2` | Sampling temperature |
| `LLM_TIMEOUT_SECONDS` | `120` | Request timeout |
| `LLM_MAX_RETRIES` | `2` | Retry count |

The built-in providers are DeepSeek, OpenAI, and OpenRouter. Any other
OpenAI-compatible endpoint can be used with `LLM_API_BASE` and `LLM_API_KEY`.
`LLM_API_KEY` takes precedence over provider variables such as
`DEEPSEEK_API_KEY`, `OPENAI_API_KEY`, or `OPENROUTER_API_KEY`.

Validate configuration without sending a model request:

```zsh
.venv/bin/python agent-factorio/llm_config.py --validate
```

## Launch the Knowledge Assistant

Interactive terminal mode:

```zsh
./agent-factorio/launch.sh
```

Resume a previous conversation by reusing its session id:

```zsh
./agent-factorio/launch.sh --session-id my-session
```

Replies render as markdown in the terminal (headings, lists, and
syntax-highlighted code via `rich`). Piping the client elsewhere prints
plain text instead.

## Session Persistence (SQLite)

Both LangGraph runtimes checkpoint sessions into `agent-factorio/data/sessions.db`,
created on first run and excluded from git. Passing `--session-id` resumes that
conversation's message history; omitting it starts a new `uuid4` session. Set
`FACTORIO_CHECKPOINT_DB` to override the database path. The database stores
conversation and plan state only — game facts are always re-observed through the
read-only bridge after a resume, so restored context is never treated as current.

## Knowledge Assistant Search Provider

Tavily search is enabled by default and works with the DeepSeek agent:

```zsh
ENABLE_TAVILY_SEARCH=1 ./agent-factorio/launch.sh
```

Run without web search:

```zsh
ENABLE_TAVILY_SEARCH=0 ./agent-factorio/launch.sh
```

## Files

- `agent.py`: Defines the LangGraph knowledge-assistant graph and allowlisted tools.
- `assistant_cli.py`: Interactive terminal client with checkpointed sessions.
- `llm_config.py`: Shared LangChain model, endpoint, key, timeout, and retry configuration.
- `instruction.md`: Shared behavior and evidence rules.
- `launch.sh`: Validates configuration and starts the terminal client.
- `runtime/`: Checkpointed context-aware agent loop and contracts.
- `runtime/checkpointing.py`: Shared SQLite LangGraph checkpoint factory (`FACTORIO_CHECKPOINT_DB` override).
- `runtime/context.py`: Sources, freshness, unknowns, environment observations,
  and task-scoped `GameContext` construction.
- `runtime/perception.py`: Read-only environment, entity, and local-summary skills.
- `runtime/circuit/`: Versioned unit catalog, primitive and compound IR,
  deterministic flattening, tick simulator, and Factorio blueprint compiler.
- `runtime/layout/`: Belt-routing engine and layout planner/verifier (A* with
  turn penalties, surface/underground/pipe segments, closed loops, inserters,
  junctions, generic building footprints) ported from `layout-optimizer/`.
- `runtime/quantify/`: Helmod-style production quantification — rates to
  machine counts, rated netlist flows, and honest unresolved reporting.
- `factorio-mod/`: Read-only Factorio bridge mod and isolated mod list.
- `tests/`: Main-loop and bridge contract tests.
- `docs/design.md`: Context-aware design assistant system design.
- `docs/roadmap.md`: Design assistant implementation roadmap.
- `docs/circuit-composition.md`: Compound circuit unit and compilation design.
