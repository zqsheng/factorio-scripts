"""Conversation and skill-loading helpers."""

from pathlib import Path

from langchain_core.messages import HumanMessage, RemoveMessage, SystemMessage


def load_skills(skills_dir: Path) -> str:
    """Load all Markdown skill instructions in stable order."""
    return "\n\n".join(
        path.read_text(encoding="utf-8") for path in sorted(skills_dir.glob("*.md"))
    )


def has_incomplete_tool_call_history(messages) -> bool:
    """Return whether an assistant tool call is not immediately answered."""
    for index, message in enumerate(messages):
        tool_calls = getattr(message, "tool_calls", None)
        if not tool_calls:
            continue
        expected_ids = {call["id"] for call in tool_calls}
        following_messages = messages[index + 1 : index + 1 + len(expected_ids)]
        actual_ids = {
            getattr(response, "tool_call_id", None) for response in following_messages
        }
        if actual_ids != expected_ids:
            return True
    return False


def invoke_question(graph, config, skill: str, question: str) -> str:
    """Invoke the graph, repairing an interrupted tool-call thread if needed."""
    existing_state = graph.get_state(config)
    existing_messages = existing_state.values.get("messages", [])
    messages = [HumanMessage(content=question)]
    if has_incomplete_tool_call_history(existing_messages):
        messages = [
            *(RemoveMessage(id=message.id) for message in existing_messages),
            SystemMessage(content=skill),
            HumanMessage(content=question),
        ]
    elif not existing_messages:
        messages.insert(0, SystemMessage(content=skill))

    result = graph.invoke({"messages": messages}, config=config)
    return result["messages"][-1].content
