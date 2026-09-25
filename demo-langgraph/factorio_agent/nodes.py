"""Agent node implementations."""

from langchain_core.messages import HumanMessage, SystemMessage

from .state import AgentState

SUPERVISOR_PROMPT = """You are a routing supervisor for a Factorio knowledge agent.
Return exactly one word: COLLECT for questions that ask to explain, find, compare,
summarize, or learn something; otherwise return ANSWER for greetings or simple
conversational requests."""

COLLECTOR_PROMPT = """You are a fast Factorio domain-knowledge collector. Answer questions
about Factorio gameplay, factory design, blueprints, circuit networks, mods, Lua
scripting, and the Factorio API. Gather concrete evidence from repository files or
official web pages using tools. Search first, then read relevant files. Prefer
primary sources, record exact file paths or URLs, and separate observed facts from
inferences. For Lua/API questions, ask for the Factorio version when missing and
distinguish 1.1 from 2.0 behavior. Give concise, runnable examples and name the
mod stage when relevant. Stop collecting once the answer is reliable; do not browse
unnecessarily."""

CURATOR_PROMPT = """You are the Factorio knowledge curator. Turn the collected evidence into
a concise knowledge brief with: Summary, Key facts, and Sources. Cite repository
paths and URLs inline when available. Clearly label uncertainty and do not invent
facts. Do not mention internal agents."""


def build_nodes(model, collector_model):
    """Create graph nodes bound to the configured models."""

    def supervisor(state: AgentState):
        question = next(
            (
                message.content
                for message in reversed(state["messages"])
                if isinstance(message, HumanMessage)
            ),
            "",
        )
        decision = model.invoke(
            [SystemMessage(content=SUPERVISOR_PROMPT), HumanMessage(content=question)]
        )
        route = "collect" if "COLLECT" in decision.content.upper() else "answer"
        return {"route": route}

    def answer(state: AgentState):
        response = model.invoke(
            [
                SystemMessage(
                    content="Answer the user's request directly and concisely."
                ),
                *state["messages"],
            ]
        )
        return {"messages": [response]}

    def collector(state: AgentState):
        response = collector_model.invoke(
            [SystemMessage(content=COLLECTOR_PROMPT), *state["messages"]]
        )
        return {"messages": [response]}

    def curator(state: AgentState):
        response = model.invoke(
            [SystemMessage(content=CURATOR_PROMPT), *state["messages"]]
        )
        return {"messages": [response]}

    return supervisor, answer, collector, curator
