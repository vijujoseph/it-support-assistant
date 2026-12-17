# Returns the chat model picked by LLM_PROVIDER in .env.
# The rest of the agent only calls get_llm(), so switching models is a .env change.
#
#   openai -> gpt-4o-mini (needs OPENAI_API_KEY)
#   ollama -> llama3.1:8b running locally (free, needs `ollama serve`)
#   mock   -> rule-based stand-in, no model at all (see mock_llm.py)

import logging

from app.common.config import ConfigError, settings, validate_llm_settings
from app.common.constants import LLMProvider

log = logging.getLogger(__name__)


def get_llm():
    validate_llm_settings(settings)
    provider = settings.llm_provider

    if provider == LLMProvider.OPENAI.value:
        from langchain_openai import ChatOpenAI

        log.info("Using OpenAI model %s", settings.openai_model)
        return ChatOpenAI(
            model=settings.openai_model,
            temperature=settings.llm_temperature,
            api_key=settings.openai_api_key,
            timeout=30,
            max_retries=2,
        )

    if provider == LLMProvider.OLLAMA.value:
        from langchain_ollama import ChatOllama

        log.info("Using Ollama model %s at %s", settings.ollama_model, settings.ollama_base_url)
        return ChatOllama(
            model=settings.ollama_model,
            base_url=settings.ollama_base_url,
            temperature=settings.llm_temperature,
        )

    if provider == LLMProvider.MOCK.value:
        from app.agent.mock_llm import MockLLM

        log.info("Using the mock LLM (rule-based, no model)")
        return MockLLM()

    raise ConfigError(f"Unknown LLM_PROVIDER={provider}")


def describe_llm():
    """Short label for the UI, e.g. 'openai / gpt-4o-mini'."""
    model = {
        LLMProvider.OPENAI.value: settings.openai_model,
        LLMProvider.OLLAMA.value: settings.ollama_model,
    }.get(settings.llm_provider, "rule-based")
    return f"{settings.llm_provider} / {model}"
