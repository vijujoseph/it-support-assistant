# Input models for the agent's tools. The descriptions here are read by the
# LLM (via bind_tools), so they're written as instructions for it.
# CreateTicketInput is also used by the dev API (POST /tickets).

from pydantic import BaseModel, Field, model_validator

from app.common.constants import Category, Priority
from app.schemas.fields import Email, EmployeeId, TicketId


class KnowledgeSearchInput(BaseModel):
    query: str = Field(min_length=3, description="The user's problem in a few words, e.g. 'reset VPN password'")


class TicketLookupInput(BaseModel):
    employee_id: EmployeeId | None = None
    ticket_id: TicketId | None = None
    keyword: str | None = Field(None, description="Word to look for in the ticket summary/description, e.g. 'laptop'")
    category: Category | None = None
    open_only: bool = Field(False, description="True to only return tickets that are still open or in progress")

    @model_validator(mode="after")
    def need_employee_or_ticket(self):
        if not (self.employee_id or self.ticket_id):
            raise ValueError("Give an employee_id or a ticket_id")
        return self


class CreateTicketInput(BaseModel):
    employee_id: EmployeeId
    category: Category
    summary: str = Field(min_length=10, max_length=120, description="One-line description of the problem")
    description: str = Field("", description="More detail from the user: error messages, what they already tried")
    priority: Priority = Priority.MEDIUM


class AddTicketNoteInput(BaseModel):
    ticket_id: TicketId
    note: str = Field(min_length=5, max_length=1000, description="The new details, in the user's own words")
    employee_id: EmployeeId | None = Field(None, description="Filled in automatically - leave empty")


class EmployeeLookupInput(BaseModel):
    # the user can identify with either one
    employee_id: EmployeeId | None = None
    email: Email | None = None

    @model_validator(mode="after")
    def need_id_or_email(self):
        if not (self.employee_id or self.email):
            raise ValueError("Give an employee_id or an email")
        return self


class SystemStatusInput(BaseModel):
    service: str | None = Field(None, description="Service name, e.g. VPN, Email, Wi-Fi. Leave empty for all services")
