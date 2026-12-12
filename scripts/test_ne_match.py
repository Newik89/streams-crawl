# -*- coding: utf-8 -*-
"""Книга 213: правка-отсев убрала единственную «игру» сайта за день — прежняя
отметка канала не должна висеть до времени игры (#13609, «BG Ring»,
12.12.2026: передача-обзор двух еврокубков стояла каналом у матча Кубка
Испании; после книги 212 сайт tv.dir.bg давал на 15.12 ноль игр, и правило 6
`app/miss.py` не давало считать пропуск).

Что проверяется:
  1. `pipeline.not_a_match` (Н1–Н4): какие причины отсева значат «передача».
  2. Сторож: каждая причина отсева в `pipeline.classify` учтена здесь —
     новая причина без решения «отзывает / не отзывает» красит тест.
  3. Разбор среза книги 212 отдаёт строку-обзор списком «не_матч».
  4. `store.not_match_rows` и заливка (О1–О3): отметка той же строки гаснет,
     чужие и подтверждённые — целы; переналивка и дозабор не отзывают.

В сеть не ходит, своя временная база:

    python scripts/test_ne_match.py
"""

from __future__ import annotations

import os
import re
import sys
import tempfile
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="ne-match-"))
os.environ["STREAMS_DB"] = str(TMP / "none.db")

import kniga  # noqa: E402
from app import db, pipeline, store  # noqa: E402

зелёных = красных = 0


def проверка(имя, вышло, ждём):
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✗ {имя}: вышло {вышло!r}, ждём {ждём!r}")


print("1. какие причины отсева значат «передача, а не матч» (Н1–Н4)")
ЗАГОЛОВОК = "УЕФА Лига Европа / УЕФА Лига на конференциите - обзори"
for что, причина, заголовок, пара, ждём in [
        ("Н1: стоп-слово стоит в заголовке",
         "стоп-слово в заголовке: обзори", ЗАГОЛОВОК, ("", ""), True),
        ("Н1: слово в другом регистре и с лишними пробелами",
         "стоп-слово в заголовке: обзори", "Лига  ОБЗОРИ", ("", ""), True),
        ("Н1: слова в заголовке нет (номер серии в поле пары)",
         "стоп-слово в заголовке: S01E02", "A-League Men", ("", ""), False),
        ("Н2: имя канала — сторона пары из заголовка",
         pipeline.CHANNEL_SIDE, "Sky Sport - Bundesliga", ("Sky Sport", "Bundesliga"), True),
        ("Н2: названия лиг — стороны пары из заголовка",
         pipeline.LEAGUE_SIDE, ЗАГОЛОВОК,
         ("УЕФА Лига Европа", "УЕФА Лига на конференциите - обзори"), True),
        ("Н2: пара взята не из заголовка",
         pipeline.LEAGUE_SIDE, "Fotbal", ("Liga Evropy", "Liga mistrů"), False),
        ("Н3: слово в поле пары", "стоп-слово или запись в паре: studio",
         "Liga národů", ("", ""), False),
        ("Н3: слово записи в описании (tv24.co.uk «A-League Men», Highlights)",
         "запись или студия: Highlights", "A-League Men Highlights", ("", ""), False),
        ("Н3: жанр в рубрике (novasports.gr, передача перед матчем)",
         "стоп-жанр в рубрике: Λιγο Πριν τη Σεντρα", "Ατρόμητος - Ολυμπιακός", ("", ""), False),
        ("Н4: нет пометки эфира", pipeline.NO_LIVE, "A - B", ("A", "B"), False),
        ("Н4: не видно пары", pipeline.NO_PAIR, "Новости", ("", ""), False),
        ("Н4: чужой вид спорта", "другой вид спорта: хоккей", "A - B", ("A", "B"), False),
        ("Н4: вид спорта не определён", "вид спорта не определён", "A - B", ("A", "B"), False),
        ("пустая причина", "", "A - B", ("A", "B"), False)]:
    проверка(что, pipeline.not_a_match(причина, заголовок, *пара), ждём)

