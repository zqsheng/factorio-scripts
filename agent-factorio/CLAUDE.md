# CLAUDE.md — Agent Factorio

Single-player Factorio design assistant: quantifies production chains and
generates/verifies factory layouts. Deterministic tools are authoritative;
the LLM translates intent and explains results — it never invents game
facts or overrides failed validation.

## Commands

```zsh
../.venv/bin/python -m pytest -q tests                      # full suite (hermetic)
../.venv/bin/python -m runtime plan-production \
  --output iron-plate=30 --input iron-ore=60                # quantifier CLI
../.venv/bin/ruff format . && ../.venv/bin/ruff check --fix .   # style (pyproject.toml)
./launch.sh                                                 # assistant (--session-id resumes)
```

## Architecture

- `runtime/quantify/` — Helmod-style quantifier: rates → machine counts,
  rated netlist (`flows`), raw inputs, energy, honest `unresolved`
  (cycles/shortfalls rejected, never invented). `size_transport(plan,
  prefs)` solves belt lanes per tier + inserter counts **on demand**.
- `runtime/layout/` — `LayoutOptimizer` (greedy A* router, default),
  `cpsat.py` (OR-Tools min-cost placement backend, dormant until the math
  model in docs is finalized), `planner.py` (`LayoutPlanner` feasible-mode
  generator + `LayoutVerifier` named checks), unified flow models
  (`FlowSegment/FlowPath/FlowNetwork` — belt/underground/pipe, closed
  loops, `Inserter`, `FlowJunction` balanced/priority).
- Belt tiers, machine/building footprints come from the bridge mod's
  exported `game-data.json` — **never hardcode tier values or entity dims**.
- Assistant graph (agent.py): domains general/layout/blueprint/circuit/
  quantify, each with allowlisted tools; tool failures return structured
  `{"error": ...}` dicts — a tool exception must never crash the session.
- System prompt = `instruction.md` (shared) + per-domain instruction
  (`*_agent.py` files / inline constants). Loaded once at import; restart
  to pick up edits.

## Conventions

- Game target: Factorio 2.0.x + Space Age. Prefer exported prototypes over
  memory for version-dependent facts.
- Docs: `docs/factory-layout.md` is the layout design source of truth
  (min Σ r(e)·len(e) + α·Area objective, layered model, worked example).
  Formulas are LaTeX (`$...$` / `$$...$$`), rendered in nvim via
  render-markdown.nvim + nabla.nvim (`<leader>mp`).
- Tests are hermetic: checkpointers use `MemorySaver`, game data via JSON
  fixtures (`test_quantify_plan.fixture_payload`). Do not touch `data/`.
- Machine input taxonomy: main material = flow edge; fuel = derived flow
  edge (energy ÷ heating value); electricity = coverage constraint. Different
  classes, different verification.
- Known open items: live-game verification of Lua export unit conventions
  (`recipe.energy` as seconds? underground `max_distance` exposed?);
  inserter feed-pattern library; routing turn-cost/underground jump edges.
