# A rule-based stand-in for the LLM (LLM_PROVIDER=mock).
#
# Lets the app run with no API key and no Ollama - e.g. for a quick check or
# if someone has neither. It picks tools with simple keyword rules and
# writes answers from the tool results with fixed templates. It is NOT the
# real agent: the reasoning comes from OpenAI / Ollama.

import json
import re
import uuid

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage

from app.common.config import settings
from app.common.constants import SERVICE_OPERATIONAL, Category, ErrorCode, ToolName

EMP_RE = re.compile(r"\bEMP\d{4}\b", re.IGNORECASE)
TICKET_RE = re.compile(r"\bINC-\d+\b", re.IGNORECASE)
EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")

ASK_FOR_TICKETS = "Would you like me to check your existing tickets?"
ASK_TO_ADD_NOTE = "Would you like me to add these details to it?"
ASK_TO_RAISE = "Would you like me to raise a ticket for the Service Desk to look at?"

TICKET_WORDS = ("raise a ticket", "create a ticket", "open a ticket", "log a ticket", "raise ticket",
                "create ticket", "raise one", "create one", "new ticket")
STATUS_WORDS = ("status", "my ticket", "my tickets", "update on", "still open")
OUTAGE_WORDS = ("down", "outage", "is it working", "working for everyone", "any issues with")
PROBLEM_WORDS = ("issue", "problem", "not working", "broken", "won't", "cannot", "can't", "doesn't", "keeps",
                 "unable", "offline", "error")
YES_WORDS = ("yes", "y", "yes please", "sure", "ok", "okay", "please do", "go ahead")
GREETINGS = ("hi", "hello", "hey", "good morning", "good afternoon")

SERVICES = {"vpn": "VPN", "email": "Email", "outlook": "Email", "wifi": "Wi-Fi", "wi-fi": "Wi-Fi",
            "hr portal": "HR Portal", "portal": "HR Portal", "print": "Printing", "sso": "Single Sign-On", "sign-on": "Single Sign-On"}

CATEGORY_WORDS = [
    (Category.NETWORK_VPN, ("vpn", "wifi", "wi-fi", "network", "internet")),
    (Category.EMAIL, ("outlook", "email", "mailbox", "e-mail")),
    (Category.ACCOUNT_ACCESS, ("password", "mfa", "login", "log in", "sign in", "locked", "access")),
    (Category.PRINTER, ("printer", "printing", "print")),
    (Category.HARDWARE, ("laptop", "battery", "screen", "keyboard", "monitor", "mouse", "dock")),
    (Category.SOFTWARE, ("install", "software", "licence", "license", "app", "crash")),
]


class MockLLM:
    def bind_tools(self, tools):
        return self

    def invoke(self, messages):
        last = messages[-1]
        if isinstance(last, ToolMessage):
            user_text = next(m.content for m in reversed(messages) if isinstance(m, HumanMessage))
            return AIMessage(_summarise(_trailing_tool_messages(messages), user_text))
        return self._decide(messages)

    # --- choosing what to do with a user message ---

    def _decide(self, messages):
        text = messages[-1].content.strip()
        low = text.lower()
        known = _known_employee(messages)
        typed_emp = (EMP_RE.search(text) or [None])[0]
        emp = (typed_emp or known or "").upper() or None
        previous_ai = next((m.content for m in reversed(messages[:-1]) if isinstance(m, AIMessage)), "")

        # follow-up to a duplicate: "yes" -> add the problem they described to the open ticket
        if ASK_TO_ADD_NOTE in previous_ai and (low.rstrip(".!") in YES_WORDS or "add" in low):
            user_texts = [m.content for m in messages if isinstance(m, HumanMessage)]
            note = text if len(text) > 20 else user_texts[-2] if len(user_texts) > 1 else text
            return _call(ToolName.ADD_TICKET_NOTE, ticket_id=TICKET_RE.search(previous_ai)[0], note=note)

        if TICKET_RE.search(text):
            return _call(ToolName.TICKET_LOOKUP, ticket_id=TICKET_RE.search(text)[0].upper())

        # "yes" to the grey-area offer counts as asking for a ticket
        wants_ticket = any(w in low for w in TICKET_WORDS) or (
            ASK_TO_RAISE in previous_ai and low.rstrip(".!") in YES_WORDS)
        if wants_ticket:
            if not emp:
                return AIMessage("I can raise a ticket for you. What is your employee ID (e.g. EMP1024) or work email?")
            return _call(ToolName.CREATE_TICKET, **_ticket_draft(messages, emp))

        if low.rstrip(".!") in YES_WORDS and ASK_FOR_TICKETS in previous_ai and emp:
            return _call(ToolName.TICKET_LOOKUP, employee_id=emp)

        # "status of all services" / "are any systems down?"
        if "status" in low and ("all" in low or "services" in low or "systems" in low):
            return _call(ToolName.SYSTEM_STATUS)

        if any(w in low for w in STATUS_WORDS):
            if not emp:
                return AIMessage("Sure - what is your employee ID (e.g. EMP1024) or work email?")
            keyword = next((w for _, words in CATEGORY_WORDS for w in words if w in low), None)
            return _call(ToolName.TICKET_LOOKUP, employee_id=emp, **({"keyword": keyword} if keyword else {}))

        if typed_emp and typed_emp.upper() != (known or "").upper():
            return _call(ToolName.EMPLOYEE_LOOKUP, employee_id=typed_emp.upper())
        email = EMAIL_RE.search(text)
        if email and not known:
            return _call(ToolName.EMPLOYEE_LOOKUP, email=email[0].lower())

        # a service problem: check for an outage first (step 1 of the troubleshooting order)
        service = next((name for word, name in SERVICES.items() if word in low), None)
        # (an unknown user reporting a problem is asked who they are first)
        reported = any(w in low for w in PROBLEM_WORDS) and emp and not low.startswith("how")
        if service and (any(w in low for w in OUTAGE_WORDS) or reported):
            return _call(ToolName.SYSTEM_STATUS, service=service)

        if low.rstrip("!.") in GREETINGS or "what can you" in low:
            return AIMessage("Hi! I can answer IT questions from the knowledge base, check the status of "
                             "your tickets, check for outages and raise new tickets. How can I help?")

        if any(w in low for w in PROBLEM_WORDS) and not emp and not low.startswith("how"):
            return AIMessage("Sorry to hear that. What is your employee ID (e.g. EMP1024) or work email?")

        return _call(ToolName.KNOWLEDGE_SEARCH, query=text[:200])


