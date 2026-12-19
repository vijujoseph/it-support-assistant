# IT Support Assistant - Application Guide

## 1. What it is

A chat assistant for the employees of a company. You describe an IT problem in plain words, and the
assistant works out what to do:

- answers how-to questions from the IT **knowledge base**,
- checks whether a service has a known **outage or maintenance**,
- looks up your **existing tickets**,
- **raises a new ticket**, or **adds details** to one that's already open - always after you confirm.

It's an *agent*: an LLM (OpenAI `gpt-4o-mini`, a local Ollama `llama3.1:8b`, or a rule-based mock) decides which
tool to use at each step, and a LangGraph graph runs those decisions and keeps the conversation's memory.

## 2. How it fits together

```mermaid
flowchart LR
    U([Employee]) --> UI[Streamlit UI<br/>or terminal chat / API]
    UI --> S[ChatService]
    S --> G[LangGraph agent]
    G <--> L[LLM<br/>OpenAI / Ollama / mock]
    G --> T[Tools + safety checks]
    T --> D[(SQLite: employees, tickets<br/>Knowledge base articles<br/>System status file)]
```

| Part | Folder | Job |
|---|---|---|
| UI | `app/ui/`, `app/cli.py`, `app/main.py` | Chat screen, confirm buttons, tool activity |
| Agent | `app/agent/` | The graph, the prompt, the tools, the safety rules |
| Data | `app/data_access/`, `data/` | Database, knowledge base search, sample data |
| Common | `app/common/` | Settings (`.env`), constants, logging |

## 3. How the agent thinks - the graph

```mermaid
flowchart TD
    START([User message]) --> AGENT[agent<br/>LLM decides what to do]
    AGENT -- "answer ready" --> END([Reply to user])
    AGENT -- "needs a tool" --> TOOLS[tools<br/>run the tool, check the rules]
    TOOLS -- "result" --> AGENT
    TOOLS -- "wants to create / update a ticket" --> CONFIRM[confirm_action<br/>pause and ask the user]
    CONFIRM -- "Confirm or Cancel" --> END
    AGENT -- "too many steps" --> LIMIT[step_limit<br/>stop politely] --> END
```

- **agent** - the LLM reads the conversation and either answers or asks for one or more tools.
- **tools** - runs the tools and sends the results back to the agent. This **loop** lets the agent take several
  steps for one question, e.g. *System Status → Knowledge Search → Ticket Lookup* before answering.
- **confirm_action** - tickets are never written straight away. The graph pauses (`interrupt()`), the UI shows
  the exact draft, and only *Confirm* saves it.
- **step_limit** - stops a confused model looping forever (`MAX_TOOL_STEPS`, default 5 per message).

**Memory:** the graph saves its state after every step under a conversation ID (a UUID). The next message in the
same conversation continues from there - so the agent remembers what you said and who you are.

What the state holds: the messages, your employee ID once known, the step counter, and any ticket draft waiting
for confirmation.

## 4. The tools

| Tool | What it does | Needs your confirmation |
|---|---|---|
| Knowledge Search | Finds how-to articles (keyword search, weak matches ignored) | no |
| System Status | Shows outages / maintenance (VPN, Email, Wi-Fi, HR Portal, Printing, SSO) | no |
| Employee Lookup | Identifies you by employee ID or work email | no |
| Ticket Lookup | Finds your tickets (by ID, keyword, category, open only) | no |
| Ticket Creation | Raises a new ticket | **yes** |
| Ticket Update | Adds new details to one of your open tickets | **yes** |

Every tool returns the same shape - `{"ok": true, "data": ...}` or `{"ok": false, "error_code": ..., "error": ...}` -
and never crashes the conversation. Error codes include `DUPLICATE_TICKET`, `NOT_ALLOWED`, `TICKET_CLOSED`,
`EMPLOYEE_INACTIVE`, `INVALID_INPUT`.

## 5. A typical conversation

```mermaid
sequenceDiagram
    actor User
    participant A as Agent (LLM)
    participant T as Tools
    participant DB as Database

    User->>A: I have a VPN issue
    A-->>User: What's your employee ID or email?
    User->>A: EMP1024
    A->>T: Employee Lookup(EMP1024)
    T->>DB: find employee
    DB-->>T: Alex Morgan
    A-->>User: Found you, Alex. Shall I check your tickets?
    User->>A: My printer is offline, please raise a ticket
    A->>T: Ticket Creation(printer, "Printer offline")
    T->>T: check: valid, active employee, no duplicate
    T-->>User: Confirm card with the draft
    User->>T: Create ticket
    T->>DB: insert ticket
    DB-->>User: Done - INC-1044 created
```

What the user sees in the UI:
- the answer, with a **Tools used** panel underneath showing each tool, its input and its result,
- a colour-coded **service status** panel when status was checked (green / orange / blue / red),
- a **confirm card** (Create ticket / Add to ticket / Cancel) before anything is saved.

## 6. Safety

