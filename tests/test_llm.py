# Offline tests - nothing here calls OpenAI.
from dataclasses import replace

import pytest
from langchain_openai import ChatOpenAI

from app.agent import llm as llm_module
from app.agent.tools import TOOLS
from app.common.config import ConfigError
from app.common.constants import LLMProvider, ToolName


def use_settings(monkeypatch, **changes):
    monkeypatch.setattr(llm_module, "settings", replace(llm_module.settings, **changes))


def test_openai_model(monkeypatch):
    use_settings(monkeypatch, llm_provider=LLMProvider.OPENAI.value, openai_api_key="sk-test-123")
    model = llm_module.get_llm()
    assert isinstance(model, ChatOpenAI)
    assert model.temperature == llm_module.settings.llm_temperature


def test_openai_without_key_fails_clearly(monkeypatch):
    use_settings(monkeypatch, llm_provider=LLMProvider.OPENAI.value, openai_api_key="")
    with pytest.raises(ConfigError, match="OPENAI_API_KEY"):
        llm_module.get_llm()


def test_bind_tools_sends_all_five_tools(monkeypatch):
    use_settings(monkeypatch, llm_provider=LLMProvider.OPENAI.value, openai_api_key="sk-test-123")
    bound = llm_module.get_llm().bind_tools(TOOLS)
    names = {t["function"]["name"] for t in bound.kwargs["tools"]}
    assert names == {t.value for t in ToolName}


def test_ollama_model(monkeypatch):
    from langchain_ollama import ChatOllama

    # building the client doesn't contact Ollama, so this works without it running
    use_settings(monkeypatch, llm_provider=LLMProvider.OLLAMA.value)
    model = llm_module.get_llm()
    assert isinstance(model, ChatOllama)
    assert model.model == llm_module.settings.ollama_model


def test_mock_model_needs_no_key(monkeypatch):
    from app.agent.mock_llm import MockLLM

    use_settings(monkeypatch, llm_provider=LLMProvider.MOCK.value, openai_api_key="")
    assert isinstance(llm_module.get_llm(), MockLLM)
