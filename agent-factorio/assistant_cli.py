"""Interactive terminal client for the LangGraph Factorio assistant."""

from __future__ import annotations

import argparse
from uuid import uuid4

from agent import build_assistant_graph
from langchain_core.messages import AIMessage, HumanMessage
from rich.console import Console
from rich.markdown import Markdown

console = Console()


def _content_text(message: AIMessage) -> str:
    if isinstance(message.content, str):
        return message.content
    return "\n".join(str(block) for block in message.content)


def main(arguments: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Agent Factorio terminal assistant")
    parser.add_argument("--session-id", default=str(uuid4()))
    options = parser.parse_args(arguments)

    graph = build_assistant_graph()
    config = {"configurable": {"thread_id": options.session_id}}
    print(f"Agent Factorio session: {options.session_id}")
    print("Type 'exit' to leave.")

    while True:
        try:
            user_input = input("\nYou> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if user_input.lower() in {"exit", "quit", "/exit", "/quit"}:
            return 0
        if not user_input:
            continue

        result = graph.invoke(
            {"messages": [HumanMessage(content=user_input)]},
            config=config,
        )
        response = next(
            message
            for message in reversed(result["messages"])
            if isinstance(message, AIMessage)
        )
        console.print()
        console.print("[bold cyan]Agent>[/bold cyan]")
        console.print(Markdown(_content_text(response)))


if __name__ == "__main__":
    raise SystemExit(main())
