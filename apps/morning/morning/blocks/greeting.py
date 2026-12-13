from __future__ import annotations

from morning.blocks import block
from morning.blocks.schedule import has_kindergarten
from morning.core import Context, Segment
from yoto_common.ru_text import WEEKDAYS, date_words


@block("greeting")
def greeting(ctx: Context, opts: dict) -> list[Segment]:
    name = ctx.name
    dp = ctx.daypart
    wd = ctx.today.weekday()

    if dp == "night":
        hello = ctx.pick([
            f"Добрый вечер, {name}! Скоро пора отдыхать.",
            f"Тихий вечер, {name}! Пора готовиться ко сну.",
            f"Привет, {name}! День подходит к концу, пора собираться спать.",
        ])
        segs = [Segment(hello, pause=0.5)]
        if opts.get("polish", True):
            segs.append(Segment(f"Dobry wieczór, {ctx.name_pl}!", lang="pl", pause=0.8))
        return segs

    if dp == "morning":
        hello = ctx.pick([
            f"Доброе утро, {name}!",
            f"Привет-привет, {name}! Доброе утро!",
            f"Просыпайся, {name}! С добрым утром!",
            f"С добрым утром, {name}! Как спалось?",
        ])
        pl_hello = f"Dzień dobry, {ctx.name_pl}!"
    elif dp == "day":
        hello = ctx.pick([
            f"Добрый день, {name}!",
            f"Привет, {name}! Добрый день!",
            f"Привет-привет, {name}! Как проходит день?",
        ])
        pl_hello = f"Dzień dobry, {ctx.name_pl}!"
    else:  # evening
        hello = ctx.pick([
            f"Добрый вечер, {name}!",
            f"Привет, {name}! Добрый вечер!",
            f"Уютного вечера, {name}!",
        ])
        pl_hello = f"Dobry wieczór, {ctx.name_pl}!"

    day = f"Сегодня {WEEKDAYS[wd]}, {date_words(ctx.today)}."
    extra = ""
    if dp == "morning":
        if wd == 4 and has_kindergarten(ctx):
            extra = " Последний день садика на этой неделе, а потом выходные!"
        elif wd == 0:
            extra = " Начинается новая неделя!"
        elif wd >= 5:
            extra = " " + ctx.pick(["Ура, выходной!", "Выходной — можно поиграть подольше!"])
    elif wd >= 5 and dp == "day":
        extra = " Отличного выходного!"

    segs = [
        Segment(hello, pause=0.4),
        Segment(day + extra, pause=0.4),
    ]
    if opts.get("polish", True):
        segs.append(Segment(pl_hello, lang="pl", pause=0.8))
    return segs


@block("goodbye")
def goodbye(ctx: Context, opts: dict) -> list[Segment]:
    dp = ctx.daypart
    if dp == "night":
        text = ctx.pick([
            f"Спокойной ночи, {ctx.name}! Сладких снов!",
            f"Добрых снов, {ctx.name}! До завтра!",
        ])
        pl_bye = "Dobranoc!"
    elif dp == "evening":
        text = ctx.pick([
            f"Уютного тебе вечера, {ctx.name}!",
            f"Спокойного и приятного вечера, {ctx.name}!",
        ])
        pl_bye = "Miłego wieczoru!"
    else:
        text = ctx.pick([
            f"Хорошего тебе дня, {ctx.name}!",
            f"Отличного дня, {ctx.name}!",
            f"Пусть день будет весёлым, {ctx.name}!",
        ])
        pl_bye = "Miłego dnia!"

    if opts.get("extra") and dp != "night":
        text += " " + opts["extra"]
    segs = [Segment(text, pause=0.3)]
    if opts.get("polish", True):
        segs.append(Segment(pl_bye, lang="pl", pause=1.0))
    return segs
