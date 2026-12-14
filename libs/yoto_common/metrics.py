"""Shared Prometheus metrics and internal HTTP metrics server for yoto-hub apps."""

from __future__ import annotations

import datetime as dt
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional

from prometheus_client import REGISTRY, Counter, Gauge, Histogram, generate_latest, start_http_server
from prometheus_client.core import GaugeMetricFamily

HTTP_REQUESTS = Counter(
    "yoto_http_requests_total",
    "HTTP requests handled by the app server (with secret token masked in route)",
    ["app", "method", "route", "status"],
)
PLAYBACK_REQUESTS = Counter(
    "yoto_playback_requests_total",
    "Audio playback requests from Yoto devices/clients",
    ["app", "method", "file", "status"],
)
PLAYBACK_LAST_TS = Gauge(
    "yoto_playback_last_request_timestamp_seconds",
    "Unix timestamp of the latest audio playback request",
    ["app"],
)
RENDER_TOTAL = Counter(
    "yoto_render_total",
    "Completed episode renders by trigger reason and outcome",
    ["app", "reason", "outcome"],
)
RENDER_DURATION = Histogram(
    "yoto_render_duration_seconds",
    "Total episode render duration in seconds",
    ["app"],
    buckets=(0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 45.0, 90.0, 180.0),
)
RENDER_IN_PROGRESS = Gauge(
    "yoto_render_in_progress",
    "1 while an episode render is currently running, else 0",
    ["app"],
)
LLM_REQUESTS = Counter(
    "yoto_llm_requests_total",
    "LLM writer section outcomes (llm call, disk cache hit, template fallback, error)",
    ["app", "provider", "model", "section", "outcome"],
)
LLM_DURATION = Histogram(
    "yoto_llm_duration_seconds",
    "Uncached LLM generation latency in seconds",
    ["app", "provider", "model", "section"],
    buckets=(0.2, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 45.0),
)
TTS_SEGMENTS = Counter(
    "yoto_tts_segments_total",
    "TTS segments processed by cache/synthesis outcome",
    ["app", "provider", "lang", "outcome"],
)
TTS_CHARS = Counter(
    "yoto_tts_chars_total",
    "Uncached characters sent to TTS synthesis (tracks Cloud TTS usage)",
    ["app", "provider", "lang"],
)
WEATHER_REQUESTS = Counter(
    "yoto_weather_requests_total",
    "Open-Meteo weather fetch attempts",
    ["app", "outcome"],
)


def dir_stats(root: Path, suffixes: tuple[str, ...]) -> tuple[int, int]:
    """Return `(file_count, total_bytes)` for cached files under ``root``."""
    if not root.exists():
        return 0, 0
    count = 0
    total = 0
    for p in root.rglob("*"):
        if p.is_file() and (not suffixes or p.suffix in suffixes):
            try:
                total += p.stat().st_size
                count += 1
            except OSError:
                pass
    return count, total


_STATE_LOCK = threading.RLock()
_STATE_PROVIDERS: dict[str, Callable[[], dict[str, Any]]] = {}
_COLLECTOR_REGISTERED = False


class _HubStateCollector:
    """Evaluates live freshness and cache disk usage on each Prometheus scrape."""

    def collect(self):
        with _STATE_LOCK:
            providers = list(_STATE_PROVIDERS.items())

        fresh_m = GaugeMetricFamily(
            "yoto_episode_fresh",
            "1 if the active episode matches today/daypart/schedule, else 0",
            labels=["app"],
        )
        last_ts_m = GaugeMetricFamily(
            "yoto_episode_last_render_timestamp_seconds",
            "Unix timestamp of the latest completed episode render",
            labels=["app"],
        )
        age_m = GaugeMetricFamily(
            "yoto_episode_age_seconds",
            "Seconds elapsed since the latest completed episode render",
            labels=["app"],
        )
        dur_m = GaugeMetricFamily(
            "yoto_episode_duration_seconds",
            "Audio duration of the latest episode in seconds",
            labels=["app"],
        )
        err_m = GaugeMetricFamily(
            "yoto_render_last_error",
            "1 if the latest render failed and has not recovered yet, else 0",
            labels=["app"],
        )
        cache_files_m = GaugeMetricFamily(
            "yoto_cache_files",
            "Number of cached files on disk",
            labels=["app", "kind"],
        )
        cache_bytes_m = GaugeMetricFamily(
            "yoto_cache_bytes",
            "Total size of cached files on disk in bytes",
            labels=["app", "kind"],
        )

        now_ts = time.time()
        for app, fn in providers:
            try:
                snap = fn() or {}
            except Exception:
                continue
            fresh_m.add_metric([app], 1.0 if snap.get("fresh") else 0.0)
            err_m.add_metric([app], 1.0 if snap.get("has_error") else 0.0)
            if snap.get("duration_seconds") is not None:
                dur_m.add_metric([app], float(snap["duration_seconds"]))
            rendered_at = snap.get("rendered_at")
            if rendered_at:
                try:
                    ts = dt.datetime.fromisoformat(str(rendered_at)).timestamp()
                    last_ts_m.add_metric([app], ts)
                    age_m.add_metric([app], max(0.0, now_ts - ts))
                except ValueError:
                    pass
            for kind, stats in (snap.get("caches") or {}).items():
                files, size_bytes = stats
                cache_files_m.add_metric([app, kind], float(files))
                cache_bytes_m.add_metric([app, kind], float(size_bytes))

        yield fresh_m
        yield last_ts_m
        yield age_m
        yield dur_m
        yield err_m
        yield cache_files_m
        yield cache_bytes_m


def register_state_provider(app: str, fn: Callable[[], dict[str, Any]]) -> None:
    """Register (or replace) the scrape-time state callback for ``app``."""
    global _COLLECTOR_REGISTERED
    with _STATE_LOCK:
        _STATE_PROVIDERS[app] = fn
        if not _COLLECTOR_REGISTERED:
            REGISTRY.register(_HubStateCollector())
            _COLLECTOR_REGISTERED = True


def render_latest() -> bytes:
    """Render current Prometheus registry in text 0.0.4 format."""
    return generate_latest(REGISTRY)


def start_metrics_server(port: int, addr: str = "0.0.0.0") -> Optional[Any]:
    """Start Prometheus HTTP metrics endpoint on ``port`` (no-op if ``port <= 0``)."""
    if port <= 0:
        return None
    return start_http_server(port, addr=addr, registry=REGISTRY)
