"""OpenAI-compatible chat completions provider (OpenAI, DeepSeek, Ollama, ...).

llm:
  provider: openai
  openai:
    api_key: ${OPENAI_API_KEY}
    base_url: https://api.openai.com/v1
    model: gpt-4o-mini
    temperature: 0.9
    timeout: 90
"""

from __future__ import annotations

from typing import Any

import httpx

from yoto_common import request_with_retry
from yoto_common.llm import LLMProvider

DEFAULT_BASE_URL = "https://api.openai.com/v1"
DEFAULT_MODEL = "gpt-4o-mini"


class OpenAILLM(LLMProvider):
    name = "openai"
    default_model = DEFAULT_MODEL

    def generate(self, system: str, prompt: str, json_mode: bool = False) -> str:
        base_url = str(self.options.get("base_url") or DEFAULT_BASE_URL).rstrip("/")
        api_key = self.options.get("api_key", "")
        if not api_key and "api.openai.com" in base_url:
            raise RuntimeError("llm.openai.api_key is not set")

        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})

        body: dict[str, Any] = {
            "model": self.options.get("model") or DEFAULT_MODEL,
            "messages": messages,
            "temperature": float(self.options.get("temperature", 0.9)),
        }
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        url = f"{base_url}/chat/completions"
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        timeout = float(self.options.get("timeout", 90))
        retries = int(self.options.get("retries", 3))
        post = self.http.post if self.http is not None else httpx.post
        r = request_with_retry(
            lambda: post(url, headers=headers, json=body, timeout=timeout),
            retries=retries,
            label=f"OpenAI ({body['model']})",
        )
        return r.json()["choices"][0]["message"]["content"].strip()
