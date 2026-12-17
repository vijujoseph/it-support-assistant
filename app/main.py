# Small dev API to poke at the data layer and the agent from the browser.
#
#   python -m app.main    (or: uvicorn app.main:app --reload)
#   then open http://127.0.0.1:8000/docs

import logging

import uvicorn
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse

from app.agent.service import ChatService, new_thread_id
from app.common.config import settings
from app.common.constants import Category
from app.common.logging_config import setup_logging
from app.data_access import db, seed
from app.data_access.db import DataAccessError
from app.schemas.chat import ChatRequest, ChatResponse, ConfirmRequest
from app.schemas.tools import CreateTicketInput

setup_logging()
log = logging.getLogger("api")

app = FastAPI(title="IT Support Assistant - dev API")


@app.get("/health")
def health():
    return {
        "status": "ok",
        "llm_provider": settings.llm_provider,
        "db_exists": settings.db_path.exists(),
    }


@app.post("/admin/seed")
def reseed():
    """Rebuild the database from the CSV files (resets any tickets you created)."""
    log.info("Seed requested via API")
    try:
        seed.run_all()
    except SystemExit:
        # the seed script exits on bad data - the reason is in the log
        raise HTTPException(500, "Seeding failed, check GET /logs")
    return {"message": "Sample data reloaded", "tickets": len(db.find_tickets())}


@app.get("/employees")
def list_employees(department: str | None = None, active_only: bool = False):
    return _call(db.list_employees, department, active_only)


@app.get("/employees/{employee_id}")
def get_employee(employee_id: str, include_tickets: bool = True):
    emp = _call(db.get_employee, employee_id)
    if emp is None:
        raise HTTPException(404, f"No employee {employee_id}")
    if include_tickets:
        emp["tickets"] = _call(db.find_tickets, employee_id=employee_id)
    return emp


@app.get("/tickets")
def find_tickets(
    employee_id: str | None = None,
    ticket_id: str | None = None,
    category: Category | None = None,
    keyword: str | None = None,
    open_only: bool = False,
):
    category = category.value if category else None
    tickets = _call(db.find_tickets, employee_id, ticket_id, category, keyword, open_only)
    log.info("GET /tickets -> %d result(s)", len(tickets))
    return tickets


@app.post("/tickets", status_code=201)
def create_ticket(ticket: CreateTicketInput):
    data = ticket.model_dump(mode="json")  # enums -> plain strings
    existing = _call(db.find_open_ticket, data["employee_id"], data["category"])
    if existing:
        raise HTTPException(409, f"Already an open {data['category']} ticket: {existing['ticket_id']}")
    return _call(db.insert_ticket, **data)


@app.get("/kb")
def list_kb_articles():
    return [{"id": a["id"], "title": a["title"], "category": a["category"]} for a in _call(db.load_kb_articles)]


@app.get("/kb/{article_id}")
def get_kb_article(article_id: str):
    for a in _call(db.load_kb_articles):
        if a["id"].lower() == article_id.lower():
            return a
    raise HTTPException(404, f"No article {article_id}")


@app.get("/status")
def system_status(service: str | None = None):
    return _call(db.get_system_status, service)


@app.get("/logs", response_class=PlainTextResponse)
def tail_logs(lines: int = 50):
    """Last few lines of logs/app.log."""
    if not settings.log_file.exists():
        return "No log file yet."
    return "".join(settings.log_file.read_text(encoding="utf-8").splitlines(keepends=True)[-lines:])


# --- the agent ---

_chat_service = None


def chat_service():
    # created on first use, so the data endpoints work even without an LLM configured
    global _chat_service
    if _chat_service is None:
        _chat_service = ChatService()
    return _chat_service


def _chat_response(thread_id, result):
    return ChatResponse(
        thread_id=thread_id,
        answer=result.answer,
        pending_action=result.pending_action,
        route=result.route,
        tool_events=[{"name": e.name, "args": e.args, "result": e.result} for e in result.tool_events],
    )


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest):
    """Send a message to the agent. Reuse the returned thread_id to continue the conversation."""
    thread_id = req.thread_id or new_thread_id()
    return _chat_response(thread_id, chat_service().send(thread_id, req.message))


@app.post("/chat/{thread_id}/confirm", response_model=ChatResponse)
def confirm_action(thread_id: str, req: ConfirmRequest):
    """Answer a pending create/update with confirm or cancel."""
    if not chat_service().pending_action(thread_id):
        raise HTTPException(409, "Nothing is waiting for confirmation in this conversation")
    return _chat_response(thread_id, chat_service().answer_confirmation(thread_id, req.action))


def _call(fn, *args, **kwargs):
    # turn data-layer errors into a 400 instead of a 500 crash
    try:
        return fn(*args, **kwargs)
    except DataAccessError as e:
        log.warning("%s failed: %s", fn.__name__, e)
        raise HTTPException(400, str(e))


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="127.0.0.1", port=8000, reload=True)
