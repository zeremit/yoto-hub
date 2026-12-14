"""Pluggable text writer module.

A TextWriter takes the verified spoken segments produced by the blocks and
returns the final spoken segments (e.g. rewritten by an LLM for daily variety).
On any error it must fall back to the local template segments.

Built-ins: "local" (default, no-op) and "llm" (yoto_common.llm + fallback).
Custom writer: `writer.provider: "my_module:MyWriter"` — a TextWriter subclass.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from typing import Any, Optional

from morning.core import Context, Segment
from yoto_common import import_object

BUILTIN = {
    "local": "morning.writer:LocalWriter",
    "llm": "morning.writer.llm:LLMWriter",
}


class TextWriter(ABC):
    name = "base"

    def __init__(self, options: dict[str, Any], config: dict[str, Any]):
        self.options = options
        self.config = config

    @abstractmethod
    def write(self, segments: list[Segment], ctx: Context,
              work_dir: Optional[Path] = None) -> list[Segment]: ...


class LocalWriter(TextWriter):
    """Default writer: keeps the deterministic template segments as-is."""

    name = "local"

    def write(self, segments: list[Segment], ctx: Context,
              work_dir: Optional[Path] = None) -> list[Segment]:
        ctx.extra["writer"] = {"provider": "local", "fallback": False}
        return segments


def create_writer(config: dict[str, Any]) -> TextWriter:
    cfg = config.get("writer") or {}
    provider = cfg.get("provider", "local")
    cls = import_object(BUILTIN.get(provider, provider))
    options = cfg.get(provider, {}) if provider in BUILTIN else cfg.get("options", {})
    return cls(options or {}, config)
