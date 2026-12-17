# Safety rules checked in code, so they hold no matter what the LLM does.

from app.agent.results import error_result, ticket_view
from app.common.constants import OPEN_STATUSES, EmployeeStatus, ErrorCode, ToolName
from app.data_access import db

# tools that work on one employee's data
EMPLOYEE_SCOPED_TOOLS = {
    ToolName.EMPLOYEE_LOOKUP.value,
    ToolName.TICKET_LOOKUP.value,
    ToolName.CREATE_TICKET.value,
    ToolName.ADD_TICKET_NOTE.value,
}


def check_ticket_draft(employee_id, category):
    """Business rules for a new ticket. Returns an error result, or None if it's fine."""
    employee = db.get_employee(employee_id)
    if employee is None:
        return error_result(ErrorCode.EMPLOYEE_NOT_FOUND, f"No employee with ID {employee_id}")
    if employee["status"] != EmployeeStatus.ACTIVE.value:
        return error_result(ErrorCode.EMPLOYEE_INACTIVE, f"{employee_id} is not an active employee")

    existing = db.find_open_ticket(employee_id, category)
    if existing:
        return error_result(
            ErrorCode.DUPLICATE_TICKET,
            f"{employee_id} already has an open {category} ticket ({existing['ticket_id']})",
            ticket_view(existing),
        )
    return None


def check_ticket_note(ticket_id, employee_id):
    """Rules for adding a note: we know the user, it's their ticket, and it's still open."""
    if not employee_id:
        return error_result(ErrorCode.NOT_ALLOWED, "Ask the user for their employee ID or email first")

    found = db.find_tickets(employee_id=employee_id, ticket_id=ticket_id)
    if not found:
        # same answer whether it doesn't exist or belongs to someone else
        return error_result(ErrorCode.NOT_FOUND, f"{employee_id} has no ticket {ticket_id}")
    if found[0]["status"] not in OPEN_STATUSES:
        return error_result(
            ErrorCode.TICKET_CLOSED,
            f"{ticket_id} is {found[0]['status']} - it can't be updated, raise a new ticket instead",
            ticket_view(found[0]),
        )
    return None


def scope_to_user(tool_name, args, user_employee_id):
    """Once we know who the user is, they can only see/create tickets for themselves.

    Returns (args, error). args may get the user's employee_id filled in, e.g. a
    lookup by ticket ID only finds the ticket if it belongs to this user.
    """
    if tool_name not in EMPLOYEE_SCOPED_TOOLS or not user_employee_id:
        return args, None

    asked_for = (args.get("employee_id") or "").strip().upper()
    if not asked_for and args.get("email"):
        # employee_lookup by email: find whose email it is
        employee = db.get_employee_by_email(args["email"])
        asked_for = employee["employee_id"] if employee else ""

    if asked_for and asked_for != user_employee_id:
        return args, error_result(
            ErrorCode.NOT_ALLOWED,
            f"The user is identified as {user_employee_id} and can only access their own tickets",
        )
    return {**args, "employee_id": user_employee_id}, None
