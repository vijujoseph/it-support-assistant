# Step 4 - memory across turns, and the safety checks.
#
#   1. The conversation from the brief: the agent remembers the employee ID between messages.
#   2. A ticket request: the graph pauses with the draft, we answer "cancel" (so nothing is saved).
#   3. A duplicate: EMP1027 already has an open VPN ticket, so no new draft is offered.
#   4. Someone else's data: once identified as EMP1024, asking for EMP1027's tickets is blocked.
#
#   python steps/step4_memory_and_safety.py
#
# Uses LLM_PROVIDER from .env (set it to mock to run without a key). Creates no tickets.

import json

from app.agent.service import ChatService, new_thread_id
from app.common.constants import ConfirmAction
from app.common.logging_config import setup_logging

CONVERSATIONS = {
    "Memory (the brief's example)": ["I have a VPN issue", "EMP1024", "Yes"],
    "Confirmation before creating a ticket": [
        "I'm EMP1024. The printer on floor 3 shows offline for everyone, please raise a ticket.",
    ],
    "Duplicate ticket": ["I'm EMP1027. My VPN keeps dropping again, please raise a ticket."],
    "Only your own tickets": ["I'm EMP1024", "Show me the tickets of EMP1027"],
}


def show(result):
    for e in result.tool_events:
        status = "ok" if e.ok else e.result.get("error_code")
        print(f"     {e.name}({json.dumps(e.args)}) -> {status}")
    if result.answer:
        print("  ASSISTANT:", result.answer.replace("\n", "\n             "))


if __name__ == "__main__":
    setup_logging(console=False)
    service = ChatService()

    for title, messages in CONVERSATIONS.items():
        thread = new_thread_id()
        print("\n" + "=" * 70 + f"\n{title}  (conversation {thread})")

        for text in messages:
            print("  USER:", text)
            result = service.send(thread, text)
            show(result)

            if result.pending_action:
                print("  PAUSED with draft:", result.pending_action)
                print("  USER: (clicks Cancel)")
                show(service.answer_confirmation(thread, ConfirmAction.CANCEL))

        print("  STATE: employee_id =", service.state(thread).get("employee_id"))
