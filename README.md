# IT Support Assistant

An AI agent that helps employees with IT problems. It answers how-to questions from a knowledge base,
checks for outages, looks up tickets and raises or updates tickets - choosing the right tool itself,
asking for missing information, and never saving anything without the user's confirmation.

Built with **LangGraph**, **Streamlit** and **OpenAI** (or a free local model via Ollama).

**▶ Demo video:** [watch on Google Drive](https://drive.google.com/file/d/1UIJP_2PR4Ol1_XpNFV8MXiA4p_NtuN7M/view?usp=sharing)  
Full details and diagrams: [docs/application-guide.md](docs/application-guide.md).

## Problem

Service desks answer the same questions again and again - *"how do I reset my VPN password?"*,
*"is email down?"*, *"what's happening with my ticket?"* - each needing a look-up in a different system.

## Solution

This assistant does those look-ups itself. An LLM decides which tool to use, a LangGraph graph runs the steps
and remembers the conversation, and safety rules in code make sure it can't invent ticket details, see other
people's data or create tickets without the user's OK.

| Tool | Does |
|---|---|
| Knowledge Search | finds how-to articles |
| System Status | shows outages and maintenance |
| Employee Lookup | identifies the user by employee ID or email |
| Ticket Lookup | finds the user's tickets |
| Ticket Creation | raises a new ticket - **after confirmation** |
| Ticket Update | adds details to an open ticket - **after confirmation** |

## Architecture

```mermaid
flowchart TD
    UI[Streamlit UI] --> AGENT
    subgraph Graph[LangGraph agent - with memory per conversation]
        AGENT[agent<br/>LLM decides] -- "needs a tool" --> TOOLS[tools<br/>run + safety checks]
        TOOLS -- "result" --> AGENT
        TOOLS -- "create / update ticket" --> CONFIRM[confirm_action<br/>wait for the user's OK]
        AGENT -- "too many steps" --> LIMIT[step_limit]
    end
    AGENT -- "answer" --> UI
    CONFIRM --> UI
    LIMIT --> UI
    AGENT <-.-> LLM[OpenAI / Ollama / mock]
    TOOLS --> DATA[(SQLite + knowledge base<br/>+ status file)]
```

## Tech stack

Python 3.10+ · LangGraph · LangChain (OpenAI, Ollama) · Pydantic · SQLite · BM25 search (`rank-bm25`) ·
Streamlit · FastAPI (dev API) · pytest

## Project structure

```
app/
  agent/         graph, nodes, tools, safety guards, prompt, LLM choice
  data_access/   SQLite queries, knowledge base search, sample data loader
  schemas/       tool input models
  common/        settings, constants, logging
  ui/            Streamlit app
  cli.py         terminal chat
  main.py        dev API
data/            sample employees, tickets, KB articles, system status
docs/            application guide
scripts/         seed_data.py
steps/           small demo scripts, one per build step
tests/           pytest suite
```

## Setup

**Needs:** Python 3.10+ and Git.

```bash
git clone https://github.com/vijujoseph/it-support-assistant.git
cd it-support-assistant

python -m venv .venv
.venv\Scripts\activate              # macOS / Linux: source .venv/bin/activate

pip install -r requirements.txt
copy .env.example .env              # macOS / Linux: cp .env.example .env
```

Open `.env` and choose an LLM:

| Option | Set in `.env` |
|---|---|
| OpenAI (best results) | `LLM_PROVIDER=openai` and `OPENAI_API_KEY=sk-...` |
| Ollama (free, local) | `LLM_PROVIDER=ollama`, after installing Ollama and running `ollama pull llama3.1:8b` |
| Mock (no model, just to look around) | `LLM_PROVIDER=mock` |

Then load the sample data:

```bash
python scripts/seed_data.py
```

> `.env` holds your API key and is git-ignored - never commit it.
> PowerShell says *"running scripts is disabled"*? Run `Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass` first.

## How to run

```bash
streamlit run app/ui/streamlit_app.py
```

The app opens at http://localhost:8501. Next time, only activate the virtual environment and run this command.

**Other commands:** `python -m app.cli` (terminal chat) · `python -m app.main` (dev API, http://127.0.0.1:8000/docs) ·
`pytest` (tests, no API key needed) · `python scripts/seed_data.py` (reset the sample data).

## Environment variables

All in `.env` - see `.env.example`. The main ones:

| Setting | Default | |
|---|---|---|
| `LLM_PROVIDER` | `openai` | `openai`, `ollama` or `mock` |
| `OPENAI_API_KEY` | - | only for OpenAI |
| `MAX_TOOL_STEPS` | `5` | tool rounds allowed per message |
| `SUPPORT_EMAIL` | `it.servicedesk@example.com` | given to users for anything the assistant can't handle |

## Sample inputs and outputs

Sample user: **EMP1024** (or `alex.morgan@example.com`).

| You type | The assistant |
|---|---|
| `I have a VPN issue` | asks who you are |
| `EMP1024` | finds Alex Morgan, offers to check tickets |
| `Yes` | lists Alex's tickets |
| `How do I reset my VPN password?` | answers from knowledge base article KB-004, with the source document listed under the answer |
| `Is email down?` | Email is degraded (incident MAJ-07) - shown with a colour-coded status panel |
| `My printer on floor 3 is offline, please raise a ticket` | shows the draft - click **Create ticket** → INC-1044 |
| `My laptop display is broken, raise a ticket` | Alex already has open ticket INC-1031 → offers to add the details to it |
| `Show me EMP1027's tickets` | refuses - users only see their own data |
| `My access card is broken` | not sure it's IT - offers a ticket for the Service Desk to triage |
| `How many leave days do I have?` | out of scope - gives the Service Desk email |
| `What's the status of INC-9999?` | says no such ticket - never a made-up status |

Open **Tools used** under any answer to see which tools ran and what they returned.

## Demo

[▶ Watch the demo video](https://drive.google.com/file/d/1UIJP_2PR4Ol1_XpNFV8MXiA4p_NtuN7M/view?usp=sharing) - the conversations above, run in the Streamlit app.

## Design decisions

- **Safety in code, not just the prompt** - inputs are validated, duplicates and other people's data are blocked,
  and ticket changes need the user's confirmation (the graph pauses until they click).
- **No invented facts** - ticket confirmations are built from the database, not written by the model, and every
  answer is checked in code before it's shown: a ticket, article or employee ID that no tool returned, a claim
  like "I've reset your password", or a leak of its instructions replaces the answer with a safe one.
- **Retrieved vs generated** - knowledge base answers name the article and list its source file under the answer; the model's own suggestions are labelled separately,
  and the raw tool results are shown in the UI.
- **Runs anywhere** - SQLite needs no install, and Ollama or the mock make it work without any paid service.

## Limitations

- No real login - an employee ID or email is trusted.
- Conversations are kept in memory and lost on restart (tickets are saved).
- One open ticket per category counts as a duplicate, even for unrelated problems.
- Keyword search, not semantic; smaller local models follow the rules less reliably.
