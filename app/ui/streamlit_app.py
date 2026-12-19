# The chat UI.
#
#   streamlit run app/ui/streamlit_app.py
#
# Streamlit re-runs this whole script on every click, so anything that must
# survive lives in st.session_state (per browser tab, gone on refresh) or
# st.cache_resource (shared, created once - the agent and its memory).
#
#   New conversation -> keeps who you are and the list of earlier conversations
#   Sign out         -> forgets everything (same as refreshing the page)

import json
from datetime import datetime

import streamlit as st

from app.agent.llm import describe_llm
from app.agent.results import cited_articles, summarize_result
from app.agent.service import ChatService, new_thread_id
from app.common.config import ConfigError, settings
from app.common.constants import SERVICE_STATUS_COLORS, TOOL_LABELS, ConfirmAction, ToolName
from app.common.logging_config import setup_logging
from app.data_access import db, seed

EXAMPLES = [
    "I have a VPN issue",
    "How do I reset my VPN password?",
    "Is email down at the moment?",
    "What's the status of my laptop battery ticket?",
    "My printer is offline, please raise a ticket",
]
TITLE_LENGTH = 40

st.set_page_config(page_title="IT Support Assistant", page_icon="🛠️", layout="centered")
setup_logging()


@st.cache_resource
def get_service():
    return ChatService()


# --- session: conversations + who the user is ---

def new_conversation():
    thread_id = new_thread_id()
    st.session_state.conversations[thread_id] = {
        "title": "New conversation",
        "started": datetime.now().strftime("%H:%M"),
        "history": [],  # [{"role", "content", "tools"}] - what we draw on screen
    }
    st.session_state.thread_id = thread_id


def reset_session():
    st.session_state.conversations = {}
    st.session_state.employee = None  # {"employee_id", "name"} once identified
    new_conversation()


def current():
    return st.session_state.conversations[st.session_state.thread_id]


if "conversations" not in st.session_state:
    reset_session()


# --- drawing ---

def show_tools(events):
    if not events or not st.session_state.get("show_tools", True):
        return
    with st.expander(f"Tools used ({len(events)}) - data retrieved, not written by the AI"):
        for i, e in enumerate(events, 1):
            icon = "✅" if e["ok"] else "⚠️"
            st.markdown(f"**{i}. {TOOL_LABELS.get(e['name'], e['name'])}** {icon} {summarize_result(e['name'], e['result'])}")
            st.caption("Input")
            st.code(json.dumps(e["args"], indent=2), language="json")
            st.caption("Result")
            st.json(e["result"], expanded=False)


def show_sources(msg):
    articles = cited_articles(msg["content"], [(e["name"], e["result"]) for e in msg.get("tools") or []])
    if not articles:
        return
    st.caption("📄 Sources")
    for a in articles:
        with st.expander(f"{a['id']} · {a['title']}"):
            st.caption(f"File: `{a['source']}`")
            st.markdown(a["content"])


def show_service_status(events):
    # drawn from the System Status tool result, so the colours always match the real data
    checks = [e for e in events or [] if e["name"] == ToolName.SYSTEM_STATUS.value and e["ok"]]
    if not checks:
        return
    data = checks[-1]["result"]["data"]
    with st.container(border=True):
        st.caption(f"Service status - updated {data['last_updated']}")
        for s in data["services"]:
            color = SERVICE_STATUS_COLORS.get(s["status"], "gray")
            line = f":{color}-badge[{s['status'].title()}] **{s['service']}** - {s['message']}"
            if s.get("incident_id"):
                line += f" ({s['incident_id']}"
                line += f", fix expected {s['eta']})" if s.get("eta") else ")"
            st.markdown(line)


def draw_message(msg):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        show_sources(msg)
        show_service_status(msg.get("tools"))
        show_tools(msg.get("tools"))


def remember(result):
    events = [{"name": e.name, "args": e.args, "result": e.result, "ok": e.ok} for e in result.tool_events]
    history = current()["history"]
    if result.answer:
        history.append({"role": "assistant", "content": result.answer, "tools": events})
    elif events:
        # paused for confirmation - keep the tool trace with a short note
        history.append({"role": "assistant", "content": "Please check the details below and confirm.", "tools": events})

    # the agent may have just identified the user - remember it for the next conversations
    employee_id = service.state(st.session_state.thread_id).get("employee_id")
    if employee_id and not st.session_state.employee:
        profile = db.get_employee(employee_id) or {}
        st.session_state.employee = {"employee_id": employee_id, "name": profile.get("name", "")}


def run_safely(fn, *args, **kwargs):
    try:
        with st.spinner("Thinking..."):
            remember(fn(st.session_state.thread_id, *args, **kwargs))
    except Exception as e:
        # bad key, no internet, Ollama not running... keep the app usable
        current()["history"].append({
            "role": "assistant",
            "content": f"⚠️ Sorry, something went wrong ({type(e).__name__}: {e}). Please try again, or contact {settings.support_email}.",
        })


