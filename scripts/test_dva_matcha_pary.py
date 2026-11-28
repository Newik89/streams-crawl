# -*- coding: utf-8 -*-
r"""Книга 189 (28.11.2026): два матча одной пары по эталону — разные матчи.

Жалоба владельца 28.11: кубковый матч «Universitatea Craiova — Dinamo» 03.12
20:00 не взят. Те же команды играют 30.11 в чемпионате; правило «эфир —
показ, ближайший к матчу» (`parse_live.nearest_shows`) сравнивало показы
ДВУХ матчей как показы одного и оставляло только показ 30.11 — у Digi
Sport 1 (digisport.ro) и у Prima Sport 1 (primaplay.ro). Так же в сборе
28.11 16:15 сняты кубковый FCSB — Csikszereda 01.12 и Real Madrid —
Deportivo Alavés 29.11 (Arena Premium 3). Эталон оба матча знает. Правила:
  1. `nearest_shows`, правило 5: показы пары сравниваются только внутри
     одного матча эталона — начала матчей не дальше `MATCH_APART` (12 часов)
     друг от друга (`_by_match`);
  2. `late_show`, правило 4: показ у начала своего матча не «поздний показ»,
     если первый показ пары у сайта начался раньше этого матча больше чем на
     `MATCH_APART`.
Сквозная проверка на живых страницах — случай книги 189 (ожидания «разбор»,
срез `kniga/slices/sbor-572-kubok-rumynii`); здесь — правила.
В сеть не ходит, база не нужна. Запуск: python scripts/test_dva_matcha_pary.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
os.environ.setdefault("STREAMS_DB", str(Path(tempfile.gettempdir()) / "dva-matcha-none.db"))

import parse_live  # noqa: E402

KYIV = ZoneInfo("Europe/Kyiv")
зелёных = красных = 0


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def когда(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=KYIV)


def показ(start: str, канал: str = "Digi Sport 1", сайт: str = "digisport.ro", честный: bool = False,
          заголовок: str = "Universitatea Craiova - Dinamo", home: str = "Universitatea Craiova", away: str = "Dinamo"):
    """Строка сайта, как её видят `nearest_shows` и `late_show`."""
    extra = {"site_flag": "live"} if честный else {"live_guess": True}
    return (сайт, SimpleNamespace(
        start_kyiv=когда(start), home=home, away=away, sport="F",
        program=SimpleNamespace(channel_raw=канал, title=заголовок, extra=extra)))


# эталон: чемпионат 30.11 20:00 и кубок 03.12 20:00 — та же пара
МАТЧИ = [когда("2026-11-30T20:00"), когда("2026-12-03T20:00")]


def начало(r):
    """Начало матча по эталону для показа: матч этой пары в ±3 часах; нет — None."""
    рядом = [t for t in МАТЧИ if abs(r.start_kyiv - t) <= timedelta(hours=3)]
    return min(рядом, key=lambda t: abs(r.start_kyiv - t)) if рядом else None


def оставлены(показы: list) -> list[str]:
    kept, _gone = parse_live.nearest_shows(показы, начало, parse_live.guessed)
    return [f"{r.start_kyiv:%d.%m %H:%M} {r.program.channel_raw}" for _d, r in sorted(kept, key=lambda x: x[1].start_kyiv)]


def поздние(показы: list, kickoff_of=начало) -> list[str]:
    firsts = parse_live.first_shows(показы)
    return [f"{r.start_kyiv:%d.%m %H:%M}" for d, r in показы
            if parse_live.late_show(d, r, firsts, kickoff_of) is not None]


print("1. Показы пары — по матчам эталона (`_by_match`, `MATCH_APART`)")
проверка("ближе полусуток одна пара дважды не играет: порог — 12 часов", parse_live.MATCH_APART, timedelta(hours=12))
ряды = [(timedelta(0), "а", МАТЧИ[1]), (timedelta(0), "б", МАТЧИ[0]), (timedelta(minutes=30), "в", МАТЧИ[0])]
проверка("три показа, два матча: части по порядку начал — (б, в) и (а)",
         [[x[1] for x in part] for part in parse_live._by_match(ряды)], [["б", "в"], ["а"]])
проверка("начала матча разошлись на 12 часов — ещё один матч, больше — уже разные",
         [len(parse_live._by_match([(0, "а", МАТЧИ[0]), (0, "б", МАТЧИ[0] + d)])) for d in (timedelta(hours=12), timedelta(hours=12, minutes=1))],
         [1, 2])
проверка("пусто — пусто", parse_live._by_match([]), [])

print("2. `nearest_shows`, правило 5: показ второго матча той же пары не снимается")
# живые строки сбора 28.11 16:15: digisport.ro — честный эфир 30.11 и угаданный кубок 03.12; primaplay.ro — оба угаданы
цифра = [показ("2026-11-30T20:00", честный=True, заголовок="Superliga: Universitatea Craiova-Dinamo"),
         показ("2026-12-03T20:00", заголовок="Cupa Romaniei: Universitatea Craiova – Dinamo")]
проверка("digisport.ro: чемпионат 30.11 и кубок 03.12 — оба эфир", оставлены(цифра), ["30.11 20:00 Digi Sport 1", "03.12 20:00 Digi Sport 1"])
прима = [показ("2026-11-30T20:00", "Prima Sport 1", "primaplay.ro"), показ("2026-12-03T20:00", "Prima Sport 1", "primaplay.ro")]
проверка("primaplay.ro: оба показа угаданы — оба эфир", оставлены(прима), ["30.11 20:00 Prima Sport 1", "03.12 20:00 Prima Sport 1"])
студия = [показ("2026-12-03T18:30", заголовок="Fotbal Club: Universitatea Craiova - Dinamo"),
          показ("2026-12-03T20:00", заголовок="Cupa Romaniei: Universitatea Craiova – Dinamo"),
          показ("2026-11-30T20:00", честный=True)]
проверка("внутри одного матча правило 3 цело: студия 18:30 перед кубком — запись, эфир 20:00 и матч 30.11 остаются",
         оставлены(студия), ["30.11 20:00 Digi Sport 1", "03.12 20:00 Digi Sport 1"])
два_канала = [показ("2026-12-03T20:00", "Digi Sport 1"), показ("2026-12-03T20:05", "Digi Sport 2"), показ("2026-11-30T20:00", честный=True)]
проверка("одновременный эфир на двух каналах в день кубка — оба (правило 3), матч 30.11 им не мешает",
         оставлены(два_канала), ["30.11 20:00 Digi Sport 1", "03.12 20:00 Digi Sport 1", "03.12 20:05 Digi Sport 2"])

print("3. `late_show`, правило 4: показ у начала своего матча — не поздний показ")
проверка("кубок 03.12 после показа чемпионата 30.11 у того же сайта — не поздний", поздние(прима), [])
проверка("без начала матча по эталону правило молчит — как раньше: второй показ пары у сайта поздний",
         поздние(прима, None), ["03.12 20:00"])
повтор = прима + [показ("2026-12-04T03:45", "Prima Sport 1", "primaplay.ro")]
проверка("ночной повтор кубка (03:45, матча рядом нет) — поздний показ, как раньше", поздние(повтор), ["04.12 03:45"])
вечер = [показ("2026-12-03T18:00", "Prima Sport 1", "primaplay.ro"), показ("2026-12-03T20:00", "Prima Sport 1", "primaplay.ro")]
проверка("первый показ в тот же вечер (за два часа до матча) — второй показ поздний, как раньше", поздние(вечер), ["03.12 20:00"])
честные = [показ("2026-11-30T20:00", честный=True), показ("2026-12-03T20:00", честный=True)]
проверка("строки с честной пометкой сайта не трогаются вовсе", поздние(честные, None), [])
проверка("прежний вызов без четвёртого параметра работает",
         parse_live.late_show(*прима[1], parse_live.first_shows(прима)), когда("2026-11-30T20:00"))
проверка("разбор зовёт правило с началом матча по эталону",
         "late_show(domain, r, firsts, _kickoff)" in (ROOT / "scripts" / "parse_live.py").read_text(encoding="utf-8"))

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
