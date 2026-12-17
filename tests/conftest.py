from dataclasses import replace

import pytest

from app.common.config import settings
from app.data_access import db, seed


@pytest.fixture
def test_db(tmp_path, monkeypatch):
    """A freshly seeded database in a temp folder, so tests never touch data/it_support.db."""
    test_settings = replace(settings, db_path=tmp_path / "test.db")
    monkeypatch.setattr(db, "settings", test_settings)
    monkeypatch.setattr(seed, "settings", test_settings)

    seed.seed_database()
    db.load_kb_articles.cache_clear()
    return test_settings.db_path
