# Step 3 - the agent as a LangGraph graph: state, nodes, edges, conditional routing
# and the agent <-> tools loop.
#
# Each question runs as its own conversation and prints the route it took.
# Also writes the graph diagram to docs/agent_graph.mmd (paste it into mermaid.live).
#
#   python steps/step3_graph.py
#
# Uses LLM_PROVIDER from .env (set it to mock to run without a key). Creates no tickets.

import json

from app.agent.service import ChatService, new_thread_id
from app.common.config import PROJECT_ROOT
from app.common.logging_config import setup_logging

QUESTIONS = [
    "How do I reset my VPN password?",
    # needs two tools -> the loop goes round twice
    "I'm EMP1024. Is my laptop battery ticket still open, and is there an article that could help meanwhile?",
    "Hi, what can you do?",
    # create_ticket -> the graph pauses at confirm_action instead of writing
    "I'm EMP1024. Outlook keeps crashing when I open attachments, please raise a ticket.",
]


def run(service, question):
    print("\n" + "=" * 70)
    print("USER:", question)
    result = service.send(new_thread_id(), question)

    for e in result.tool_events:
        status = "ok" if e.ok else e.result.get("error_code")
        print(f"  {e.name}({json.dumps(e.args)}) -> {status}")
    print("ROUTE:", " -> ".join(result.route))

    if result.pending_action:
        print("PAUSED - waiting for the user to confirm this draft:", result.pending_action)
    else:
        print("ASSISTANT:", result.answer)


if __name__ == "__main__":
    setup_logging()
    service = ChatService()

    diagram = service.graph.get_graph().draw_mermaid()
    out = PROJECT_ROOT / "docs" / "agent_graph.mmd"
    out.parent.mkdir(exist_ok=True)
    out.write_text(diagram, encoding="utf-8")
    print(f"Graph diagram written to {out}")

    for q in QUESTIONS:
        run(service, q)
