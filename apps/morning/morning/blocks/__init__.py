"""Content blocks. Each block is a function (ctx, options) -> list[Segment].

Built-in blocks are registered with @block("name"). In config.yaml you can
also reference your own: `- type: "my_module:my_block"`.
"""

from __future__ import annotations

from typing import Any, Callable

from morning.core import Context, Segment
from yoto_common import import_object

BlockFn = Callable[[Context, dict[str, Any]], list[Segment]]
BLOCKS: dict[str, BlockFn] = {}


def block(name: str) -> Callable[[BlockFn], BlockFn]:
    def deco(fn: BlockFn) -> BlockFn:
        BLOCKS[name] = fn
        return fn

    return deco


def get_block(name: str) -> BlockFn:
    if name in BLOCKS:
        return BLOCKS[name]
    if ":" in name:
        return import_object(name)
    raise KeyError(f"Unknown block '{name}'. Available: {', '.join(sorted(BLOCKS))}")


# Register built-ins
from morning.blocks import (  # noqa: E402,F401
    countdown,
    greeting,
    music,
    polish_word,
    riddle,
    schedule,
    weather,
)
