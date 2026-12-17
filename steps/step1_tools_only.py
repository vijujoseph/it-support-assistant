# Step 1 - the tools on their own, no LLM yet.
#
# Shows (1) what the LLM will "see" for a tool and (2) what each tool returns,
# including the error cases. Uses the real sample data but never creates a
# ticket, so the demo data stays clean.
#
#   python steps/step1_tools_only.py

import json

from app.agent.tools import TOOLS, TOOLS_BY_NAME, run_tool
from app.common.constants import ToolName
from app.common.logging_config import setup_logging


def show(title, name, args):
    print(f"\n=== {title} ===")
    print(f"{name}({args})")
    print(json.dumps(run_tool(name, args), indent=2)[:1200])  # trim long KB articles


if __name__ == "__main__":
    setup_logging()

    print("Tools the agent will have:")
    for t in TOOLS:
        print(f"  - {t.name}: {t.description.splitlines()[0]}")

    print("\nWhat the LLM sees for create_ticket (sent by bind_tools in the next step):")
    schema = TOOLS_BY_NAME[ToolName.CREATE_TICKET.value].tool_call_schema.model_json_schema()
    print(json.dumps(schema, indent=2))

    show("Knowledge search", ToolName.KNOWLEDGE_SEARCH.value, {"query": "How do I reset my VPN password?"})
    show("Employee lookup", ToolName.EMPLOYEE_LOOKUP.value, {"employee_id": "emp1024"})
    show("My tickets about the laptop", ToolName.TICKET_LOOKUP.value, {"employee_id": "EMP1024", "keyword": "laptop"})
    show("Is email working?", ToolName.SYSTEM_STATUS.value, {"service": "email"})

    # the safety checks - none of these create anything
    show("Duplicate ticket is refused", ToolName.CREATE_TICKET.value,
         {"employee_id": "EMP1027", "category": "network_vpn", "summary": "VPN keeps dropping again"})
    show("Inactive employee is refused", ToolName.CREATE_TICKET.value,
         {"employee_id": "EMP1050", "category": "hardware", "summary": "Laptop screen is cracked"})
    show("Made-up category is rejected", ToolName.CREATE_TICKET.value,
         {"employee_id": "EMP1024", "category": "coffee_machine", "summary": "Coffee machine broken"})
    show("Bad employee ID format", ToolName.EMPLOYEE_LOOKUP.value, {"employee_id": "1024"})
