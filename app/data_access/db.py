# All reading/writing of local data lives here:
#   employees + tickets -> SQLite (data/it_support.db)
#   knowledge base      -> markdown files in data/kb
#   system status       -> data/system_status.json
# The tools call these functions and never touch SQL or files directly.
#
# Quick check: python -m app.data_access.db

import json
import logging
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime
from functools import lru_cache

from app.common.config import PROJECT_ROOT, settings
from app.common.constants import (
    DEFAULT_TEAM, OPEN_STATUSES, TEAM_BY_CATEGORY, Category, EmployeeStatus, Priority, Status,
)

log = logging.getLogger(__name__)


class DataAccessError(Exception):
    pass


@contextmanager
def get_connection():
    if not settings.db_path.exists():
        raise DataAccessError(f"No database at {settings.db_path} - run scripts/seed_data.py first")

    conn = sqlite3.connect(settings.db_path)
    conn.row_factory = sqlite3.Row  # so we can do row["name"]
    conn.execute("PRAGMA foreign_keys = ON")  # sqlite has this off by default!
    try:
        yield conn
        conn.commit()
    except sqlite3.Error as e:
        conn.rollback()
        log.error("DB error: %s", e)
        raise DataAccessError(str(e)) from e
    finally:
        conn.close()


# --- employees ---

def get_employee(employee_id):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM employees WHERE employee_id = ?",
            (employee_id.strip().upper(),),
        ).fetchone()
    return dict(row) if row else None


def get_employee_by_email(email):
    with get_connection() as conn:
        row = conn.execute(
            "SELECT * FROM employees WHERE email = ? COLLATE NOCASE",
            (email.strip(),),
        ).fetchone()
    return dict(row) if row else None


def list_employees(department=None, active_only=False):
    sql = "SELECT * FROM employees WHERE 1=1"
    params = []
    if department:
        sql += " AND department = ? COLLATE NOCASE"
        params.append(department.strip())
    if active_only:
        sql += " AND status = ?"
        params.append(EmployeeStatus.ACTIVE.value)

    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql + " ORDER BY employee_id", params).fetchall()]


# --- tickets ---

def find_tickets(employee_id=None, ticket_id=None, category=None, keyword=None, open_only=False):
    # build the query from whichever filters we got.
    # values always go in as ? params, never pasted into the SQL string
    sql = "SELECT * FROM tickets WHERE 1=1"
    params = []

    if employee_id:
        sql += " AND employee_id = ?"
        params.append(employee_id.strip().upper())
    if ticket_id:
        sql += " AND ticket_id = ?"
        params.append(ticket_id.strip().upper())
    if category:
        sql += " AND category = ?"
        params.append(category.strip().lower())
    if keyword:
        sql += " AND (summary LIKE ? OR description LIKE ?)"
        params += [f"%{keyword.strip()}%"] * 2
    if open_only:
        sql += " AND status IN (?, ?)"
        params += OPEN_STATUSES

    sql += " ORDER BY created_at DESC"

    with get_connection() as conn:
        return [dict(r) for r in conn.execute(sql, params).fetchall()]


def find_open_ticket(employee_id, category):
    """Used for the duplicate check before creating a ticket."""
    tickets = find_tickets(employee_id=employee_id, category=category, open_only=True)
    return tickets[0] if tickets else None