def handle_user_message(text):
    conversation = current()
    if not conversation["history"]:
        conversation["title"] = text if len(text) <= TITLE_LENGTH else text[:TITLE_LENGTH] + "..."
    conversation["history"].append({"role": "user", "content": text})

    known = st.session_state.employee
    run_safely(service.send, text, employee_id=known["employee_id"] if known else None)


def confirmation_card(pending):
    draft = pending["draft"]
    is_note = pending["tool"] == ToolName.ADD_TICKET_NOTE.value

    with st.container(border=True):
        if is_note:
            st.markdown(f"#### Add details to {draft['ticket_id']}")
            rows = [("Ticket", draft["ticket_id"]), ("New details", draft["note"])]
            confirm_label, user_says = "Add to ticket", "✅ Add it to the ticket"
        else:
            st.markdown("#### Confirm new ticket")
            rows = [("Employee", draft["employee_id"]), ("Category", draft["category"]),
                    ("Summary", draft["summary"]), ("Description", draft["description"] or "(none)"),
                    ("Priority", draft["priority"])]
            confirm_label, user_says = "Create ticket", "✅ Create the ticket"

        st.markdown("| | |\n|---|---|\n" + "\n".join(f"| {k} | {v} |" for k, v in rows))
        st.caption("Nothing is saved until you confirm.")
        yes, no = st.columns(2)
        if yes.button(confirm_label, type="primary", use_container_width=True):
            current()["history"].append({"role": "user", "content": user_says})
            run_safely(service.answer_confirmation, ConfirmAction.CONFIRM)
            st.rerun()
        if no.button("Cancel", use_container_width=True):
            current()["history"].append({"role": "user", "content": "❌ Cancel"})
            run_safely(service.answer_confirmation, ConfirmAction.CANCEL)
            st.rerun()


# --- page ---

try:
    service = get_service()
    model_label = describe_llm()
except ConfigError as e:
    st.error(f"Configuration problem: {e}")
    st.info("Fix your .env file (see .env.example), or set LLM_PROVIDER=mock to try the app without a model.")
    st.stop()

# a create/update waiting for confirmation in this conversation (read from the agent, so it survives switching)
pending = service.pending_action(st.session_state.thread_id)

with st.sidebar:
    st.header("🛠️ IT Support")
    st.caption(f"Model: **{model_label}**")

    # --- who you are: one compact row, Sign out on the right ---
    employee = st.session_state.employee
    if employee:
        who, out = st.columns([3, 1], vertical_alignment="center")
        who.markdown(f"👤 **{employee['name']}** ({employee['employee_id']})")
        # signing out also clears the conversations, so the next person starts clean
        if out.button("Sign out", type="tertiary", help="Forget who you are and clear all conversations"):
            reset_session()
            st.rerun()
    else:
        st.caption("👤 Not signed in yet - the assistant will ask for your employee ID or email.")

    # --- conversations ---
    st.markdown("**Conversations**")
    if st.button("➕ New conversation", type="primary", use_container_width=True):
        new_conversation()
        st.rerun()

    for thread_id, conv in reversed(st.session_state.conversations.items()):
        is_current = thread_id == st.session_state.thread_id
        label = f"{'▶ ' if is_current else ''}{conv['started']} · {thread_id}"
        # hover shows how it began
        if st.button(label, key=f"conv-{thread_id}", help=conv["title"],
                     use_container_width=True, disabled=is_current):
            st.session_state.thread_id = thread_id
            st.rerun()

    st.divider()
    st.toggle("Show tool activity", value=True, key="show_tools")
    st.markdown("**Try asking**")
    for example in EXAMPLES:
        if st.button(example, use_container_width=True, disabled=bool(pending)):
            st.session_state.queued = example

    st.divider()
    if not settings.db_path.exists():
        st.warning("No database yet.")
    if st.button("Reset sample data", use_container_width=True):
        try:
            seed.run_all()
            st.success("Sample data reloaded.")
        except SystemExit:
            st.error("Seeding failed - see logs/app.log")

st.title("IT Support Assistant")
st.info(
    "**For the demo** you can ask an IT question, check a ticket or raise a new one.  \n"
    "Sign in with employee ID **`EMP1024`** or **`alex.morgan@example.com`** (Alex Morgan, Finance).",
    icon="💡",
)

for msg in current()["history"]:
    draw_message(msg)

text = st.chat_input(
    "Confirm or cancel above first" if pending else "Describe your IT issue...",
    disabled=bool(pending),
)
text = text or st.session_state.pop("queued", None)

if text:
    handle_user_message(text)
    st.rerun()

if pending:
    confirmation_card(pending)
