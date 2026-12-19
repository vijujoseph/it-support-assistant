# The graph's nodes. Each one takes the current state and returns only the
# parts of the state it wants to change.

import json
import logging
from functools import lru_cache

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.types import interrupt
from pydantic import ValidationError

from app.agent.answer_check import find_problems, safe_answer
from app.agent.guards import check_ticket_draft, check_ticket_note, scope_to_user
from app.agent.llm import get_llm
from app.agent.prompts import SYSTEM_PROMPT, current_user_section
from app.agent.results import describe_validation_error, error_result, summarize_result
from app.agent.state import log_prefix, turn_number
from app.agent.tools import TOOLS, run_tool
from app.common.config import settings
from app.common.constants import TOOL_LABELS, WRITE_TOOLS, ConfirmAction, ErrorCode, ToolName
from app.data_access import db
from app.schemas.tools import AddTicketNoteInput, CreateTicketInput

log = logging.getLogger(__name__)


@lru_cache
def get_agent_llm():
    return get_llm().bind_tools(TOOLS)


def _prefix(state, config):
    # "[f8899538] Turn 2" - conversation id + which user message this belongs to
    return log_prefix(config["configurable"]["thread_id"], turn_number(state["messages"]))


def _steps_so_far(messages):
    # tool calls already made for the current user message, so step numbers keep counting up
    count = 0
    for m in reversed(messages):
        if isinstance(m, HumanMessage):
            break
        count += isinstance(m, ToolMessage)
    return count


def _args_text(args):
    return ", ".join(f"{k}={v!r}" for k, v in args.items())


def _tool_message(call, result):
    return ToolMessage(content=json.dumps(result, default=str), tool_call_id=call["id"], name=call["name"])


def agent_node(state, config: RunnableConfig):
    """Ask the LLM what to do next: answer, or call one or more tools."""
    employee_id = state.get("employee_id")
    employee = db.get_employee(employee_id) if employee_id else None
    system = f"{current_user_section(employee)}\n\n{SYSTEM_PROMPT}"

    reply = get_agent_llm().invoke([SystemMessage(system), *state["messages"]])
    if reply.tool_calls:
        return {"messages": [reply]}

    # a final answer: make sure it's built on what the tools returned
    known = "\n".join([system, *(_text(m) for m in state["messages"])])
    problems = find_problems(_text(reply), known, SYSTEM_PROMPT)
    if problems:
        log.warning("%s - Answer blocked (%s): %s", _prefix(state, config), "; ".join(problems), _text(reply)[:200])
        reply = AIMessage(safe_answer())
    return {"messages": [reply]}


def _text(message):
    # content is usually a string, but some models return a list of parts
    content = message.content
    if isinstance(content, list):
        return " ".join(p.get("text", "") if isinstance(p, dict) else str(p) for p in content)
    return content or ""


def tools_node(state, config: RunnableConfig):
    """Run the tools the agent asked for. Write tools are NOT run - they become a pending action."""
    last = state["messages"][-1]
    user_id = state.get("employee_id")
    updates = {"tool_steps": state.get("tool_steps", 0) + 1}
    new_messages = []
    step = _steps_so_far(state["messages"])

    for call in last.tool_calls:
        step += 1
        args, blocked = scope_to_user(call["name"], call["args"], user_id)

        if blocked:
            result = blocked
        elif call["name"] in WRITE_TOOLS:
            result, pending = _prepare_write(call["name"], args)
            if pending:
                updates["pending_action"] = pending
        else:
            result = run_tool(call["name"], args)
            if result["ok"] and call["name"] == ToolName.EMPLOYEE_LOOKUP.value:
                updates["employee_id"] = result["data"]["employee_id"]

        label = TOOL_LABELS.get(call["name"], call["name"])
        problem = not result["ok"] and result["error_code"] != ErrorCode.NEEDS_CONFIRMATION.value
        log.log(logging.WARNING if problem else logging.INFO, "%s - Step %d: %s (%s) -> %s",
                _prefix(state, config), step, label, _args_text(call["args"]), summarize_result(call["name"], result))
        new_messages.append(_tool_message(call, result))

    updates["messages"] = new_messages
    return updates


