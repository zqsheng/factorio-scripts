"""CLI entry point for the Factorio knowledge agent."""

import argparse
import os
import sqlite3
from pathlib import Path

from factorio_agent.graph import build_graph
from factorio_agent.runtime import invoke_question, load_skills
from langgraph.checkpoint.sqlite import SqliteSaver

SKILLS_DIR = Path(__file__).with_name("skills")


def parse_args() -> argparse.Namespace:
    """Parse command-line options."""
    parser = argparse.ArgumentParser(description="Run the Factorio knowledge agent.")
    parser.add_argument(
        "question",
        nargs="?",
        help="The question to send to the model; omit it for interactive mode.",
    )
    parser.add_argument(
        "--model",
        default=os.getenv("LANGGRAPH_MODEL", "deepseek-v4-flash"),
        help="DeepSeek model name (default: LANGGRAPH_MODEL or deepseek-v4-flash).",
    )
    parser.add_argument(
        "--session-id",
        default=os.getenv("LANGGRAPH_SESSION_ID", "default"),
        help="Conversation ID to resume (default: LANGGRAPH_SESSION_ID or default).",
    )
    parser.add_argument(
        "--db",
        default=os.getenv("LANGGRAPH_CHECKPOINT_DB", "demo-langgraph/checkpoints.db"),
        help="SQLite checkpoint database path.",
    )
    return parser.parse_args()


def run_interactive(graph, config, skill: str) -> None:
    """Run the interactive question loop."""
    print("Interactive mode. Type 'exit' or 'quit' to leave.")
    while True:
        try:
            question = input("You: ").strip()
        except EOFError:
            print()
            break
        if question.lower() in {"exit", "quit"}:
            break
        if question:
            print(f"Assistant: {invoke_question(graph, config, skill, question)}")


def main() -> None:
    """Create the graph and run one or more questions."""
    args = parse_args()
    api_key = os.getenv("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("DEEPSEEK_API_KEY is not set.")

    database_path = Path(args.db)
    database_path.parent.mkdir(parents=True, exist_ok=True)
    skill = load_skills(SKILLS_DIR)
    with sqlite3.connect(database_path, check_same_thread=False) as connection:
        checkpointer = SqliteSaver(connection)
        checkpointer.setup()
        graph = build_graph(args.model, checkpointer, api_key)
        config = {"configurable": {"thread_id": args.session_id}}
        if args.question:
            print(invoke_question(graph, config, skill, args.question))
        else:
            run_interactive(graph, config, skill)


if __name__ == "__main__":
    main()
