"""Core types for the morning app."""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from yoto_common.audio import Segment

__all__ = ["Context", "Segment", "PACKAGE_DATA"]

PACKAGE_DATA = Path(__file__).parent / "data"


@dataclass
class Context:
    """Everything a block may need to produce its segments."""

    today: dt.date
    now: dt.datetime
    config: dict[str, Any]
    rng: random.Random  # seeded by date: same day -> same phrasing
    http: httpx.Client
    data_dir: Path = PACKAGE_DATA
    extra: dict[str, Any] = field(default_factory=dict)  # blocks may share data here

    @property
    def child(self) -> dict[str, Any]:
        return self.config.get("child", {})

    @property
    def name(self) -> str:
        return self.child.get("name", "малыш")

    @property
    def name_pl(self) -> str:
        return self.child.get("name_pl", self.name)

    def pick(self, options: list[str]) -> str:
        return self.rng.choice(options)