# for each write tool: the input model, and the business rules to check before asking the user
WRITE_CHECKS = {
    ToolName.CREATE_TICKET.value: (
        CreateTicketInput, lambda d: check_ticket_draft(d["employee_id"], d["category"])),
    ToolName.ADD_TICKET_NOTE.value: (
        AddTicketNoteInput, lambda d: check_ticket_note(d["ticket_id"], d["employee_id"])),
}


def _prepare_write(tool_name, args):
    # check everything now, so we never ask the user to confirm something
    # that would fail anyway (bad input, unknown employee, duplicate, closed ticket)
    model, check = WRITE_CHECKS[tool_name]
    try:
        draft = model.model_validate(args).model_dump(mode="json")
    except ValidationError as e:
        return error_result(ErrorCode.INVALID_INPUT, describe_validation_error(e)), None

    problem = check(draft)
    if problem:
        return problem, None

    result = error_result(ErrorCode.NEEDS_CONFIRMATION, "Not done yet - waiting for the user to confirm", draft)
    return result, {"tool": tool_name, "args": draft}


def confirm_action_node(state, config: RunnableConfig):
    """Pause the graph and ask the user to confirm a write (new ticket / note on a ticket).

    interrupt() stops here and hands the draft to the UI. When the UI resumes the
    graph with the user's answer, this function runs again from the top and
    interrupt() returns that answer.
    """
    pending = state["pending_action"]
    tool_name, draft = pending["tool"], pending["args"]
    answer = interrupt({"type": "confirm_action", "tool": tool_name, "draft": draft})
    action = answer.get("action") if isinstance(answer, dict) else answer
    label = TOOL_LABELS[tool_name]

    if action != ConfirmAction.CONFIRM.value:
        log.info("%s - User cancelled: %s, nothing changed", _prefix(state, config), label)
        return {"messages": [AIMessage(_cancelled_text(tool_name, draft))], "pending_action": None}

    result = run_tool(tool_name, draft)
    log.info("%s - User confirmed: %s -> %s", _prefix(state, config), label, summarize_result(tool_name, result))
    if result["ok"]:
        text = _done_text(tool_name, result["data"])
    else:
        text = f"Sorry, that didn't work: {result['error']}. If you need help, contact {settings.support_email}."
    return {"messages": [AIMessage(text)], "pending_action": None}


# written from the tool result, not by the LLM - so ticket details can't be made up
def _done_text(tool_name, t):
    if tool_name == ToolName.ADD_TICKET_NOTE.value:
        return f"Done - I've added your details to **{t['ticket_id']}** ({t['status']}, {t['assigned_team']})."
    return (
        f"Done - ticket **{t['ticket_id']}** has been created.\n"
        f"- Summary: {t['summary']}\n"
        f"- Status: {t['status']}\n"
        f"- Priority: {t['priority']}\n"
        f"- Assigned to: {t['assigned_team']}"
    )


def _cancelled_text(tool_name, draft):
    if tool_name == ToolName.ADD_TICKET_NOTE.value:
        return f"OK, I haven't changed {draft['ticket_id']}."
    return "OK, I haven't created the ticket. Tell me if you'd like to change anything and try again."


def step_limit_node(state, config: RunnableConfig):
    """Stop a runaway loop. Every open tool call still needs an answer, or the next LLM call fails."""
    last = state["messages"][-1]
    skipped = error_result(ErrorCode.TOOL_FAILED, "Skipped - step limit reached")
    messages = [_tool_message(call, skipped) for call in last.tool_calls]
    messages.append(AIMessage(
        f"Sorry, I couldn't finish that within {settings.max_tool_steps} steps. "
        f"Could you rephrase your request, or contact the Service Desk at {settings.support_email}?"
    ))
    log.warning("%s - Step limit (%d rounds) reached, stopped", _prefix(state, config), settings.max_tool_steps)
    return {"messages": messages}
