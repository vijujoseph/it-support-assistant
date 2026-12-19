# The result shape every tool returns, plus small helpers to build it.
#   {"ok": True,  "data": ...}
#   {"ok": False, "error_code": "...", "error": "message", "data": ...}

from app.common.constants import SERVICE_OPERATIONAL, ErrorCode, ToolName

# fields of a ticket worth showing to the LLM / user
TICKET_FIELDS = ("ticket_id", "summary", "description", "category", "priority", "status",
                 "assigned_team", "created_at", "updated_at", "resolution_notes")


def ok_result(data):
    return {"ok": True, "data": data}


def error_result(code, message, data=None):
    return {"ok": False, "error_code": code.value, "error": message, "data": data}


def ticket_view(ticket):
    return {k: ticket[k] for k in TICKET_FIELDS}


def describe_validation_error(e):
    # "summary: String should have at least 10 characters; category: ..."
    return "; ".join(f"{'.'.join(map(str, err['loc'])) or 'input'}: {err['msg']}" for err in e.errors())


def cited_articles(answer, tool_calls):
    """KB articles the answer refers to by ID, taken from the knowledge_search results.

    tool_calls is a list of (tool name, result) pairs. Built from the tool data, not
    from the LLM's text, so the title and file shown are always the real ones.
    """
    found = {}
    for name, result in tool_calls:
        if name != ToolName.KNOWLEDGE_SEARCH.value or not result.get("ok"):
            continue
        for a in result["data"]["articles"]:
            if a["id"] in (answer or "") and a["id"] not in found:
                found[a["id"]] = a
    return list(found.values())


def summarize_result(tool_name, result):
    """One line for the log / UI, e.g. 'found KB-004, KB-001' or 'failed - DUPLICATE_TICKET: ...'."""
    data = result.get("data")
    if not result["ok"]:
        if result["error_code"] == ErrorCode.NEEDS_CONFIRMATION.value:
            return "draft ready, waiting for the user to confirm"
        return f"failed - {result['error_code']}: {result['error']}"

    if tool_name == ToolName.KNOWLEDGE_SEARCH.value:
        ids = [a["id"] for a in data["articles"]]
        return f"found {', '.join(ids)}" if ids else "no matching article"
    if tool_name == ToolName.TICKET_LOOKUP.value:
        tickets = [f"{t['ticket_id']} ({t['status']})" for t in data["tickets"]]
        return f"{len(tickets)} ticket(s): {', '.join(tickets)}" if tickets else "no tickets found"
    if tool_name == ToolName.CREATE_TICKET.value:
        return f"created {data['ticket_id']}"
    if tool_name == ToolName.ADD_TICKET_NOTE.value:
        return f"added a note to {data['ticket_id']}"
    if tool_name == ToolName.EMPLOYEE_LOOKUP.value:
        return f"found {data['employee_id']} {data['name']} ({data['status']})"
    if tool_name == ToolName.SYSTEM_STATUS.value:
        problems = [f"{s['service']} {s['status']}" for s in data["services"] if s["status"] != SERVICE_OPERATIONAL]
        if len(data["services"]) == 1 and not problems:
            return f"{data['services'][0]['service']} {SERVICE_OPERATIONAL}"
        return ", ".join(problems) if problems else "all services operational"
    return "ok"
