# -*- coding: utf-8 -*-
"""Книга 197: кусок заголовка программы не становится написанием команды.

Учёба словаря (`canon.apply`) берёт написания сторон из сырого заголовка
(`canon._entry_sides`): режет его по тире пары. Вместе с именем в сторону
попадало всё, что стояло до хозяев и после гостей: вид спорта, лига, тур,
«прямая трансляция». Похожесть считает по словам — лишние слова ей не мешают,
и куски ложились в словарь команд навсегда, с каждым туром новые (замер 06.12
по словарю сервера: около 1300 записей, 20 сайтов; жалоба — мусор у Ellas
Syrou, ert.gr). Правила К1–К5 — `app/canon.py`, раздел «Книга 197».

Заголовки ниже — живые, из сбора 06.12.2026 и из словаря сервера.

Запуск: venv\\Scripts\\python.exe scripts/test_kusok_zagolovka.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="kusok-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, names  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def стороны(заголовок: str) -> tuple[str, str]:
    """Что `_entry_sides` отдаёт для одного заголовка."""
    got = list(canon._entry_sides({"entries": [{"raw_title": заголовок}]}))
    return got[0] if got else ("", "")


def имена(заголовок: str, хозяева: str, гости: str) -> tuple[str, str]:
    """Имена из заголовка по правилам К1–К5 против команд эталона."""
    h, a = стороны(заголовок)
    return (canon.title_name(h, True, хозяева, хозяева),
            canon.title_name(a, False, гости, гости))


#: заголовок сайта, команды эталона, что должно выйти (хозяева, гости), сайт
ЖИВЫЕ = (
    ("Ποδόσφαιρο | Superbet League 2 | Νίκη Βόλου – Μαρκό | 14η Αγωνιστική",
     "Niki Volou", "Marko", ("Νίκη Βόλου", "Μαρκό"), "ert.gr: черта"),
    ("Ποδόσφαιρο | Superbet League 2 | Λάρισα – Πανιώνιος | 14η Αγωνιστική",
     "Larisa", "Panionios", ("Λάρισα", "Πανιώνιος"), "ert.gr: вторая игра тура"),
    ("STOIXIMAN SUPER LEAGUE | ΠΑΝΑΘΗΝΑΪΚΟΣ - ΑΡΗΣ",
     "Panathinaikos", "Aris", ("ΠΑΝΑΘΗΝΑΪΚΟΣ", "ΑΡΗΣ"), "skai.gr: черта"),
    ("Футбол. Чемпионат Италии. Серия А. 14 тур. «Аталанта» — «Марко». Прямая трансляция",
     "Atalanta", "Marko", ("Аталанта", "Марко"), "sports.kz: точки, кавычки, короткое имя перед хвостом"),
    ("Лига Пари. Тур 21. Прямая трансляция. \"Енисей\" - \"Торпедо\"",
     "Yenisey", "Torpedo Moscow", ("Енисей", "Торпедо"), "ntvplus.tv: точки и прямые кавычки"),
    ("Футбол. Чемпионат Испании. Ла Лига. 16-й тур. Бетис - Барселона",
     "Betis", "Barcelona", ("Бетис", "Барселона"), "news.by: точки"),
    ("Graikijos krepšinio lyga. Mykonos - Olympiakos",
     "Mykonos", "Olympiacos", ("Mykonos", "Olympiakos"), "tv3.lt: точка"),
    ("Локомотив Пловдив - Миконос Бетсон, среща от груповата фаза на FIBA Europe Cup",
     "Lokomotiv Plovdiv", "Mykonos", ("Локомотив Пловдив", "Миконос Бетсон"),
     "bnt.bg: хвост после запятой"),
    ("Čile - Brazil, SP U17, I poluvrijeme, direktno",
     "Chile", "Brazil", ("Čile", "Brazil"), "sportklub: хвост после запятой"),
)

#: честные имена — режутся только там, где стоит делитель заголовка
ЧЕСТНЫЕ = (
    ("St. Pauli - B. Monchengladbach", "St. Pauli", "B. Monchengladbach",
     ("St. Pauli", "B. Monchengladbach"), "сокращение с точкой — часть имени"),
    ("1. FC Köln - Olymp. Marseille", "FC Koln", "Marseille",
     ("1. FC Köln", "Olymp. Marseille"), "номер и сокращение с точкой — часть имени"),
    ("B. Dortmund - Din. Zagreb", "Dortmund", "Dinamo Zagreb",
     ("B. Dortmund", ""), "сокращение не отрезано: «Din. Zagreb» целиком не читается — не учим, куска «Din» не берём"),
    ("Sepsi Sf. Gheorghe - U. Craiova", "Sepsi Sf. Gheorghe", "Univ. Craiova",
     ("Sepsi Sf. Gheorghe", "U. Craiova"), "сокращение в середине имени (primaplay.ro)"),
    ("Rennes - Stade Brest", "Rennes", "Brest", ("Rennes", "Stade Brest"),
     "длинное имя без делителей — целиком"),
    ("Lens - Bodo/Glimt", "Lens", "Bodo/Glimt", ("Lens", "Bodo/Glimt"),
     "косая черта — часть имени"),
    ("Kosner Baskonia Vitoria-Gasteiz - Real Madrid", "Baskonia", "Real Madrid",
     ("Kosner Baskonia Vitoria-Gasteiz", "Real Madrid"), "имя со спонсором, на два слова длиннее"),
)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")

    print("К1, К3: кусок заголовка отрезан, осталось имя")
    for заголовок, хозяева, гости, ждём, имя in ЖИВЫЕ:
        проверка(имя, имена(заголовок, хозяева, гости), ждём)

    print("К2 и честные имена: ничего не потеряно")
    for заголовок, хозяева, гости, ждём, имя in ЧЕСТНЫЕ:
        проверка(имя, имена(заголовок, хозяева, гости), ждём)

    print("К2: точка — часть имени или делитель заголовка")
    проверка("«НБА. Бостон» — имя «Бостон», лига отрезана",
             canon.title_name("Баскетбол. НБА. Бостон", True, "Boston Celtics", "Бостон"), "Бостон")
    проверка("гости «St. Pauli, direktno» — имя с сокращением целиком",
             canon.title_name("St. Pauli, direktno", False, "St. Pauli", "St. Pauli"), "St. Pauli")
    проверка("гости «Марко. Прямая трансляция» — короткое имя, хвост отрезан",
             canon.title_name("Марко. Прямая трансляция", False, "Marko", "Марко"), "Марко")
    проверка("иврит: «א.ס. אשקלון» — сокращение не отрезано",
             canon.title_name("א.ס. אשקלון, מחזור 10", False, "AS Ashkelon", "א.ס. אשקלון"),
             "א.ס. אשקלון")
    проверка("иврит: гершаим внутри слова — не кавычка",
             canon._chunks('מכבי ת"א')[0][0], 'מכבי ת"א')

    проверка("гости «Krásno n. Kysucou, prenos» — сокращение внутри имени цело",
             canon.title_name("Krásno n. Kysucou, prenos", False, "Krasno", "Krasno"),
             "Krásno n. Kysucou")

    print("К4: сторона, где имя не читается, ничего не даёт")
    проверка("«16-й тур» вместо команды", canon.title_name("16-й тур", True, "Betis", "Бетис"), "")
    проверка("хвост «Прямая трансляция» вместо гостей",
             canon.title_name("Прямая трансляция", False, "Atalanta", "Аталанта"), "")

    print("К5: заголовок слитно, без делителей — не имя")
    проверка("trtspor.com.tr: лига и тур слитно с командой",
             canon.title_name("TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 17.HAFTA BURSASPOR", True,
                              "Bursaspor", "BURSASPOR"), "")
    проверка("ipko.tv: лига слитно с командой",
             canon.title_name("Albi Mall Superliga e Kosoves Llapi", True, "Llapi", "Llapi"), "")
    проверка("само имя игры такое же длинное — не заголовок",
             canon.title_name("Kosner Baskonia Vitoria-Gasteiz", True, "Baskonia",
                              "Kosner Baskonia Vitoria-Gasteiz"), "Kosner Baskonia Vitoria-Gasteiz")

    print("Чистка словаря: что считается куском (`canon.title_piece`)")
    for alias, team, ждём in (
            ("Μαρκό | 14η Αγωνιστική", "Marko", True),
            ("Ποδόσφαιρο | Superbet League 2 | Ελλάς Σύρου", "Ellas Syrou", True),
            ("Футбол. Чемпионат Испании. Ла Лига. 16-й тур. Бетис", "Betis", True),
            ("Čile, SP U17, I poluvrijeme, direktno", "Chile U17", True),
            ("St. Pauli", "St. Pauli", False),
            ("B. Monchengladbach", "B. Monchengladbach", False),
            ("Stade Brest", "Brest", False),
            ("FC Bayern München Basketball", "Bayern", False),
            ("Eto N. (Япо)", "Eto N.", False),
            ("Oktay R. K. (Тур)", "Oktay R. K.", False),
            ("Buchnik M./Yardley S. KRECZ", "Buchnik M./Yardley S. RETIRED", False),
            ("Де Ла Фуенте С./Олівьєрі Дж. А.", "De La Fuente S./Olivieri G. A.", False),
            ("Din. Moskova", "Dynamo Moscow", False),
            ("F.C. Südtirol", "Sudtirol", False),
            ("B. Dortmund", "Dortmund", False),
            ("Krásno n. Kysucou", "Krasno", False),
            ("Asteras T. F", "Asteras Tripolis W", False),
            ("Рубин (Казань). Прямая трансляция", "Rubin Kazan", True),
            ("Бетис", "Betis", False)):
        проверка(f"«{alias}» → {team}", canon.title_piece(alias, team), ждём)
    # книга 202 (П3): точка после короткого слова («lyga») — делитель, только
    # когда отрезанное — подпись лиги из словаря лиг; без подписи запись не кусок
    проверка("«Graikijos krepšinio lyga. Aris» → Aris: с подписью лиги из словаря",
             canon.title_piece("Graikijos krepšinio lyga. Aris", "Aris",
                               frozenset({"graikijos krepšinio lyga"})), True)
    проверка("«Graikijos krepšinio lyga. Aris» → Aris: без подписи — не кусок",
             canon.title_piece("Graikijos krepšinio lyga. Aris", "Aris"), False)

    print("Сквозная: `apply` пишет в словарь имя, а не кусок")
    conn = db.connect()
    db.init_db(conn)
    names.set_overrides({})
    время = "2026-12-06T12:30"
    игра = {"home": "Λάρισα", "away": "Πανιώνιος", "league": "Superbet League 2", "sport": "F",
            "start_kyiv": время,
            "entries": [
                {"source": "ert.gr", "raw_title":
                 "Ποδόσφαιρο | Superbet League 2 | Λάρισα – Πανιώνιος | 14η Αγωνιστική"},
                {"source": "sports.kz", "raw_title":
                 "Футбол. Чемпионат Греции. 14 тур. «Лариса» — «Паниониос». Прямая трансляция"}]}
    эталон = {"home": "Larisa", "away": "Panionios", "league": "GREECE: Super League 2",
              "sport": "F", "start_kyiv": время, "fs_id": "test197"}
    aligned = canon.align([игра], [эталон], {})
    проверка("пара сведена уверенно", len(aligned["sure"]), 1)
    canon.apply(conn, aligned)
    записано = {r["alias"] for r in conn.execute("SELECT alias FROM team_aliases")}
    куски = sorted(a for a in записано if "|" in a or "тур" in a or "трансляция" in a
                   or "Αγωνιστική" in a or "Ποδόσφαιρο" in a)
    проверка("кусков заголовка в словаре нет", куски, [])
    проверка("имена сайта в словаре есть",
             {"Λάρισα", "Πανιώνιος"} <= записано, True)
    проверка("имена второго сайта (из заголовка) в словаре есть",
             {"Лариса", "Паниониос"} <= записано, True)
    conn.close()

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
