# 0002. Russian primary, Polish woven in

- **Status:** accepted
- **Date:** 2026-12-11

## Context
The family speaks Russian; Tima's kindergarten and friends are Polish. Options considered:
Russian + Polish block, alternate languages by day, mixed by block, everything in both.

## Decision
Russian is the primary language. Polish appears as: greeting ("Dzień dobry, Tymek!"),
the Polish word of the day with a practical kindergarten sentence, and the goodbye
("Miłego dnia!"). Each segment carries `lang`, so each language is read by its own voice.

## Consequences
- Episode stays short and understandable; Polish is practical (toilet, help, my turn…).
- Word list (`data/polish_words.yaml`) is the main lever for Polish learning.
- Easy to change later: blocks decide their language per segment.
