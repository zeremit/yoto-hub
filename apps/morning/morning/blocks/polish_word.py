"""Polish word of the day — practical words for kindergarten and friends."""

from __future__ import annotations

import yaml

from morning.blocks import block
from morning.blocks.schedule import has_kindergarten
from morning.core import Context, Segment


@block("polish_word")
def polish_word(ctx: Context, opts: dict) -> list[Segment]:
    path = opts.get("file") or (ctx.data_dir / "polish_words.yaml")
    with open(path, encoding="utf-8") as f:
        words = yaml.safe_load(f)
    w = words[ctx.today.toordinal() % len(words)]

    intro = ctx.pick([
        "А теперь польское слово дня!",
        "Польское слово дня!",
        "Учим новое польское слово!",
    ])
    segs = [
        Segment(intro, pause=0.5),
        Segment(w["pl"], lang="pl", pause=0.6),
        Segment(f"Это значит — {w['ru']}.", pause=0.5),
        Segment(w["pl"], lang="pl", pause=0.7),
    ]
    if w.get("example_pl"):
        if w.get("prompt"):
            lead = w["prompt"]
        elif w.get("kindergarten") and has_kindergarten(ctx):
            lead = ctx.pick(["Например, можно сказать:", "Попробуй сказать в садике:"])
        else:
            lead = "Например, можно сказать:"
        segs += [
            Segment(lead, pause=0.4),
            Segment(w["example_pl"], lang="pl", pause=0.5),
            Segment(f"Это значит: {w['example_ru']}", pause=0.9),
        ]
    return segs
