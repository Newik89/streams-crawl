# -*- coding: utf-8 -*-
r"""Книга 233: страница «пусто», с которой разбор снял игры, — расписание.

Отметка-сирота 26.12.2026 (#14365 «האל - לידס», yes Sport 1,
sport1.maariv.co.il): сайт 21.12 убрал матч, а канал висел живым до дня
игры. Счётчик меток времени у сайта, отдающего расписание данными, времени
не видит — в отчёте сбора страница дня «пусто», хотя разбор снял с неё 11
игр. Пустая страница гасить не вправе, и отметки такого сайта не гасли
никогда. Правило 5д `app/miss.py`: «пусто» с адреса, с которого в этом
сборе пришла игра, считается расписанием.

Каждый сценарий идёт настоящим путём: `store.save_games` с отчётом сбора.
В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_pusto_s_igrami.py

Выход 0 — все проверки зелёные.
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="pusto-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import db, miss, store  # noqa: E402

DAY = "2026-12-25"                 # день сбора
D1, D2 = "2026-12-26", "2026-12-27"
NOW = datetime(2026, 12, 25, 21, 0)
COLLECTED = "2026-12-25 21:00"

DATA = "data.test"       # сетка на каждый день, расписание данными: «пусто»
CHAN = "datachan.test"   # страница канала на каждый день, тоже данными
OTHER = "other.test"     # другой сайт: подтверждает, что игра есть
ПУСТО, ЕСТЬ, УПАЛА = "пусто", "расписание есть", "не открылась"

passed, failed = 0, []


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print("  ✔", name)
    else:
        failed.append(name)
        print("  ✖", name, extra)


def url(domain: str, channel: str, day: str) -> str:
    if domain == DATA:
        return f"https://data.test/wp-json/v1/broadcast/day/{day}/?live=1"
    if domain == CHAN:
        return f"https://datachan.test/api/epg/{channel.lower().replace(' ', '-')}?date={day}"
    return "https://other.test/tv/"


def fresh_db():
    fresh_db.n = getattr(fresh_db, "n", 0) + 1
    os.environ["STREAMS_DB"] = str(TMP / f"test{fresh_db.n}.db")
    conn = db.connect()
    db.init_db(conn)
    for domain in (DATA, CHAN, OTHER):
        conn.execute("INSERT INTO sources (domain, name, base_url, country) "
                     "VALUES (?, ?, ?, 'XX')", (domain, domain, f"https://{domain}/"))
    conn.commit()
    return conn


def game(home, away, day, hhmm, *entries):
    """entries — (сайт, канал): страница — за день игры."""
    return {"sport": "F", "league": "", "home": home, "away": away,
            "start_kyiv": f"{day}T{hhmm}", "start_utc": "",
            "entries": [{"source": e[0], "channel": e[1],
                         "url": url(e[0], e[1], day), "raw_title": ""}
                        for e in entries]}


def row(domain, day, verdict=ПУСТО, channel=""):
    return {"domain": domain, "channel": channel, "day": day, "итог": verdict,
            "url": url(domain, channel, day)}


def run(first, second, rows):
    """Первая заливка заводит игры и отметки (отчёта нет — не гасит ничего),
    вторая — проверяемый сбор."""
    conn = fresh_db()
    store.save_games(conn, first, now=NOW)
    store.save_games(conn, second, now=NOW, punish=True,
                     coverage=miss.покрытие_из_отчёта(rows), collected=COLLECTED)
    return conn


def miss_of(conn, domain, channel, home):
    r = conn.execute(
        "SELECT ec.miss_count FROM event_channels ec "
        "JOIN sources s ON s.id = ec.source_id "
        "JOIN channel_aliases ca ON ca.channel_id = ec.channel_id "
        "AND ca.source_id = ec.source_id "
        "JOIN events e ON e.id = ec.event_id "
        "WHERE s.domain = ? AND ca.alias = ? AND e.team_home_auto = ?",
        (domain, channel, home)).fetchone()
    return r[0] if r else None


HULL = ("Hull", "Leeds", D1, "19:20")          # матч, который сайт убрал
EVERTON = ("Everton", "Sunderland", D1, "17:00")
VILLA = ("Aston Villa", "Fulham", D1, "14:30")
NEXT = ("Celtic", "Dundee", D2, "17:00")

print("Книга 233 — страница «пусто», давшая игры (правило 5д)")

# ── сетка на день: сайт убрал матч вовсе (сирота) ────────────────────────────
было = [game(*HULL, (DATA, "Sport 1")), game(*EVERTON, (DATA, "Sport 4"))]
стало = [game(*EVERTON, (DATA, "Sport 4"))]
отчёт = [row(DATA, D1), row(DATA, D2)]
conn = run(было, стало, отчёт)
check("сирота: страница дня «пусто», но игры с неё пришли — канал убранного матча гаснет",
      miss_of(conn, DATA, "Sport 1", "Hull") == 1, miss_of(conn, DATA, "Sport 1", "Hull"))
check("подтверждённый матч той же страницы не тронут",
      miss_of(conn, DATA, "Sport 4", "Everton") == 0)

conn = run(было + [game(*NEXT, (DATA, "Sport 4"))],
           [game(*NEXT, (DATA, "Sport 4"))], отчёт)
check("игры пришли только со страницы ДРУГОГО дня — страница дня игры пуста, не гасим",
      miss_of(conn, DATA, "Sport 1", "Hull") == 0)
check("…и второй матч пустого дня тоже не гасим",
      miss_of(conn, DATA, "Sport 4", "Everton") == 0)

conn = run(было, стало, [row(DATA, D1, УПАЛА), row(DATA, D2)])
check("страница дня «не открылась» — правило её не лечит, не гасим",
      miss_of(conn, DATA, "Sport 1", "Hull") == 0)

conn = run(было, стало, [row(DATA, D1, "заглушка защиты"), row(DATA, D2)])
check("страница дня «заглушка защиты» — не гасим",
      miss_of(conn, DATA, "Sport 1", "Hull") == 0)

conn = run(было, стало, [row(DATA, D2)])
check("страницы дня игры в отчёте нет вовсе — не гасим",
      miss_of(conn, DATA, "Sport 1", "Hull") == 0)

conn = run(было, стало, [row(DATA, D1, ЕСТЬ), row(DATA, D2)])
check("счётчик увидел время («расписание есть») — гаснет по прежним правилам",
      miss_of(conn, DATA, "Sport 1", "Hull") == 1)

conn = run(было + [game(*VILLA, (DATA, "Sport 2")),
                   game("Chelsea", "Arsenal", D1, "21:00", (DATA, "Sport 3"))],
           стало, отчёт)
check("сайт дал на день меньше половины прежних игр — правило 6 не даёт гасить",
      miss_of(conn, DATA, "Sport 1", "Hull") == 0)

# ── сетка на день: матч перенесён с канала на канал ──────────────────────────
было_п = [game(*HULL, (DATA, "Sport 1"), (OTHER, "Arena 1"))]
стало_п = [game(*HULL, (DATA, "Sport 2"), (OTHER, "Arena 1"))]
conn = run(было_п, стало_п, отчёт + [row(OTHER, DAY, ЕСТЬ)])
check("перенос на другой канал: страница «пусто» дала игру — старый канал гаснет",
      miss_of(conn, DATA, "Sport 1", "Hull") == 1)
check("новый канал живой", miss_of(conn, DATA, "Sport 2", "Hull") == 0)
check("канал другого сайта не тронут", miss_of(conn, OTHER, "Arena 1", "Hull") == 0)

# ── страницы каналов: доказывает только своя страница ────────────────────────
ARSENAL = ("Chelsea", "Arsenal", D1, "21:00")
было_к = [game(*HULL, (CHAN, "Sport 1")), game(*EVERTON, (CHAN, "Sport 1")),
          game(*ARSENAL, (CHAN, "Sport 1")), game(*VILLA, (CHAN, "Sport 2"))]
стало_к = [game(*EVERTON, (CHAN, "Sport 1")), game(*ARSENAL, (CHAN, "Sport 1"))]
отчёт_к = [row(CHAN, D1, channel="Sport 1"), row(CHAN, D1, channel="Sport 2")]
conn = run(было_к, стало_к, отчёт_к)
check("страница канала «пусто» дала игру — убранный матч этого канала гаснет",
      miss_of(conn, CHAN, "Sport 1", "Hull") == 1, miss_of(conn, CHAN, "Sport 1", "Hull"))
check("страница другого канала «пусто» без игр — его отметка не гаснет",
      miss_of(conn, CHAN, "Sport 2", "Aston Villa") == 0)

# ── сам ответ правила: причина словами, покрытие ─────────────────────────────
conn = fresh_db()
г = miss.Гашение(conn, miss.покрытие_из_отчёта(отчёт), True, COLLECTED, store.MISS_LIMIT)
г.жили[(1, D1)] = 1
ответ = г.почему_нельзя(source_id=1, channel_id=8, адрес=url(DATA, "", D1),
                        start=f"{D1} 19:20", в_сборе=True)
check("игр со страницы ещё нет — причина прежняя «5»", ответ.startswith("5:"), ответ)
г.учесть(1, D1, 10, 7, адрес=url(DATA, "", D1), start=f"{D1}T17:00")
ответ = г.почему_нельзя(source_id=1, channel_id=8, адрес=url(DATA, "", D1),
                        start=f"{D1} 19:20", в_сборе=True)
check("игра со страницы пришла — гасить можно (ответ пуст)", ответ == "", ответ)
ответ = г.почему_нельзя(source_id=1, channel_id=8, адрес=url(DATA, "", D2),
                        start=f"{D2} 19:20", в_сборе=True)
check("страница соседнего дня игр не дала — причина «5»", ответ.startswith("5:"), ответ)
cov = miss.покрытие_из_отчёта(отчёт, {url(DATA, "", D1) + "x"})
check("адрес сверяется буква в букву: похожий адрес страницу не оживляет",
      not cov.страница_цела(url(DATA, "", D1), D1, set()))
cov = miss.покрытие_из_отчёта([row(DATA, D1, УПАЛА)], {url(DATA, "", D1)})
check("покрытие: «не открылась» с играми с адреса — страница не цела",
      not cov.страница_цела(url(DATA, "", D1), D1, set()))
г = miss.Гашение(conn, miss.Покрытие(), True, COLLECTED, store.MISS_LIMIT)
г.учесть(1, D1, 10, 7, адрес=url(DATA, "", D1), start=f"{D1}T17:00")
check("покрытие собрано без строк отчёта — правило молчит, ничего не падает",
      г.почему_нельзя(source_id=1, channel_id=8, адрес=url(DATA, "", D1),
                      start=f"{D1} 19:20", в_сборе=True).startswith("4"))

print(f"\nИтого: {passed} зелёных, {len(failed)} красных")
if failed:
    for name in failed:
        print("  ✖", name)
    sys.exit(1)
