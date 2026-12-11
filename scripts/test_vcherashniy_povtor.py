# -*- coding: utf-8 -*-
r"""Книга 209 (жалоба 29.11.2026, условия владельца 30.11): повтор ВЧЕРАШНЕГО матча.

Сайт без пометки эфира ставит вчерашний матч снова; эталон сбора начинается с
сегодняшней полуночи, а в тот же час по эталону играет другая команда того же
клуба или тёзка — мост «одна сторона» принимает показ за эфир:
  * «Roma - Sporting» 09.12 17:00 (tvarenasport.ba, Arena Sport 1) — матч
    Лиги чемпионов сыгран 08.12 22:00;
  * «RENNES - DINAMO» 11.12 20:00 (tvarenasport.hr, Arena Sport 7) — матч
    Лиги Европы сыгран 10.12 19:45, в 20:00 по эталону баскетбольный
    «Split — Dinamo Zagreb»;
  * «Racing - Deportivo» 06.12 13:00 (allente.no) — матч сыгран 05.12 15:00.
Правило П6 — в шапке `app/played.py`. В сеть не ходит.
Запуск: python scripts/test_vcherashniy_povtor.py
"""
from __future__ import annotations

import inspect
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

from app import played  # noqa: E402
from app.reference import Reference  # noqa: E402
import parse_live  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


# записи памяти и эталона — как в сборах 06–11.12 (`results/games.json`)
РОМА = {"sport": "F", "home": "AS Roma", "away": "Sporting CP", "league": "EUROPE: Champions League - League phase",
        "fs_id": "0Irves6b", "start_kyiv": "2026-12-08T22:00", "names": {"hr": ["AS Roma", "Sporting"]}}
РЕНН = {"sport": "F", "home": "Rennes", "away": "Din. Zagreb", "league": "EUROPE: Europa League - League phase",
        "fs_id": "Im6yd5OP", "start_kyiv": "2026-12-10T19:45",
        "names": {"hr": ["Rennes", "Dinamo"], "ru": ["Ренн", "Динамо Загреб"]}}
РАСИНГ = {"sport": "F", "home": "Racing Santander", "away": "Dep. A Coruna", "league": "SPAIN: LaLiga",
          "fs_id": "ppVW86sp", "start_kyiv": "2026-12-05T15:00", "names": {"hr": ["R. Santander", "Dep. A Coruna"]}}
память = Reference([РОМА, РЕНН, РАСИНГ])
# что стоит в эталоне в час показа: чужие матчи с одной похожей стороной
ЭТАЛОН_09 = Reference([
    {"sport": "B", "home": "Kolossos Rhodes", "away": "Sporting CP", "league": "EUROPE: FIBA Europe Cup",
     "fs_id": "dhKbOzSP", "start_kyiv": "2026-12-09T18:00", "names": {"hr": ["Kolossos Rhodes", "Sporting CP"]}},
    {"sport": "B", "home": "Lietkabelis", "away": "BC Roma", "league": "EUROPE: Eurocup",
     "fs_id": "jeVLO8Q9", "start_kyiv": "2026-12-09T19:00", "names": {"hr": ["Lietkabelis", "BC Roma"]}}])
ЭТАЛОН_11 = Reference([
    {"sport": "B", "home": "Split", "away": "Dinamo Zagreb", "league": "CROATIA: Premijer liga",
     "fs_id": "6c8oTjhl", "start_kyiv": "2026-12-11T20:00", "names": {"hr": ["Split", "Dinamo Zagreb"]}}])
ЭТАЛОН_06 = Reference([
    {"sport": "B", "home": "Manresa", "away": "Leyma Coruna", "league": "SPAIN: ACB",
     "fs_id": "0Sgh4NAN", "start_kyiv": "2026-12-06T13:00", "names": {"hr": ["Manresa", "Leyma Coruna"]}}])
пустой = Reference([])


def повтор(home, away, когда, эталон, near):
    return (played.replay_of(home, away, datetime.fromisoformat(когда), память, эталон, near=near) or {}).get("fs_id")


