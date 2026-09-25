"""Graph state definitions."""

from typing import Annotated

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages
from typing_extensions import TypedDict


class AgentState(TypedDict):
    """Messages and the route selected by the supervisor."""

    messages: Annotated[list[AnyMessage], add_messages]
    route: str
