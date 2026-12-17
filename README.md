# IT Support Assistant - an agentic AI helpdesk

Capstone Project 3 (AI Operations Assistant Using Agentic AI) - IIT Patna / USDC GenAI Development Program.

A chat assistant for the employees of a fictional company. It answers IT questions from a
knowledge base, checks ticket status, checks for outages and raises new tickets - deciding by
itself which tool to use, asking for missing information, and never saving a ticket without
the user's confirmation.

**New here?** Follow [Getting started](#getting-started-first-time) to clone and run it.

**Full guide with diagrams:** [docs/application-guide.md](docs/application-guide.md)

## Problem

Service desks spend a lot of time on the same questions: "how do I reset my VPN password?",
"what's happening with my ticket?", "is email down?". Each needs someone to look something up in a
different place (wiki, ticketing system, status page), and many tickets get raised for problems
that already have a fix or are part of a known outage.

## Solution

An AI agent built with **LangGraph** that sits in front of those systems:

- understands the request and decides whether a tool is needed and which one,
- calls the tool with the right parameters and reads the result,
- remembers the conversation (who the user is, what was said),
- asks for missing information instead of guessing,
- and keeps the risky part - creating tickets - behind a human confirmation step.

### Tools

| Tool | What it does | Data source |
|---|---|---|
| `knowledge_search` | Finds how-to / troubleshooting articles (BM25 search) | `data/kb/*.md` (10 articles) |
| `ticket_lookup` | Finds existing tickets by employee, ticket ID, keyword, category | SQLite `tickets` table |
| `create_ticket` | Raises a new ticket (after confirmation) | SQLite `tickets` table |
| `add_ticket_note` | Adds new details to the user's own open ticket (after confirmation) | SQLite `tickets` table |
| `employee_lookup` | Confirms who the user is, by employee ID or work email | SQLite `employees` table |
| `system_status` | Known outages / maintenance | `data/system_status.json` |

## Architecture

```mermaid
flowchart TD
    UI["Streamlit UI / CLI / FastAPI"] --> SVC["ChatService<br/>(thread_id per conversation)"]
    SVC --> G

    subgraph G["LangGraph agent (state saved by a checkpointer)"]
        START([start]) --> AGENT["agent<br/>LLM decides: answer or call tools"]
        AGENT -- "no tool calls" --> END([end])
        AGENT -- "too many steps" --> LIMIT[step_limit] --> END
        AGENT -- "tool calls" --> TOOLS["tools<br/>guards + run read-only tools"]
        TOOLS -- "results" --> AGENT
        TOOLS -- "write draft OK<br/>(create_ticket / add_ticket_note)" --> CONFIRM["confirm_action<br/>interrupt(): wait for user"]
        CONFIRM -- "confirm / cancel" --> END
    end

    TOOLS --> DATA[("SQLite: employees, tickets<br/>KB markdown files<br/>system_status.json")]
    CONFIRM --> DATA
    AGENT -.-> LLM["LLM: OpenAI gpt-4o-mini<br/>or Ollama llama3.1:8b<br/>or mock (no model)"]
```

**State** (`app/agent/state.py`): `messages`, `employee_id`, `tool_steps`, `pending_action` (a create/update waiting for a yes/no).

**How a message flows**

1. The `agent` node sends the conversation + tool descriptions to the LLM.
2. If the LLM asks for tools, the `tools` node runs them and the results go back to the agent
   (this loop is what lets it do several steps, e.g. find the employee, then their tickets).
3. The write tools (`create_ticket`, `add_ticket_note`) are never run directly. Their input is validated
   and checked (employee exists and is active, no duplicate open ticket, the ticket is the user's own and
   still open), then the graph **pauses** in `confirm_action` and the UI shows
   the draft. Only after the user clicks *Create ticket* is it saved.
4. The final answer is shown together with the tool calls that produced it.

## Tech stack

| | |
|---|---|
| Language | Python 3.10+ |
| Agent framework | LangGraph (StateGraph, conditional edges, MemorySaver checkpointer, `interrupt`) |
| LLM | OpenAI `gpt-4o-mini` via `langchain-openai`, or local Ollama `llama3.1:8b` via `langchain-ollama`, or a rule-based mock |
| Validation | Pydantic v2 (tool input schemas) |
| Data | SQLite (built in to Python), Markdown KB, JSON status file |
| Search | BM25 (`rank-bm25`) |
| UI | Streamlit |
| Dev API | FastAPI + Uvicorn (Swagger at `/docs`) |
| Tests | pytest (100+ tests, no API key needed) |

No paid service is required: with `LLM_PROVIDER=ollama` or `mock` everything runs offline.

## Project structure

```
app/
  common/        config.py (settings from .env), constants.py (enums), logging_config.py
  data_access/   db.py (SQLite queries), kb_search.py (BM25), seed.py (loads sample data)
  schemas/       Pydantic models: tool inputs, chat API
  agent/
    tools.py     the 6 tools + run_tool() (never raises, always returns ok/error)
    guards.py    safety rules in code: duplicate check, active employee, own-data-only
    state.py     the graph state
    nodes.py     agent / tools / confirm_action / step_limit nodes
    graph.py     edges + conditional routing
    service.py   ChatService - the one entry point used by all UIs
    llm.py       picks OpenAI / Ollama / mock from .env
    mock_llm.py  rule-based stand-in LLM (no key needed)
    prompts.py   system prompt
  ui/streamlit_app.py   chat UI
  cli.py         terminal chat
  main.py        dev API (data endpoints + /chat)
data/            schema.sql, seed CSVs, KB articles, system_status.json
scripts/         seed_data.py
steps/           step-by-step demo scripts (tools -> tool calling -> graph -> memory & safety)
tests/           pytest suite
docs/            application-guide.md + agent_graph.mmd (generated graph diagram)
```

## Getting started (first time)

Step by step, for someone who has never run the project. Takes about 5 minutes.

### 1. Install the prerequisites

| Needed | Check it's installed | Get it |
|---|---|---|
| **Python 3.10 or newer** | `python --version` (Windows may need `py --version`) | https://www.python.org/downloads/ - on Windows tick *"Add python.exe to PATH"* |
| **Git** | `git --version` | https://git-scm.com/downloads |
| An LLM - pick **one** | | see step 5 |

### 2. Get the code

```bash
git clone https://github.com/vijujoseph/it-support-assistant.git
cd it-support-assistant
```

(Or download the ZIP from the repository page, unzip it and open a terminal in that folder.)

### 3. Create a virtual environment

Keeps this project's packages separate from the rest of your computer.

```bash
python -m venv .venv
```

Activate it - **do this every time you open a new terminal**:

| System | Command |
|---|---|
| Windows (PowerShell) | `.venv\Scripts\Activate.ps1` |
| Windows (Command Prompt) | `.venv\Scripts\activate.bat` |
| macOS / Linux | `source .venv/bin/activate` |

You should now see `(.venv)` at the start of the prompt.

> PowerShell says *"running scripts is disabled"*? Run
> `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` (only affects this window), then activate again.

### 4. Install the packages

```bash
pip install -r requirements.txt
```

### 5. Create your settings file

```bash
copy .env.example .env        # Windows
cp .env.example .env          # macOS / Linux
```

Open `.env` in any text editor and choose **one** LLM:

| Option | Set in `.env` | Cost |
|---|---|---|
| **OpenAI** (best results) | `LLM_PROVIDER=openai` and `OPENAI_API_KEY=sk-...` (your key from https://platform.openai.com/api-keys) | a few cents for a demo |
| **Ollama** (free, runs on your computer) | `LLM_PROVIDER=ollama` - install from https://ollama.com, then run `ollama pull llama3.1:8b` once | free (needs ~5 GB disk, 8 GB+ RAM) |
| **Mock** (just to look around) | `LLM_PROVIDER=mock` | free, no setup - keyword rules, not a real AI |

`.env` holds your key - **never commit it** (it's already in `.gitignore`).

### 6. Load the sample data

```bash
python scripts/seed_data.py
```

Expected last line: `Sample data ready`.

### 7. Start the app

```bash
streamlit run app/ui/streamlit_app.py
```

Your browser opens at http://localhost:8501 (if not, open that address yourself).

### 8. Try it

| Type this | What happens |
|---|---|
| `I have a VPN issue` | asks who you are |
| `EMP1024` | finds Alex Morgan, offers to check tickets |
| `Yes` | lists Alex's tickets |
| `Is email down?` | shows the service status (Email is degraded in the sample data) |
| `My printer on floor 3 is offline, please raise a ticket` | shows a ticket draft - click **Create ticket** |

Open **Tools used** under any answer to see what the agent did.

### 9. Stop and restart

- Stop: press **Ctrl+C** in the terminal.
- Next time: open a terminal in the project folder, activate the virtual environment (step 3), then
  `streamlit run app/ui/streamlit_app.py`. Steps 4-6 are only needed once.
- Remove the tickets you created: `python scripts/seed_data.py` again (or *Reset sample data* in the sidebar).

### If something goes wrong

| Problem | Fix |
|---|---|
| `python` not found | use `py` on Windows, or reinstall Python with *Add to PATH* ticked |
| `No module named ...` | the virtual environment isn't active (step 3), or run `pip install -r requirements.txt` again |
| Page shows *Configuration problem: ... OPENAI_API_KEY* | add your key to `.env`, or switch to `ollama` / `mock`, then restart |
| *No database at ...* | run `python scripts/seed_data.py` |
| "Something went wrong" with Ollama | make sure Ollama is running and `ollama list` shows `llama3.1:8b` |
| Changes to `.env` don't show | stop (Ctrl+C) and start the app again |

## Environment variables

See `.env.example` (`.env` itself is git-ignored and must never be committed).

| Variable | Default | Meaning |
|---|---|---|
| `LLM_PROVIDER` | `openai` | `openai`, `ollama` or `mock` |
| `LLM_TEMPERATURE` | `0` | 0 = repeatable answers |
| `OPENAI_API_KEY` | - | needed only for `openai` |
| `OPENAI_MODEL` | `gpt-4o-mini` | |
| `OLLAMA_MODEL` | `llama3.1:8b` | |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | |
| `MAX_TOOL_STEPS` | `5` | max tool rounds per user message (stops runaway loops) |
| `KB_TOP_K` | `3` | articles returned by a KB search |
| `SUPPORT_EMAIL` | `it.servicedesk@example.com` | where users are sent for anything out of scope or unclear |
| `KB_MIN_SCORE` | `3.0` | weaker matches count as "no article found" |
| `DB_PATH`, `KB_DIR`, `SYSTEM_STATUS_PATH` | `data/...` | data locations |
| `LOG_LEVEL`, `LOG_FILE` | `INFO`, `logs/app.log` | logging |

## How to run

| What | Command |
|---|---|
| **Streamlit chat UI** | `streamlit run app/ui/streamlit_app.py` |
| Terminal chat | `python -m app.cli` (`/new`, `/reset`, `/state`, `/trace`, `/quit`) |
| Dev API + Swagger | `python -m app.main` then open http://127.0.0.1:8000/docs |
| Tests | `pytest` |
| Step-by-step demos | `python steps/step1_tools_only.py` ... `python steps/step4_memory_and_safety.py` |
| Reset sample data | `python scripts/seed_data.py` (or the button in the UI sidebar) |

> After changing code under `app/agent/`, restart Streamlit (Ctrl+C, then run it again). Saving a file only
> re-runs the page script; the agent is created once and kept in memory.

## Sample data

- **Employees** (`data/seed/employees.csv`) - try **EMP1024** or **alex.morgan@example.com** (Alex Morgan, Finance). EMP1050 is inactive.
- **14 tickets** INC-1030 to INC-1043 (`data/seed/tickets.csv`) - new tickets start at INC-1044.
- **10 KB articles** - passwords, MFA, VPN, Outlook, printers, Wi-Fi, laptops, software, shared drives.
- **System status** - Email currently *degraded* (incident MAJ-07), HR Portal in maintenance.

## Sample conversations

**Multi-turn with memory** (the example from the brief)
```
You:       I have a VPN issue
Assistant: Sorry to hear that. What is your employee ID?
You:       EMP1024
           [employee_lookup -> ok]
Assistant: I found your profile: Alex Morgan (Finance). Would you like me to check your existing tickets?
You:       Yes
           [ticket_lookup -> ok]
Assistant: You have INC-1031 "Laptop battery drains fast" (In Progress). There's no open VPN ticket...
```

**Knowledge question** - "How do I reset my VPN password?" → `knowledge_search` → steps from **KB-004**,
labelled *From the knowledge base*.

**Outage** - "Is email down?" → `system_status` → "Email is degraded, incident MAJ-07, expected fix 13:00".

**Raise a ticket** - "My printer on floor 3 is offline, please raise a ticket" → draft shown
(category printer, priority Medium) → user clicks **Create ticket** → "Ticket **INC-1044** has been created,
assigned to Service Desk".

**Problem with a portal** - identified as EMP1024, "I can't apply for vacation in the office portal" →
`system_status` finds the HR Portal in planned maintenance (CHG-112, read-only) → explains that's the cause.
If there were no outage, the agent would go on to `knowledge_search`, then `ticket_lookup`, then offer a ticket.

**Duplicate → add details instead** - EMP1024 (already has open hardware ticket INC-1031):
"My laptop display is broken, raise a ticket" → `create_ticket` returns DUPLICATE_TICKET → "You already have
INC-1031 open - shall I add these details to it?" → "yes" → card **Add details to INC-1031** → *Add to ticket* →
the note is appended to INC-1031 with a date stamp.

**Someone else's data** - identified as EMP1024, "show EMP1027's tickets" → blocked (`NOT_ALLOWED`).

## Logs

`logs/app.log` reads as the agent's decisions. Each line has the conversation id, the turn
(one per user message) and the step (one per tool call within that turn):

```
[abc12345] Turn 1 - User: Hi, I'm alex.morgan@example.com
[abc12345] Turn 1 - Step 1: Employee Lookup (email='alex.morgan@example.com') -> found EMP1024 Alex Morgan (active)
[abc12345] Turn 1 - Assistant: I found your profile: Alex Morgan (Finance)...
[abc12345] Turn 2 - User: I am unable to apply vacation from the office portal
[abc12345] Turn 2 - Step 1: System Status (service='HR Portal') -> HR Portal maintenance
[abc12345] Turn 2 - Assistant: The HR Portal is in planned maintenance (CHG-112)...
[abc12345] Turn 3 - User: My printer is offline on floor 3, please raise a ticket
[abc12345] Turn 3 - Step 1: Ticket Creation (...) -> draft ready, waiting for the user to confirm
[abc12345] Turn 3 - User: (confirm the ticket)
[abc12345] Turn 3 - User confirmed: Ticket Creation -> created INC-1044
```

Set `LOG_LEVEL=DEBUG` to also see the raw tool inputs and results.

## Design decisions

- **Safety in code, not just in the prompt.** The prompt asks the LLM to behave, but the rules that
  matter are enforced in Python: Pydantic validates every tool input, `guards.py` checks duplicates,
  inactive employees, closed tickets and data ownership, and the graph structure means a write tool can only run
  after the user confirms (`interrupt()`).
- **Ticket confirmations are written from the database result, not by the LLM**, so a ticket ID or
  status can never be made up.
- **Tools never raise.** `run_tool()` turns bad input, missing data and crashes into an
  `{"ok": false, "error_code": ...}` result the LLM can explain to the user.
- **Retrieved vs generated** is kept apart twice: the prompt makes the LLM label KB content and its
  own suggestions separately, and the UI shows the raw tool results in a "Tools used" panel.
- **Clear about its limits.** Anything outside IT support, or anything it's unsure about, gets a plain
  "I can't help with or take action on that" plus the Service Desk email (`SUPPORT_EMAIL`) - no guessing.
- **Step limit** (`MAX_TOOL_STEPS`) stops a confused model looping forever.
- **SQLite** - real queries, constraints and auto-numbered ticket IDs, but nothing to install.
- **One `ChatService`** used by Streamlit, the CLI and the API, so all three behave the same.
- **Three LLM options** - OpenAI for the best tool calling, Ollama to run free and offline, mock so the
  app and tests run with no model at all.
- **Constants as enums** (`constants.py`) for categories, priorities, statuses, tool names, error codes;
  a test checks they match the database CHECK constraints.

## Limitations

- Conversation memory is in-process (`MemorySaver`): it's lost when the app restarts. In the UI, the
  conversation list and sign-in last until the page is refreshed or *Sign out* is clicked.
- There's no real login - the user identifies with an employee ID or email, which is trusted.
- Duplicate rule is simple: one open ticket per employee per category (e.g. a second, unrelated
  hardware problem is reported as a duplicate of the first).
- KB search is keyword based (BM25), not semantic; it can miss questions phrased very differently.
- Smaller local models (llama3.1:8b) choose tools less reliably than gpt-4o-mini.
- The mock LLM is keyword rules only - it's for running without a model, not a real agent.
- Tickets can be created and have details added, but not closed, reassigned or re-prioritised.
- Ticket notes are appended to the description (no separate history table).
