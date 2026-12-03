"""LangGraph knowledge assistant for Factorio design and scripting."""

from __future__ import annotations

import os
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any, Literal

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import BaseTool, tool
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from blueprint_agent import BLUEPRINT_SPECIALIST_INSTRUCTION
from layout_optimizer_agent import LAYOUT_OPTIMIZER_INSTRUCTION
from llm_config import create_llm
from runtime import (
    CircuitNetworkAnalyzer,
    CircuitSubagent,
    CircuitUnitRequest,
    FactorioBridgeError,
    ProductionCalculator,
    ProductionRequest,
    PrototypeData,
    SinglePlayerEventBridge,
    build_default_circuit_catalog,
    create_sqlite_checkpointer,
    default_game_data_path,
)

Domain = Literal["general", "layout", "blueprint", "circuit", "quantify"]


class AssistantState(MessagesState):
    """Conversation state checkpointed by the knowledge-assistant graph."""

    domain: Domain


GENERAL_INSTRUCTION = Path(__file__).with_name("instruction.md").read_text(
    encoding="utf-8"
)

CIRCUIT_SPECIALIST_INSTRUCTION = """
You are the Factorio circuit specialist. Translate user intent into reusable
combinator units and explain signal timing precisely. Prefer the deterministic
generate_circuit_blueprint tool for SR flip-flops, counters, timer variants, and
compound units such as delayed latches. State the resolved variant, signal names,
reset priority, latency, tick behavior, and assumptions. Treat the tool's validated
blueprint as evidence; do not invent an in-game validation.
""".strip()

QUANTIFY_SPECIALIST_INSTRUCTION = """
You are the Factorio production quantification specialist (Helmod-style).
Translate throughput questions into deterministic plan_production calls; the
tool result is authoritative and must not be overridden by estimation. Resolve
item and recipe names with search_production_recipes first — never invent
prototype names. Report machine counts (exact and ceiling), per-line rates,
power draw, and raw input demands from the plan. Report unresolved items
(missing recipes, recipe cycles, supply shortfalls) as unresolved — do not
fill gaps with guesses. All rates are items per second. If the tools report
missing game data, tell the user to export it from the bridge mod
(/agent-export-context) or set FACTORIO_GAME_DATA.
""".strip()


def _load_prototype_data() -> PrototypeData:
    return PrototypeData.load(default_game_data_path())


def _parse_assignments(pairs: list[str], label: str) -> dict[str, str]:
    result: dict[str, str] = {}
    for pair in pairs:
        key, separator, value = pair.partition("=")
        if not separator or not key or not value:
            raise ValueError(f"expected {label} as KEY=VALUE, got {pair!r}")
        result[key.strip()] = value.strip()
    return result


def _parse_rate_assignments(pairs: list[str], label: str) -> dict[str, float]:
    parsed = _parse_assignments(pairs, label)
    rates: dict[str, float] = {}
    for key, value in parsed.items():
        try:
            rates[key] = float(value)
        except ValueError as exc:
            raise ValueError(f"{label} rate for {key!r} must be a number") from exc
    return rates


@tool("search_production_recipes")
def search_production_recipes(query: str) -> dict[str, Any]:
    """Find exported recipes, products, and ingredients by name substring."""
    try:
        data = _load_prototype_data()
    except ValueError as exc:
        return {"error": str(exc)}
    needle = query.strip().lower()
    if not needle:
        return {"error": "query cannot be empty"}
    matches = []
    for name in sorted(data.recipes):
        recipe = data.recipes[name]
        haystacks = [name, *recipe.products, *recipe.ingredients]
        if any(needle in entry.lower() for entry in haystacks):
            matches.append(
                {
                    "recipe": name,
                    "category": recipe.category,
                    "products": recipe.products,
                    "ingredients": recipe.ingredients,
                }
            )
        if len(matches) >= 20:
            break
    if not matches:
        return {
            "error": f"no exported recipe matches {query!r}",
            "hint": "recipes come from the bridge mod export (game-data.json)",
        }
    return {"query": query, "matches": matches}


@tool("plan_production")
def plan_production(
    outputs: list[str],
    inputs: list[str] | None = None,
    prefer: list[str] | None = None,
    machine: list[str] | None = None,
) -> dict[str, Any]:
    """Compute a Helmod-style production plan.

    Args:
        outputs: required rates as ITEM=RATE, e.g. ["iron-plate=30"].
        inputs: declared external supply as ITEM=RATE.
        prefer: explicit recipe choices as ITEM=RECIPE.
        machine: explicit machine choices as RECIPE=MACHINE.
    """
    try:
        data = _load_prototype_data()
        request = ProductionRequest(
            outputs=_parse_rate_assignments(outputs, "output"),
            available_inputs=_parse_rate_assignments(inputs or [], "input"),
            recipe_choices=_parse_assignments(prefer or [], "prefer"),
            machine_choices=_parse_assignments(machine or [], "machine"),
        )
        plan = ProductionCalculator(data).solve(request)
    except ValueError as exc:
        return {"error": str(exc)}
    result = plan.model_dump(mode="json")
    result["valid"] = plan.valid
    return result