def _call(tool_name, **args):
    return AIMessage(content="", tool_calls=[{"name": tool_name.value, "args": args, "id": f"mock_{uuid.uuid4().hex[:8]}"}])


def _known_employee(messages):
    system = next((m.content for m in messages if isinstance(m, SystemMessage)), "")
    match = re.search(r"Current user: .*\((EMP\d{4})\)", system)
    return match[1] if match else None


def _category(text):
    text = text.lower()
    return next((c for c, words in CATEGORY_WORDS if any(w in text for w in words)), None)


def _ticket_draft(messages, employee_id):
    # use the user's own words: this message, or if it's only "raise a ticket",
    # the latest earlier message that describes a problem
    user_texts = [m.content for m in messages if isinstance(m, HumanMessage)]
    problem = user_texts[-1]
    if not _category(problem):
        # e.g. "yes" or "raise a ticket": use the earlier message that described the problem
        problem = (next((t for t in reversed(user_texts) if _category(t)), None)
                   or next((t for t in reversed(user_texts[:-1]) if _is_problem(t)), problem))
    category = _category(problem) or Category.OTHER

    # first sentence of what they said, minus "I'm EMP1024" and "please raise a ticket"
    sentences = [x.strip(" ,.") for x in re.split(r"[.!?\n]", EMP_RE.sub("", problem).replace("I'm", ""))]
    summary = next((x for x in sentences if len(x) >= 10), "")
    summary = re.sub(r",?\s*(please\s+)?(" + "|".join(TICKET_WORDS) + r")\b.*$", "", summary, flags=re.IGNORECASE).strip(" ,.")
    if len(summary) < 10:
        summary = f"{category.value.replace('_', ' ').title()} issue reported by user"
    return {"employee_id": employee_id, "category": category.value, "summary": summary[:120], "description": problem}


def _is_problem(text):
    return any(w in text.lower() for w in PROBLEM_WORDS)


def _trailing_tool_messages(messages):
    out = []
    for m in reversed(messages):
        if not isinstance(m, ToolMessage):
            break
        out.append(m)
    return list(reversed(out))


# --- writing an answer from tool results ---

def _summarise(tool_messages, user_text=""):
    return "\n\n".join(_summarise_one(m.name, json.loads(m.content), user_text) for m in tool_messages)


def _summarise_one(name, result, user_text=""):
    if not result["ok"]:
        if result.get("error_code") == ErrorCode.DUPLICATE_TICKET.value:
            t = result["data"]
            return (f"You already have an open ticket for this: **{t['ticket_id']}** - {t['summary']} "
                    f"({t['status']}), so I haven't created a new one. {ASK_TO_ADD_NOTE}")
        return f"Sorry, I couldn't do that: {result['error']}"

    data = result["data"]
    if name == ToolName.EMPLOYEE_LOOKUP.value:
        return f"I found your profile: {data['name']} ({data['department']}). {ASK_FOR_TICKETS}"

    if name == ToolName.TICKET_LOOKUP.value:
        if not data["tickets"]:
            return "I couldn't find any matching tickets for you."
        lines = [f"- **{t['ticket_id']}**: {t['summary']} - {t['status']}" for t in data["tickets"]]
        return "Here are your tickets:\n" + "\n".join(lines)

    if name == ToolName.KNOWLEDGE_SEARCH.value:
        if not data["articles"] and _is_problem(user_text):
            # something is broken but we have no article - might not be IT, so offer a ticket for triage
            return (f"I'm not sure this is something IT handles, and I don't have an article for it. "
                    f"{ASK_TO_RAISE} They can pass it to the right team. Or contact {settings.support_email}.")
        if not data["articles"]:
            # nothing matched - either out of scope or something we can't answer: say so, don't guess
            return (f"Sorry, I can't help with or take action on that. I handle IT support (devices, accounts, "
                    f"VPN, email, printers, software and IT tickets). For anything else, please contact "
                    f"{settings.support_email}. If it is an IT problem, tell me more and I can raise a ticket.")
        a = data["articles"][0]
        return f"**From the knowledge base: {a['id']} - {a['title']}**\n\n{a['content']}"

    if name == ToolName.SYSTEM_STATUS.value:
        # the full list is drawn by the app, so only mention what's wrong
        problems = [s for s in data["services"] if s["status"] != SERVICE_OPERATIONAL]
        if not problems:
            return "Everything is running normally."
        lines = []
        for s in problems:
            line = f"- **{s['service']}** is {s['status']}: {s['message']}"
            if s.get("incident_id"):
                line += f" (incident {s['incident_id']}, expected fix {s['eta']})"
            lines.append(line)
        return "Here's what isn't running normally:\n" + "\n".join(lines)

    return json.dumps(data)
