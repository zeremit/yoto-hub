import os
import time
import wave
from pathlib import Path

import pytest

from yoto_common import prune_old_files
from yoto_common.audio import Segment, segments_to_text, silence
from yoto_common.tts import BUILTIN, TTSProvider, create_provider
from yoto_common.tts.piper import voice_url


class CountingTTS(TTSProvider):
    """Test provider: writes 0.1 s of silence and counts calls."""

    name = "counting"
    calls = 0

    def _synthesize(self, text, lang, out_path):
        CountingTTS.calls += 1
        with wave.open(str(out_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(22050)
            wf.writeframes(b"\x00\x00" * 2205)


def test_builtin_registry_points_to_importable_classes():
    assert set(BUILTIN) == {"piper", "google"}
    gp = create_provider({"provider": "google", "google": {"api_key": "x"}}, Path("/tmp/yh-test"))
    assert gp.name == "google"
    assert gp.voice_id("pl") == "pl-PL-Wavenet-F"


def test_custom_provider_by_dotted_path(tmp_path):
    p = create_provider({"provider": f"{__name__}:CountingTTS", "options": {"x": 1}}, tmp_path)
    assert isinstance(p, CountingTTS)
    assert p.options == {"x": 1}


def test_cache_reuses_files(tmp_path):
    p = CountingTTS({}, tmp_path)
    CountingTTS.calls = 0
    a = p.synthesize("привет", "ru")
    b = p.synthesize("привет", "ru")
    c = p.synthesize("привет", "pl")
    assert a == b and a != c
    assert CountingTTS.calls == 2
    assert a.exists()


def test_cache_hit_refreshes_mtime(tmp_path):
    p = CountingTTS({}, tmp_path)
    wav = p.synthesize("привет", "ru")
    old_ts = time.time() - 20 * 86400
    os.utime(wav, (old_ts, old_ts))
    p.synthesize("привет", "ru")
    assert wav.stat().st_mtime > old_ts + 86400


def test_prune_old_files(tmp_path):
    sub = tmp_path / "google"
    sub.mkdir()
    old_wav = sub / "old.wav"
    fresh_wav = sub / "fresh.wav"
    old_other = sub / "keep.txt"
    for p in (old_wav, fresh_wav, old_other):
        p.write_bytes(b"x")
    now = 1_800_000_000.0
    old_ts = now - 15 * 86400
    fresh_ts = now - 2 * 86400
    os.utime(old_wav, (old_ts, old_ts))
    os.utime(old_other, (old_ts, old_ts))
    os.utime(fresh_wav, (fresh_ts, fresh_ts))

    assert prune_old_files(tmp_path, 0, suffixes=(".wav",), now_ts=now) == 0
    assert old_wav.exists()

    assert prune_old_files(tmp_path, 14, suffixes=(".wav",), now_ts=now) == 1
    assert not old_wav.exists()
    assert fresh_wav.exists()
    assert old_other.exists()


def test_cache_key_depends_on_voice_settings(tmp_path):
    a = CountingTTS({"voices": {"ru": "v1"}}, tmp_path).cache_key("x", "ru")
    b = CountingTTS({"voices": {"ru": "v2"}}, tmp_path).cache_key("x", "ru")
    assert a != b


@pytest.mark.parametrize("voice,url_tail", [
    ("ru_RU-irina-medium", "ru/ru_RU/irina/medium/ru_RU-irina-medium"),
    ("pl_PL-mc_speech-medium", "pl/pl_PL/mc_speech/medium/pl_PL-mc_speech-medium"),
])
def test_piper_voice_url(voice, url_tail):
    assert voice_url(voice).endswith(url_tail)


def test_silence_is_cached_and_correct_length(tmp_path):
    p = silence(tmp_path, 0.5)
    assert silence(tmp_path, 0.5) == p
    with wave.open(str(p)) as wf:
        assert wf.getnframes() == 22050


def test_segments_to_text():
    segs = [Segment("Привет"), Segment("Cześć", lang="pl"), Segment(audio_file=Path("/m/song.mp3"))]
    assert segments_to_text(segs) == "[ru] Привет\n[pl] Cześć\n[music: song.mp3]"


def test_google_tts_retries_503(tmp_path, monkeypatch):
    import base64
    import httpx
    from yoto_common.tts.google import GoogleTTS

    monkeypatch.setattr("time.sleep", lambda _: None)
    calls = {"n": 0}

    def handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] < 2:
            return httpx.Response(503, text="busy")
        return httpx.Response(200, json={"audioContent": base64.b64encode(b"WAVDATA").decode()})

    p = GoogleTTS({"api_key": "k"}, tmp_path, http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert p.concurrency() == 4
    out = p.synthesize("Привет", "ru")
    assert calls["n"] == 2
    assert out.read_bytes() == b"WAVDATA"


def test_synthesize_many_queues_fixed_pool_and_deduplicates(tmp_path):
    import threading

    class SlowTTS(TTSProvider):
        name = "slow"
        default_concurrency = 4

        def __init__(self, options, work_dir):
            super().__init__(options, work_dir)
            self.lock = threading.Lock()
            self.active = 0
            self.peak = 0
            self.calls = 0

        def _synthesize(self, text, lang, out_path):
            with self.lock:
                self.calls += 1
                self.active += 1
                self.peak = max(self.peak, self.active)
            time.sleep(0.02)
            with self.lock:
                self.active -= 1
            out_path.write_bytes(text.encode())

    p = SlowTTS({"concurrency": 4}, tmp_path)
    items = [(f"phrase-{i}", "ru") for i in range(10)] + [("phrase-0", "ru"), ("phrase-1", "ru")]
    res = p.synthesize_many(items)
    assert len(res) == 10
    assert p.calls == 10
    assert 1 <= p.peak <= 4
    assert CountingTTS({}, tmp_path).concurrency() == 1


def test_render_mp3_computes_block_offsets(tmp_path, monkeypatch):
    from yoto_common import audio as A

    monkeypatch.setattr(A.subprocess, "run", lambda cmd, **kw: Path(cmd[-1]).write_bytes(b"MP3"))
    tts = CountingTTS({}, tmp_path)  # each segment = 0.1s
    segs = [
        Segment("Раз", pause=0.4, block="greeting"),
        Segment("Два", pause=0.4, block="weather"),
        Segment("Три", pause=0.5, block="weather"),
        Segment("Четыре", pause=0.9, block="riddle"),
    ]
    timings = []
    out = tmp_path / "ep.mp3"
    A.render_mp3(segs, tts, out, tmp_path, lead_in=0.5, timings_out=timings)
    assert out.read_bytes() == b"MP3"
    assert timings == [
        {"block": "greeting", "start": 0.5, "end": 1.0},
        {"block": "weather", "start": 1.0, "end": 2.1},
        {"block": "riddle", "start": 2.1, "end": 3.1},
    ]