def insert_ticket(employee_id, category, summary, description="", priority=Priority.MEDIUM.value):
    category = category.strip().lower()
    priority = priority.strip().capitalize()

    # check here for a friendly message; schema.sql's CHECK rules are the backup
    if category not in [c.value for c in Category]:
        raise DataAccessError(f"Unknown category '{category}'")
    if priority not in [p.value for p in Priority]:
        raise DataAccessError(f"Unknown priority '{priority}'")

    now = datetime.now().strftime("%Y-%m-%d %H:%M")

    try:
        with get_connection() as conn:
            # insert with a throwaway id first, then use the autoincrement number
            # to make the real one (INC-1044 etc). Same transaction, so it's safe.
            cur = conn.execute(
                """INSERT INTO tickets (ticket_id, employee_id, category, summary, description,
                                        priority, status, assigned_team, created_at, updated_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (f"TMP-{uuid.uuid4().hex}", employee_id.strip().upper(), category,
                 summary.strip(), description.strip(), priority, Status.OPEN.value,
                 TEAM_BY_CATEGORY.get(category, DEFAULT_TEAM), now, now),
            )
            ticket_id = f"INC-{cur.lastrowid}"
            conn.execute("UPDATE tickets SET ticket_id = ? WHERE id = ?", (ticket_id, cur.lastrowid))
            row = conn.execute("SELECT * FROM tickets WHERE id = ?", (cur.lastrowid,)).fetchone()
    except DataAccessError as e:
        # the schema's CHECK / FOREIGN KEY rules caught something
        if "CHECK" in str(e):
            raise DataAccessError(f"Ticket breaks a database rule: {e}") from e
        if "FOREIGN KEY" in str(e):
            raise DataAccessError(f"Employee {employee_id} doesn't exist") from e
        raise

    log.info("Created %s for %s", ticket_id, employee_id)
    return dict(row)


def add_ticket_note(ticket_id, note):
    """Append a dated note to the ticket's description, e.g. extra details from the user."""
    now = datetime.now().strftime("%Y-%m-%d %H:%M")
    ticket_id = ticket_id.strip().upper()
    with get_connection() as conn:
        cur = conn.execute(
            """UPDATE tickets
               SET description = description || ? , updated_at = ?
               WHERE ticket_id = ?""",
            (f"\n\n[Update {now}] {note.strip()}", now, ticket_id),
        )
        if cur.rowcount == 0:
            raise DataAccessError(f"No ticket {ticket_id}")
        row = conn.execute("SELECT * FROM tickets WHERE ticket_id = ?", (ticket_id,)).fetchone()

    log.info("Added a note to %s", ticket_id)
    return dict(row)


# --- knowledge base ---

def parse_front_matter(text):
    """Split an article into (header dict, body). Header = the key: value lines between the --- lines."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text

    meta = {}
    for i, line in enumerate(lines[1:], start=1):
        if line.strip() == "---":
            return meta, "\n".join(lines[i + 1:]).strip()
        key, _, value = line.partition(":")
        meta[key.strip()] = value.strip()
    return meta, ""


@lru_cache  # files don't change while the app runs, so only read them once
def load_kb_articles():
    if not settings.kb_dir.is_dir():
        raise DataAccessError(f"KB folder not found: {settings.kb_dir}")

    articles = []
    for path in sorted(settings.kb_dir.glob("*.md")):
        meta, body = parse_front_matter(path.read_text(encoding="utf-8"))
        if "id" not in meta:
            log.warning("Skipping %s, no id in header", path.name)
            continue
        articles.append({
            "id": meta["id"],
            "title": meta.get("title", ""),
            "category": meta.get("category", ""),
            "tags": [t.strip() for t in meta.get("tags", "").split(",") if t.strip()],
            "body": body,
            "source": _source_path(path),
        })
    return articles


def _source_path(path):
    # shown to users as the reference, e.g. data/kb/KB-004-vpn-password-reset.md
    try:
        return path.relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return path.name


# --- system status ---

def get_system_status(service=None):
    try:
        data = json.loads(settings.system_status_path.read_text(encoding="utf-8"))
    except (FileNotFoundError, json.JSONDecodeError) as e:
        raise DataAccessError(f"Can't read system status file: {e}") from e

    services = data.get("services", [])
    if service:
        # loose match so "wifi" finds "Wi-Fi"
        wanted = _letters_only(service)
        services = [s for s in services if wanted in _letters_only(s["service"])]
    return {"last_updated": data.get("last_updated"), "services": services}


def _letters_only(text):
    return "".join(c for c in text.lower() if c.isalnum())


if __name__ == "__main__":
    from app.common.logging_config import setup_logging
    setup_logging()

    # read-only checks, so the demo data doesn't change. print() here because
    # showing the results IS the point of this block
    print(get_employee("emp1024"))
    print(get_employee("EMP9999"))

    print("\nEMP1024 tickets:")
    for t in find_tickets(employee_id="EMP1024"):
        print(" ", t["ticket_id"], t["status"], "-", t["summary"])

    print("\nlaptop keyword:", [t["ticket_id"] for t in find_tickets("EMP1024", keyword="laptop")])
    print("open VPN ticket for EMP1027:", (find_open_ticket("EMP1027", "network_vpn") or {}).get("ticket_id"))
    print("open VPN ticket for EMP1024:", find_open_ticket("EMP1024", "network_vpn"))

    kb = load_kb_articles()
    print(f"\n{len(kb)} KB articles, e.g. {kb[3]['id']} - {kb[3]['title']}")
    print("\nemail status:", get_system_status("email"))
