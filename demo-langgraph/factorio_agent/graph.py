"""Build the Factorio knowledge graph."""

from langchain_openai import ChatOpenAI
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, START, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from .nodes import build_nodes
from .state import AgentState
from .tools import FACTORIO_TOOLS


def build_graph(model_name: str, checkpointer: SqliteSaver, api_key: str):
    """Compile the supervisor, collector, and curator workflow."""
    model = ChatOpenAI(
        api_key=api_key,
        base_url="https://api.deepseek.com",
        model=model_name,
        temperature=0,
    )
    collector_model = model.bind_tools(FACTORIO_TOOLS)
    supervisor, answer, collector, curator = build_nodes(model, collector_model)

    graph = StateGraph(AgentState)
    graph.add_node("supervisor", supervisor)
    graph.add_node("answer", answer)
    graph.add_node("collector", collector)
    graph.add_node("tools", ToolNode(FACTORIO_TOOLS))
    graph.add_node("curator", curator)
    graph.add_edge(START, "supervisor")
    graph.add_conditional_edges(
        "supervisor",
        lambda state: state["route"],
        {"answer": "answer", "collect": "collector"},
    )
    graph.add_edge("answer", END)
    graph.add_conditional_edges(
        "collector", tools_condition, {"tools": "tools", END: "curator"}
    )
    graph.add_edge("tools", "collector")
    graph.add_edge("curator", END)
    return graph.compile(checkpointer=checkpointer)
