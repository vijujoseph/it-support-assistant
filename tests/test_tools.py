import pytest

from app.agent.results import cited_articles
from app.agent.tools import TOOLS, TOOLS_BY_NAME, run_tool
from app.common.config import PROJECT_ROOT
from app.common.constants import Category, ErrorCode, ToolName

KB = ToolName.KNOWLEDGE_SEARCH.value
LOOKUP = ToolName.TICKET_LOOKUP.value
CREATE = ToolName.CREATE_TICKET.value
EMPLOYEE = ToolName.EMPLOYEE_LOOKUP.value
STATUS = ToolName.SYSTEM_STATUS.value


def article_ids(result):
    return [a["id"] for a in result["data"]["articles"]]


# --- general ---

def test_every_tool_name_is_a_constant():
    assert set(TOOLS_BY_NAME) == {t.value for t in ToolName}
    assert all(t.description for t in TOOLS)  # the LLM needs a description


def test_llm_sees_allowed_categories():
    # what bind_tools() will send to the LLM for create_ticket
    schema = TOOLS_BY_NAME[CREATE].tool_call_schema.model_json_schema()
    assert all(c.value in str(schema) for c in Category)


def test_unknown_tool():
    assert run_tool("delete_everything", {})["error_code"] == ErrorCode.UNKNOWN_TOOL.value


# --- knowledge_search ---

@pytest.mark.parametrize("query, expected", [
    ("How do I reset my VPN password?", "KB-004"),
    ("VPN keeps disconnecting", "KB-003"),
    ("printer offline", "KB-006"),
    ("new phone no MFA prompt", "KB-002"),
])
def test_kb_finds_right_article(test_db, query, expected):
    result = run_tool(KB, {"query": query})
    assert result["ok"]
    assert article_ids(result)[0] == expected


def test_kb_no_match(test_db):
    result = run_tool(KB, {"query": "quantum flux capacitor"})
    assert result["ok"]
    assert result["data"]["articles"] == []


def test_kb_ignores_weak_matches(test_db):
    # only "office" matches (in the Wi-Fi article) - that's not an answer
    result = run_tool(KB, {"query": "apply vacation from office portal"})
    assert article_ids(result) == []
    assert "ticket" in result["data"]["note"]


def test_kb_articles_name_their_source_file(test_db):
    article = run_tool(KB, {"query": "How do I reset my VPN password?"})["data"]["articles"][0]
    assert article["source"] == "data/kb/KB-004-vpn-password-reset.md"
    assert (PROJECT_ROOT / article["source"]).is_file()


def test_cited_articles_only_lists_what_the_answer_used(test_db):
    result = run_tool(KB, {"query": "How do I reset my VPN password?"})
    assert len(article_ids(result)) > 1
    answer = "**From the knowledge base: KB-004 - Reset your VPN password**\n1. Open the portal..."
    cited = cited_articles(answer, [(KB, result)])
    assert [a["id"] for a in cited] == ["KB-004"]
    assert cited[0]["title"] and cited[0]["source"].endswith(".md")


def test_cited_articles_ignores_ids_no_tool_returned(test_db):
    # the model mentioning an article doesn't make it a source - it has to come from the search
    assert cited_articles("See KB-009 for that.", []) == []
    assert cited_articles("See KB-009.", [(KB, run_tool(KB, {"query": "printer offline"}))]) == []


def test_kb_query_too_short(test_db):
    assert run_tool(KB, {"query": "a"})["error_code"] == ErrorCode.INVALID_INPUT.value


# --- employee_lookup ---

def test_employee_lookup(test_db):
    result = run_tool(EMPLOYEE, {"employee_id": " emp1024 "})
    assert result["ok"]
    assert result["data"]["name"] == "Alex Morgan"


def test_employee_lookup_by_email(test_db):
    result = run_tool(EMPLOYEE, {"email": " Alex.Morgan@Example.com "})
    assert result["data"]["employee_id"] == "EMP1024"


def test_employee_lookup_needs_id_or_email(test_db):
    assert run_tool(EMPLOYEE, {})["error_code"] == ErrorCode.INVALID_INPUT.value
    assert run_tool(EMPLOYEE, {"email": "not-an-email"})["error_code"] == ErrorCode.INVALID_INPUT.value


def test_employee_not_found(test_db):
    assert run_tool(EMPLOYEE, {"employee_id": "EMP9999"})["error_code"] == ErrorCode.EMPLOYEE_NOT_FOUND.value


def test_employee_bad_format(test_db):
    # "1024" doesn't match EMP#### so it never reaches the database
    assert run_tool(EMPLOYEE, {"employee_id": "1024"})["error_code"] == ErrorCode.INVALID_INPUT.value


# --- ticket_lookup ---

def test_ticket_lookup_by_keyword(test_db):
    result = run_tool(LOOKUP, {"employee_id": "EMP1024", "keyword": "battery"})
    assert result["data"]["count"] == 1
    assert result["data"]["tickets"][0]["ticket_id"] == "INC-1031"


def test_ticket_lookup_needs_employee_or_ticket(test_db):
    result = run_tool(LOOKUP, {"keyword": "vpn"})
    assert result["error_code"] == ErrorCode.INVALID_INPUT.value


