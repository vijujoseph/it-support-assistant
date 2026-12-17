# Reusable field types, so the ID rules live in one place.

from typing import Annotated

from pydantic import BeforeValidator, Field

from app.common.constants import EMAIL_PATTERN, EMPLOYEE_ID_PATTERN, TICKET_ID_PATTERN


def _clean_id(value):
    # " emp1024 " -> "EMP1024" before the pattern check
    return value.strip().upper() if isinstance(value, str) else value


EmployeeId = Annotated[
    str,
    BeforeValidator(_clean_id),
    Field(pattern=EMPLOYEE_ID_PATTERN, description="Employee ID, e.g. EMP1024"),
]

TicketId = Annotated[
    str,
    BeforeValidator(_clean_id),
    Field(pattern=TICKET_ID_PATTERN, description="Ticket ID, e.g. INC-1031"),
]


def _clean_email(value):
    return value.strip().lower() if isinstance(value, str) else value


Email = Annotated[
    str,
    BeforeValidator(_clean_email),
    Field(pattern=EMAIL_PATTERN, description="Work email address, e.g. alex.morgan@example.com"),
]
