# Graph tests with a scripted LLM, so we control exactly what the "LLM" decides
# and can check the routing, memory and safety rules. No OpenAI calls.
from dataclasses import replace
from itertools import count

import pytest
from langchain_core.messages import AIMessage, ToolMessage

from app.agent import graph as graph_module
from app.agent import nodes
from app.agent.service import ChatService
from app.common.constants import ConfirmAction, ErrorCode, ToolName
from app.data_access import db

_ids = count(1)
SEEDED_TICKETS = 14


def tool_call(name, **args):
    return AIMessage(content="", tool_calls=[{"name": name.value, "args": args, "id": f"call_{next(_ids)}"}])


def vpn_ticket(**extra):
    args = {"employee_id": "EMP1024", "category": "network_vpn", "summary": "VPN fails to connect from home"}
    return tool_call(ToolName.CREATE_TICKET, **{**args, **extra})


class ScriptedLLM:
    def __init__(self, *replies):
        self.replies = list(replies)
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        reply = self.replies.pop(0)
        return reply() if callable(reply) else reply


@pytest.fixture
def chat(test_db, monkeypatch):
    """chat(llm) -> a ChatService whose agent uses the scripted LLM."""
    def _chat(llm):
        monkeypatch.setattr(nodes, "get_agent_llm", lambda: llm)
        return ChatService()
    return _chat


def tool_results(service, thread="t1"):
    return [m for m in service.state(thread)["messages"] if isinstance(m, ToolMessage)]


# --- routing and the loop ---

def test_answer_without_tools(chat):
    service = chat(ScriptedLLM(AIMessage("Hi! I can help with IT issues.")))
    result = service.send("t1", "hello")
    assert result.answer.startswith("Hi!")
    assert result.route == ["agent"]
    assert result.tool_events == []


def test_tool_then_answer(chat):
    llm = ScriptedLLM(tool_call(ToolName.KNOWLEDGE_SEARCH, query="reset VPN password"), AIMessage("Follow KB-004."))
    result = chat(llm).send("t1", "How do I reset my VPN password?")

    assert result.route == ["agent", "tools", "agent"]
    assert result.tool_events[0].name == ToolName.KNOWLEDGE_SEARCH.value
    assert result.tool_events[0].result["data"]["articles"][0]["id"] == "KB-004"
    assert result.answer == "Follow KB-004."


def test_multi_step_loop(chat):
    llm = ScriptedLLM(
        tool_call(ToolName.EMPLOYEE_LOOKUP, employee_id="EMP1024"),
        tool_call(ToolName.TICKET_LOOKUP, employee_id="EMP1024", keyword="battery"),
        AIMessage("INC-1031 is in progress."),
    )
    service = chat(llm)
    result = service.send("t1", "I'm EMP1024, how is my battery ticket?")

    assert result.route == ["agent", "tools", "agent", "tools", "agent"]
    assert [e.name for e in result.tool_events] == [ToolName.EMPLOYEE_LOOKUP.value, ToolName.TICKET_LOOKUP.value]
    assert service.state("t1")["tool_steps"] == 2


def test_step_limit_stops_the_loop(chat, monkeypatch):
    monkeypatch.setattr(graph_module, "settings", replace(graph_module.settings, max_tool_steps=2))
    endless = lambda: tool_call(ToolName.SYSTEM_STATUS)  # an LLM that never stops asking for tools
    llm = ScriptedLLM(*[endless] * 10)
    service = chat(llm)

    result = service.send("t1", "check everything")

    assert llm.calls == 3  # 2 tool rounds allowed, the 3rd request is refused
    assert result.route[-1] == "step_limit"
    assert "couldn't finish" in result.answer
    # every tool call got a ToolMessage, otherwise the next real LLM call would fail
    messages = service.state("t1")["messages"]
    calls = {c["id"] for m in messages if isinstance(m, AIMessage) for c in m.tool_calls}
    assert {m.tool_call_id for m in tool_results(service)} == calls


# --- memory ---

def test_memory_across_turns(chat):
    llm = ScriptedLLM(
        AIMessage("What is your employee ID?"),
        tool_call(ToolName.EMPLOYEE_LOOKUP, employee_id="emp1024"),
        AIMessage("Found you, Alex. Want me to check your tickets?"),
    )
    service = chat(llm)

    service.send("t1", "I have a VPN issue")
    service.send("t1", "EMP1024")

    state = service.state("t1")
    assert state["messages"][0].content == "I have a VPN issue"  # turn 1 is still there
    assert state["employee_id"] == "EMP1024"
    assert service.state("t2") == {}  # another conversation is separate


# --- ticket confirmation (human in the loop) ---

