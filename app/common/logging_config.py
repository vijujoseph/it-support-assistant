# Call setup_logging() once at the start of any entry point (app, runner, scripts).
# Every module then just does:  log = logging.getLogger(__name__)

import logging

from app.common.config import settings


def setup_logging(console=True):
    # console=False -> log file only (used by the chat CLI, so logs don't mix with the chat)
    root = logging.getLogger()
    if root.handlers:  # already set up (streamlit re-runs the script on every click)
        return

    settings.log_file.parent.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)-7s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S")

    logfile = logging.FileHandler(settings.log_file, encoding="utf-8")
    logfile.setFormatter(fmt)
    root.addHandler(logfile)

    if console:
        stream = logging.StreamHandler()
        stream.setFormatter(fmt)
        root.addHandler(stream)

    root.setLevel(settings.log_level)

    # these libraries are chatty at INFO level
    for noisy in ("httpx", "httpx2", "httpcore", "openai", "urllib3"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
