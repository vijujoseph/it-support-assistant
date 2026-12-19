# Full conversations through the real graph with the mock LLM - the same flows
# as the demo, runnable without any API key.
import pytest

from app.agent import nodes
from app.agent.mock_llm import MockLLM
from app.agent.results import cited_articles
from app.agent.service import ChatService
from app.common.constants import DEFAULT_TEAM, Category, ConfirmAction, ToolName
from app.data_access import db


@pytest.fixture
def service(test_db, monkeypatch):
    monkeypatch.setattr(nodes, "get_agent_llm", lambda: MockLLM())
    return ChatService()


def tools_used(result):
    return [e.name for e in result.tool_events]


def test_multi_turn_conversation(service):
    # the multi-turn example: ask who they are, look them up, then check tickets
    r = service.send("t1", "I have a VPN issue")
    assert "employee ID" in r.answer

    r = service.send("t1", "EMP1024")
    assert tools_used(r) == [ToolName.EMPLOYEE_LOOKUP.value]
    assert "Alex Morgan" in r.answer and "existing tickets" in r.answer

    r = service.send("t1", "Yes")
    assert tools_used(r) == [ToolName.TICKET_LOOKUP.value]
    assert "INC-1031" in r.answer


def test_raise_and_confirm_ticket(service):
    service.send("t1", "I have a VPN issue")
    service.send("t1", "EMP1024")
    r = service.send("t1", "My printer is offline on floor 3, please raise a ticket")

    # the ticket is about this message, not the VPN one earlier
    assert r.pending_action["draft"]["category"] == "printer"
    assert "printer" in r.pending_action["draft"]["summary"].lower()
    assert r.pending_action["draft"]["employee_id"] == "EMP1024"

    r = service.answer_confirmation("t1", ConfirmAction.CONFIRM)
    assert "INC-1044" in r.answer
    assert db.find_tickets(ticket_id="INC-1044")[0]["employee_id"] == "EMP1024"


def test_grey_area_offers_a_ticket_for_the_service_desk(service):
    # an access card might not be IT - offer a ticket for triage instead of refusing
    from app.common.config import settings

    service.send("t1", "I'm EMP1024")
    r = service.send("t1", "My access card is broken")
    assert r.pending_action is None  # only offered, nothing drafted yet
    assert "raise a ticket" in r.answer
    assert settings.support_email in r.answer

    r = service.send("t1", "yes")
    draft = r.pending_action["draft"]
    # the mock files it by keyword ("access" -> account_access); either way it goes to the Service Desk
    assert draft["category"] in (Category.OTHER.value, Category.ACCOUNT_ACCESS.value)
    assert "access card" in draft["summary"].lower()

    r = service.answer_confirmation("t1", ConfirmAction.CONFIRM)
    assert db.find_tickets(ticket_id="INC-1044")[0]["assigned_team"] == DEFAULT_TEAM


def test_knowledge_question(service):
    r = service.send("t1", "How do I reset my VPN password?")
    assert tools_used(r) == [ToolName.KNOWLEDGE_SEARCH.value]
    assert "KB-004" in r.answer
    cited = cited_articles(r.answer, [(e.name, e.result) for e in r.tool_events])
    # the article used comes first; KB-001 is listed too because KB-004 says "see KB-001"
    assert cited[0]["source"] == "data/kb/KB-004-vpn-password-reset.md"


def test_outage_check(service):
    r = service.send("t1", "Is email down?")
    assert tools_used(r) == [ToolName.SYSTEM_STATUS.value]
    assert "MAJ-07" in r.answer


def test_status_answer_only_mentions_problems(service):
    # the UI shows every service with a badge, so the text shouldn't repeat the working ones
    r = service.send("t1", "What's the status of all services?")
    assert tools_used(r) == [ToolName.SYSTEM_STATUS.value]
    assert "Email" in r.answer and "HR Portal" in r.answer
    assert "VPN" not in r.answer and "Printing" not in r.answer


def test_duplicate_ticket(service):
    r = service.send("t1", "I'm EMP1027, my VPN keeps dropping, raise a ticket")
    assert r.pending_action is None
    assert "INC-1032" in r.answer


def test_identify_by_email_then_portal_problem(service):
    r = service.send("t1", "Hi, I'm alex.morgan@example.com")
    assert tools_used(r) == [ToolName.EMPLOYEE_LOOKUP.value]
    assert service.state("t1")["employee_id"] == "EMP1024"

    # the HR Portal is in maintenance in the sample data - that's the answer
    r = service.send("t1", "I am unable to apply vacation from the office portal")
    assert tools_used(r) == [ToolName.SYSTEM_STATUS.value]
    assert "CHG-112" in r.answer


def test_duplicate_offers_to_add_details(service):
    service.send("t1", "I'm EMP1024")  # identified first - notes need a confirmed user
    r = service.send("t1", "My laptop display is broken, please raise a ticket")
    assert "INC-1031" in r.answer and "add these details" in r.answer

    r = service.send("t1", "yes")
    assert r.pending_action["tool"] == ToolName.ADD_TICKET_NOTE.value
    assert r.pending_action["draft"]["ticket_id"] == "INC-1031"

    r = service.answer_confirmation("t1", ConfirmAction.CONFIRM)
    assert "INC-1031" in r.answer
    assert "display is broken" in db.find_tickets(ticket_id="INC-1031")[0]["description"]


@pytest.mark.parametrize("question", ["What's the weather in London tomorrow?", "How many leave days do I have left?"])
def test_out_of_scope_gives_support_email(service, question):
    from app.common.config import settings

    r = service.send("t1", question)
    assert "can't help" in r.answer
    assert settings.support_email in r.answer