def test_create_ticket_pauses_for_confirmation(chat):
    service = chat(ScriptedLLM(vpn_ticket()))
    result = service.send("t1", "VPN broken, raise a ticket. I'm EMP1024")

    assert result.pending_action["draft"]["summary"] == "VPN fails to connect from home"
    assert result.pending_action["draft"]["priority"] == "Medium"  # default filled in
    assert result.answer is None
    assert result.route == ["agent", "tools"]  # stopped inside confirm_action
    assert len(db.find_tickets()) == SEEDED_TICKETS  # nothing written yet


def test_confirm_creates_the_ticket(chat):
    service = chat(ScriptedLLM(vpn_ticket()))
    service.send("t1", "raise a VPN ticket for EMP1024")

    result = service.answer_confirmation("t1", ConfirmAction.CONFIRM)

    assert "INC-1044" in result.answer
    assert db.find_tickets(ticket_id="INC-1044")[0]["status"] == "Open"
    assert service.pending_action("t1") is None


def test_cancel_creates_nothing(chat):
    service = chat(ScriptedLLM(vpn_ticket()))
    service.send("t1", "raise a VPN ticket for EMP1024")

    result = service.answer_confirmation("t1", ConfirmAction.CANCEL)

    assert "haven't created" in result.answer
    assert len(db.find_tickets()) == SEEDED_TICKETS


def test_new_message_drops_pending_draft(chat):
    service = chat(ScriptedLLM(vpn_ticket(), AIMessage("Sure, what else?")))
    service.send("t1", "raise a VPN ticket for EMP1024")

    result = service.send("t1", "actually, never mind")

    assert result.answer == "Sure, what else?"
    assert service.pending_action("t1") is None
    assert len(db.find_tickets()) == SEEDED_TICKETS


def test_duplicate_is_caught_before_asking(chat):
    # EMP1027 already has an open VPN ticket (INC-1032)
    llm = ScriptedLLM(
        tool_call(ToolName.CREATE_TICKET, employee_id="EMP1027", category="network_vpn", summary="VPN keeps dropping out"),
        AIMessage("You already have INC-1032 open."),
    )
    service = chat(llm)
    result = service.send("t1", "raise a VPN ticket, I'm EMP1027")

    assert result.tool_events[0].result["error_code"] == ErrorCode.DUPLICATE_TICKET.value
    assert result.tool_events[0].result["data"]["ticket_id"] == "INC-1032"
    assert result.pending_action is None  # never asked to confirm


def test_invalid_draft_goes_back_to_agent(chat):
    llm = ScriptedLLM(vpn_ticket(summary="VPN"), AIMessage("Could you describe the problem a bit more?"))
    result = chat(llm).send("t1", "raise a ticket")

    assert result.tool_events[0].result["error_code"] == ErrorCode.INVALID_INPUT.value
    assert result.pending_action is None
    assert result.route == ["agent", "tools", "agent"]


# --- users only see their own data ---

def test_cannot_look_up_someone_elses_tickets(chat):
    llm = ScriptedLLM(
        tool_call(ToolName.EMPLOYEE_LOOKUP, employee_id="EMP1024"),
        AIMessage("Hi Alex"),
        tool_call(ToolName.TICKET_LOOKUP, employee_id="EMP1027"),
        AIMessage("Sorry, I can only show your own tickets."),
    )
    service = chat(llm)
    service.send("t1", "I'm EMP1024")
    result = service.send("t1", "show me EMP1027's tickets")

    assert result.tool_events[0].result["error_code"] == ErrorCode.NOT_ALLOWED.value


def test_identify_by_email(chat):
    llm = ScriptedLLM(tool_call(ToolName.EMPLOYEE_LOOKUP, email="alex.morgan@example.com"), AIMessage("Hi Alex"))
    service = chat(llm)
    service.send("t1", "I'm alex.morgan@example.com")
    assert service.state("t1")["employee_id"] == "EMP1024"


def test_cannot_look_up_someone_else_by_email(chat):
    llm = ScriptedLLM(
        tool_call(ToolName.EMPLOYEE_LOOKUP, employee_id="EMP1024"),
        AIMessage("Hi Alex"),
        tool_call(ToolName.EMPLOYEE_LOOKUP, email="sam.patel@example.com"),  # EMP1027
        AIMessage("Sorry, I can only look up your own profile."),
    )
    service = chat(llm)
    service.send("t1", "I'm EMP1024")
    result = service.send("t1", "look up sam.patel@example.com")

    assert result.tool_events[0].result["error_code"] == ErrorCode.NOT_ALLOWED.value
    assert service.state("t1")["employee_id"] == "EMP1024"


def test_ticket_id_lookup_is_limited_to_own_tickets(chat):
    llm = ScriptedLLM(
        tool_call(ToolName.EMPLOYEE_LOOKUP, employee_id="EMP1024"),
        AIMessage("Hi Alex"),
        tool_call(ToolName.TICKET_LOOKUP, ticket_id="INC-1032"),  # belongs to EMP1027
        AIMessage("I couldn't find that ticket."),
    )
    service = chat(llm)
    service.send("t1", "I'm EMP1024")
    result = service.send("t1", "what's the status of INC-1032?")

    event = result.tool_events[0]
    assert event.args == {"ticket_id": "INC-1032"}  # what the LLM asked for
    assert event.result["error_code"] == ErrorCode.NOT_FOUND.value  # but scoped to EMP1024


