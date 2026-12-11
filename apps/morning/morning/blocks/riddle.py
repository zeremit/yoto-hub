from __future__ import annotations

import yaml

from morning.blocks import block
from morning.core import Context, Segment


@block("riddle")
def riddle(ctx: Context, opts: dict) -> list[Segment]:
    path = opts.get("file") or (ctx.data_dir / "riddles_ru.yaml")
    with open(path, encoding="utf-8") as f:
        riddles = yaml.safe_load(f)
    # different stride than polish_word so pairs don't repeat in sync
    r = riddles[(ctx.today.toordinal() * 7) % len(riddles)]
    think = float(opts.get("think_seconds", 4))
    return [
        Segment(ctx.pick(["А вот загадка!", "Отгадай загадку!", "Загадка дня!"]), pause=0.5),
        Segment(r["q"], pause=1.0),
        Segment("Подумай…", pause=think),
        Segment(ctx.pick([
            f"Это {r['a']}! Угадал?",
            f"Правильный ответ — {r['a']}!",
            f"Конечно, это {r['a']}!",
        ]), pause=0.9),
    ]
