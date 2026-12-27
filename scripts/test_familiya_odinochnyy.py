# -*- coding: utf-8 -*-
r"""Книга 234 (слово владельца 27.12.2026: «делай правило чтения одной фамилии»):
сторона ОДИНОЧНОГО теннисного матча на витрине читается по игрокам словаря.

Замер 27.12 (634 незнакомых куска из сборов с 01.09): сайты пишут игрока одной
фамилией («Kenin», «Γκοφ»), инициалом с фамилией («A. Féry»), половиной двойной
фамилии («Melichar»); игрок в словаре есть у 229 из 236 таких имён.

Что проверяем (правила — `app/tennis_pair.py` Ф1–Ф6, `app/store.py` О1–О5, В7):
  Ф3. одна фамилия читается, когда её в словаре носит ровно один игрок;
      фамилию двоих не читаем — даже если она лежит написанием одного;
  Ф1. фамилия берётся и из местного написания flashscore («Γκοφ K.»);
  Ф4. инициал с фамилией выбирает одного из носящих фамилию;
  Ф5. часть составной фамилии — только из канонических имён, слово двоих — нет;
  Ф6. имя с фамилией этим правилом не читается;
  О3. хвост « W» возвращается; О4. читаются ОБЕ стороны, иначе показ прежний;
  О5. в базе текст сайта, игра не «названа»; не теннис не трогаем;
  В7. в паре кусок читается теми же правилами.
В сеть не ходит, база временная. Запуск: python scripts/test_familiya_odinochnyy.py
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
TMP = Path(tempfile.mkdtemp(prefix="familiya-"))
os.environ["STREAMS_DB"] = str(TMP / "t.db")

from app import db, dictionary, names, store, tennis_pair  # noqa: E402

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
            "start_kyiv": f"{ДЕНЬ}T{час}", "start_utc": f"{ДЕНЬ}T{час}",
            "entries": [{"source": "sportklub.hr", "channel": f"SK {час}", "url": "",
                         "raw_title": f"{ЛИГА}: {home} - {away}"}]}


db.init_db()
conn = db.connect()
conn.execute("INSERT INTO sources (id, domain, name, base_url, country, enabled) "
             "VALUES (1, 'sportklub.hr', 'sportklub.hr', 'https://sportklub.hr/', 'HR', 1)")
conn.commit()
for написание, игрок, язык in (
        ("Kenin S.", "Kenin S.", None), ("Fernandez L.", "Fernandez L.", None),
        ("Gauff C.", "Gauff C.", None), ("Γκοφ K.", "Gauff C.", "el"),
        ("Sakkari M.", "Sakkari M.", None), ("Σάκκαρη Μ.", "Sakkari M.", "el"),
        ("Fery A.", "Fery A.", None), ("Buse I.", "Buse I.", None),
        ("Cerundolo F.", "Cerundolo F.", None), ("Cerundolo J. M.", "Cerundolo J. M.", None),
        ("Medvedev D.", "Medvedev D.", None),
        ("Wu Y.", "Wu Y.", None), ("Wu F.", "Wu F.", None), ("Wu", "Wu Y.", None),
        ("Melichar-Martinez N.", "Melichar-Martinez N.", None), ("Bucsa C.", "Bucsa C.", None),
        ("Van De Zandschulp B.", "Van De Zandschulp B.", None),
        ("Sanchez Bronzetti E.", "Sanchez Bronzetti E.", None),
        ("Σάντσεζ Μπρονζέτι Ε.", "Sanchez Bronzetti E.", "el"),
        ("Garcia Martinez A.", "Garcia Martinez A.", None),
        ("Ruse G.", "Ruse G.", None), ("Noskova L.", "Noskova L.", None),
        ("Krawietz K.", "Krawietz K.", None), ("Rublev A.", "Rublev A.", None),
        ("Babos T.", "Babos T.", None), ("Μπάμπος Τ.", "Babos T.", "el"),
        ("Paris", "Paris", None), ("Lyon X.", "Lyon X.", None), ("Paris Y.", "Paris Y.", None)):
    dictionary.remember_team(conn, написание, игрок, lang=язык)
conn.commit()
names.set_overrides({})

ИГРЫ = [
    игра("Kenin", "Fernandez", "09:00"),
    игра("Γκοφ", "Σάκκαρη", "09:30"),
    игра("A. Féry", "I. Buse", "10:00"),
    игра("Medvedev", "F. Cerundolo", "10:30"),
    игра("Buse", "Cerundolo", "11:00"),
    игра("Wu", "Kenin", "11:30"),
    игра("Melichar", "Zandschulp", "12:00"),
    игра("Martinez", "Kenin", "12:30"),
    игра("Μπρονζέτι", "Σάκκαρη", "13:00"),
    игра("Ruse W", "Noskova W", "13:30"),
    игра("Kenin", "Neznakoma", "14:00"),
    игра("Kevin Krawietz", "Rublev", "14:30"),
    игра("Kenin", "Fernandez", "15:00", sport="F"),
    игра("Bucsa/Melichar", "Μπάμπος/Γκοφ", "15:30"),
    игра("Lyon", "Paris", "16:00"),
]


def база(conn):
    return [(r[0], r[1], r[2]) for r in conn.execute(
        "SELECT sport, team_home_auto, team_away_auto FROM events ORDER BY start_kyiv")]


def витрина(conn):
    return {g["time"]: (g["home"], g["away"], g["named"]) for g in store.schedule(conn, now=ЧАСЫ)}


def прежний(home, away):
    return (names.suggest_canonical(home), names.suggest_canonical(away))


store.save_games(conn, ИГРЫ, now=ЧАСЫ, punish=False)
первый = база(conn)
показ = витрина(conn)

print("Ф3, Ф1. Одна фамилия — когда игрок с ней в словаре один")
проверка("«Kenin - Fernandez» → «Kenin S. - Fernandez L.»", показ["09:00"][:2], ("Kenin S.", "Fernandez L."))
проверка("фамилия из греческого написания flashscore: «Γκοφ - Σάκκαρη»", показ["09:30"][:2], ("Gauff C.", "Sakkari M."))
проверка("фамилию «Cerundolo» носят двое — не читаем, показ прежний у обеих сторон",
         показ["11:00"][:2], прежний("Buse", "Cerundolo"))
проверка("«Wu» лежит в словаре написанием одного игрока — сторону, как и раньше, называет словарь",
         показ["11:30"][:2], ("Wu Y.", "Kenin S."))
проверка("`side_player`: само правило фамилию двоих не читает, даже по написанию словаря (П5а)",
         tennis_pair.side_player("Wu", dictionary.team_overrides(conn).get, dictionary.player_readings(conn)), "")

print("Ф4. Инициал с фамилией")
проверка("«A. Féry - I. Buse» → «Fery A. - Buse I.»", показ["10:00"][:2], ("Fery A.", "Buse I."))
проверка("инициал выбирает одного из двоих: «F. Cerundolo» → «Cerundolo F.»",
         показ["10:30"][:2], ("Medvedev D.", "Cerundolo F."))

print("Ф5. Часть составной фамилии")
проверка("«Melichar - Zandschulp» → полные имена", показ["12:00"][:2],
         ("Melichar-Martinez N.", "Van De Zandschulp B."))
проверка("слово «Martinez» в фамилиях двоих — не читаем", показ["12:30"][:2], прежний("Martinez", "Kenin"))
проверка("часть фамилии из местного написания не берём («Μπρονζέτι» — не «Sanchez Bronzetti E.»)",
         показ["13:00"][:2], прежний("Μπρονζέτι", "Σάκκαρη"))

print("О3–О5, Ф6. Хвост, обе стороны, только показ")
проверка("хвост « W» на месте: «Ruse W - Noskova W»", показ["13:30"][:2], ("Ruse G. W", "Noskova L. W"))
проверка("соперник незнаком — показ прежний у обеих сторон", показ["14:00"][:2], прежний("Kenin", "Neznakoma"))
проверка("имя с фамилией этим правилом не читается — показ прежний", показ["14:30"][:2],
         прежний("Kevin Krawietz", "Rublev"))
проверка("не теннис не трогаем", показ["15:00"][:2], прежний("Kenin", "Fernandez"))
проверка("клуб «Paris» словарь знает не игроком — «Lyon - Paris» игроками не читается",
         показ["16:00"][:2], (names.suggest_canonical("Lyon"), "Paris"))
проверка("прочитанная по фамилии игра не «названа» — остаётся в «Names to fix»",
         (показ["09:00"][2], показ["10:00"][2], показ["12:00"][2]), (False, False, False))

print("В7. В паре кусок читается теми же правилами")
проверка("«Bucsa/Melichar - Μπάμπος/Γκοφ»", показ["15:30"][:2],
         ("Bucsa C./Melichar-Martinez N.", "Babos T./Gauff C."))
указатель = dictionary.player_readings(conn)
нет = lambda кусок: None  # noqa: E731
проверка("`side_player`: пусто, пара, заглушка, инициал посреди — пусто",
         [tennis_pair.side_player(x, нет, указатель) for x in ("", "Kenin/Fernandez", "TBD", "Kenin S. Sofia", "S.")],
         ["", "", "", "", ""])
проверка("`side_player`: «Fernandez L.», «L. Fernandez», «FERNANDEZ» — один игрок",
         [tennis_pair.side_player(x, нет, указатель) for x in ("Fernandez L.", "L. Fernandez", "FERNANDEZ")],
         ["Fernandez L."] * 3)
проверка("`side_player`: чужой инициал — не он («X. Fernandez»)",
         tennis_pair.side_player("X. Fernandez", нет, указатель), "")

print("В4 (книга 229). Меняется только показ")
проверка("в базе — текст сайта", первый[0], ("T", "Kenin", "Fernandez"))
store.save_games(conn, ИГРЫ, now=ЧАСЫ, punish=False)
проверка("второй сбор садится в те же игры, база и витрина те же", (база(conn), витрина(conn)), (первый, показ))
conn.close()

всего = зелёных + красных
print(f"\nпроверок: {всего}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