@tool("search_factorio_docs")
def tavily_search(query: str) -> dict[str, Any]:
    """Search current Factorio documentation and return source-backed results."""
    from tavily import TavilyClient

    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        return {"error": "TAVILY_API_KEY is not configured."}
    payload = TavilyClient(api_key=api_key).search(
        query=query,
        search_depth="basic",
        max_results=5,
    )
    return {
        "query": query,
        "results": [
            {
                "title": item["title"],
                "url": item["url"],
                "content": item["content"],
            }
            for item in payload.get("results", [])
        ],
    }


@tool("generate_circuit_blueprint")
def generate_circuit_blueprint(
    unit: Literal["sr-flip-flop", "counter", "timer", "delayed-latch"],
    variant: str | None = None,
    name: str = "circuit-unit",
    duration_ticks: int = 60,
    step: int = 1,
) -> dict[str, Any]:
    """Generate and validate a Factorio 2.1 circuit-unit blueprint string."""
    request = CircuitUnitRequest(
        unit_kind=unit,
        variant=variant,
        name=name,
        duration_ticks=duration_ticks,
        step=step,
    )
    artifact = CircuitSubagent().design_blueprint(request)
    return {
        "design_id": artifact.design_id,
        "unit": unit,
        "unit_ref": (
            artifact.unit_ref.model_dump(mode="json")
            if artifact.unit_ref is not None
            else None
        ),
        "implementation_id": artifact.implementation_id,
        "resolution_lock": (
            artifact.resolution_lock.model_dump(mode="json")
            if artifact.resolution_lock is not None
            else None
        ),
        "validation": artifact.validation.model_dump(mode="json"),
        "blueprint_string": artifact.blueprint_string,
    }


@tool("list_circuit_units")
def list_circuit_units() -> dict[str, Any]:
    """List versioned circuit variants, typed ports, and supported parameters."""
    catalog = build_default_circuit_catalog()
    return {
        "catalog_revision": catalog.revision,
        "units": [
            contract.model_dump(mode="json") for contract in catalog.contracts()
        ],
    }


@tool("observe_character_environment")
def observe_character_environment(
    radius: float = 16,
    entity_limit: int = 64,
    resource_limit: int = 64,
) -> dict[str, Any]:
    """Read live player position, inventory, nearby entities, and resources."""
    try:
        context = SinglePlayerEventBridge().build_game_context(
            radius=radius,
            entity_limit=entity_limit,
            resource_limit=resource_limit,
            request_scope="knowledge-assistant",
        )
    except (FactorioBridgeError, ValueError) as exc:
        return {"error": str(exc)}
    return context.model_dump(mode="json")


@tool("inspect_nearby_entity")
def inspect_nearby_entity(unit_number: int) -> dict[str, Any]:
    """Read one nearby Factorio entity by the unit number from perception."""
    try:
        entity = SinglePlayerEventBridge().observe_entity(unit_number)
    except (FactorioBridgeError, ValueError) as exc:
        return {"error": str(exc)}
    return entity.model_dump(mode="json")


@tool("observe_circuit_network")
def observe_circuit_network(radius: float = 16) -> dict[str, Any]:
    """Read and structurally analyze nearby red/green circuit networks."""
    try:
        context = SinglePlayerEventBridge().build_game_context(
            radius=radius,
            request_scope="knowledge-assistant-circuit-network",
        )
    except (FactorioBridgeError, ValueError) as exc:
        return {"error": str(exc)}
    snapshot = context.circuit_networks
    return {
        "observed_at_tick": context.observed_at_tick,
        "world_revision": context.world_revision,
        "circuit": snapshot.model_dump(mode="json"),
        "analysis": CircuitNetworkAnalyzer()
        .analyze(snapshot)
        .model_dump(mode="json"),
        "unknowns": [
            unknown.model_dump(mode="json")
            for unknown in context.unknowns
            if unknown.path.startswith("circuit")
        ],
    }


