# -*- coding: utf-8 -*-
"""Книга 221: какой это состав, говорит лига строки.

Жалоба владельца 20.12.2026: матч второй лиги Испании «Сельта Фортуна —
Эльденсе» (ntvplus.tv, «Чемпионат Испании. Сегунда. Прямая трансляция.
"Сельта Фортуна" - "Эльденсе"») стоял на витрине красной строкой «вид
спорта не подтверждён», без перевода, хотя в эталоне есть «Celta Vigo B —
Eldense», SPAIN: LaLiga2. Его слово: «так это вторая лига SEGUNDA».

Правила — у `parse_live.ref_pair_score` (1–3) и `leagues.canon_map` (1–3).
Имена — живые, из сбора #715 (20.12.2026). Проверяется:

  * правило 2: строка жалобы сходится с записью эталона, когда лига строки
    по словарю — тот же турнир;
  * правило 3 (ловушки): словарь лигу не знает; турнир другой; расходится
    не состав, а пол — стена стоит;
  * правило 1: пара, которая сходилась и без лиги, считается как раньше;
  * кириллическая «Б» без скобок меткой состава не считается (В2 книги
    195), и такую строку тоже ведёт лига;
  * `ref_sport_of`: строка получает вид спорта эталона;
  * `leagues.canon_map`: написание одной лиги; спорная подпись; стадии
    одного турнира; лига без буквы вида спорта; живой файл словаря.

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_dubl_po_lige.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

TMP = Path(tempfile.mkdtemp(prefix="dubl-po-lige-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, leagues, names  # noqa: E402
import parse_live  # noqa: E402

зелёных = красных = 0

КИЕВ = ZoneInfo("Europe/Kyiv")

#: запись эталона из сбора #715 (fs:MiL7yF5S), зеркала — те, что нужны
ЭТАЛОН = {"sport": "F", "home": "Celta Vigo B", "away": "Eldense",
          "league": "SPAIN: LaLiga2", "fs_id": "MiL7yF5S",
          "start_kyiv": "2026-12-21T21:30",
          "names": {"ru": ["Сельта (Б)", "Эльденсе"],
                    "bg": ["Селта Виго B", "Елденсе"],
                    "es": ["Celta de Vigo B", "Eldense"]}}

#: словарь лиг теста: подпись (как у `leagues.canon_map`) → лига
ЛИГИ = {"сегунда": "SPAIN: LaLiga2", "кубок испании": "SPAIN: Copa del Rey"}


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def строка(home: str, away: str, league: str = "", league_raw: str = "",
           when: str = "2026-12-21T21:25"):
    """Строка разбора — только поля, которые читает правило."""
    return SimpleNamespace(
        home=home, away=away, league=league,
        start_kyiv=datetime.fromisoformat(when).replace(tzinfo=КИЕВ),
        program=SimpleNamespace(league_raw=league_raw))


def сошлась(r, ref=None, лиги=ЛИГИ) -> bool:
    return parse_live.ref_pair_score(r, ref or ЭТАЛОН, лиги) >= names.SIMILAR_ENOUGH


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    жалоба = строка("Сельта Фортуна", "Эльденсе", "Сегунда")

    print("Правило 2: лига строки — тот же турнир, что у записи эталона")
    проверка("без лиги стена «основной состав ≠ дубль» стоит (как было)",
             canon._pair_score({"home": "Сельта Фортуна", "away": "Эльденсе"}, ЭТАЛОН), 0)
    проверка("строка жалобы с лигой «Сегунда» сходится с «Celta Vigo B — Eldense»",
             сошлась(жалоба), True)
    проверка("лига только в сырой подписи сайта — тоже",
             сошлась(строка("Сельта Фортуна", "Эльденсе", "", "Сегунда")), True)
    проверка("лига с хвостом тура («Сегунда. 20-й тур») — тоже",
             bool(parse_live.row_league_canon(
                 строка("Сельта Фортуна", "Эльденсе", "Сегунда. 20-й тур"), ЛИГИ)),
             bool(leagues._norm_key(leagues.clean("Сегунда. 20-й тур")) in ЛИГИ))
    проверка("русская «Б» без скобок меткой состава не считается (В2 книги 195)",
             names.category("Сельта Б"), "")
    проверка("…и строку «Сельта Б — Эльденсе» в Сегунде ведёт лига",
             сошлась(строка("Сельта Б", "Эльденсе", "Сегунда")), True)

    print("Правило 3: ловушки — стена стоит")
    проверка("словарь лигу строки не знает",
             сошлась(строка("Сельта Фортуна", "Эльденсе", "Какая-то лига")), False)
    проверка("лиги у строки нет",
             сошлась(строка("Сельта Фортуна", "Эльденсе")), False)
    проверка("словаря лиг нет вовсе", сошлась(жалоба, лиги=None), False)
    проверка("турнир строки другой («Кубок Испании» против LaLiga2)",
             сошлась(строка("Сельта Фортуна", "Эльденсе", "Кубок Испании")), False)
    женская = dict(ЭТАЛОН, home="Celta Vigo B W", away="Eldense W",
                   names={"ru": ["Сельта (Б) (Ж)", "Эльденсе (Ж)"]})
    проверка("расходится ещё и пол — вторая попытка не делается",
             сошлась(жалоба, женская), False)
    чужая = dict(ЭТАЛОН, home="Malaga B", away="Eldense",
                 names={"ru": ["Малага (Б)", "Эльденсе"]})
    проверка("лига та же, а клуб другой («Malaga B») — буквы не сходятся",
             сошлась(жалоба, чужая), False)

    print("Правило 1: пара, сходившаяся без лиги, считается как раньше")
    основа = {"sport": "F", "home": "Celta Vigo", "away": "Eldense",
              "league": "SPAIN: Copa del Rey", "start_kyiv": "2026-12-21T21:30",
              "names": {"ru": ["Сельта", "Эльденсе"]}}
    r = строка("Сельта", "Эльденсе", "Кубок Испании")
    проверка("«Сельта — Эльденсе» с матчем основы: счёт тот же, что без лиги",
             parse_live.ref_pair_score(r, основа, ЛИГИ),
             canon._pair_score({"home": "Сельта", "away": "Эльденсе"}, основа))
    проверка("…и он выше порога", сошлась(r, основа), True)

    print("Вид спорта строки по эталону (`ref_sport_of`)")
    проверка("с лигой строки — футбол эталона",
             parse_live.ref_sport_of(жалоба, [ЭТАЛОН], лиги=ЛИГИ), "F")
    проверка("без словаря лиг — эталон пару не знает (как было)",
             parse_live.ref_sport_of(жалоба, [ЭТАЛОН]), "")
    проверка("матч эталона дальше трёх часов — не в счёт",
             parse_live.ref_sport_of(
                 строка("Сельта Фортуна", "Эльденсе", "Сегунда", when="2026-12-21T14:00"),
                 [ЭТАЛОН], лиги=ЛИГИ), "")

    print("Словарь лиг из файла (`leagues.canon_map`)")
    файл = TMP / "dictionaries.json"
    файл.write_text(json.dumps({"leagues": [
        {"name": "SPAIN: LaLiga2", "sport": None, "aliases": ["Сегунда", "  LALIGA   Hypermotion "]},
        {"name": "SPAIN: LaLiga", "sport": "F", "aliases": ["Чемпионат Испании"]},
        {"name": "SPAIN: ACB", "sport": "B", "aliases": ["Чемпионат Испании"]},
        {"name": "URUGUAY: Segunda Division", "sport": "F", "aliases": ["Сегунда Уругвая"]},
        {"name": "URUGUAY: Segunda Division - Play Offs", "sport": "F",
         "aliases": ["Сегунда Уругвая"]},
        {"name": "", "sport": "F", "aliases": ["пустая лига"]},
    ]}, ensure_ascii=False), encoding="utf-8")
    карта = leagues.canon_map(файл)
    проверка("1: написание и канон — ключи, регистр и пробелы не важны",
             (карта.get("сегунда"), карта.get("laliga hypermotion"),
              карта.get("spain: laliga2")),
             ("SPAIN: LaLiga2",) * 3)
    проверка("2: подпись у лиг с разной основой лигу не называет",
             "чемпионат испании" in карта, False)
    проверка("2: стадии одного турнира спором не считаются",
             (карта.get("сегунда уругвая") or "").split(" - ")[0],
             "URUGUAY: Segunda Division")
    проверка("3: лига без буквы вида спорта берётся",
             карта.get("сегунда"), "SPAIN: LaLiga2")
    проверка("лига без имени пропускается", "пустая лига" in карта, False)
    проверка("файла нет — пустой словарь", leagues.canon_map(TMP / "нет.json"), {})
    проверка("живой файл словаря: «Сегунда» — SPAIN: LaLiga2",
             leagues.canon_map().get("сегунда"), "SPAIN: LaLiga2")
    проверка("строка жалобы на живом файле словаря",
             сошлась(жалоба, лиги=leagues.canon_map()), True)

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    raise SystemExit(main())
