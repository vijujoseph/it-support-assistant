# One place that talks to the graph, used by the CLI, the Streamlit UI and the API.
#
#   service = ChatService()
#   result = service.send(thread_id, "My VPN is broken, raise a ticket")
#   if result.pending_action:                       # graph is paused, waiting for a yes/no
#       result = service.answer_confirmation(thread_id, ConfirmAction.CONFIRM)

import json
import logging
import uuid
from dataclasses import dataclass, field

from langgraph.types import Command

from app.agent.graph import build_graph, new_turn
from app.agent.state import log_prefix, turn_number
from app.common.constants import MAX_MESSAGE_CHARS, ConfirmAction

log = logging.getLogger(__name__)


@dataclass
class ToolEvent:
    name: str
    args: dict
    result: dict

    @property
    def ok(self):
        return self.result.get("ok", False)


@dataclass
class TurnResult:
    answer: str | None                       # None while waiting for a confirmation
    tool_events: list[ToolEvent] = field(default_factory=list)
    route: list[str] = field(default_factory=list)
    pending_action: dict | None = None       # {"tool", "draft"} the user needs to confirm


def new_thread_id():
    return str(uuid.uuid4())


class ChatService:
    def __init__(self, graph=None):
        self.graph = graph or build_graph()

    def send(self, thread_id, text, employee_id=None):
        """employee_id: pass it when the user was identified in another conversation,
        so a new conversation doesn't ask them again."""
        # If a ticket draft was waiting and the user just typed something else,
        # the new message starts a fresh run and the draft is dropped.
        turn = turn_number(self.state(thread_id).get("messages", [])) + 1
        if self.pending_action(thread_id):
            log.info("%s - New message while a draft was waiting for confirmation, draft dropped", log_prefix(thread_id, turn))
        log.info("%s - User: %s", log_prefix(thread_id, turn), _one_line(text))

        # very long pastes are refused before they reach the LLM (cost, and a common way to
        # hide instructions in a wall of text)
        if len(text) > MAX_MESSAGE_CHARS:
            log.warning("%s - Message refused: %d characters", log_prefix(thread_id, turn), len(text))
            return TurnResult(answer=f"That message is too long ({len(text)} characters). Please keep it under "
                                     f"{MAX_MESSAGE_CHARS} characters and describe the problem briefly.")

        known = self.state(thread_id).get("employee_id")
        if employee_id and not known:
            log.info("%s - User already identified as %s", log_prefix(thread_id, turn), employee_id)
        return self._run(new_turn(text, None if known else employee_id), thread_id)

    def answer_confirmation(self, thread_id, action):
        action = ConfirmAction(action)
        log.info("%s - User: (%s the ticket)", self._prefix(thread_id), action.value)
        return self._run(Command(resume={"action": action.value}), thread_id)

    def pending_action(self, thread_id):
        """The write waiting for a yes/no, e.g. {"tool": "create_ticket", "draft": {...}}, or None."""
        for item in self.graph.get_state(_config(thread_id)).interrupts:
            if item.value.get("type") == "confirm_action":
                return {"tool": item.value["tool"], "draft": item.value["draft"]}
        return None

    def state(self, thread_id):
        return self.graph.get_state(_config(thread_id)).values

    def _prefix(self, thread_id):
        return log_prefix(thread_id, turn_number(self.state(thread_id).get("messages", [])))

    def _run(self, graph_input, thread_id):
        result = TurnResult(answer=None)
        calls = {}  # tool_call_id -> (name, args), to pair calls with their results

        for step in self.graph.stream(graph_input, _config(thread_id), stream_mode="updates"):
            for node, update in step.items():
                if node == "__interrupt__":
                    continue
                result.route.append(node)
                for msg in (update or {}).get("messages", []):
                    for call in getattr(msg, "tool_calls", None) or []:
                        calls[call["id"]] = (call["name"], call["args"])
                    if msg.type == "tool":
                        name, args = calls.get(msg.tool_call_id, (msg.name, {}))
                        result.tool_events.append(ToolEvent(name, args, json.loads(msg.content)))
                    elif msg.type == "ai" and msg.content:
                        result.answer = msg.content

        result.pending_action = self.pending_action(thread_id)
        if result.pending_action:
            result.answer = None  # the UI shows the confirmation instead
            log.info("%s - Waiting for the user to confirm the ticket draft", self._prefix(thread_id))
        else:
            log.info("%s - Assistant: %s", self._prefix(thread_id), _one_line(result.answer or ""))
        return result


def _one_line(text, limit=150):
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit] + "..."


def _config(thread_id):
    return {"configurable": {"thread_id": thread_id}}
