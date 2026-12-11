"""Pluggable LLM providers.

Built-in providers: "gemini" (Google AI Studio) and "openai" (any OpenAI-compatible
endpoint: OpenAI, DeepSeek, OpenRouter, Ollama).
Custom provider: `provider: "my_module:MyLLM"` — an LLMProvider subclass.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any, Optional

import httpx

from yoto_common import import_object

BUILTIN = {
    "gemini": "yoto_common.llm.gemini:GeminiLLM",
    "openai": "yoto_common.llm.openai:OpenAILLM",
}


class LLMProvider(ABC):
    """Text generation provider. Subclasses implement `generate`."""

    name = "base"

    def __init__(self, options: dict[str, Any], http: Optional[httpx.Client] = None):
        self.options = options
        self.http = http

    @abstractmethod
    def generate(self, system: str, prompt: str, json_mode: bool = False) -> str: ...


def create_llm(llm_config: dict[str, Any], http: Optional[httpx.Client] = None) -> LLMProvider:
    provider = llm_config.get("provider", "gemini")
    cls = import_object(BUILTIN.get(provider, provider))
    options = llm_config.get(provider, {}) if provider in BUILTIN else llm_config.get("options", {})
    return cls(options or {}, http=http)