def route_request(state: AssistantState) -> dict[str, Domain]:
    """Route by explicit domain vocabulary without spending an LLM call."""
    latest = next(
        (
            message
            for message in reversed(state["messages"])
            if isinstance(message, HumanMessage)
        ),
        None,
    )
    text = str(latest.content if latest is not None else "").lower()
    domains: tuple[tuple[Domain, tuple[str, ...]], ...] = (
        (
            "circuit",
            (
                "circuit",
                "combinator",
                "flip-flop",
                "counter",
                "timer",
                "电路",
                "组合器",
                "触发器",
                "计数器",
                "定时器",
                "信号网络",
            ),
        ),
        ("blueprint", ("blueprint", "蓝图")),
        (
            "quantify",
            (
                "量化",
                "产能",
                "产率",
                "需要多少",
                "多少个",
                "耗电",
                "功率",
                "每秒",
                "production rate",
                "production plan",
                "how many",
                "machine count",
                "items per second",
                "power consumption",
            ),
        ),
        (
            "layout",
            (
                "layout",
                "optimizer",
                "belt routing",
                "factory layout",
                "布局",
                "传送带",
                "物流系统",
                "工厂规划",
            ),
        ),
    )
    for domain, keywords in domains:
        if any(keyword in text for keyword in keywords):
            return {"domain": domain}
    return {"domain": "general"}


def _specialist_node(
    model: BaseChatModel,
    *,
    domain: Domain,
    instruction: str,
    tools: Sequence[BaseTool],
) -> Callable[[AssistantState], dict[str, Any]]:
    runnable = model.bind_tools(list(tools)) if tools else model
    system_message = SystemMessage(
        content=f"{GENERAL_INSTRUCTION}\n\nSpecialist mode:\n{instruction}"
    )

    def invoke(state: AssistantState) -> dict[str, Any]:
        response = runnable.invoke([system_message, *state["messages"]])
        return {"messages": [response], "domain": domain}

    return invoke


def _has_tool_calls(state: AssistantState) -> str:
    latest = state["messages"][-1]
    if isinstance(latest, AIMessage) and latest.tool_calls:
        return "tools"
    return "end"


def build_default_tools() -> dict[Domain, list[BaseTool]]:
    """Return the allowlisted tools exposed to each specialist node."""
    search_tools = (
        [tavily_search] if os.getenv("ENABLE_TAVILY_SEARCH", "1") == "1" else []
    )
    perception_tools = [
        observe_character_environment,
        inspect_nearby_entity,
        observe_circuit_network,
    ]
    production_tools = [search_production_recipes, plan_production]
    return {
        "general": [*perception_tools, *search_tools],
        "layout": [*perception_tools, *search_tools],
        "blueprint": [
            list_circuit_units,
            generate_circuit_blueprint,
            *perception_tools,
            *search_tools,
        ],
        "circuit": [
            list_circuit_units,
            generate_circuit_blueprint,
            *perception_tools,
            *search_tools,
        ],
        "quantify": [*production_tools, *search_tools],
    }


def build_assistant_graph(
    *,
    model: BaseChatModel | None = None,
    tools_by_domain: dict[Domain, list[BaseTool]] | None = None,
    checkpointer: Any | None = None,
):
    """Build the single supported LangGraph assistant runtime."""
    chat_model = model or create_llm()
    domain_tools = (
        build_default_tools() if tools_by_domain is None else tools_by_domain
    )
    instructions: dict[Domain, str] = {
        "general": "Answer general Factorio scripting and design questions.",
        "layout": LAYOUT_OPTIMIZER_INSTRUCTION,
        "blueprint": BLUEPRINT_SPECIALIST_INSTRUCTION,
        "circuit": CIRCUIT_SPECIALIST_INSTRUCTION,
        "quantify": QUANTIFY_SPECIALIST_INSTRUCTION,
    }

    workflow = StateGraph(AssistantState)
    workflow.add_node("route", route_request)
    workflow.add_edge(START, "route")
    workflow.add_conditional_edges(
        "route",
        lambda state: state["domain"],
        {domain: domain for domain in instructions},
    )

    for domain, instruction in instructions.items():
        tools = domain_tools.get(domain, [])
        workflow.add_node(
            domain,
            _specialist_node(
                chat_model,
                domain=domain,
                instruction=instruction,
                tools=tools,
            ),
        )
        if tools:
            tool_node = f"{domain}_tools"
            workflow.add_node(tool_node, ToolNode(tools))
            workflow.add_conditional_edges(
                domain,
                _has_tool_calls,
                {"tools": tool_node, "end": END},
            )
            workflow.add_edge(tool_node, domain)
        else:
            workflow.add_edge(domain, END)

    return workflow.compile(
        checkpointer=checkpointer or create_sqlite_checkpointer(),
        name="factorio_knowledge_assistant",
    )
