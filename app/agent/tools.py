# The agent's tools.
#
# Each tool = a Pydantic input model (in app/schemas/tools.py) + a function decorated with @tool.
# The LLM never sees the code, only the tool name, the docstring and the
# input schema - so those are written for the LLM to read.
#
# Every tool returns the same shape:
#   {"ok": True,  "data": ...}
#   {"ok": False, "error_code": "...", "error": "message", "data": ...}
# (helpers in app/agent/results.py, ticket rules in app/agent/guards.py)
#
# run_tool() is how the agent calls them: it also catches bad input and errors,
# so a failing tool never crashes the conversation.

import logging
from enum import Enum

from langchain_core.tools import tool
from pydantic import ValidationError

from app.agent.guards import check_ticket_draft, check_ticket_note
from app.agent.results import describe_validation_error, error_result, ok_result, ticket_view
from app.common.config import settings
from app.common.constants import ErrorCode, Priority, ToolName
from app.data_access import db
from app.data_access.db import DataAccessError
from app.data_access.kb_search import search_kb
from app.schemas.tools import (
    AddTicketNoteInput, CreateTicketInput, EmployeeLookupInput, KnowledgeSearchInput, SystemStatusInput,
    TicketLookupInput,
)

log = logging.getLogger(__name__)

STATUS_NOTE = ("The app already shows the user this full list with coloured status badges. Don't list the "
               "services again: in one or two sentences mention only the ones that aren't operational and "
               "how that affects the user, or say that everything is running normally.")


def _value(x):
    return x.value if isinstance(x, Enum) else x


# --- tools ---

@tool(ToolName.KNOWLEDGE_SEARCH.value, args_schema=KnowledgeSearchInput)
def knowledge_search(query):
    """Search the IT knowledge base for how-to and troubleshooting articles.
    Use for questions like 'how do I...' or when the user describes a problem they may fix themselves."""
    articles = search_kb(query, top_k=settings.kb_top_k, min_score=settings.kb_min_score)
    if not articles:
        return ok_result({
            "articles": [],
            "note": "No matching article in the knowledge base. Don't invent steps. If you know who the "
                    "user is, check their existing tickets for this problem, then offer to raise a ticket.",
        })
    return ok_result({"articles": [
        {"id": a["id"], "title": a["title"], "source": a["source"], "score": a["score"], "content": a["body"]}
        for a in articles
    ]})


@tool(ToolName.TICKET_LOOKUP.value, args_schema=TicketLookupInput)
def ticket_lookup(employee_id=None, ticket_id=None, keyword=None, category=None, open_only=False):
    """Look up existing support tickets, by employee and/or ticket ID.
    Use when the user asks about the status of an issue, or before creating a new ticket."""
    tickets = db.find_tickets(
        employee_id=employee_id, ticket_id=ticket_id, keyword=keyword,
        category=_value(category), open_only=open_only,
    )
    if ticket_id and not tickets:
        return error_result(ErrorCode.NOT_FOUND, f"No ticket {ticket_id} found")
    return ok_result({"count": len(tickets), "tickets": [ticket_view(t) for t in tickets]})


@tool(ToolName.CREATE_TICKET.value, args_schema=CreateTicketInput)
def create_ticket(employee_id, category, summary, description="", priority=Priority.MEDIUM):
    """Create a new IT support ticket for an employee.
    Only use after the user has asked for a ticket (or agreed to one) and the employee ID is known."""
    category = _value(category)

    problem = check_ticket_draft(employee_id, category)
    if problem:
        return problem

    ticket = db.insert_ticket(employee_id, category, summary, description, _value(priority))
    return ok_result(ticket_view(ticket))


@tool(ToolName.ADD_TICKET_NOTE.value, args_schema=AddTicketNoteInput)
def add_ticket_note(ticket_id, note, employee_id=None):
    """Add new details to one of the user's existing OPEN tickets (e.g. more symptoms, an error message).
    Use this instead of create_ticket when the user already has an open ticket for the same problem."""
    problem = check_ticket_note(ticket_id, employee_id)
    if problem:
        return problem
    return ok_result(ticket_view(db.add_ticket_note(ticket_id, note)))


@tool(ToolName.EMPLOYEE_LOOKUP.value, args_schema=EmployeeLookupInput)
def employee_lookup(employee_id=None, email=None):
    """Find an employee's profile (name, department, location, laptop) by employee ID or work email.
    Use to confirm who the user is before looking up or creating tickets."""
    if employee_id:
        employee = db.get_employee(employee_id)
    else:
        employee = db.get_employee_by_email(email)
    if employee is None:
        return error_result(ErrorCode.EMPLOYEE_NOT_FOUND, f"No employee found for {employee_id or email}")
    return ok_result(employee)


@tool(ToolName.SYSTEM_STATUS.value, args_schema=SystemStatusInput)
def system_status(service=None):
    """Check whether IT services and company portals (VPN, Email, Wi-Fi, HR Portal, Printing,
    Single Sign-On) are working, or have a known outage or maintenance.
    Use first when the user says a service, portal or app isn't working - before searching the
    knowledge base or creating a ticket. Leave service empty to see everything."""
    status = db.get_system_status(service)
    if service and not status["services"]:
        known = [s["service"] for s in db.get_system_status()["services"]]
        return error_result(ErrorCode.NOT_FOUND, f"No service called '{service}'. Known services: {', '.join(known)}")
    # the app draws this list for the user with coloured badges, so the reply shouldn't repeat it
    return ok_result({**status, "note": STATUS_NOTE})


TOOLS = [knowledge_search, ticket_lookup, create_ticket, add_ticket_note, employee_lookup, system_status]
TOOLS_BY_NAME = {t.name: t for t in TOOLS}


def run_tool(name, args):
    """Run a tool by name. Always returns the ok/error dict, never raises."""
    log.debug("Tool call: %s %s", name, args)
    selected = TOOLS_BY_NAME.get(name)
    if selected is None:
        return error_result(ErrorCode.UNKNOWN_TOOL, f"There is no tool called '{name}'")

    try:
        result = selected.invoke(args)
    except ValidationError as e:
        # the LLM passed something that doesn't fit the input model
        result = error_result(ErrorCode.INVALID_INPUT, describe_validation_error(e))
    except DataAccessError as e:
        result = error_result(ErrorCode.DATA_ERROR, str(e))
    except Exception:
        log.exception("Tool %s crashed", name)
        result = error_result(ErrorCode.TOOL_FAILED, "The tool failed unexpectedly. Please try again.")

    log.debug("Tool result: %s %s", name, result)
    return result
