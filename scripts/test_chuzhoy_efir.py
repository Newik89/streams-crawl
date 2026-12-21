# -*- coding: utf-8 -*-
"""Книга 217: сайт перенёс матч на канал, которого мы не обходим, а на старом
канале в минуту игры показывает не матч (другой вид спорта, запись,
заставку) — отметка старого канала не должна висеть до времени игры (#13545,
14.12.2026: Ferencvaros — Puskas Academy стоял на «M4 Sport», где шли женский
гандбол и заставки; матч показывал «Duna World»; у mediaklikk.hu на день
ноль игр, правило 6 `app/miss.py` пропуск не считало).

Что проверяется:
  1. `store.other_sport_slots` (Ч1–Ч3): промежутки «на канале идёт не матч».
  2. Заливка (Ч4–Ч7): отметка внутри промежутка гаснет; чужой канал, чужой
     сайт, подтверждённая отметка, та же строка, переналивка и дозабор — целы.

В сеть не ходит, своя временная база:

    python scripts/test_chuzhoy_efir.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="chuzhoy-efir-"))
os.environ["STREAMS_DB"] = str(TMP / "none.db")

import parse_live  # noqa: E402
from app import db, store  # noqa: E402

зелёных = красных = 0


def проверка(имя, вышло, ждём):
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


ДЕНЬ = (date.today() + timedelta(days=1)).isoformat()
ГАНДБОЛ = "Női kézilabda Európa-bajnokság, műsor, élő adásban"
ФУТБОЛ = "OTP Bank Liga, műsor, élő adásban"


def чужой(час_мин, домен="mediaklikk.hu", канал="M4 Sport", заголовок=ГАНДБОЛ):
    return {"домен": домен, "канал": канал, "заголовок": заголовок, "вид": "гандбол",
            "start_kyiv": f"{ДЕНЬ}T{час_мин}"}


def снято(час_мин, домен="mediaklikk.hu", канал="M4 Sport", заголовок="M4 Csatorna ID-k", фильтр=""):
    return {"домен": домен, "канал": канал, "заголовок": заголовок,
            "start_kyiv": f"{ДЕНЬ}T{час_мин}", "фильтр": фильтр or parse_live.СНЯТО_НЕТ_В_ЭТАЛОНЕ}


def игра(*строки, час_мин="20:30", пара=("Ferencvaros", "Puskas Academy")):
    """строки — (сайт, канал, исходный заголовок)."""
    return {"sport": "F", "league": "", "home": пара[0], "away": пара[1],
            "start_kyiv": f"{ДЕНЬ}T{час_мин}", "start_utc": "",
            "entries": [{"source": сайт, "channel": канал, "url": f"https://{сайт}/tv",
                         "raw_title": заголовок} for сайт, канал, заголовок in строки]}


print("1. промежутки «на канале идёт не матч» (Ч1–Ч3)")
ЗАСТАВКА = "M4 Csatorna ID-k"
# живой случай (сбор 14.12 14:53): гандбол 19:30, заставка 20:09, заставка 20:52, гандбол 20:55
ФАЙЛ = {"другие_виды": [чужой("19:30"), чужой("20:55")], "снято": [снято("20:09"), снято("20:52")],
        "games": []}
проверка("случай #13545: матч 20:30 — внутри заставки 20:09–20:52, промежуток 20:29–20:32",
         store.other_sport_slots(ФАЙЛ),
         {("mediaklikk.hu", "M4 Sport", f"{ДЕНЬ} 20:29", f"{ДЕНЬ} 20:32", ЗАСТАВКА)})
проверка("то же у port.hu: гандбол 19:30, следующий 21:00 — промежуток 19:50–20:40",
         store.other_sport_slots({"другие_виды": [чужой("19:30", домен="www.port.hu"),
                                                   чужой("21:00", домен="www.port.hu")]}),
         {("port.hu", "M4 Sport", f"{ДЕНЬ} 19:50", f"{ДЕНЬ} 20:40", ГАНДБОЛ)})
проверка("Ч2: следующей строки на канале нет — промежутка нет",
         store.other_sport_slots({"другие_виды": [чужой("19:30")]}), set())
проверка("Ч3: до следующей строки меньше двух допусков — промежутка нет",
         store.other_sport_slots({"другие_виды": [чужой("19:30"), чужой("20:05")]}), set())
проверка("Ч3: дыра в сетке на полдня — промежуток не длиннее трёх часов от начала",
         store.other_sport_slots({"другие_виды": [чужой("08:00"), чужой("20:00")]}),
         {("mediaklikk.hu", "M4 Sport", f"{ДЕНЬ} 08:20", f"{ДЕНЬ} 10:40", ГАНДБОЛ)})
проверка("Ч1: строка игры сайта на этом канале закрывает промежуток",
         store.other_sport_slots({"другие_виды": [чужой("19:30")],
                                  "games": [игра(("www.mediaklikk.hu", "M4 Sport", ФУТБОЛ), час_мин="20:30")]}),
         {("mediaklikk.hu", "M4 Sport", f"{ДЕНЬ} 19:50", f"{ДЕНЬ} 20:10", ГАНДБОЛ)})
проверка("Ч2: игра промежуток не открывает — после неё до следующей строки ничего не судим",
         store.other_sport_slots({"games": [игра(("mediaklikk.hu", "M4 Sport", ФУТБОЛ), час_мин="19:30")],
                                  "другие_виды": [чужой("23:00")]}), set())
проверка("Ч2: в ту же минуту у канала есть и игра — эта минута промежуток не открывает",
         store.other_sport_slots({"другие_виды": [чужой("19:30"), чужой("23:00")],
                                  "games": [игра(("mediaklikk.hu", "M4 Sport", ФУТБОЛ), час_мин="19:30")]}),
         set())
проверка("Ч2: строка «на_разбор» в ту же минуту — тоже не открывает (вдруг это матч)",
         store.other_sport_slots({"другие_виды": [чужой("19:30"), чужой("23:00")],
                                  "на_разбор": [{"домен": "mediaklikk.hu", "канал": "M4 Sport",
                                                 "start_kyiv": f"{ДЕНЬ}T19:30"}]}), set())
проверка("сторож: оба фильтра «эфир угадан, пары в эталоне нет» начинаются со слов из store",
         (parse_live.СНЯТО_НЕТ_В_ЭТАЛОНЕ.startswith(store.СНЯТО_НЕ_МАТЧ),
          parse_live.СНЯТО_НЕТ_В_ЭТАЛОНЕ_БТ.startswith(store.СНЯТО_НЕ_МАТЧ)), (True, True))
проверка("Ч2: снятый второй показ настоящего матча промежуток не открывает",
         store.other_sport_slots({"другие_виды": [чужой("23:00")],
                                  "снято": [снято("19:30", заголовок="Barcelona - Celta",
                                                  фильтр="вторая строка того же канала у той же игры")]}),
         set())
проверка("Ч2: строка-передача «не_матч» промежуток не открывает, но закрывает",
         store.other_sport_slots({"другие_виды": [чужой("19:30")],
                                  "не_матч": [{"домен": "mediaklikk.hu", "канал": "M4 Sport",
                                               "заголовок": "Felvezető műsor", "start_kyiv": f"{ДЕНЬ}T20:30"},
                                              {"домен": "mediaklikk.hu", "канал": "M4 Sport",
                                               "заголовок": "Sporthírek", "start_kyiv": f"{ДЕНЬ}T23:30"}]}),
         {("mediaklikk.hu", "M4 Sport", f"{ДЕНЬ} 19:50", f"{ДЕНЬ} 20:10", ГАНДБОЛ)})
проверка("каналы и сайты считаются порознь",
         store.other_sport_slots({"другие_виды": [чужой("19:30"), чужой("21:00", канал="M4 Sport+"),
                                                   чужой("21:00", домен="port.hu")]}), set())
проверка("старый файл без этих ключей — пусто", store.other_sport_slots({"games": []}), set())

print("2. заливка: отметка внутри промежутка отзывается сразу (Ч4–Ч6)")


def база(n):
    os.environ["STREAMS_DB"] = str(TMP / f"n{n}.db")
    conn = db.connect()
    db.init_db(conn)
    for домен in ("mediaklikk.hu", "port.hu", "sport1tv.hu"):
        conn.execute("INSERT INTO sources (domain, name, base_url, country) "
                     "VALUES (?, ?, ?, 'HU')", (домен, домен, f"https://{домен}/"))
    conn.commit()
    return conn


def отметки(conn):
    return sorted((r["domain"], r["alias"], r["miss_count"]) for r in conn.execute(
        "SELECT s.domain, ca.alias, ec.miss_count FROM event_channels ec "
        "JOIN channel_aliases ca ON ca.channel_id = ec.channel_id "
        "JOIN sources s ON s.id = ec.source_id"))


M4 = ("mediaklikk.hu", "M4 Sport", ФУТБОЛ)
SPORT1 = ("sport1tv.hu", "Sport1", "Ferencváros - Puskás")
первый = [игра(M4, SPORT1)]              # 10.12: матч объявлен на M4 Sport
второй = [игра(SPORT1)]                  # 14.12: mediaklikk.hu игр на день не даёт
слоты = store.other_sport_slots(ФАЙЛ)

conn = база(1)
store.save_games(conn, первый)
store.save_games(conn, второй)
проверка("без промежутков отметка «M4 Sport» висит (как было до книги 217)",
         отметки(conn), [("mediaklikk.hu", "M4 Sport", 0), ("sport1tv.hu", "Sport1", 0)])
итог = store.save_games(conn, второй, other_sport=слоты)
проверка("с промежутком — «M4 Sport» погашен, канал другого сайта цел",
         отметки(conn), [("mediaklikk.hu", "M4 Sport", store.MISS_LIMIT), ("sport1tv.hu", "Sport1", 0)])
проверка("в итоге заливки — сколько отозвано", итог.other_sport_gone, 1)
проверка("в итоге заливки — какая отметка: игра, канал сайта, сайт (для журнала)",
         итог.other_sport_rows,
         [f"#{conn.execute('SELECT id FROM events').fetchone()[0]} «M4 Sport» (mediaklikk.hu)"])

conn = база(2)
store.save_games(conn, первый)
итог = store.save_games(conn, первый, other_sport=слоты)
проверка("Ч6: отметку, подтверждённую этим же сбором, не трогаем",
         (отметки(conn), итог.other_sport_gone),
         ([("mediaklikk.hu", "M4 Sport", 0), ("sport1tv.hu", "Sport1", 0)], 0))

conn = база(3)
store.save_games(conn, [игра(M4, SPORT1, час_мин="20:40")])
итог = store.save_games(conn, [игра(SPORT1, час_мин="20:40")], other_sport=слоты)
проверка("Ч5: игра в 20:40 — за краем промежутка (до следующей строки меньше допуска) — цела",
         (отметки(conn), итог.other_sport_gone),
         ([("mediaklikk.hu", "M4 Sport", 0), ("sport1tv.hu", "Sport1", 0)], 0))

conn = база(4)
store.save_games(conn, первый)
чужие_слоты = store.other_sport_slots({"другие_виды": [чужой("19:30", канал="M4 Sport+"),
                                                       чужой("20:55", канал="M4 Sport+"),
                                                       чужой("19:30", домен="port.hu"),
                                                       чужой("20:55", домен="port.hu")]})
итог = store.save_games(conn, второй, other_sport=чужие_слоты)
проверка("Ч4: чужой вид идёт на ДРУГОМ канале сайта или у ДРУГОГО сайта — отметка цела",
         (len(чужие_слоты), отметки(conn), итог.other_sport_gone),
         (2, [("mediaklikk.hu", "M4 Sport", 0), ("sport1tv.hu", "Sport1", 0)], 0))

conn = база(6)
store.save_games(conn, [игра(("mediaklikk.hu", "M4 Sport", ЗАСТАВКА), SPORT1)])
итог = store.save_games(conn, второй, other_sport=слоты)
проверка("Ч7: отметка заведена из той же строки, что передача промежутка, — не наш случай (книга 213)",
         (отметки(conn), итог.other_sport_gone),
         ([("mediaklikk.hu", "M4 Sport", 0), ("sport1tv.hu", "Sport1", 0)], 0))

conn = база(5)
store.save_games(conn, первый)
итог = store.save_games(conn, второй, other_sport=слоты, punish=False)
проверка("переналивка того же файла (punish=False) — не отзывает", итог.other_sport_gone, 0)
итог = store.save_games(conn, второй, other_sport=слоты, add_only=True)
проверка("дозабор (add_only) — не отзывает", итог.other_sport_gone, 0)

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
