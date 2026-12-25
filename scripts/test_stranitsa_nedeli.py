# -*- coding: utf-8 -*-
r"""Книга 232: канал, с которого сайт перенёс матч, гаснет и у игры другого дня.

Жалоба владельца 26.12.2026 (#14317 Aston Villa — Leeds, #14324 Hull —
Liverpool): livesoccertv.com 21.12 перенёс оба матча с Super Sport 3 на Super
Sport 2, новый канал встал, а старый висел живым до дня игры. Страница канала
у сайта одна на всю неделю, в отчёте сбора у неё день сбора — правило 5
`app/miss.py` не находило страницу «на день игры». Правило 5г читает саму
страницу: скачана, цела и дошла дальше начала игры — значит, матч бы показала.

Каждый сценарий идёт настоящим путём: `store.save_games` с отчётом сбора.
В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_stranitsa_nedeli.py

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

TMP = Path(tempfile.mkdtemp(prefix="nedelya-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import db, miss, store  # noqa: E402

DAY = "2026-12-21"                 # день сбора
D1, D2 = "2026-12-22", "2026-12-23"
NOW = datetime(2026, 12, 21, 9, 0)
COLLECTED = "2026-12-21 09:00"

WEEK = "week.test"       # одна страница канала на всю неделю, адрес без даты
WGRID = "weekgrid.test"  # одна сетка на всю неделю, адрес без даты
DATED = "dated.test"     # страница канала на каждый день, дата в адресе
OTHER = "other.test"     # другой сайт: подтверждает, что игра есть

passed, failed = 0, []


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print("  ✔", name)
    else:
        failed.append(name)
        print("  ✖", name, extra)


def url(domain: str, channel: str, day: str = DAY) -> str:
    slug = channel.lower().replace(" ", "-")
    if domain == WEEK:
        return f"https://week.test/channels/{slug}-digitalb/"
    if domain == WGRID:
        return "https://weekgrid.test/tv-guide/"
    if domain == DATED:
        return f"https://dated.test/channel/{slug}?date={day}"
    return "https://other.test/tv/"


def fresh_db():
    fresh_db.n = getattr(fresh_db, "n", 0) + 1
    os.environ["STREAMS_DB"] = str(TMP / f"test{fresh_db.n}.db")
    conn = db.connect()
    db.init_db(conn)
    for domain in (WEEK, WGRID, DATED, OTHER):
        conn.execute("INSERT INTO sources (domain, name, base_url, country) "
                     "VALUES (?, ?, ?, 'XX')", (domain, domain, f"https://{domain}/"))
    conn.commit()
    return conn


def game(home, away, day, hhmm, *entries):
    """entries — (сайт, канал) или (сайт, канал, день страницы)."""
    return {"sport": "F", "league": "", "home": home, "away": away,
            "start_kyiv": f"{day}T{hhmm}", "start_utc": "",
            "entries": [{"source": e[0], "channel": e[1],
                         "url": url(e[0], e[1], e[2] if len(e) > 2 else DAY),
                         "raw_title": ""} for e in entries]}


def row(domain, channel="", verdict="расписание есть", day=DAY):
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


VILLA = ("Aston Villa", "Leeds", D1, "14:30")
LATER = ("Kilmarnock", "Rangers", D1, "19:45")       # позже в тот же день
EARLY = ("Hearts", "Hibernian", D1, "12:00")         # раньше игры отметки
NEXT = ("Celtic", "Dundee", D2, "17:00")             # на следующий день

print("Книга 232 — страница недели (правило 5г)")

# ── страница канала на всю неделю ────────────────────────────────────────────
было = [game(*VILLA, (WEEK, "Super Sport 3"), (OTHER, "Arena 1")),
        game(*LATER, (WEEK, "Super Sport 3"))]
стало = [game(*VILLA, (WEEK, "Super Sport 2"), (OTHER, "Arena 1")),
         game(*LATER, (WEEK, "Super Sport 3"))]
отчёт = [row(WEEK, "Super Sport 2"), row(WEEK, "Super Sport 3"), row(OTHER)]
conn = run(было, стало, отчёт)
check("жалоба: сайт перенёс матч завтрашнего дня на другой канал — старый гаснет",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 1,
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa"))
check("новый канал у матча живой",
      miss_of(conn, WEEK, "Super Sport 2", "Aston Villa") == 0)
check("подтверждённый матч старого канала не тронут",
      miss_of(conn, WEEK, "Super Sport 3", "Kilmarnock") == 0)
check("канал другого сайта у матча не тронут",
      miss_of(conn, OTHER, "Arena 1", "Aston Villa") == 0)

conn = run(было[:1] + [game(*NEXT, (WEEK, "Super Sport 3"))],
           стало[:1] + [game(*NEXT, (WEEK, "Super Sport 3"))], отчёт)
check("страница дошла до следующего дня — тоже доказательство",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 1)

conn = run(было[:1], стало[:1], отчёт)
check("со страницы канала позже ничего не пришло — не гасим (могла оборваться)",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 0)

conn = run(было[:1] + [game(*EARLY, (WEEK, "Super Sport 3"))],
           стало[:1] + [game(*EARLY, (WEEK, "Super Sport 3"))], отчёт)
check("со страницы канала пришла только игра РАНЬШЕ — не гасим",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 0)

conn = run(было[:1] + [game(*LATER, (WEEK, "Super Sport 2"))],
           стало[:1] + [game(*LATER, (WEEK, "Super Sport 2"))], отчёт)
check("позже пришла игра ДРУГОГО канала сайта — странице этого канала не доказательство",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 0)

conn = run(было, стало, [row(WEEK, "Super Sport 2"),
                         row(WEEK, "Super Sport 3", "не открылась"), row(OTHER)])
check("страница старого канала не открылась — не гасим",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 0)

conn = run(было, стало, [row(WEEK, "Super Sport 2"), row(OTHER)])
check("страницы старого канала в сборе нет вовсе — не гасим",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 0)

conn = run(было, стало, [row(WEEK, "Super Sport 2", day=D2),
                         row(WEEK, "Super Sport 3", day=D2), row(OTHER)])
check("страница скачана за день ПОЗЖЕ игры — не гасим",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 0)

# ── сайт вернулся к странице на каждый день: решают прежние правила ──────────
по_дням = [row(WEEK, "Super Sport 2"), row(WEEK, "Super Sport 3"),
           row(WEEK, "Super Sport 2", day=D1), row(WEEK, "Super Sport 3", day=D1),
           row(OTHER)]
conn = run(было[:1], стало[:1], по_дням)
check("сайт даёт страницу на день игры — гаснет по прежнему правилу, без игры позже",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 1)
по_дням[3] = row(WEEK, "Super Sport 3", "не открылась", day=D1)
conn = run(было, стало, по_дням)
check("страница на день игры есть, но упала — страница дня сбора её не заменяет",
      miss_of(conn, WEEK, "Super Sport 3", "Aston Villa") == 0)

# ── адрес с датой: правило 5г не вмешивается ─────────────────────────────────
было_д = [game(*VILLA, (DATED, "Super Sport 3", D1), (OTHER, "Arena 1")),
          game(*LATER, (DATED, "Super Sport 3", D1))]
стало_д = [game(*VILLA, (DATED, "Super Sport 2", D1), (OTHER, "Arena 1")),
           game(*LATER, (DATED, "Super Sport 3", D1))]
conn = run(было_д, стало_д, [row(DATED, "Super Sport 2"), row(DATED, "Super Sport 3"),
                             row(OTHER)])
check("датированные страницы, дня игры в сборе нет — не гасим, как раньше",
      miss_of(conn, DATED, "Super Sport 3", "Aston Villa") == 0)
conn = run(было_д, стало_д, [row(DATED, "Super Sport 2", day=D1),
                             row(DATED, "Super Sport 3", day=D1), row(OTHER)])
check("датированные страницы, день игры скачан — гаснет, как раньше",
      miss_of(conn, DATED, "Super Sport 3", "Aston Villa") == 1)

# ── одна сетка на всю неделю ─────────────────────────────────────────────────
было_с = [game(*VILLA, (WGRID, "Sport A"), (OTHER, "Arena 1")),
          game(*LATER, (WGRID, "Sport C"))]
стало_с = [game(*VILLA, (WGRID, "Sport B"), (OTHER, "Arena 1")),
           game(*LATER, (WGRID, "Sport C"))]
conn = run(было_с, стало_с, [row(WGRID), row(OTHER)])
check("сетка недели: матч перенесён на другой канал, сетка дошла дальше — старый гаснет",
      miss_of(conn, WGRID, "Sport A", "Aston Villa") == 1)
conn = run(было_с[:1], стало_с[:1], [row(WGRID), row(OTHER)])
check("сетка недели: позже игр нет — не гасим",
      miss_of(conn, WGRID, "Sport A", "Aston Villa") == 0)
conn = run(было_с, стало_с, [row(WGRID, verdict="не открылась"), row(OTHER)])
check("сетка недели не открылась — не гасим",
      miss_of(conn, WGRID, "Sport A", "Aston Villa") == 0)

# ── сам ответ правила: причина словами ───────────────────────────────────────
conn = fresh_db()
cov = miss.покрытие_из_отчёта(отчёт)
г = miss.Гашение(conn, cov, True, COLLECTED, store.MISS_LIMIT)
г.жили[(1, D1)] = 1
г.учесть(1, D1, 10, 7, адрес=url(WEEK, "Super Sport 2"), start=f"{D1}T14:30")
ответ = г.почему_нельзя(source_id=1, channel_id=8, адрес=url(WEEK, "Super Sport 3"),
                        start=f"{D1} 14:30", в_сборе=True)
check("страница цела, но дальше игры не дошла — причина «5г»", ответ.startswith("5г"), ответ)
ответ = miss.Гашение(conn, miss.покрытие_из_отчёта([row(WEEK, "Super Sport 2")]),
                     True, COLLECTED, store.MISS_LIMIT).почему_нельзя(
    source_id=1, channel_id=8, адрес=url(WEEK, "Super Sport 3"),
    start=f"{D1} 14:30", в_сборе=True)
check("страницы канала нет — причина прежняя «5»", ответ.startswith("5:"), ответ)

print(f"\nИтого: {passed} зелёных, {len(failed)} красных")
if failed:
    for name in failed:
        print("  ✖", name)
    sys.exit(1)
