from typing import Annotated, TypedDict

from langchain_core.messages import AnyMessage, HumanMessage
from langgraph.graph.message import add_messages


class AgentState(TypedDict, total=False):
    # the conversation. add_messages means a node returns only its NEW messages
    # and LangGraph appends them, instead of replacing the whole list
    messages: Annotated[list[AnyMessage], add_messages]

    # filled in once employee_lookup finds the user, so we don't ask again
    employee_id: str | None

    # how many times the tools node ran for the current user message (loop guard)
    tool_steps: int

    # a write waiting for the user to say yes/no: {"tool": "create_ticket", "args": {...}}
    pending_action: dict | None


def turn_number(messages):
    """Which user message we're on (1 = first). Used to label log lines."""
    return sum(isinstance(m, HumanMessage) for m in messages)


def log_prefix(thread_id, turn):
    return f"[{thread_id}] Turn {turn}"
