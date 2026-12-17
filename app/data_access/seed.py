# Builds data/it_support.db from the CSV files in data/seed and sanity-checks
# the KB articles and system_status.json. Safe to re-run - it wipes the tables
# first, which is handy for resetting the demo.
#
# Run it with:  python scripts/seed_data.py

import csv
import json
import logging
import sqlite3
import sys

from app.common.config import PROJECT_ROOT, settings
from app.data_access.db import parse_front_matter

log = logging.getLogger(__name__)

SEED_DIR = PROJECT_ROOT / "data" / "seed"
SCHEMA_FILE = PROJECT_ROOT / "data" / "schema.sql"


def read_csv(name):
    with open(SEED_DIR / name, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def seed_database():
    employees = read_csv("employees.csv")
    tickets = read_csv("tickets.csv")
    for t in tickets:
        # INC-1031 -> row id 1031, so the next ticket sqlite creates is INC-1044
        t["id"] = int(t["ticket_id"].split("-")[1])

    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(settings.db_path)
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA_FILE.read_text(encoding="utf-8"))
        conn.executemany(
            """INSERT INTO employees VALUES
               (:employee_id, :name, :email, :department, :job_title, :location, :device, :status)""",
            employees,
        )
        conn.executemany(
            """INSERT INTO tickets VALUES
               (:id, :ticket_id, :employee_id, :category, :summary, :description, :priority,
                :status, :assigned_team, :created_at, :updated_at, :resolution_notes)""",
            tickets,
        )
        conn.commit()
        next_id = conn.execute("SELECT MAX(id) + 1 FROM tickets").fetchone()[0]
    except sqlite3.IntegrityError as e:
        log.error("A row in the CSV files breaks a rule in schema.sql: %s", e)
        sys.exit(1)
    finally:
        conn.close()

    log.info("Database created at %s", settings.db_path)
    log.info("Loaded %d employees, %d tickets (next new ticket: INC-%d)", len(employees), len(tickets), next_id)


def check_kb():
    ids = []
    for path in sorted(settings.kb_dir.glob("*.md")):
        meta, _ = parse_front_matter(path.read_text(encoding="utf-8"))
        missing = [f for f in ("id", "title", "category", "tags") if not meta.get(f)]
        if missing:
            log.error("%s is missing %s in its header", path.name, missing)
            sys.exit(1)
        ids.append(meta["id"])

    if not ids:
        log.error("No KB articles found in %s", settings.kb_dir)
        sys.exit(1)
    if len(ids) != len(set(ids)):
        log.error("Two KB articles have the same id")
        sys.exit(1)
    log.info("KB ok: %d articles", len(ids))


def check_system_status():
    data = json.loads(settings.system_status_path.read_text(encoding="utf-8"))
    for svc in data["services"]:
        if not (svc.get("service") and svc.get("status")):
            log.error("Incomplete entry in system_status.json: %s", svc)
            sys.exit(1)
    log.info("System status ok: %d services", len(data["services"]))


def run_all():
    seed_database()
    check_kb()
    check_system_status()
    log.info("Sample data ready")