print("1. Игра с угаданным эфиром: память судит вчерашний матч (П6)")
проверка("«Roma - Sporting» 09.12 17:00 — повтор матча 08.12 22:00",
         повтор("Roma", "Sporting", "2026-12-09T17:00", ЭТАЛОН_09, True), "0Irves6b")
проверка("«DINAMO - RENNES» 11.12 20:00 (стороны в другом порядке) — повтор матча 10.12 19:45",
         повтор("DINAMO", "RENNES", "2026-12-11T20:00", ЭТАЛОН_11, True), "Im6yd5OP")
проверка("«Racing - Deportivo» 06.12 13:00 — повтор матча 05.12 15:00",
         повтор("Racing", "Deportivo", "2026-12-06T13:00", ЭТАЛОН_06, True), "ppVW86sp")

print("2. Чего правило не трогает")
проверка("у игры есть строка с пометкой эфира от сайта — вчерашний матч память не судит (порог прежний, 60 часов)",
         [повтор("Roma", "Sporting", "2026-12-09T17:00", ЭТАЛОН_09, False),
          повтор("DINAMO", "RENNES", "2026-12-11T20:00", ЭТАЛОН_11, False)], [None, None])
проверка("сам матч и показ с задержкой до 3 часов — не повтор",
         [повтор("Roma", "Sporting", "2026-12-08T22:00", пустой, True),
          повтор("Roma", "Sporting", "2026-12-09T00:30", пустой, True),
          повтор("Roma", "Sporting", "2026-12-09T01:00", пустой, True)], [None, None, None])
проверка("показ позже 3 часов после начала — повтор", повтор("Roma", "Sporting", "2026-12-09T01:05", пустой, True), "0Irves6b")
проверка("показ РАНЬШЕ матча памяти — не повтор", повтор("Roma", "Sporting", "2026-12-08T17:00", пустой, True), None)
НОВАЯ = Reference([{"sport": "F", "home": "Sporting CP", "away": "AS Roma", "league": "EUROPE: Champions League",
                    "fs_id": "new", "start_kyiv": "2026-12-09T22:00", "names": {"hr": ["Sporting", "AS Roma"]}}])
проверка("эталон подтвердил пару целиком на это время (новая встреча) — не повтор (П2, П5)",
         повтор("Sporting", "Roma", "2026-12-09T22:00", НОВАЯ, True), None)
проверка("другая пара с той же командой — не повтор", повтор("Roma", "Lazio", "2026-12-09T17:00", пустой, True), None)
проверка("старые пороги не тронуты", (played.NEAR, played.AFTER, played.DEPTH),
         (timedelta(hours=3), timedelta(hours=60), timedelta(days=8)))

print("3. Список игр сбора (`drop_replays`) и место в разборе")


def игра(home, away, когда, угадан):
    return SimpleNamespace(home=home, away=away, start=datetime.fromisoformat(когда), sport="F", channels=["Arena Sport 1"],
                           entries=[SimpleNamespace(payload=SimpleNamespace(sport_source=""), угадан=угадан)])


игры = [игра("Roma", "Sporting", "2026-12-09T17:00", True), игра("Roma", "Sporting", "2026-12-09T17:00", False),
        игра("Lietkabelis", "BC Roma", "2026-12-09T19:00", True)]
запись = {e["fs_id"]: e for e in (РОМА, РЕНН, РАСИНГ)}
оставлены, сняты = played.drop_replays(игры, запись, ЭТАЛОН_09, guessed_only=lambda g: all(e.угадан for e in g.entries))
проверка("снята только игра с угаданным эфиром; та же пара с пометкой сайта и настоящий матч остались",
         ([(g.home, g.entries[0].угадан) for g in оставлены], [(g.home, e["fs_id"]) for g, e in сняты]),
         ([("Roma", False), ("Lietkabelis", True)], [("Roma", "0Irves6b")]))
проверка("без признака угаданного эфира правило молчит (прежнее поведение)",
         played.drop_replays(игры, запись, ЭТАЛОН_09)[1], [])
код = inspect.getsource(parse_live)
проверка("детектор: разбор передаёт памяти признак «все строки игры — угаданный эфир»",
         "guessed_only=lambda g: all(guessed(e.source, e.payload) for e in g.entries)" in код)

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
