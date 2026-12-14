"""Google Cloud Text-to-Speech via REST + API key.

tts:
  provider: google
  google:
    api_key: ${GOOGLE_TTS_API_KEY}
    voices:
      ru: ru-RU-Wavenet-A      # https://cloud.google.com/text-to-speech/docs/voices
      pl: pl-PL-Wavenet-F
    speaking_rate: 0.95
"""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any, Optional

import httpx

from yoto_common import request_with_retry
from yoto_common.tts import TTSProvider

DEFAULT_VOICES = {"ru": "ru-RU-Wavenet-A", "pl": "pl-PL-Wavenet-F"}
URL = "https://texttospeech.googleapis.com/v1/text:synthesize"


class GoogleTTS(TTSProvider):
    name = "google"
    default_concurrency = 4

    def __init__(self, options: dict[str, Any], work_dir: Path, http: Optional[httpx.Client] = None):
        super().__init__(options, work_dir)
        self._http = http or httpx.Client(timeout=30)

    def voice_id(self, lang: str) -> str:
        return {**DEFAULT_VOICES, **(self.options.get("voices") or {})}[lang]

    def cache_salt(self) -> str:
        return str(self.options.get("speaking_rate", ""))

    def _synthesize(self, text: str, lang: str, out_path: Path) -> None:
        api_key = self.options.get("api_key")
        if not api_key:
            raise RuntimeError("tts.google.api_key is not set")
        voice = self.voice_id(lang)
        body = {
            "input": {"text": text},
            "voice": {"languageCode": "-".join(voice.split("-")[:2]), "name": voice},
            "audioConfig": {
                "audioEncoding": "LINEAR16",
                "sampleRateHertz": 24000,
                "speakingRate": float(self.options.get("speaking_rate", 1.0)),
            },
        }
        retries = int(self.options.get("retries", 3))
        r = request_with_retry(
            lambda: self._http.post(URL, params={"key": api_key}, json=body, timeout=30),
            retries=retries,
            label=f"GoogleTTS ({voice})",
        )
        out_path.write_bytes(base64.b64decode(r.json()["audioContent"]))  # WAV incl. header
