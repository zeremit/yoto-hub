"""Google Gemini API provider (Google AI Studio key).

llm:
  provider: gemini
  gemini:
    api_key: ${GEMINI_API_KEY}
    model: gemini-3.8-flash
    thinking_level: low
    temperature: 0.9
    timeout: 90
"""

from __future__ import annotations

from typing import Any

import httpx

from yoto_common import request_with_retry
from yoto_common.llm import LLMProvider

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
DEFAULT_MODEL = "gemini-3.8-flash"


class GeminiLLM(LLMProvider):
    name = "gemini"
    default_model = DEFAULT_MODEL

    def generate(self, system: str, prompt: str, json_mode: bool = False) -> str:
        api_key = self.options.get("api_key")
        if not api_key:
            raise RuntimeError("llm.gemini.api_key is not set")
        model = self.options.get("model") or DEFAULT_MODEL
        gen_cfg: dict[str, Any] = {"temperature": float(self.options.get("temperature", 0.9))}
        if self.options.get("thinking_level"):
            gen_cfg["thinkingConfig"] = {"thinkingLevel": str(self.options["thinking_level"])}
        if json_mode:
            gen_cfg["responseMimeType"] = "application/json"
        body: dict[str, Any] = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": gen_cfg,
        }
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}

        url = f"{BASE_URL}/models/{model}:generateContent"
        timeout = float(self.options.get("timeout", 45))
        retries = int(self.options.get("retries", 3))
        headers = {"x-goog-api-key": api_key}
        post = self.http.post if self.http is not None else httpx.post
        r = request_with_retry(
            lambda: post(url, headers=headers, json=body, timeout=timeout),
            retries=retries,
            label=f"Gemini ({model})",
        )
        data = r.json()
        parts = data["candidates"][0]["content"]["parts"]
        return "".join(p.get("text", "") for p in parts).strip()