def test_ticket_lookup_unknown_ticket(test_db):
    assert run_tool(LOOKUP, {"ticket_id": "inc-9999"})["error_code"] == ErrorCode.NOT_FOUND.value


def test_ticket_lookup_no_tickets_is_ok(test_db):
    result = run_tool(LOOKUP, {"employee_id": "EMP1024", "category": "network_vpn"})
    assert result["ok"]
    assert result["data"]["count"] == 0


# --- create_ticket ---

NEW_VPN_TICKET = {
    "employee_id": "EMP1024",
    "category": "network_vpn",
    "summary": "VPN fails to connect from home",
}


def test_create_ticket(test_db):
    result = run_tool(CREATE, NEW_VPN_TICKET)
    assert result["ok"]
    assert result["data"]["ticket_id"] == "INC-1044"
    assert result["data"]["assigned_team"] == "Network Support"


def test_create_ticket_blocks_duplicate(test_db):
    run_tool(CREATE, NEW_VPN_TICKET)
    again = run_tool(CREATE, NEW_VPN_TICKET)
    assert again["error_code"] == ErrorCode.DUPLICATE_TICKET.value
    assert again["data"]["ticket_id"] == "INC-1044"  # tells us which ticket already exists


def test_create_ticket_existing_duplicate_in_sample_data(test_db):
    result = run_tool(CREATE, {**NEW_VPN_TICKET, "employee_id": "EMP1027"})
    assert result["data"]["ticket_id"] == "INC-1032"


def test_create_ticket_inactive_employee(test_db):
    result = run_tool(CREATE, {**NEW_VPN_TICKET, "employee_id": "EMP1050"})
    assert result["error_code"] == ErrorCode.EMPLOYEE_INACTIVE.value


def test_create_ticket_unknown_employee(test_db):
    result = run_tool(CREATE, {**NEW_VPN_TICKET, "employee_id": "EMP9999"})
    assert result["error_code"] == ErrorCode.EMPLOYEE_NOT_FOUND.value


@pytest.mark.parametrize("bad", [
    {"category": "coffee_machine"},
    {"summary": "VPN"},          # too short
    {"priority": "Urgent!!"},
])
def test_create_ticket_rejects_bad_input(test_db, bad):
    result = run_tool(CREATE, {**NEW_VPN_TICKET, **bad})
    assert result["error_code"] == ErrorCode.INVALID_INPUT.value


def test_create_ticket_missing_field(test_db):
    result = run_tool(CREATE, {"employee_id": "EMP1024", "category": "hardware"})
    assert result["error_code"] == ErrorCode.INVALID_INPUT.value
    assert "summary" in result["error"]


# --- system_status ---

def test_system_status_email_outage(test_db):
    service = run_tool(STATUS, {"service": "email"})["data"]["services"][0]
    assert service["status"] == "degraded"


def test_system_status_all(test_db):
    assert len(run_tool(STATUS, {})["data"]["services"]) == 6


def test_system_status_tells_the_model_not_to_repeat_the_list(test_db):
    # the UI draws the list, so the result asks the model to mention only the problems
    assert "Don't list the services again" in run_tool(STATUS, {})["data"]["note"]


def test_system_status_unknown_service(test_db):
    result = run_tool(STATUS, {"service": "teleporter"})
    assert result["error_code"] == ErrorCode.NOT_FOUND.value
    assert "VPN" in result["error"]  # lists the services that do exist


# --- errors inside a tool don't crash ---

def test_missing_database_is_reported_not_raised(tmp_path, monkeypatch):
    from dataclasses import replace
    from app.data_access import db

    monkeypatch.setattr(db, "settings", replace(db.settings, db_path=tmp_path / "missing.db"))
    result = run_tool(EMPLOYEE, {"employee_id": "EMP1024"})
    assert result["error_code"] == ErrorCode.DATA_ERROR.value


# --- add_ticket_note ---

NOTE = ToolName.ADD_TICKET_NOTE.value


def test_add_note_to_own_open_ticket(test_db):
    result = run_tool(NOTE, {"ticket_id": "INC-1031", "employee_id": "EMP1024", "note": "Screen is broken too"})
    assert result["ok"]
    assert result["data"]["description"].endswith("Screen is broken too")
    assert "[Update " in result["data"]["description"]


def test_cannot_add_note_to_closed_ticket(test_db):
    # INC-1035 is Resolved
    result = run_tool(NOTE, {"ticket_id": "INC-1035", "employee_id": "EMP1024", "note": "It's back again"})
    assert result["error_code"] == ErrorCode.TICKET_CLOSED.value


def test_cannot_add_note_to_someone_elses_ticket(test_db):
    # INC-1032 belongs to EMP1027
    result = run_tool(NOTE, {"ticket_id": "INC-1032", "employee_id": "EMP1024", "note": "Hello there"})
    assert result["error_code"] == ErrorCode.NOT_FOUND.value


def test_add_note_needs_a_known_user(test_db):
    result = run_tool(NOTE, {"ticket_id": "INC-1031", "note": "Screen is broken too"})
    assert result["error_code"] == ErrorCode.NOT_ALLOWED.value
