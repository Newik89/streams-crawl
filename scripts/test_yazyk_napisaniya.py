# -*- coding: utf-8 -*-
r"""Язык сайта у написания, которое программа запоминает сама (книга 240,
слово владельца 29.12.2026: «почему язык не указан, если мы ведём словарь?»
— «да, писать»).

Повод: аудит 07.09, пункт E1. Замер 29.12 на сервере: у 16 152 написаний
команд из 163 109 язык пуст, и такие добавлялись каждый день — сверка с
эталоном (`canon.apply`) учила написание сайта без языка, хотя язык сайта
известен (`site_lang.SITE_LANGS`).

ПРАВИЛА (что сторожится, `app/canon.py`):
  Я1. сайт без языка или неизвестный — языка нет;
  Я2. написание не латиницей — единственный язык сайта с этой письменностью;
      у сайта такого нет, а письменность знает один язык — он; иначе нет;
  Я3. латиница, у сайта один латинский язык — он;
  Я4. у сайта несколько языков или сайт пишет не латиницей, а имя латинское
      — языка нет;
  Я5. имя игры (склеенное) — язык, только когда все сайты игры дают один;
  Я6. язык пишется только НОВОМУ написанию: повторная заливка копий не
      добавляет; лежащее у этой команды без языка не трогаем; встреченное
      на сайте второго языка получает запись без языка («на любом языке»);
      написание с этим языком у ДРУГОЙ команды — учим без языка, как раньше;
  +   ответ программы («ответила программа») несёт язык так же;
  +   подпись лиги — те же правила.

В сеть не ходит. База — пустая, во временной папке. Запуск:
    python scripts/test_yazyk_napisaniya.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
TMP = Path(tempfile.mkdtemp(prefix="yazyk240_"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, dictionary, names  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def свежая_база():
    свежая_база.n = getattr(свежая_база, "n", 0) + 1
    os.environ["STREAMS_DB"] = str(TMP / f"test{свежая_база.n}.db")
    conn = db.connect()
    db.init_db(conn)
    names.set_overrides({})
    return conn


ЛИГА = "GERMANY: Bundesliga"
ВРЕМЯ = "2026-12-30T19:00"


def игра(home, away, sources, league=ЛИГА, titles=None):
    entries = [{"source": s, "channel": "Kanal 1",
                "raw_title": (titles or {}).get(s, f"{home} - {away}")} for s in sources]
    return {"home": home, "away": away, "league": league, "sport": "F",
            "start_kyiv": ВРЕМЯ, "entries": entries}


def эталон(home, away, league=ЛИГА):
    return {"home": home, "away": away, "league": league, "sport": "F",
            "start_kyiv": ВРЕМЯ, "fs_id": f"{home}-{away}"}


def языки(conn, alias, table="team_aliases"):
    return sorted((r[0] or "—") for r in conn.execute(
        f"SELECT lang FROM {table} WHERE alias = ?", (alias,)))


def залить(conn, game, refs):
    canon.apply(conn, canon.align([game], refs, {}))
    conn.commit()


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")

    print("1. язык одного написания (`alias_lang`, Я1–Я4)")
    for сайт, текст, ждём in (
            ("teleman.pl", "Bayern Monachium", "pl"),            # Я3
            ("www.teleman.pl", "Bayern Monachium", "pl"),        # Я3: www не мешает
            ("ert.gr", "Τσέλσι", "el"),                          # Я2: язык сайта
            ("tv3.lt", "Зенит", None),                           # Я2: кириллица — чей язык, неизвестно
            ("tv3.lt", "Žalgiris", "lt"),                        # Я3
            ("teleman.pl", "מכבי תל אביב", "he"),               # Я2: письменность одного языка
            ("sports.kz", "Кайрат", None),                       # Я2: у сайта два кириллических
            ("sports.kz", "Kairat", None),                       # Я4: два языка
            ("sport5.co.il", "Real Madrid", None),               # Я4: сайт на иврите, имя латинское
            ("sport5.co.il", "ריאל מדריד", "he"),               # Я2
            ("rtrs.tv", "Crvena zvezda", None),                  # Я4: сербохорватские — несколько
            ("net-takogo-sayta.example", "Bayern", None),        # Я1
            ("", "Bayern", None)):                               # Я1
        проверка(f"{сайт or '(пусто)'}: «{текст}» → {ждём}", canon.alias_lang(сайт, текст), ждём)

    print("2. язык имени игры (`game_lang`, Я5)")
    проверка("один сайт — его язык",
             canon.game_lang(игра("A", "B", ["teleman.pl"]), "Bayern Monachium"), "pl")
    проверка("два сайта одного языка — он",
             canon.game_lang(игра("A", "B", ["tv.sport1.de", "tv.orf.at"]), "Bayern München"), "de")
    проверка("сайты разных языков — языка нет",
             canon.game_lang(игра("A", "B", ["teleman.pl", "ert.gr"]), "Bayern Monachium"), None)
    проверка("один из сайтов без языка — языка нет",
             canon.game_lang(игра("A", "B", ["teleman.pl", "net-takogo.example"]), "Bayern"), None)
    проверка("записей нет — языка нет", canon.game_lang({"entries": []}, "Bayern"), None)

    print("3. заливка: новое написание получает язык сайта")
    conn = свежая_база()
    REF = эталон("Bayern Munich", "Dortmund")
    залить(conn, игра("Bayern Monachium", "Dortmund", ["teleman.pl"]), [REF])
    проверка("«Bayern Monachium» с teleman.pl — язык pl", языки(conn, "Bayern Monachium"), ["pl"])
    залить(conn, игра("Bayern Monachium", "Dortmund", ["teleman.pl"]), [REF])
    проверка("повторная заливка строк не плодит", языки(conn, "Bayern Monachium"), ["pl"])
    залить(conn, игра("Bayern Monachium", "Dortmund", ["teleman.pl", "m.flashscore.pl"]), [REF])
    проверка("заливка с двух сайтов того же языка — по-прежнему одна запись",
             языки(conn, "Bayern Monachium"), ["pl"])
    залить(conn, игра("Bayern Monachium", "Dortmund", ["tv.sport1.de"]), [REF])
    проверка("то же написание на сайте второго языка — добавилась запись без языка (Я6в)",
             языки(conn, "Bayern Monachium"), ["pl", "—"])
    залить(conn, игра("Bayern Monachium", "Dortmund", ["tv.sport1.de"]), [REF])
    залить(conn, игра("Bayern Monachium", "Dortmund", ["teleman.pl"]), [REF])
    проверка("дальше заливки с обоих сайтов ничего не добавляют",
             языки(conn, "Bayern Monachium"), ["pl", "—"])

    print("4. Я6: прежние записи словаря не трогаем")
    conn = свежая_база()
    dictionary.remember_team(conn, "Bayern Monachium", "Bayern Munich")       # без языка, как раньше
    conn.commit()
    залить(conn, игра("Bayern Monachium", "Dortmund", ["teleman.pl"]), [REF])
    проверка("написание без языка у той же команды — так и осталось одно, без языка",
             языки(conn, "Bayern Monachium"), ["—"])
    conn = свежая_база()
    dictionary.remember_team(conn, "Bayern Monachium", "Bayern Munich II", lang="pl")
    conn.commit()
    залить(conn, игра("Bayern Monachium", "Dortmund", ["teleman.pl"]), [REF])
    хозяева = sorted(r[0] for r in conn.execute(
        "SELECT t.canonical_name FROM team_aliases a JOIN teams t ON t.id = a.team_id "
        "WHERE a.alias = 'Bayern Monachium'"))
    проверка("написание с этим языком у другой команды — выучено без языка, не потеряно",
             (хозяева, языки(conn, "Bayern Monachium")),
             (["Bayern Munich", "Bayern Munich II"], ["pl", "—"]))

    print("5. сайты разных языков и сайт без языка — как раньше, без языка")
    conn = свежая_база()
    залить(conn, игра("Bayern Monachium", "Dortmund", ["teleman.pl", "ert.gr"],
                      titles={"ert.gr": "Bayern Monachium - Dortmund"}), [REF])
    проверка("имя игры с двух сайтов разных языков — без языка (Я5)",
             языки(conn, "Bayern Monachium"), ["—"])
    conn = свежая_база()
    залить(conn, игра("Bayern Monachium", "Dortmund", ["net-takogo.example"]), [REF])
    проверка("сайт без языка — написание без языка", языки(conn, "Bayern Monachium"), ["—"])

    print("6. подпись лиги")
    conn = свежая_база()
    залить(conn, игра("Bayern Munich", "Dortmund", ["teleman.pl"], league="Liga niemiecka"), [REF])
    проверка("«Liga niemiecka» с teleman.pl — язык pl",
             языки(conn, "Liga niemiecka", "league_aliases"), ["pl"])
    залить(conn, игра("Bayern Munich", "Dortmund", ["teleman.pl"], league="Liga niemiecka"), [REF])
    проверка("повторная заливка копий не добавляет",
             языки(conn, "Liga niemiecka", "league_aliases"), ["pl"])

    print("7. ответ программы несёт язык (слабая сторона пары)")
    conn = свежая_база()
    залить(conn, игра("Bayern Munich", "Kvxzq Plorb", ["teleman.pl"]),
           [REF, эталон("Bayern Munchen II", "Koln")])
    строки = conn.execute("SELECT status, answered_by FROM moderation WHERE kind = 'team' "
                          "AND raw_value = 'Kvxzq Plorb'").fetchall()
    проверка("слабая сторона закрыта ответом программы",
             [(r[0], (r[1] or "").startswith(dictionary.PROGRAM_MARK)) for r in строки],
             [("done", True)])
    проверка("её написание — с языком сайта", языки(conn, "Kvxzq Plorb"), ["pl"])

    print(f"\nитог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
