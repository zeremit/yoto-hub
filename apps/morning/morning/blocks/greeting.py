from __future__ import annotations

from morning.blocks import block
from morning.blocks.schedule import has_kindergarten
from morning.core import Context, Segment
from yoto_common.ru_text import WEEKDAYS, date_words


@block("greeting")
def greeting(ctx: Context, opts: dict) -> list[Segment]:
    name = ctx.name
    hello = ctx.pick([
        f"Доброе утро, {name}!",
        f"Привет-привет, {name}! Доброе утро!",
        f"Просыпайся, {name}! С добрым утром!",
        f"С добрым утром, {name}! Как спалось?",
    ])
    wd = ctx.today.weekday()
    day = f"Сегодня {WEEKDAYS[wd]}, {date_words(ctx.today)}."

    extra = ""
    if wd == 4 and has_kindergarten(ctx):
        extra = " Последний день садика на этой неделе, а потом выходные!"
    elif wd == 0:
        extra = " Начинается новая неделя!"
    elif wd >= 5:
        extra = " " + ctx.pick(["Ура, выходной!", "Выходной — можно поиграть подольше!"])

    segs = [
        Segment(hello, pause=0.4),
        Segment(day + extra, pause=0.4),
    ]
    if opts.get("polish", True):
        segs.append(Segment(f"Dzień dobry, {ctx.name_pl}!", lang="pl", pause=0.8))
    return segs


@block("goodbye")
def goodbye(ctx: Context, opts: dict) -> list[Segment]:
    text = ctx.pick([
        f"Хорошего тебе дня, {ctx.name}!",
        f"Отличного дня, {ctx.name}!",
        f"Пусть день будет весёлым, {ctx.name}!",
    ])
    if opts.get("extra"):
        text += " " + opts["extra"]
    segs = [Segment(text, pause=0.3)]
    if opts.get("polish", True):
        segs.append(Segment("Miłego dnia!", lang="pl", pause=1.0))
    return segs
