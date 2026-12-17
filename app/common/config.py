# Settings for the whole project. Everything is read from .env so nothing
# is hard-coded. Run `python -m app.common.config` to see what got loaded.

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

from app.common.constants import LLMProvider

PROJECT_ROOT = Path(__file__).resolve().parents[2]  # app/common/config.py -> project folder
load_dotenv(PROJECT_ROOT / ".env")


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Settings:
    llm_provider: str
    llm_temperature: float
    openai_api_key: str
    openai_model: str
    ollama_model: str
    ollama_base_url: str
    max_tool_steps: int
    kb_top_k: int
    kb_min_score: float
    support_email: str
    db_path: Path
    kb_dir: Path
    system_status_path: Path
    log_level: str
    log_file: Path


def _env(name, default):
    return os.getenv(name, default).strip()


def _path(name, default):
    # relative paths are taken from the project folder, so it doesn't matter
    # where you start the app from
    p = Path(_env(name, default))
    return p if p.is_absolute() else PROJECT_ROOT / p


def load_settings():
    try:
        s = Settings(
            llm_provider=_env("LLM_PROVIDER", LLMProvider.OPENAI.value).lower(),
            llm_temperature=float(_env("LLM_TEMPERATURE", "0")),
            openai_api_key=_env("OPENAI_API_KEY", ""),
            openai_model=_env("OPENAI_MODEL", "gpt-4o-mini"),
            ollama_model=_env("OLLAMA_MODEL", "llama3.1:8b"),
            ollama_base_url=_env("OLLAMA_BASE_URL", "http://localhost:11434"),
            max_tool_steps=int(_env("MAX_TOOL_STEPS", "5")),
            kb_top_k=int(_env("KB_TOP_K", "3")),
            kb_min_score=float(_env("KB_MIN_SCORE", "3.0")),
            support_email=_env("SUPPORT_EMAIL", "it.servicedesk@example.com"),
            db_path=_path("DB_PATH", "data/it_support.db"),
            kb_dir=_path("KB_DIR", "data/kb"),
            system_status_path=_path("SYSTEM_STATUS_PATH", "data/system_status.json"),
            log_level=_env("LOG_LEVEL", "INFO").upper(),
            log_file=_path("LOG_FILE", "logs/app.log"),
        )
    except ValueError as e:
        raise ConfigError(f"Bad number in .env: {e}")

    allowed = [p.value for p in LLMProvider]
    if s.llm_provider not in allowed:
        raise ConfigError(f"LLM_PROVIDER should be one of {allowed} (got '{s.llm_provider}')")
    if s.max_tool_steps < 1 or s.kb_top_k < 1:
        raise ConfigError("MAX_TOOL_STEPS and KB_TOP_K need to be at least 1")
    return s


def validate_llm_settings(s):
    # Only checked when we actually call the LLM - the seed script etc.
    # should still work without an API key.
    if s.llm_provider == LLMProvider.OPENAI.value and (not s.openai_api_key or s.openai_api_key.startswith("sk-your")):
        raise ConfigError("LLM_PROVIDER is openai but OPENAI_API_KEY isn't set in .env")


settings = load_settings()


if __name__ == "__main__":
    validate_llm_settings(settings)
    for key, value in vars(settings).items():
        if key == "openai_api_key":
            value = "****" + value[-4:] if value else "(not set)"
        print(f"{key:20} {value}")
