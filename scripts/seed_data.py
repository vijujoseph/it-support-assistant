# Rebuild the sample database and check the data files.
#   python scripts/seed_data.py

from app.common.logging_config import setup_logging
from app.data_access.seed import run_all

if __name__ == "__main__":
    setup_logging()
    run_all()
