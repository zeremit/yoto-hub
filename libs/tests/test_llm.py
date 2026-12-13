import json

import httpx
import pytest

from yoto_common.llm import BUILTIN, LLMProvider, create_llm


class FakeLLM(LLMProvider):
    name = "fake"

    def generate(self, system: str, prompt: str, json_mode: bool = False) -> str:
        return f"sys={system}|prompt={prompt}|json={json_mode}"


def test_registry_and_custom_provider():
    assert set(BUILTIN) == {"gemini", "openai"}
    llm = create_llm({"provider": f"{__name__}:FakeLLM", "options": {"k": 1}})
    assert isinstance(llm, FakeLLM)
    assert llm.options == {"k": 1}
    assert llm.generate("S", "P", json_mode=True) == "sys=S|prompt=P|json=True"


def test_gemini_request_and_response():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["key"] = req.headers.get("x-goog-api-key")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={
            "candidates": [{"content": {"parts": [{"text": '{"ok": true}'}]}}],
        })

    client = httpx.Client(transport=httpx.MockTransport(handler))
    llm = create_llm({"provider": "gemini", "gemini": {
        "api_key": "gkey", "model": "gemini-test", "thinking_level": "low",
    }}, http=client)
    out = llm.generate("be kind", "hi", json_mode=True)
    assert out == '{"ok": true}'
    assert seen["url"].endswith("/models/gemini-test:generateContent")
    assert seen["key"] == "gkey"
    assert seen["body"]["generationConfig"]["responseMimeType"] == "application/json"
    assert seen["body"]["generationConfig"]["thinkingConfig"] == {"thinkingLevel": "low"}
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "be kind"


def test_gemini_requires_api_key():
    llm = create_llm({"provider": "gemini", "gemini": {}})
    with pytest.raises(RuntimeError, match="api_key"):
        llm.generate("s", "p")


def test_openai_request_and_ollama_no_key():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        seen["auth"] = req.headers.get("authorization")
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": "hello"}}],
        })

    client = httpx.Client(transport=httpx.MockTransport(handler))
    llm = create_llm({
        "provider": "openai",
        "openai": {"base_url": "http://mac.local:11434/v1/", "model": "qwen2.5"},
    }, http=client)
    assert llm.generate("sys", "usr", json_mode=True) == "hello"
    assert seen["url"] == "http://mac.local:11434/v1/chat/completions"
    assert seen["auth"] is None
    assert seen["body"]["response_format"] == {"type": "json_object"}


def test_openai_cloud_requires_api_key():
    llm = create_llm({"provider": "openai", "openai": {}})
    with pytest.raises(RuntimeError, match="api_key"):
        llm.generate("s", "p")


def test_empty_model_falls_back_to_default():
    seen = {}

    def handler(req: httpx.Request) -> httpx.Response:
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "ok"}]}}]})

    client = httpx.Client(transport=httpx.MockTransport(handler))
    llm = create_llm({"provider": "gemini", "gemini": {"api_key": "k", "model": ""}}, http=client)
    assert llm.generate("s", "p") == "ok"
    assert "/models/gemini-3.8-flash:generateContent" in seen["url"]
