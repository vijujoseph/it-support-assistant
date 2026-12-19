# Fixed values used across the project. If you add a category/priority/status
# here, add it to the CHECK lists in data/schema.sql too
# (tests/test_constants.py will fail if they get out of sync).

from enum import Enum


class Category(str, Enum):
    NETWORK_VPN = "network_vpn"
    HARDWARE = "hardware"
    SOFTWARE = "software"
    EMAIL = "email"
    ACCOUNT_ACCESS = "account_access"
    PRINTER = "printer"
    OTHER = "other"


class Priority(str, Enum):
    LOW = "Low"
    MEDIUM = "Medium"
    HIGH = "High"
    CRITICAL = "Critical"


class Status(str, Enum):
    OPEN = "Open"
    IN_PROGRESS = "In Progress"
    RESOLVED = "Resolved"
    CLOSED = "Closed"


class ServiceStatus(str, Enum):
    # status of a service in data/system_status.json
    OPERATIONAL = "operational"
    DEGRADED = "degraded"
    MAINTENANCE = "maintenance"
    OUTAGE = "outage"


SERVICE_OPERATIONAL = ServiceStatus.OPERATIONAL.value

# colour of each status in the UI (Streamlit colour names); unknown statuses show grey
SERVICE_STATUS_COLORS = {
    ServiceStatus.OPERATIONAL.value: "green",
    ServiceStatus.DEGRADED.value: "orange",
    ServiceStatus.MAINTENANCE.value: "blue",
    ServiceStatus.OUTAGE.value: "red",
}


class EmployeeStatus(str, Enum):
    ACTIVE = "active"
    INACTIVE = "inactive"


# a ticket counts as "still open" (e.g. for the duplicate check) in these states
OPEN_STATUSES = (Status.OPEN.value, Status.IN_PROGRESS.value)

class LLMProvider(str, Enum):
    OPENAI = "openai"
    OLLAMA = "ollama"
    MOCK = "mock"


EMPLOYEE_ID_PATTERN = r"^EMP\d{4}$"   # EMP1024
TICKET_ID_PATTERN = r"^INC-\d+$"      # INC-1044
KB_ID_PATTERN = r"^KB-\d{3}$"          # KB-004
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[a-z]{2,}$"   # alex.morgan@example.com

MAX_MESSAGE_CHARS = 2000   # longer user messages are refused before they reach the LLM


class ToolName(str, Enum):
    KNOWLEDGE_SEARCH = "knowledge_search"
    TICKET_LOOKUP = "ticket_lookup"
    CREATE_TICKET = "create_ticket"
    EMPLOYEE_LOOKUP = "employee_lookup"
    SYSTEM_STATUS = "system_status"
    ADD_TICKET_NOTE = "add_ticket_note"


# readable names for logs and the UI
TOOL_LABELS = {
    ToolName.KNOWLEDGE_SEARCH.value: "Knowledge Search",
    ToolName.TICKET_LOOKUP.value: "Ticket Lookup",
    ToolName.CREATE_TICKET.value: "Ticket Creation",
    ToolName.EMPLOYEE_LOOKUP.value: "Employee Lookup",
    ToolName.SYSTEM_STATUS.value: "System Status",
    ToolName.ADD_TICKET_NOTE.value: "Ticket Update",
}

# tools that change data - the graph never runs these without the user confirming
WRITE_TOOLS = frozenset({ToolName.CREATE_TICKET.value, ToolName.ADD_TICKET_NOTE.value})


class GraphNode(str, Enum):
    AGENT = "agent"
    TOOLS = "tools"
    CONFIRM_ACTION = "confirm_action"
    STEP_LIMIT = "step_limit"


class ErrorCode(str, Enum):
    INVALID_INPUT = "INVALID_INPUT"
    NEEDS_CONFIRMATION = "NEEDS_CONFIRMATION"
    NOT_FOUND = "NOT_FOUND"
    EMPLOYEE_NOT_FOUND = "EMPLOYEE_NOT_FOUND"
    EMPLOYEE_INACTIVE = "EMPLOYEE_INACTIVE"
    DUPLICATE_TICKET = "DUPLICATE_TICKET"
    DATA_ERROR = "DATA_ERROR"
    UNKNOWN_TOOL = "UNKNOWN_TOOL"
    TOOL_FAILED = "TOOL_FAILED"
    NOT_ALLOWED = "NOT_ALLOWED"
    TICKET_CLOSED = "TICKET_CLOSED"


class ConfirmAction(str, Enum):
    # what the user can answer when the graph pauses on a create/update draft
    CONFIRM = "confirm"
    CANCEL = "cancel"


DEFAULT_TEAM = "Service Desk"
TEAM_BY_CATEGORY = {
    Category.NETWORK_VPN.value: "Network Support",
    Category.HARDWARE.value: "Hardware Support",
}  # anything not listed goes to DEFAULT_TEAM
