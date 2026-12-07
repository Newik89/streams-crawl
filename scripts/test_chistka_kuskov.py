# -*- coding: utf-8 -*-
"""Книга 202: чистка кусков словаря — заменять чистым написанием, а не удалять.

Первая чистка по `canon.title_piece` (книга 197) сняла бы 1064 записи
вслепую. Проверка на базе сервера 06.12 показала два промаха: у 240 записей
чистого написания той же команды в словаре нет («Рубин (Казань). Прямая
трансляция» — чистого «Рубин (Казань)» нет: удаление потеряло бы знание), а
часть записей — не куски, а настоящие имена с сокращением внутри («Hrádek n.
Nisou», «Cal St. Bakersfield», «Λίνκολν, Μο.»). Владелец 06.12: «что
удаляется, а что сохранится?». Правила П1–П4 — `app/canon.py`, раздел «Книга
202»; порядок чистки — `scripts/dict_clean.py`, раздел `pieces`.

Записи ниже — живые, из словаря сервера 07.12.2026 (написание и команда).

Запуск: venv\\Scripts\\python.exe scripts/test_chistka_kuskov.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

TMP = Path(tempfile.mkdtemp(prefix="chistka-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


#: подписи лиг, как их отдаёт `dict_clean.league_names` (нижний регистр)
ЛИГИ = frozenset({"serie a", "graikijos krepšinio lyga", "slovenska 1. liga"})

#: написание, команда, чистое написание, можно ли ему верить (П4)
КУСКИ = (
    ("Рубин (Казань). Прямая трансляция", "Rubin Kazan", "Рубин (Казань)", True),
    ("Футбол. Чемпионат Беларуси. 21-й тур. Славия (Мозырь)", "Slavia Mozyr",
     "Славия (Мозырь)", True),
    ("Футбол. Лига Pari. Прямая трансляция. \"Урал\" (Екатеринбург)", "Ural",
     "Урал (Екатеринбург)", True),
    ("Реал Мадрид» (Испания). Прямая трансляция", "Real Madrid",
     "Реал Мадрид (Испания)", True),
    ("Cyrstal Palace | UEFA Avrupa Ligi Grup Maçları", "Crystal Palace", "Cyrstal Palace", True),
    ("Moreirense, 5. forduló", "Moreirense", "Moreirense", True),
    ("ФК Минск. Прямая трансляция", "FC Minsk", "ФК Минск", True),
    ("Eurolygos rungtynės. Milano „Olimpia“", "Olimpia Milano", "Milano Olimpia", True),
    ("STOIXIMAN GBL 2026-27 | ΗΡΑΚΛΗΣ", "Iraklis", "ΗΡΑΚΛΗΣ", True),
    # кусок, но чистому написанию верить нельзя
    ("Nogomet, Liga prvaka: Liverpool", "Liverpool", "Liga prvaka: Liverpool", False),
    ("Slovenska 1. liga: Nafta", "Nafta", "liga: Nafta", False),
    ("Баскетбол. Чемпионат мира. Женщины. Мали", "Mali W", "Женщины. Мали", False),
    ("Čile, SP U17, I poluvrijeme, direktno", "Chile U17", "Čile, SP U17", False),
    ("Баскетбол. Чемпионат Германии. Брауншвейг", "Basketball Braunschweig", "Баскетбол", False),
)

#: настоящие имена с сокращением и разметкой — не куски (П1–П3)
НЕ_КУСКИ = (
    ("Hrádek n. Nisou", "Hradek nad Nisou", "П2: сокращение в середине имени"),
    ("Spišská N. Ves", "Spisska Nova Ves", "П2"),
    ("Devínska N. Ves", "Devinska N. Ves", "П2"),
    ("FC St. Johnstone", "St Johnstone", "П2"),
    ("Λίνκολν, Μο.", "Lincoln Mo.", "П2: запятая внутри имени"),
    ("Лінь Х. Ю", "Lin Hao Yu", "инициалы теннисиста"),
    ("Cal St. Bakersfield", "CSU Bakersfield", "П3: сокращение перед именем"),
    ("CS Rm. Vâlcea", "Valcea", "П3"),
    ("SCM Rm. Valcea", "Ramnicu Valcea", "П3"),
    ("SPG Wallern/St. Marienkirchen", "Wallern/St Marienkirchen", "П3: сокращение после косой черты"),
    ("Polonia Środa Wlkp. II K", "Sroda II W", "П3: после имени нет слова длиннее сокращения"),
    ("Polonia Środa Wlkp. K", "Sroda W", "П3"),
    ("Brighton &amp;amp; Hove Albion", "Brighton", "П1: значок разметки — не делитель"),
    ("9. Hafta Boluspor", "Boluspor", "номер тура слитно — не трогаем"),
)

#: предел: короткое слово с точкой перед именем — кусок только с подписью лиги из словаря
ПРЕДЕЛ = (
    ("Graikijos krepšinio lyga. Aris", "Aris", True),
    ("Serie A. \"Udinese", "Udinese", True),
    ("Turkijos krepšinio lyga. Fenerbahce", "Fenerbahce", False),
    ("Portugalijos \"Primeira\" futbolo lyga. FC Porto", "FC Porto", False),
    ("Despedida Messi. Argentina", "Argentina", False),
)


def команда(conn, имя: str) -> int:
    row = conn.execute("SELECT id FROM teams WHERE canonical_name = ?", (имя,)).fetchone()
    if row:
        return row["id"]
    slug = f"t{conn.execute('SELECT count(*) FROM teams').fetchone()[0] + 1}"
    return conn.execute("INSERT INTO teams (canonical_name, slug) VALUES (?, ?)",
                        (имя, slug)).lastrowid


def запись(conn, написание: str, имя: str, язык=None) -> int:
    return conn.execute("INSERT INTO team_aliases (team_id, alias, lang) VALUES (?, ?, ?)",
                        (команда(conn, имя), написание, язык)).lastrowid


def словарь(conn) -> dict:
    """Команда → отсортированные написания (вместе с копиями)."""
    out: dict[str, list] = {}
    for r in conn.execute("SELECT t.canonical_name AS canon, a.alias FROM team_aliases a "
                          "JOIN teams t ON t.id = a.team_id ORDER BY a.alias"):
        out.setdefault(r["canon"], []).append(r["alias"])
    return out


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")

    print("Кусок заголовка и его чистое написание (`title_piece`, `title_clean`)")
    for alias, team, чистое, верить in КУСКИ:
        проверка(f"«{alias}» → {team}",
                 (canon.title_piece(alias, team, ЛИГИ), canon.title_clean(alias, team, ЛИГИ)),
                 (True, (чистое, верить)))

    print("П1–П3: имя с сокращением или разметкой — не кусок")
    for alias, team, почему in НЕ_КУСКИ:
        проверка(f"«{alias}» → {team} ({почему})",
                 (canon.title_piece(alias, team, ЛИГИ), canon.title_clean(alias, team, ЛИГИ)),
                 (False, ("", False)))

    print("П3, предел: подпись лиги из словаря лиг делает точку делителем")
    for alias, team, ждём in ПРЕДЕЛ:
        проверка(f"«{alias}» → {team}: с подписями лиг", canon.title_piece(alias, team, ЛИГИ), ждём)
        проверка(f"«{alias}» → {team}: без подписей — не кусок", canon.title_piece(alias, team), False)

    print("Сквозная: `dict_clean.pieces` на временной базе")
    import dict_clean
    conn = db.connect()
    db.init_db(conn)
    лига = conn.execute("INSERT INTO leagues (slug, canonical_name) VALUES (?, ?)",
                        ("greece-basket", "GREECE: Basket League")).lastrowid
    conn.execute("INSERT INTO league_aliases (league_id, alias, lang) VALUES (?, ?, ?)",
                 (лига, "Graikijos krepšinio lyga", "lt"))
    conn.execute("INSERT INTO leagues (slug, canonical_name) VALUES (?, ?)",
                 ("italy-serie-a", "ITALY: Serie A"))
    # замена: чистого написания у команды нет
    рубин = запись(conn, "Рубин (Казань). Прямая трансляция", "Rubin Kazan")
    # снятие: чистое у команды есть
    запись(conn, "ФК Минск", "FC Minsk")
    запись(conn, "ФК Минск. Прямая трансляция", "FC Minsk")
    запись(conn, "Футбол. Чемпионат Беларуси. 22-й тур. ФК Минск", "FC Minsk")
    # два куска с одним чистым: первый заменён, второй снят
    запись(conn, "Футбол. Чемпионат Испании. Ла Лига. 5-й тур. Реал (Мадрид)", "Real Madrid")
    запись(conn, "Реал (Мадрид). Прямая трансляция. В перерыве Спорт-центр", "Real Madrid")
    # копии одной записи (язык пустой — база пускает): одна заменена, другая снята
    запись(conn, "Футбол. Чемпионат Беларуси. 21-й тур. Славия (Мозырь)", "Slavia Mozyr")
    запись(conn, "Футбол. Чемпионат Беларуси. 21-й тур. Славия (Мозырь)", "Slavia Mozyr")
    # чистому верить нельзя, но имя внутри у команды есть — снятие
    запись(conn, "Liverpool", "Liverpool")
    запись(conn, "Nogomet, Liga prvaka: Liverpool", "Liverpool")
    # чистому верить нельзя, имени нет — остаётся
    запись(conn, "Баскетбол. Чемпионат мира. Женщины. Мали", "Mali W")
    # чистое написание занято другой командой — остаётся, чужая запись цела
    запись(conn, "ΗΡΑΚΛΗΣ", "Iraklis 1908")
    запись(conn, "STOIXIMAN GBL 2026-27 | ΗΡΑΚΛΗΣ", "Iraklis")
    # подпись лиги из словаря: канон «СТРАНА: Лига» и написание лиги
    запись(conn, "Aris", "Aris")
    запись(conn, "Graikijos krepšinio lyga. Aris", "Aris")
    запись(conn, "Serie A. \"Udinese", "Udinese")
    # предел и настоящие имена — не трогаются
    запись(conn, "Turkijos krepšinio lyga. Fenerbahce", "Fenerbahce")
    запись(conn, "Hrádek n. Nisou", "Hradek nad Nisou", "cs")
    запись(conn, "Cal St. Bakersfield", "CSU Bakersfield", "de")
    запись(conn, "Brighton &amp;amp; Hove Albion", "Brighton")
    conn.commit()

    проверка("подписи лиг: написание лиги и часть канона после двоеточия",
             {"graikijos krepšinio lyga", "serie a", "italy: serie a"} <= dict_clean.league_names(conn),
             True)
    до = словарь(conn)
    строки: list[str] = []
    итог = dict_clean.pieces(conn, False, строки.append)
    проверка("показ без --apply: счёт", итог,
             "снято 7, заменено чистым написанием 3, оставлено 2")
    проверка("показ без --apply: в базе ничего не изменилось", словарь(conn), до)
    проверка("показ: каждой записи — строка отчёта", len(строки), 12)
    проверка("показ: замена названа", any(
        "'Рубин (Казань). Прямая трансляция' — заменено на «Рубин (Казань)»" in s for s in строки), True)
    проверка("показ: оставленное названо", sum("ОСТАВЛЕНО" in s for s in строки), 2)

    итог = dict_clean.pieces(conn, True, строки.append)
    conn.commit()
    после = словарь(conn)
    проверка("запись: счёт тот же, что в показе", итог,
             "снято 7, заменено чистым написанием 3, оставлено 2")
    проверка("замена: чистого не было — запись стала чистой",
             после.get("Rubin Kazan"), ["Рубин (Казань)"])
    проверка("замена — та же строка базы, а не новая",
             conn.execute("SELECT alias FROM team_aliases WHERE id = ?", (рубин,)).fetchone()["alias"],
             "Рубин (Казань)")
    проверка("снятие: чистое у команды было", после.get("FC Minsk"), ["ФК Минск"])
    проверка("два куска с одним чистым: одна запись", после.get("Real Madrid"), ["Реал (Мадрид)"])
    проверка("копии одной записи: одна запись", после.get("Slavia Mozyr"), ["Славия (Мозырь)"])
    проверка("имя внутри куска у команды есть — кусок снят", после.get("Liverpool"), ["Liverpool"])
    проверка("чистому верить нельзя, имени нет — запись осталась",
             после.get("Mali W"), ["Баскетбол. Чемпионат мира. Женщины. Мали"])
    проверка("чистое занято другой командой — запись осталась, чужая цела",
             (после.get("Iraklis"), после.get("Iraklis 1908")),
             (["STOIXIMAN GBL 2026-27 | ΗΡΑΚΛΗΣ"], ["ΗΡΑΚΛΗΣ"]))
    проверка("подпись лиги из словаря: кусок снят, имя осталось", после.get("Aris"), ["Aris"])
    проверка("подпись лиги из канона: чистое — само имя команды, кусок снят, команда на месте",
             (после.get("Udinese"),
              conn.execute("SELECT count(*) FROM teams WHERE canonical_name = 'Udinese'").fetchone()[0]),
             (None, 1))
    проверка("предел и настоящие имена не тронуты",
             (после.get("Fenerbahce"), после.get("Hradek nad Nisou"),
              после.get("CSU Bakersfield"), после.get("Brighton")),
             (["Turkijos krepšinio lyga. Fenerbahce"], ["Hrádek n. Nisou"],
              ["Cal St. Bakersfield"], ["Brighton &amp;amp; Hove Albion"]))
    проверка("без написаний осталась только команда, чьё имя и есть чистое написание",
             sorted(set(до) - set(после)), ["Udinese"])
    проверка("повторный прогон ничего не меняет",
             (dict_clean.pieces(conn, True, строки.append), словарь(conn)),
             ("снято 0, заменено чистым написанием 0, оставлено 2", после))
    conn.close()

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
