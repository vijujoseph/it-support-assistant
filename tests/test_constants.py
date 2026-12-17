import pytest

from app.common.config import PROJECT_ROOT
from app.common.constants import Category, EmployeeStatus, Priority, Status
from app.data_access import db

SCHEMA = (PROJECT_ROOT / "data" / "schema.sql").read_text(encoding="utf-8")


@pytest.mark.parametrize("value", [e.value for e in (*Category, *Priority, *Status, *EmployeeStatus)])
def test_schema_allows_every_constant(value):
    # if this fails, a value was added to app/common/constants.py but not to schema.sql
    assert f"'{value}'" in SCHEMA


@pytest.mark.parametrize("category", list(Category))
def test_can_create_ticket_in_every_category(test_db, category):
    t = db.insert_ticket("EMP1024", category.value, "Test ticket")
    assert t["category"] == category.value


def test_sample_tickets_only_use_known_values(test_db):
    for t in db.find_tickets():
        assert t["category"] in [c.value for c in Category]
        assert t["priority"] in [p.value for p in Priority]
        assert t["status"] in [s.value for s in Status]
