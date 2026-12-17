from dataclasses import replace

import pytest

from app.data_access import db, seed
from app.data_access.db import DataAccessError


# --- employees ---

def test_get_employee(test_db):
    emp = db.get_employee("EMP1024")
    assert emp["name"] == "Alex Morgan"
    assert emp["department"] == "Finance"


def test_get_employee_ignores_case_and_spaces(test_db):
    assert db.get_employee("  emp1024 ")["employee_id"] == "EMP1024"


def test_get_employee_by_email(test_db):
    assert db.get_employee_by_email(" Alex.Morgan@Example.com ")["employee_id"] == "EMP1024"
    assert db.get_employee_by_email("nobody@example.com") is None


def test_unknown_employee_returns_none(test_db):
    assert db.get_employee("EMP9999") is None


def test_list_employees(test_db):
    rows = seed.read_csv("employees.csv")
    assert len(db.list_employees()) == len(rows)
    assert len(db.list_employees(active_only=True)) == len(rows) - 1  # EMP1050 is inactive
    finance = [e["employee_id"] for e in db.list_employees(department="finance")]
    assert finance == ["EMP1024", "EMP1036"]


# --- tickets ---

def test_find_tickets_for_employee(test_db):
    ids = [t["ticket_id"] for t in db.find_tickets(employee_id="EMP1024")]
    assert ids == ["INC-1031", "INC-1035"]  # newest first


def test_find_tickets_by_keyword(test_db):
    tickets = db.find_tickets(employee_id="EMP1024", keyword="battery")
    assert [t["ticket_id"] for t in tickets] == ["INC-1031"]
    assert tickets[0]["status"] == "In Progress"


def test_keyword_also_searches_description(test_db):
    # "laptop" is in INC-1031's summary and in INC-1035's description
    ids = [t["ticket_id"] for t in db.find_tickets(employee_id="EMP1024", keyword="laptop")]
    assert ids == ["INC-1031", "INC-1035"]


def test_find_ticket_by_id(test_db):
    assert db.find_tickets(ticket_id="inc-1032")[0]["employee_id"] == "EMP1027"


def test_open_only_skips_resolved(test_db):
    statuses = {t["status"] for t in db.find_tickets(employee_id="EMP1024", open_only=True)}
    assert statuses == {"In Progress"}


def test_duplicate_check(test_db):
    assert db.find_open_ticket("EMP1027", "network_vpn")["ticket_id"] == "INC-1032"
    assert db.find_open_ticket("EMP1024", "network_vpn") is None


def test_insert_ticket(test_db):
    t = db.insert_ticket("EMP1024", "network_vpn", "VPN not connecting", priority="high")

    assert t["ticket_id"] == "INC-1044"
    assert t["status"] == "Open"
    assert t["priority"] == "High"
    assert t["assigned_team"] == "Network Support"
    # and now the duplicate check should find it
    assert db.find_open_ticket("EMP1024", "network_vpn")["ticket_id"] == "INC-1044"


def test_ticket_numbers_keep_going_up(test_db):
    first = db.insert_ticket("EMP1024", "printer", "Printer jam")
    second = db.insert_ticket("EMP1008", "software", "Need Python installed")
    assert (first["ticket_id"], second["ticket_id"]) == ("INC-1044", "INC-1045")


def test_insert_rejects_bad_category(test_db):
    with pytest.raises(DataAccessError, match="category"):
        db.insert_ticket("EMP1024", "coffee_machine", "Out of coffee")


def test_insert_rejects_unknown_employee(test_db):
    with pytest.raises(DataAccessError, match="EMP9999"):
        db.insert_ticket("EMP9999", "hardware", "Broken screen")


def test_failed_insert_leaves_nothing_behind(test_db):
    with pytest.raises(DataAccessError):
        db.insert_ticket("EMP9999", "hardware", "Broken screen")
    assert len(db.find_tickets()) == 14


def test_missing_database_gives_clear_error(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "settings", replace(db.settings, db_path=tmp_path / "nope.db"))
    with pytest.raises(DataAccessError, match="seed_data"):
        db.get_employee("EMP1024")


# --- knowledge base ---

def test_kb_articles_load(test_db):
    articles = db.load_kb_articles()
    assert len(articles) == 10

    vpn = next(a for a in articles if a["id"] == "KB-004")
    assert "VPN" in vpn["title"]
    assert "password" in vpn["tags"]
    assert vpn["body"].startswith("## When to use this")  # header stripped off


# --- system status ---

def test_status_loose_match(test_db):
    assert db.get_system_status("wifi")["services"][0]["service"] == "Wi-Fi"


def test_email_outage(test_db):
    email = db.get_system_status("Email")["services"][0]
    assert email["status"] == "degraded"
    assert email["incident_id"] == "MAJ-07"


def test_unknown_service_returns_empty(test_db):
    assert db.get_system_status("teleporter")["services"] == []


def test_all_services_when_no_filter(test_db):
    assert len(db.get_system_status()["services"]) == 6
