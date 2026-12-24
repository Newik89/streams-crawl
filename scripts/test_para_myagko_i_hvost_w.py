# -*- coding: utf-8 -*-
r"""Книга 231 (слово владельца 24.12.2026: «да, делай отдельной книгой после
229»): теннисная пара на витрине — хвост « W» и чтение по одной фамилии.

Замер 24.12 по 389 парным играм из сохранённых сборов: твёрдо (книга 229)
имя собиралось у 5 игр; не спотыкаясь о хвост « W» — у 12; читая ещё и одну
фамилию, когда игрок с ней в словаре один, — у 22.

Что проверяем (правила — `app/store.py`, `pair_shown`, В5–В6):
  В5. хвост « W» снимается перед чтением и возвращается к имени — не теряется;
      пару без хвоста словарь знает целиком — берётся его запись, с хвостом;
  В6. кусок из одной фамилии читается, когда игрок с ней в словаре ровно
      один; фамилию двух игроков не читаем; мягко собранная пара на витрине
      показана, но «названной» не считается (остаётся в «Names to fix»);
  В4 (книга 229) цел: в базе текст сайта, повторный сбор двойников не даёт.
В сеть не ходит, база временная. Запуск: python scripts/test_para_myagko_i_hvost_w.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="para-myagko-"))
os.environ["STREAMS_DB"] = str(TMP / "t.db")

from app import db, dictionary, names, store  # noqa: E402

зелёных = красных = 0
ДЕНЬ = (date.today() + timedelta(days=2)).isoformat()
ЧАСЫ = datetime.combine(date.today(), datetime.min.time()).replace(hour=12)
ЛИГА = "WTA 500 Tokyo"


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def игра(home, away, час, sport="T"):
    return {"sport": sport, "league": ЛИГА, "home": home, "away": away,
            "start_kyiv": f"{ДЕНЬ}T{час}", "start_utc": f"{ДЕНЬ}T08:30",
            "entries": [{"source": "sportklub.hr", "channel": "SK 5", "url": "",
                         "raw_title": f"{ЛИГА}: {home} - {away} (parovi)"}]}


db.init_db()
conn = db.connect()
conn.execute("INSERT INTO sources (id, domain, name, base_url, country, enabled) "
             "VALUES (1, 'sportklub.hr', 'sportklub.hr', 'https://sportklub.hr/', 'HR', 1)")
conn.commit()
for написание, игрок in (
        ("Dabrowski G.", "Dabrowski G."), ("Stefani L.", "Stefani L."),
        ("Kozyreva M.", "Kozyreva M."), ("Zvonareva V.", "Zvonareva V."),
        ("Klepac A.", "Klepac A."), ("Joint M.", "Joint M."),
        ("L. Kichenok", "Kichenok L."), ("Muhammad A.", "Muhammad A."),
        ("Ruud", "Ruud C."), ("Borges", "Borges N."),
        ("Cash J.", "Cash J."), ("Cash R.", "Cash R."), ("Glasspool L.", "Glasspool L."),
        ("Li W.", "Li W."), ("Tang Q.", "Tang Q."),
        # пару без хвоста словарь знает целиком, в своём порядке
        ("Perez/Schuurs", "Schuurs D./Perez E.")):
    dictionary.remember_team(conn, написание, игрок)
conn.commit()
names.set_overrides({})

ИГРЫ = [
    игра("Dabrowski/Stefani W", "Kozyreva/Zvonareva W", "09:00"),
    игра("Joint/Klepač W", "L. Kichenok/Muhammad W", "10:00"),
    игра("Ruud/Borges W", "Perez/Schuurs W", "11:00"),
    игра("Cash/Glasspool", "Tang/Li W", "12:00"),
    игра("Kozyreva/Zvonareva", "Neznakoma/Stefani W", "13:00"),
    игра("Dabrowski/Stefani W", "Kozyreva/Zvonareva W", "14:00", sport="F"),
]


def база(conn):
    return [(r[0], r[1], r[2]) for r in conn.execute(
        "SELECT sport, team_home_auto, team_away_auto FROM events ORDER BY start_kyiv")]


def витрина(conn):
    return {g["time"]: (g["home"], g["away"], g["named"]) for g in store.schedule(conn, now=ЧАСЫ)}


store.save_games(conn, ИГРЫ, now=ЧАСЫ, punish=False)
первый = база(conn)
показ = витрина(conn)

print("В5. Хвост « W» не мешает собрать пару и не теряется")
проверка("твёрдые игроки: «Ruud/Borges W» → «Ruud C./Borges N. W»", показ["11:00"][0], "Ruud C./Borges N. W")
проверка("пару без хвоста словарь знает целиком — его запись и его порядок, с хвостом",
         показ["11:00"][1], "Schuurs D./Perez E. W")
проверка("обе стороны собраны твёрдо — игра названа", показ["11:00"][2], True)

print("В6. Одна фамилия читается, когда игрок с ней в словаре один")
проверка("«Dabrowski/Stefani W - Kozyreva/Zvonareva W» → имена игроков, хвост на месте",
         показ["09:00"][:2], ("Dabrowski G./Stefani L. W", "Kozyreva M./Zvonareva V. W"))
проверка("без регистра и надстрочных знаков («Klepač»); инициал впереди («L. Kichenok») — написание словаря",
         показ["10:00"][:2], ("Joint M./Klepac A. W", "Kichenok L./Muhammad A. W"))
проверка("пара без хвоста собирается так же", показ["13:00"][0], "Kozyreva M./Zvonareva V.")
проверка("мягко собранная игра показана, но «названной» не считается — остаётся в «Names to fix»",
         (показ["09:00"][2], показ["10:00"][2]), (False, False))

print("В6. Ничего лишнего не угадываем")
проверка("фамилию «Cash» в словаре носят двое — пара не собирается",
         показ["12:00"][0], names.suggest_canonical("Cash/Glasspool"))
проверка("«Tang/Li W»: хвост — не инициал игрока «Li W.»; фамилии по одной → «Tang Q./Li W. W»",
         показ["12:00"][1], "Tang Q./Li W. W")
проверка("один игрок незнаком — показ прежний, хвост на месте",
         показ["13:00"][1], names.suggest_canonical("Neznakoma/Stefani W"))
проверка("не теннис не трогаем", показ["14:00"][0], names.suggest_canonical("Dabrowski/Stefani W"))
словарь_имён = dictionary.team_overrides(conn)
книга = store.pair_book(словарь_имён)
проверка("`pair_shown`: твёрдо «Kozyreva/Zvonareva W» не собирается, мягко — да; пустое и не-пара — пусто",
         [store.pair_shown(словарь_имён, "Kozyreva/Zvonareva W", книга),
          store.pair_shown(словарь_имён, "Kozyreva/Zvonareva W", книга, soft=True),
          store.pair_shown(словарь_имён, " W", книга, soft=True),
          store.pair_shown(словарь_имён, "Zvonareva W", книга, soft=True)],
         ["", "Kozyreva M./Zvonareva V. W", "", ""])

print("В4 (книга 229). Меняется только показ")
проверка("в базе — текст сайта, с хвостом", первый[0], ("T", "Dabrowski/Stefani W", "Kozyreva/Zvonareva W"))
store.save_games(conn, ИГРЫ, now=ЧАСЫ, punish=False)
store.save_games(conn, ИГРЫ, now=ЧАСЫ, punish=False)
проверка("второй и третий сбор садятся в те же шесть игр, база и витрина те же",
         (база(conn), витрина(conn)), (первый, показ))
conn.close()

всего = зелёных + красных
print(f"\nпроверок: {всего}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
