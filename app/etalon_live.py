# -*- coding: utf-8 -*-
"""Книга 186: начало идущего матча — из эталона прошлого сбора, а не «сейчас».

Находка 28.11 при проверке сбора 16:15: у 26 футбольных матчей на витрине
начало «16:49» вместо настоящего (Saarbrucken — Alemannia и Al Wakrah —
Al Sadd начались в 15:00). У идущего матча страница эталона вместо часов
начала показывает минуту игры (`<span class="live">62'</span>`), разборщик
ставил такой записи «сейчас» — время разбора, — а сервер после заливки
переносил его в базу («время по flashscore»). Так после каждого сбора:
в дневном сборе 27.11 таких записей 32, утром 28.11 — 6, днём 28.11 — 124.
Слово владельца 28.11 на «идущему матчу оставлять начало, которое эталон
знал в прошлом сборе»: «Да, делаем».

Правила:
  Ж1. Строка идущего матча часов не несёт. Разборщик ставит ей «сейчас»
      (иначе матч пропал бы из эталона) и помечает `clock=False`;
      `flashscore_mobi.settle` берёт часы с другой страницы, если матч там
      стоит с часами, и говорит, есть ли они у матча (`extra["clock"]`).
  Ж2. Матчу без часов начало берётся у эталона ПРОШЛОГО полного сбора
      (`results/games.json`, запись «эталон») по `fs_id`: тогда матч ещё не
      шёл и стоял на странице с часами (`restore`).
  Ж3. Прошлая запись годится, если она сама с часами (без пометки
      `NO_CLOCK`) и её начало — не позже «сейчас» + `EARLY` и не раньше
      чем за `LIVE_LONGEST` до «сейчас». Иначе это не тот показ: матч
      перенесли, и прежнему времени верить нельзя.
  Ж4. Не нашлось — запись остаётся со временем «сейчас» (сверке «идёт ли
      матч в час показа» этого хватает, её допуск ±3 часа) и несёт в итог
      сбора пометку `NO_CLOCK`.
  Ж5. Запись с пометкой время игре не диктует (`knows_start`): правила
      «время по эталону» её пропускают — `canon.retime`, заливка
      (`fs_start` в `games_import.py`), `canon_backfill.py`. У игры
      остаётся время сайтов или прежнее время базы.
Предел: обход по списку сайтов эталон занимает целиком (книга 184) — там
идущих матчей «без часов» не бывает, пометка едет вместе с занятой записью.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

#: Ж4: пометка записи эталона «начало неизвестно, стоит время разбора»
NO_CLOCK = "без_часов"
#: Ж3: идущий матч начался не раньше, чем за столько до «сейчас»: самый
#: долгий матч (теннис, пять сетов — до 5,5 часа) плюс сам сбор (страница
#: эталона качается в его начале, разбор идёт в конце — до 2 часов)
LIVE_LONGEST = timedelta(hours=8)
#: Ж3: запас на расхождение часов: начало прошлой записи чуть позже «сейчас»
EARLY = timedelta(minutes=15)
KYIV = ZoneInfo("Europe/Kyiv")


def knows_start(record: dict | None) -> bool:
    """Ж5: запись эталона знает начало матча (пометки `NO_CLOCK` нет)."""
    return not (isinstance(record, dict) and record.get(NO_CLOCK))


def _start(record: dict) -> datetime | None:
    """Начало записи эталона (киевское, с поясом); нет или битое — None."""
    try:
        return datetime.strptime(str(record.get("start_kyiv") or ""),
                                 "%Y-%m-%dT%H:%M").replace(tzinfo=KYIV)
    except ValueError:
        return None


def previous_starts(previous: list | None) -> dict[str, datetime]:
    """Ж2–Ж3: `fs_id` → начало по эталону прошлого сбора. Записи без метки
    матча, без времени и с пометкой `NO_CLOCK` не берём."""
    out: dict[str, datetime] = {}
    for record in previous or []:
        if not isinstance(record, dict) or not knows_start(record):
            continue
        fs_id = str(record.get("fs_id") or "")
        start = _start(record)
        if fs_id and start is not None:
            out.setdefault(fs_id, start)
    return out


def fits(known: datetime, now: datetime) -> bool:
    """Ж3: прежнее начало `known` годится матчу, который идёт в `now`."""
    return now - LIVE_LONGEST <= known <= now + EARLY


def restore(programs: list, previous: list | None) -> tuple[int, int]:
    """Ж2–Ж4 для строк эталона после `flashscore_mobi.settle`. Строке без
    часов (`extra["clock"]` — False; её `start` — «сейчас» разбора) ставит
    начало из эталона прошлого сбора; не нашлось — помечает `NO_CLOCK`.
    Возвращает (скольким начало возвращено, сколько осталось без часов)."""
    known = previous_starts(previous)
    back = lost = 0
    for prg in programs:
        extra = prg.extra or {}
        if extra.get("clock", True) or prg.start is None:
            continue
        start = known.get(str(extra.get("fs_id") or ""))
        if start is not None and fits(start, prg.start):
            # в поясе самой строки: день записи (`extra["day"]`) — по часам сайта
            start = start.astimezone(prg.start.tzinfo)
            prg.start = start
            prg.raw_time = start.strftime("%H:%M")
            prg.extra = {**extra, "day": start.date().isoformat(), "clock": True}
            back += 1
        else:
            prg.extra = {**extra, NO_CLOCK: True}
            lost += 1
    return back, lost
