"""Polish expression/word of the day for a 6-year-old bilingual growing up in Poland.

Full breakdown (expression + meaning + example) in the morning; short recap
of today's expression in `recap_in` dayparts (e.g. `["day", "evening"]`).
"""

from __future__ import annotations

import yaml

from morning.blocks import block
from morning.core import Context, Segment


@block("polish_word")
def polish_word(ctx: Context, opts: dict) -> list[Segment]:
    path = opts.get("file") or (ctx.data_dir / "polish_words.yaml")
    with open(path, encoding="utf-8") as f:
        words = yaml.safe_load(f)
    w = words[ctx.today.toordinal() % len(words)]
    is_phrase = " " in w["pl"].strip()
    noun = "выражение" if is_phrase else "слово"

    recap_in = opts.get("recap_in") or []
    if ctx.daypart in recap_in:
        lead = ctx.pick([
            f"Помнишь сегодняшнее польское {noun}?",
            f"Давай вспомним сегодняшнее польское {noun}!",
        ])
        return [
            Segment(lead, pause=0.4),
            Segment(w["pl"], lang="pl", pause=0.6),
            Segment(f"Это значит — {w['ru']}.", pause=0.9),
        ]

    kind = w.get("kind", "")
    if kind == "false_friend":
        intro = ctx.pick(["Хитрые польские слова!", "Внимание, слово-ловушка!"])
    elif is_phrase:
        intro = ctx.pick([
            "А теперь польское выражение дня!",
            "Классная польская фраза дня!",
        ])
    else:
        intro = ctx.pick([
            "А теперь польское слово дня!",
            "Интересное польское слово дня!",
        ])

    segs = [
        Segment(intro, pause=0.5),
        Segment(w["pl"], lang="pl", pause=0.6),
        Segment(f"Это значит — {w['ru']}.", pause=0.5),
        Segment(w["pl"], lang="pl", pause=0.7),
    ]
    if w.get("example_pl"):
        lead = w.get("prompt") or "Например:"
        segs += [
            Segment(lead, pause=0.4),
            Segment(w["example_pl"], lang="pl", pause=0.5),
            Segment(f"По-русски это: {w['example_ru']}", pause=0.9),
        ]
    return segs
