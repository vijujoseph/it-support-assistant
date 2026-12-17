import sqlite3

from app.data_access import seed


def count(db_path, table):
    with sqlite3.connect(db_path) as conn:
        return conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def test_seed_loads_all_rows(test_db):
    assert count(test_db, "employees") == len(seed.read_csv("employees.csv"))
    assert count(test_db, "tickets") == len(seed.read_csv("tickets.csv"))


def test_seed_can_be_rerun(test_db):
    # running it again should reset, not duplicate
    seed.seed_database()
    assert count(test_db, "tickets") == 14


def test_kb_and_status_files_are_valid():
    # these exit the script if anything is wrong
    seed.check_kb()
    seed.check_system_status()
