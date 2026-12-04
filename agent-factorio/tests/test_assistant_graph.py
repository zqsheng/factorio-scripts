"""Behavior tests for the unified LangChain/LangGraph knowledge assistant."""

from __future__ import annotations

import sys
import types
from uuid import uuid4

import pytest
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.checkpoint.memory import MemorySaver

from agent import (
    build_assistant_graph,
    build_default_tools,
    generate_circuit_blueprint,
    route_request,
    tavily_search,
)
from meta_resolver_agent import solve_integer_model


class ToolCapableFakeModel(FakeMessagesListChatModel):
    def bind_tools(self, tools, **kwargs):
        return self


@pytest.mark.parametrize(
    ("prompt", "expected"),
    [
        ("Create a 120 tick circuit timer", "circuit"),
        ("生成一个炼油厂蓝图", "blueprint"),
        ("30 铁板每秒需要多少炉子", "quantify"),
        ("How many furnaces for 30 plates per second", "quantify"),
        ("优化传送带布局", "layout"),
        ("用 meta-resolver 推导传送带布局", "meta_resolver"),
        ("这是一个复杂的布局优化问题，请建模", "meta_resolver"),
        ("我周围有什么，背包里有什么", "general"),
        ("Explain Lua event handlers", "general"),
    ],
)
def test_router_selects_domain(prompt: str, expected: str) -> None:
    result = route_request({"messages": [HumanMessage(content=prompt)]})

    assert result["domain"] == expected


def test_graph_invokes_selected_specialist() -> None:
    model = FakeMessagesListChatModel(
        responses=[AIMessage(content="Use a reset-priority timer.")]
    )
    no_tools = {
        "general": [],
        "layout": [],
        "blueprint": [],
        "circuit": [],
    }
    graph = build_assistant_graph(
        model=model,
        tools_by_domain=no_tools,
        checkpointer=MemorySaver(),
    )

    result = graph.invoke(
        {"messages": [HumanMessage(content="Design a circuit timer")]},
        config={"configurable": {"thread_id": str(uuid4())}},
    )

    assert result["domain"] == "circuit"
    assert result["messages"][-1].content == "Use a reset-priority timer."


def test_circuit_tool_returns_valid_blueprint() -> None:
    result = generate_circuit_blueprint.invoke(
        {"unit": "counter", "name": "test-counter", "step": 2}
    )

    assert result["validation"]["valid"] is True
    assert result["blueprint_string"].startswith("0")


def test_tavily_search_returns_error_instead_of_crashing(
    monkeypatch,
) -> None:
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")

    class FailingClient:
        def __init__(self, api_key: str) -> None:
            pass

        def search(self, **kwargs):
            raise RuntimeError("SSL: connection exploded")

    monkeypatch.setitem(
        sys.modules, "tavily", types.SimpleNamespace(TavilyClient=FailingClient)
    )

    result = tavily_search.invoke({"query": "biolab recipe"})

    assert "search failed" in result["error"]
    assert "ENABLE_TAVILY_SEARCH=0" in result["hint"]


def test_graph_executes_tool_and_returns_to_specialist() -> None:
    model = ToolCapableFakeModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "generate_circuit_blueprint",
                        "args": {"unit": "timer", "duration_ticks": 30},
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="The validated timer blueprint is ready."),
        ]
    )
    graph = build_assistant_graph(
        model=model,
        tools_by_domain={
            "general": [],
            "layout": [],
            "blueprint": [],
            "circuit": [generate_circuit_blueprint],
        },
        checkpointer=MemorySaver(),
    )

    result = graph.invoke(
        {"messages": [HumanMessage(content="Generate a 30 tick circuit timer")]},
        config={"configurable": {"thread_id": str(uuid4())}},
    )

    assert any(isinstance(message, ToolMessage) for message in result["messages"])
    assert result["messages"][-1].content == "The validated timer blueprint is ready."


def test_meta_resolver_graph_calls_integer_solver() -> None:
    model = ToolCapableFakeModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "solve_integer_model",
                        "args": {
                            "problem": {
                                "description": "at least five units",
                                "variables": [
                                    {"name": "machines", "lower": 0, "upper": 5}
                                ],
                                "constraints": [
                                    {
                                        "id": "output",
                                        "coefficients": {"machines": 2},
                                        "relation": ">=",
                                        "rhs": 5,
                                    }
                                ],
                                "objective": {
                                    "coefficients": {"machines": 1},
                                    "direction": "min",
                                },
                                "unresolved": ["electricity coverage"],
                            }
                        },
                        "id": "solve-1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="Three machines; electricity remains unresolved."),
        ]
    )
    graph = build_assistant_graph(
        model=model,
        tools_by_domain={"meta_resolver": [solve_integer_model]},
        checkpointer=MemorySaver(),
    )
    result = graph.invoke(
        {"messages": [HumanMessage(content="用 meta-resolver 求解")]},
        config={"configurable": {"thread_id": str(uuid4())}},
    )
    tool_result = next(m for m in result["messages"] if isinstance(m, ToolMessage))
    assert '"machines": 3' in tool_result.content
    assert '"status": "partial"' in tool_result.content
    assert "electricity coverage" in tool_result.content
    assert result["domain"] == "meta_resolver"


def test_meta_resolver_tools_include_calculation_and_game_facts() -> None:
    names = {tool.name for tool in build_default_tools()["meta_resolver"]}
    assert {
        "solve_integer_model",
        "plan_production",
        "search_production_recipes",
    } <= names


def test_integer_model_tool_returns_structured_error_for_bad_input() -> None:
    assert "error" in solve_integer_model.invoke(
        {"problem": {"description": "incomplete"}}
    )
