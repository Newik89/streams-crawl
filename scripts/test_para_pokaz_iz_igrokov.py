# -*- coding: utf-8 -*-
r"""Книга 229 (слово владельца 24.12.2026: «почему не решить проблему сейчас
и остальные тоже вопросы»): показ теннисной пары, которую эталон не подтвердил.

Было: словарь знает обоих игроков по одному (книга 226), но пары целиком в
нём нет — витрина показывала текст сайта буквами («Bu Junchaokete / Van
Sinjuj»). Стало: имя собирается из игроков («Bu Y./Wang Xi.»).

Что проверяем (правила — `app/store.py`, `pair_shown`, В1–В4):
  В1. сторону, которую словарь знает целиком, не трогаем;
  В2. пара собирается, только когда ОБА игрока известны твёрдо: один кусок
      незнаком или узнан бы лишь по фамилии — показ прежний;
  В3. словарь знает пару в другом порядке — берётся его порядок;
  В4. меняется только показ: в базе остаётся текст сайта, повторный сбор
      садится в ту же игру, двойник не заводится; не теннис не трогаем.
В сеть не ходит, база временная. Запуск: python scripts/test_para_pokaz_iz_igrokov.py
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
TMP = Path(tempfile.mkdtemp(prefix="para-pokaz-"))
os.environ["STREAMS_DB"] = str(TMP / "t.db")

from app import db, dictionary, names, store  # noqa: E402

зелёных = красных = 0
ДЕНЬ = (date.today() + timedelta(days=2)).isoformat()
ЧАСЫ = datetime.combine(date.today(), datetime.min.time()).replace(hour=12)
ЛИГА = "World Tennis Continental Clash-2026"


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def игра(home, away, час="10:30", sport="T"):
    заголовок = f"Теннис. {ЛИГА}. Прямая трансляция. {home} - {away}"
    return {"sport": sport, "league": ЛИГА, "home": home, "away": away,
            "start_kyiv": f"{ДЕНЬ}T{час}", "start_utc": f"{ДЕНЬ}T08:30",
            "entries": [{"source": "ntvplus.tv", "channel": "Теннис", "url": "", "raw_title": заголовок}]}


db.init_db()
conn = db.connect()
conn.execute("INSERT INTO sources (id, domain, name, base_url, country, enabled) "
             "VALUES (1, 'ntvplus.tv', 'ntvplus.tv', 'https://ntvplus.tv/', 'RU', 1)")
conn.commit()
# словарь знает ИГРОКОВ по одному (книга 226), пар целиком — нет
for написание, игрок in (
        ("Бу Юньчаокэтэ", "Bu Y."), ("Ван Синьюй", "Wang Xi."),
        ("Андрей Рублёв", "Rublev A."), ("Майя Хвалиньска", "Chwalinska M."),
        ("Κρίστιαν Χάρισον", "Harrison C."), ("Νιλ Σκούπσκι", "Skupski N."),
        ("Goffin D.", "Goffin D."), ("Collignon R.", "Collignon R."),
        ("Cash J.", "Cash J."), ("Cash R.", "Cash R."), ("Cash", "Cash J."),
        ("Glasspool L.", "Glasspool L."), ("Glasspool", "Glasspool L."),
        # а эту пару словарь знает целиком, и в ДРУГОМ порядке игроков
        ("Skupski/Harrison", "Skupski N./Harrison C."),
        ("Мухаммад Э./Пегула Дж.", "Pegula J./Muhammad A.")):
    dictionary.remember_team(conn, написание, игрок)
conn.commit()
names.set_overrides({})

ИГРЫ = [
    игра("Бу Юньчаокэтэ / Ван Синьюй", "Андрей Рублёв / Майя Хвалиньска"),
    игра("Κρίστιαν Χάρισον / Νιλ Σκούπσκι", "Мухаммад Э./Пегула Дж.", час="12:00"),
    игра("Бу Юньчаокэтэ / Иван Незнакомый", "Collignon/Goffin", час="14:00"),
    игра("Cash/Glasspool", "Бу Юньчаокэтэ/Андрей Рублёв", час="16:00"),
    игра("Бу Юньчаокэтэ / Ван Синьюй", "Андрей Рублёв / Майя Хвалиньска", час="18:00", sport="F"),
]


def база(conn):
    return [(r[0], r[1], r[2], r[3]) for r in conn.execute(
        "SELECT sport, team_home_auto, team_away_auto, team_home_id IS NULL AND team_away_id IS NULL "
        "FROM events ORDER BY start_kyiv")]


def витрина(conn):
    return {g["time"]: (g["home"], g["away"], g["named"]) for g in store.schedule(conn, now=ЧАСЫ)}


store.save_games(conn, ИГРЫ, now=ЧАСЫ, punish=False)
первый = база(conn)
показ = витрина(conn)

print("В2. Оба игрока известны твёрдо — имя пары собрано из игроков")
проверка("«Бу Юньчаокэтэ / Ван Синьюй - Андрей Рублёв / Майя Хвалиньска» → имена игроков словаря, игра названа",
         показ["10:30"], ("Bu Y./Wang Xi.", "Rublev A./Chwalinska M.", True))
проверка("пара с косой без пробелов собирается так же", показ["16:00"][1], "Bu Y./Rublev A.")

print("В3. Словарь знает пару в другом порядке — берётся его порядок")
проверка("«Κρίστιαν Χάρισον / Νιλ Σκούπσκι» → «Skupski N./Harrison C.», как записано в словаре",
         показ["12:00"][0], "Skupski N./Harrison C.")

print("В1. Сторону, которую словарь знает целиком, не трогаем")
проверка("«Мухаммад Э./Пегула Дж.» — запись словаря как была", показ["12:00"][1], "Pegula J./Muhammad A.")

print("В2. Ничего не угадываем")
проверка("один игрок незнаком — показ прежний (буквами), игра не названа",
         (показ["14:00"][0], показ["14:00"][2]),
         (names.suggest_canonical("Бу Юньчаокэтэ / Иван Незнакомый"), False))
словарь_имён = dictionary.team_overrides(conn)
проверка("игроки узнались бы только по фамилии («Collignon/Goffin») — твёрдо пара не собирается "
         "(мягкое чтение — книга 231, `test_para_myagko_i_hvost_w.py`)",
         store.pair_shown(словарь_имён, "Collignon/Goffin", store.pair_book(словарь_имён)), "")
проверка("фамилию «Cash» в словаре носят двое — пара не собирается",
         показ["16:00"][0], names.suggest_canonical("Cash/Glasspool"))
проверка("не теннис не трогаем", показ["18:00"][0], names.suggest_canonical("Бу Юньчаокэтэ / Ван Синьюй"))

print("В4. Меняется только показ: база хранит текст сайта, двойников нет")
проверка("в базе у пары без записи словаря — текст сайта, номера команды нет",
         первый[0], ("T", "Бу Юньчаокэтэ / Ван Синьюй", "Андрей Рублёв / Майя Хвалиньска", 1))
store.save_games(conn, ИГРЫ, now=ЧАСЫ, punish=False)
store.save_games(conn, ИГРЫ, now=ЧАСЫ, punish=False)
проверка("второй и третий сбор садятся в те же пять игр, база не изменилась", база(conn), первый)
проверка("и витрина после повторных сборов та же", витрина(conn), показ)
проверка("`pair_shown` отдаёт пустую строку на не-паре и на пустом",
         [store.pair_shown({}, x, store.pair_book({})) for x in ("Rublev A.", "", None, "A / B / C")], [""] * 4)
conn.close()

всего = зелёных + красных
print(f"\nпроверок: {всего}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