print("2. сторож: каждая причина отсева в classify и live.check учтена")
#: дословно правые части `row.reason = …` в `app/pipeline.py`. Появилась
#: новая — решить, отзывает ли она прежнюю отметку (`pipeline.not_a_match`,
#: Н1–Н4), и вписать сюда
УЧТЕНЫ = {
    "verdict.reason",                          # слово `live.check`: ниже
    "CHANNEL_SIDE",                            # Н2 — отзывает
    "LEAGUE_SIDE",                             # Н2 — отзывает
    "no_pair_reason",                          # то же слово `live.check`
    'f"другой вид спорта: {decision.word}"',   # Н4 — свой список «другие_виды»
    '"вид спорта не определён"',               # Н4 — очередь владельца
    "NO_PAIR",                                 # Н4
    '"не разобрали время"',                    # Н4 — без времени гасить нечего
}
код = (ROOT / "app" / "pipeline.py").read_text(encoding="utf-8")
в_коде = {m.strip() for m in re.findall(r"row\.reason = (.+)", код)}
проверка("новых причин отсева без решения нет", sorted(в_коде - УЧТЕНЫ), [])
проверка("в списке сторожа нет причин, которых уже нет в коде",
         sorted(УЧТЕНЫ - в_коде), [])
#: дословно начала причин отказа `live.check` (`Verdict(False, …)` в
#: `app/live.py`) → отзывает ли причина прежнюю отметку, когда слово стоит в
#: заголовке. Новая причина — решить и вписать
ПРИЧИНЫ_LIVE = {
    "{NEXT_PART}{part}": False,              # Н4: продолжение того же показа
    "стоп-слово в заголовке": True,          # Н1
    "стоп-жанр в рубрике": False,            # Н3
    "запись или студия": False,              # Н3
    "стоп-слово или запись в паре": False,   # Н3
    "нет маркера прямого эфира": False,      # Н4
    "не видно пары команд": False,           # Н4
}
слова_live = set(re.findall(r'Verdict\(False, f?"([^":]+)',
                            (ROOT / "app" / "live.py").read_text(encoding="utf-8")))
проверка("новых причин отказа `live.check` без решения нет",
         sorted(слова_live - set(ПРИЧИНЫ_LIVE)), [])
проверка("решение сторожа по каждой причине совпадает с not_a_match",
         {w: pipeline.not_a_match(f"{w}: слово", "заголовок со словом слово")
          for w in ПРИЧИНЫ_LIVE if not w.startswith("{")},
         {w: да for w, да in ПРИЧИНЫ_LIVE.items() if not w.startswith("{")})

print("3. разбор среза книги 212: строка-обзор уходит списком «не_матч»")
games, журнал = kniga.parse_slice("sbor-653-obzor-dvuh-lig", TMP)
if games is None:
    проверка("срез разобран", журнал[-400:], "")
else:
    обзор = [r for r in games.get("не_матч") or []
             if r["домен"].endswith("tv.dir.bg") and "обзори" in r["заголовок"]
             and r["start_kyiv"] == "2026-12-15T20:00"]
    проверка("строка «… - обзори» 15.12 20:00 в списке «не_матч»", len(обзор), 1)
    проверка("у строки есть канал сайта и причина",
             bool(обзор and обзор[0]["канал"] and обзор[0]["причина"]),
             True)
    проверка("игрой строка не встала",
             [g for g in games.get("games") or [] if "обзори" in (g.get("away") or "")], [])

print("4. заливка: отметка той же строки отзывается сразу (О1–О3)")
ЗАВТРА = (date.today() + timedelta(days=1)).isoformat()
ОБЗОР = "УЕФА Лига Европа / УЕФА Лига на конференциите - обзори"


def база(n):
    os.environ["STREAMS_DB"] = str(TMP / f"n{n}.db")
    conn = db.connect()
    db.init_db(conn)
    for домен in ("tv.dir.bg", "movistarplus.es"):
        conn.execute("INSERT INTO sources (domain, name, base_url, country) "
                     "VALUES (?, ?, ?, 'BG')", (домен, домен, f"https://{домен}/"))
    conn.commit()
    return conn