The prompt tells the model how to behave; the important rules are **enforced in code** so they hold even if the
model gets it wrong.

| Rule | How |
|---|---|
| Nothing is saved without the user's OK | Write tools pause the graph until *Confirm* |
| No made-up ticket details | Confirmation messages are written from the database result, not by the model |
| No duplicate tickets | One open ticket per employee per category; offers to add details to it instead |
| You only see your own data | Once identified, every ticket lookup is limited to your employee ID; other employees are blocked |
| Bad input is caught | Pydantic checks every tool input (ID format, category, summary length...) |
| Tool failures don't break the chat | Errors come back as messages the agent explains |
| Knowledge base vs the model's own advice | Shown under separate headings; raw tool data in the *Tools used* panel |
| Every answer is checked before it's shown | `answer_check.py`: an INC / KB / EMP ID no tool returned, a claim like "I've reset your password", or leaked instructions replaces the answer with a safe one and logs why |
| Knowledge base answers cite their source | Article ID and title in the heading; the app lists the source file under the answer, built from the search result |
| Out of scope or unsure | Says it can't help with that and gives the Service Desk email (`SUPPORT_EMAIL`) |
| Grey areas (access cards, desk phones...) | Offers a ticket with category `other` for the Service Desk to triage, instead of refusing |
| Very long messages | Over 2,000 characters is refused before reaching the model |

## 7. Data

All local. SQLite comes with Python.

| Data | File |
|---|---|
| Employees (try **EMP1024** / alex.morgan@example.com; EMP1050 is inactive) | `data/seed/employees.csv` |
| Tickets INC-1030 to INC-1043 (new ones start at INC-1044) | `data/seed/tickets.csv` |
| 10 knowledge base articles (KB-001 ... KB-010) | `data/kb/*.md` |
| Service status (Email degraded, HR Portal in maintenance) | `data/system_status.json` |
| The database built from the CSVs | `data/it_support.db` |

```mermaid
erDiagram
    EMPLOYEES ||--o{ TICKETS : raises
    EMPLOYEES {
        text employee_id PK
        text name
        text email
        text department
        text status "active / inactive"
    }
    TICKETS {
        text ticket_id "INC-1044"
        text employee_id FK
        text category
        text summary
        text description
        text priority
        text status "Open / In Progress / Resolved / Closed"
        text assigned_team
    }
```

**Reset the data** (deletes tickets created in the app): *Reset sample data* in the UI sidebar, or
`python scripts/seed_data.py`.

## 8. Running it

First time? The README's [Setup](../README.md#setup) section walks through
cloning, installing and running, step by step. In short:

```bash
git clone https://github.com/vijujoseph/it-support-assistant.git && cd it-support-assistant
python -m venv .venv && .venv\Scripts\activate   # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env              # add OPENAI_API_KEY, or set LLM_PROVIDER=ollama / mock
python scripts/seed_data.py         # build the database
streamlit run app/ui/streamlit_app.py
```

Other ways in: `python -m app.cli` (terminal chat) and `python -m app.main` (dev API at http://127.0.0.1:8000/docs).

**Main settings in `.env`:**

| Setting | Default | |
|---|---|---|
| `LLM_PROVIDER` | `openai` | `openai`, `ollama` (free, local) or `mock` (no model) |
| `OPENAI_API_KEY` | - | only for `openai` |
| `MAX_TOOL_STEPS` | `5` | tool rounds per message |
| `KB_MIN_SCORE` | `3.0` | weaker KB matches count as "not found" |
| `SUPPORT_EMAIL` | `it.servicedesk@example.com` | given out for anything the assistant can't handle |

Restart the app after changing `.env` or code under `app/agent/`.

**Using the UI sidebar:** your name and *Sign out* at the top, then *New conversation* and the list of
conversations (time + ID, click to reopen). You stay signed in across new conversations until you sign out or
refresh the page.

## 9. Logs and tests

`logs/app.log` shows every decision, per conversation, turn and step:

```
[24c3ab95-...] Turn 2 - User: My printer is not printing
[24c3ab95-...] Turn 2 - Step 1: System Status (service='Printing') -> Printing operational
[24c3ab95-...] Turn 2 - Step 2: Knowledge Search (query='printer not printing') -> found KB-006
[24c3ab95-...] Turn 2 - Step 3: Ticket Lookup (employee_id='EMP1024', keyword='printer') -> no tickets found
```

`pytest` runs 120 tests in about 10 seconds with **no API key** - a scripted fake LLM tests the graph, the guards
and the confirmation flow, and the mock LLM runs whole conversations.

## 10. Limitations

- No real login - whoever types an employee ID or email is trusted.
- Conversations are kept in memory: lost when the app restarts (tickets are kept in the database).
- Duplicate rule is simple: one open ticket per category.
- Knowledge base search is keyword based, not semantic.
- Tickets can be created and updated with notes, but not closed or reassigned.
- Smaller local models follow the rules less reliably than `gpt-4o-mini`.
