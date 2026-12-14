"""Core types for the morning app."""

from __future__ import annotations

import datetime as dt
import random
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

from morning.daypart import DaypartCfg, daypart_of, target_date_of
from yoto_common.audio import Segment

__all__ = ["Context", "Segment", "PACKAGE_DATA"]

PACKAGE_DATA = Path(__file__).parent / "data"


@dataclass
class Context:
    """Everything a block may need to produce its segments."""

    today: dt.date
    now: dt.datetime
    config: dict[str, Any]
    rng: random.Random  # seeded by (date, daypart)
    http: httpx.Client
    data_dir: Path = PACKAGE_DATA
    extra: dict[str, Any] = field(default_factory=dict)
    refresh_cache: bool = False

    @property
    def daypart(self) -> str:
        return daypart_of(self.now, DaypartCfg.from_config(self.config))

    @property
    def target_date(self) -> dt.date:
        """Today during morning/day/evening; tomorrow at night."""
        return target_date_of(self.now, DaypartCfg.from_config(self.config))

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