def игра(*строки, час=20):
    """строки — (сайт, канал, исходный заголовок)."""
    return {"sport": "F", "league": "", "home": "CE Europa", "away": "Malaga",
            "start_kyiv": f"{ЗАВТРА}T{час:02d}:00", "start_utc": "",
            "entries": [{"source": сайт, "channel": канал, "url": f"https://{сайт}/tv",
                         "raw_title": заголовок} for сайт, канал, заголовок in строки]}


def отметки(conn):
    return sorted((r["alias"], r["miss_count"]) for r in conn.execute(
        "SELECT ca.alias, ec.miss_count FROM event_channels ec "
        "JOIN channel_aliases ca ON ca.channel_id = ec.channel_id"))


def не_матч(канал="Ring", заголовок=ОБЗОР, час=20):
    return {"не_матч": [{"домен": "www.tv.dir.bg", "канал": канал, "заголовок": заголовок,
                        "start_kyiv": f"{ЗАВТРА}T{час:02d}:00",
                        "причина": pipeline.LEAGUE_SIDE}]}


MOVISTAR = ("movistarplus.es", "M+ Liga de Campeones 2", "Europa - Malaga")
RING = ("tv.dir.bg", "Ring", ОБЗОР)
первый = [игра(MOVISTAR, RING)]          # старый код: обзор встал каналом игры
второй = [игра(MOVISTAR)]                # новый код: у tv.dir.bg игр на день нет

проверка("not_match_rows: сайт без www, канал, заголовок, время",
         store.not_match_rows(не_матч()),
         {("tv.dir.bg", "Ring", ОБЗОР, f"{ЗАВТРА} 20:00")})
проверка("старый файл без ключа «не_матч» — пусто", store.not_match_rows({}), set())

conn = база(1)
store.save_games(conn, первый)
store.save_games(conn, второй)
проверка("без списка «не_матч» ложная отметка висит (как было до книги 213)",
         отметки(conn), [("M+ Liga de Campeones 2", 0), ("Ring", 0)])
итог = store.save_games(conn, второй, not_match=store.not_match_rows(не_матч()))
проверка("со списком — отметка «Ring» погашена, чужая цела",
         отметки(conn), [("M+ Liga de Campeones 2", 0), ("Ring", store.MISS_LIMIT)])
проверка("в итоге заливки — сколько отозвано", итог.not_match_gone, 1)

conn = база(2)
store.save_games(conn, первый)
итог = store.save_games(conn, первый, not_match=store.not_match_rows(не_матч()))
проверка("О3: отметку, подтверждённую этим же сбором, не трогаем",
         (отметки(conn), итог.not_match_gone),
         ([("M+ Liga de Campeones 2", 0), ("Ring", 0)], 0))

for n, (что, список) in enumerate([
        ("О1: другой заголовок", не_матч(заголовок="Студия - обзори")),
        ("О1: другой канал сайта", не_матч(канал="Diema Sport")),
        ("О2: строка дальше 60 минут от игры", не_матч(час=18))], start=3):
    conn = база(n)
    store.save_games(conn, первый)
    store.save_games(conn, второй, not_match=store.not_match_rows(список))
    проверка(f"{что} — отметка цела", отметки(conn),
             [("M+ Liga de Campeones 2", 0), ("Ring", 0)])

conn = база(6)
store.save_games(conn, первый)
store.save_games(conn, второй, not_match=store.not_match_rows(не_матч(час=19)))
проверка("О2: строка в 19:00 у игры 20:00 (сверка свела «тот же час») — отметка погашена",
         отметки(conn), [("M+ Liga de Campeones 2", 0), ("Ring", store.MISS_LIMIT)])

conn = база(7)
store.save_games(conn, первый)
store.save_games(conn, второй, punish=False, not_match=store.not_match_rows(не_матч()))
проверка("переналивка того же файла (punish=False) — не отзывает",
         отметки(conn), [("M+ Liga de Campeones 2", 0), ("Ring", 0)])
conn = база(8)
store.save_games(conn, первый)
store.save_games(conn, второй, add_only=True, not_match=store.not_match_rows(не_матч()))
проверка("дозабор (add_only) — не отзывает",
         отметки(conn), [("M+ Liga de Campeones 2", 0), ("Ring", 0)])

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
