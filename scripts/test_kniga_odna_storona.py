# -*- coding: utf-8 -*-
r"""Книга 237 (жалоба владельца 28.12.2026, #14747 и #14695): ipko.tv пишет
«Basketboll: NBA Cleveland - Charlotte» — слово «NBA» прилипло к хозяевам.
Эталон узнавал строку лишь одной стороной («Charlotte»), срез по эталону
одно слово не режет (О8), а книгу знаний такая строка не спрашивала — игра
стояла на витрине отдельной строкой «NBA Cleveland — Charlotte» рядом с
«Charlotte Hornets — Cleveland Cavaliers».

Проверяет шаг 4 `pipeline.trim_over_pair` и его правила Г1–Г2
(`pipeline._book_same_match`), а также правило 5 `parse_live.late_show`:
как только имена пары стали чистыми, второй канал того же сайта (эфир
начат на пять минут позже) снимался как «поздний показ».
В сеть не ходит, базы не трогает.

Запуск: python scripts/test_kniga_odna_storona.py
"""
from __future__ import annotations

import sys
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

from app import live, pipeline, site_lang  # noqa: E402
from app.parsers import Program  # noqa: E402
from app.reference import Reference  # noqa: E402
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


эталон = Reference([
    {"sport": "B", "home": "Charlotte Hornets", "away": "Cleveland Cavaliers", "league": "USA: NBA",
     "fs_id": "cha", "start_kyiv": "2027-01-02T20:00"},
    {"sport": "B", "home": "Dallas Mavericks", "away": "Houston Rockets", "league": "USA: NBA",
     "fs_id": "dal", "start_kyiv": "2027-01-02T20:00"},
])
# книга знаний: «NBA» перед хозяевами — слово сайта на албанском (ipko.tv)
книга = {pipeline.KNOWN_HOME: {"nba": frozenset({"sq"})}, pipeline.KNOWN_AWAY: {}}
КОГДА = datetime(2027, 1, 2, 20, 0, tzinfo=KYIV)


def строка(сайт: str, пара: str, знания=книга):
    """Шаг 4: строка с парой `пара` у сайта `сайт` → (хозяева, гости, по чему
    срезано) или None — строка осталась как была."""
    home, _, away = пара.partition(" - ")
    p = Program(channel_raw="Sport 3", title=f"Basketboll: {пара}", start=КОГДА, raw_time="",
                match_raw=пара, live_raw="", league_raw="", sport_raw="", source_url="", extra={})
    got = pipeline.trim_over_pair(p, live.Verdict(True, "", live_marker="эталон", home=home, away=away),
                                  эталон, КОГДА, langs=site_lang.of(сайт), known=знания)
    return None if got is None else (got.home, got.away, p.extra[pipeline.TRIMMED]["по"])


print("Шаг 4: эталон узнал строку одной стороной, слово перед хозяевами — в книге знаний")
одной = эталон.confirm("NBA Cleveland", "Charlotte", КОГДА)
проверка("до среза эталон знает строку, но не целиком (иначе случай не тот)",
         одной is not None and одной.how not in ("пара", pipeline.MARKS_HOW))
проверка("«NBA Cleveland - Charlotte» → пара без слова лиги, стороны в порядке эталона",
         строка("ipko.tv", "NBA Cleveland - Charlotte"), ("Charlotte", "Cleveland", "книга"))
проверка("Г1: после среза эталон пару целиком не подтверждает (матча таких команд нет) — срез не берётся",
         pipeline._book_same_match("NBA Chicago", "Boston", одной, эталон, КОГДА, "",
                                   site_lang.of("ipko.tv"), книга), None)
проверка("слово книги на другом языке сайту не годится (Б1) — строка как была",
         строка("webtv.sk", "NBA Cleveland - Charlotte"), None)
проверка("книги нет или слова в ней нет — строка как была",
         [строка("ipko.tv", "NBA Cleveland - Charlotte", {}), строка("ipko.tv", "WNBA Cleveland - Charlotte")],
         [None, None])
проверка("пара и так сходится целиком — шаг 4 её не трогает",
         строка("ipko.tv", "Cleveland - Charlotte"), None)

print("Г2: срез обязан дать ТОТ ЖЕ матч, что эталон узнал одной стороной")
чужой = эталон.confirm("Dallas Mavericks", "Houston Rockets", КОГДА)
проверка("эталон узнал одной стороной другой матч — срез не берётся",
         pipeline._book_same_match("NBA Cleveland", "Charlotte", чужой, эталон, КОГДА, "",
                                   site_lang.of("ipko.tv"), книга), None)
проверка("тот же матч — срез берётся",
         (pipeline._book_same_match("NBA Cleveland", "Charlotte", одной, эталон, КОГДА, "",
                                    site_lang.of("ipko.tv"), книга) or ())[:2], ("Charlotte", "Cleveland"))

print("`late_show`, правило 5: одновременный эфир на двух каналах сайта — не поздний показ")


def показ(время: str, канал: str, честный: bool = False):
    """Строка ipko.tv с парой Cleveland — Charlotte, как её видит `late_show`."""
    extra = {"site_flag": "live"} if честный else {"live_guess": True}
    return ("ipko.tv", SimpleNamespace(
        start_kyiv=datetime.fromisoformat(время).replace(tzinfo=KYIV), home="Charlotte", away="Cleveland",
        sport="B", program=SimpleNamespace(channel_raw=канал, title="Cleveland - Charlotte", extra=extra)))


def поздние(показы: list) -> list[str]:
    firsts = parse_live.first_shows(показы)
    return [f"{r.start_kyiv:%H:%M} {r.program.channel_raw}" for d, r in показы
            if parse_live.late_show(d, r, firsts) is not None]


проверка("Tring Sport 2 в 19:55 и Sport 3 в 20:00 — оба эфир",
         поздние([показ("2027-01-02T19:55", "Tring Sport 2"), показ("2027-01-02T20:00", "Sport 3")]), [])
проверка("граница — `SAME_SHOW` (15 минут): ровно через 15 минут ещё эфир, через 16 — поздний показ",
         (parse_live.SAME_SHOW.total_seconds() / 60,
          поздние([показ("2027-01-02T19:55", "Tring Sport 2"), показ("2027-01-02T20:10", "Sport 3")]),
          поздние([показ("2027-01-02T19:55", "Tring Sport 2"), показ("2027-01-02T20:11", "Sport 3")])),
         (15.0, [], ["20:11 Sport 3"]))
проверка("повтор той же пары ночью — поздний показ, как раньше",
         поздние([показ("2027-01-02T20:00", "Sport 3"), показ("2027-01-03T02:00", "Sport 3")]), ["02:00 Sport 3"])

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