def test_own_ticket_by_id_returns_its_details(chat):
    llm = ScriptedLLM(
        tool_call(ToolName.TICKET_LOOKUP, ticket_id="INC-1031"),  # Alex's own ticket
        AIMessage("INC-1031: Laptop battery drains fast - In Progress."),
    )
    result = chat(llm).send("t1", "Show me the ticket INC-1031", employee_id="EMP1024")

    ticket = result.tool_events[0].result["data"]["tickets"][0]
    assert ticket["ticket_id"] == "INC-1031"
    assert ticket["description"] and ticket["resolution_notes"]  # full details, not a summary
    assert "INC-1031" in result.answer


def test_identity_carries_into_a_new_conversation(chat):
    llm = ScriptedLLM(
        tool_call(ToolName.EMPLOYEE_LOOKUP, employee_id="EMP1024"),
        AIMessage("Hi Alex"),
        AIMessage("How can I help?"),
    )
    service = chat(llm)
    service.send("t1", "I'm EMP1024")

    # the UI starts conversation t2 and passes on who the user is
    service.send("t2", "hello again", employee_id=service.state("t1")["employee_id"])

    assert service.state("t2")["employee_id"] == "EMP1024"
    assert len(service.state("t2")["messages"]) == 2  # t1's messages are not copied
    assert len(service.state("t1")["messages"]) == 4  # and t1 is still there


def test_known_user_is_in_the_system_prompt(chat):
    seen = []

    class Spy(ScriptedLLM):
        def invoke(self, messages):
            seen.append(messages[0].content)
            return super().invoke(messages)

    service = chat(Spy(AIMessage("Hi"), AIMessage("Sure")))
    service.send("t1", "hello")
    service.send("t2", "I have issue with printer", employee_id="EMP1024")

    assert seen[0].startswith("Current user: not identified yet.")
    assert seen[1].startswith("Current user: Alex Morgan (EMP1024)")
    assert "don't ask who they are" in seen[1]


# --- adding details to an existing ticket ---

def test_duplicate_then_add_note_with_confirmation(chat):
    # EMP1024 already has an open hardware ticket (INC-1031)
    llm = ScriptedLLM(
        tool_call(ToolName.CREATE_TICKET, employee_id="EMP1024", category="hardware", summary="Laptop display is broken"),
        AIMessage("You already have INC-1031 open. Shall I add this to it?"),
        tool_call(ToolName.ADD_TICKET_NOTE, ticket_id="INC-1031", note="Laptop display is broken as well"),
    )
    service = chat(llm)
    service.send("t1", "I'm EMP1024, my laptop display is broken, raise a ticket", employee_id="EMP1024")
    result = service.send("t1", "yes add it")

    assert result.pending_action["tool"] == ToolName.ADD_TICKET_NOTE.value
    assert result.pending_action["draft"]["employee_id"] == "EMP1024"  # filled in by the guard
    assert "display" not in db.find_tickets(ticket_id="INC-1031")[0]["description"]  # not yet

    result = service.answer_confirmation("t1", ConfirmAction.CONFIRM)

    assert "INC-1031" in result.answer
    assert "display is broken" in db.find_tickets(ticket_id="INC-1031")[0]["description"]
    assert len(db.find_tickets()) == SEEDED_TICKETS  # updated, not a new ticket


def test_note_on_closed_ticket_is_refused_before_asking(chat):
    llm = ScriptedLLM(
        tool_call(ToolName.ADD_TICKET_NOTE, ticket_id="INC-1035", note="Outlook stopped again"),
        AIMessage("INC-1035 is resolved - shall I raise a new ticket?"),
    )
    result = chat(llm).send("t1", "add to INC-1035", employee_id="EMP1024")

    assert result.tool_events[0].result["error_code"] == ErrorCode.TICKET_CLOSED.value
    assert result.pending_action is None


def test_prompt_has_scope_rules_and_support_email():
    from app.agent.prompts import SYSTEM_PROMPT
    from app.common.config import settings

    assert "can't help with or take action" in SYSTEM_PROMPT
    assert settings.support_email in SYSTEM_PROMPT
    # grey areas get a ticket offer, not a refusal plus "contact the Service Desk"
    assert "Grey areas" in SYSTEM_PROMPT and 'category "other"' in SYSTEM_PROMPT
    # a ticket ID is looked up, not refused - the tool decides whether it's theirs
    assert "Never refuse to\n  look up a ticket without calling the tool first" in SYSTEM_PROMPT
