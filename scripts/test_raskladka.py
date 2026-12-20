# -*- coding: utf-8 -*-
r"""Книга 219: раскладка кусков словаря команд на лигу, служебные слова и команду.

Слово владельца 17.12.2026: кусок («TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 6.HAFTA
ANTALYASPOR A.Ş», «Liga e Kampioneve Shakhtar Donetsk») не удалять вслепую, а
разложить и каждую часть положить на свою полку: лигу — в словарь лиг, имя —
в словарь команд, раскладку — в книгу знаний; сам кусок из словаря команд
снять. Правила Р1–Р4 — `scripts/raskladka.py`.

Куски ниже — живые: словарь сервера 15–17.12.2026 (проба окна 70).

Запуск: venv\Scripts\python.exe scripts/test_raskladka.py — без сети.
"""

from __future__ import annotations

import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="raskladka-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")
os.environ.pop("STREAMS_LOCAL", None)

from app import db, dictionary, pipeline  # noqa: E402
import raskladka  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


КНИГА = raskladka.Book()


def слова(текст: str) -> tuple[list, str]:
    найдено, остаток = raskladka.service(текст, КНИГА)
    return sorted(f"{w} = {что}" for w, что in найдено), остаток


def правило_1() -> None:
    print("Р1. Команда — самое длинное чистое написание на краю куска")
    проверка("имя в конце", raskladka.team_edge(
        "Liga e Kampioneve Shakhtar Donetsk", ["Shakhtar", "Shakhtar Donetsk", "Шахтёр"], КНИГА),
        ("Shakhtar Donetsk", "Liga e Kampioneve "))
    проверка("имя в начале", raskladka.team_edge("SK Rapid Das Spiel", ["Rapid Wien", "SK Rapid"], КНИГА),
             ("SK Rapid", " Das Spiel"))
    проверка("турецкие буквы и регистр — одно", raskladka.team_edge(
        "TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 6.HAFTA ANTALYASPOR A.Ş", ["Antalyaspor A.Ş", "Antalyaspor"], КНИГА),
        ("Antalyaspor A.Ş", "TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 6.HAFTA "))
    проверка("имя внутри слова — не край", raskladka.team_edge("Superliga e Turqise Rizespor", ["Spor", "por"], КНИГА),
             ("", "Superliga e Turqise Rizespor"))
    проверка("написание со словом тура — не чистое, берём короче", raskladka.team_edge(
        "TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 13.HAFTA BURSASPOR", ["Hafta Bursaspor", "Bursaspor"], КНИГА),
        ("Bursaspor", "TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 13.HAFTA "))
    проверка("написание со словом «матч» — не чистое", raskladka.clean_name("Futbol Karşılaşması Udinese", КНИГА), False)
    проверка("обычное имя — чистое", raskladka.clean_name("Alagöz Holding Iğdır Futbol Kulübü", КНИГА), True)
    проверка("весь кусок именем не считается", raskladka.team_edge("Ligue 1 PSG", ["Ligue 1 PSG"], КНИГА),
             ("", "Ligue 1 PSG"))


def правило_2() -> None:
    print("Р2. Служебные слова: матч, эфир, сезон, тур; вид спорта — только перед словом «матч»")
    проверка("матч + вид спорта + тур", слова("TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 6.HAFTA"),
             (["6.HAFTA = тур", "FUTBOL = вид спорта", "KARŞILAŞMASI = матч"], "TRENDYOL 1.LİG"))
    проверка("«Superliga» — часть названия лиги", слова("Albi Mall Superliga"), ([], "Albi Mall Superliga"))
    проверка("«EuroCup» остаётся, «Basketbol» перед «матч» срезается",
             слова("BKT EuroCup Basketbol Karşılaşması"),
             (["Basketbol = вид спорта", "Karşılaşması = матч"], "BKT EuroCup"))
    проверка("вид спорта не перед словом «матч» — остаётся", слова("Serie A Calcio (T26/27):"),
             (["(T26/27) = сезон"], "Serie A Calcio :"))
    проверка("сезон словами", слова("BKT EuroCup 2026-2027 Sezonu"), (["2026-2027 Sezonu = сезон"], "BKT EuroCup"))
    проверка("тур и сезон у итальянцев", слова("Serie A2 Old Wild West 2026/27-- 7a giornata"),
             (["2026/27 = сезон", "7a giornata = тур"], "Serie A2 Old Wild West --"))
    проверка("стадия «Son 16 Turu»", слова("İTALYA KUPASI FUTBOL KARŞILAŞMASI SON 16 TURU"),
             (["FUTBOL = вид спорта", "KARŞILAŞMASI = матч", "SON 16 TURU = стадия"], "İTALYA KUPASI"))
    проверка("эфир", слова("Прямая трансляция. В перерыве Спорт-центр")[0], ["Прямая трансляция = эфир"])
    проверка("венгерское «матч»", слова("Felkészülési mérkőzés:"), (["mérkőzés = матч"], "Felkészülési :"))
    проверка("русский тур", слова("Чемпионат Испании. 6-й тур.")[0], ["6-й тур = тур"])
    проверка("номер лиги — не тур", слова("TRENDYOL 1.LİG"), ([], "TRENDYOL 1.LİG"))


def правило_3() -> None:
    print("Р3. Текст лиги — остаток без знаков по краям")
    проверка("двоеточие и пробелы", raskladka.league_text(" Premier League  : "), "Premier League")
    проверка("оборванная кавычка", raskladka.league_text('TFF 1.LİG "'), "TFF 1.LİG")
    проверка("целая скобка остаётся", raskladka.league_text("UEFA Liga nacija (M): "), "UEFA Liga nacija (M)")
    проверка("оборванная скобка снимается", raskladka.league_text("Serie A ("), "Serie A")
    проверка("ключ: регистр и знаки не в счёт",
             raskladka.key("TRENDYOL 1.LİG") == raskladka.key("Trendyol 1. Lig"), True)
    for кусок, имена, ждём in (
            ("Premier League (T26/27): Ipswich", ["Ipswich"], ("Ipswich", "Premier League")),
            ("UEFA ŞAMPİYONLAR LİGİ FUTBOL KARŞILAŞMASI REAL MADRID", ["Real Madrid"], ("Real Madrid", "UEFA ŞAMPİYONLAR LİGİ")),
            ("Superliga e Turqise Rizespor", ["Rizespor"], ("Rizespor", "Superliga e Turqise")),
            ("Купа на Италия Фречароса: Сасуоло", ["Сасуоло"], ("Сасуоло", "Купа на Италия Фречароса")),
            ("Újpest FC mérkőzés", ["Újpest FC"], ("Újpest FC", "")),
    ):
        вышло = raskladka.split_piece(кусок, имена, КНИГА)
        проверка(f"«{кусок}»", (вышло["чистое"], вышло["лига_текст"]), ждём)


def правило_4() -> None:
    print("Р4. Какая это лига — голосование команд")
    кл, лл, кубок, серия = "EUROPE: Champions League", "SPAIN: LaLiga", "ITALY: Coppa Italia", "ITALY: Serie A"
    играли = {1: {кл, лл}, 2: {кл, "ENGLAND: Premier League"}, 3: {кл}, 4: {кл, "FRANCE: Ligue 1"},
              5: {серия, кубок}, 6: {серия, кубок}, 7: {серия}, 8: {"ENGLAND: FA Cup"},
              9: {"TURKEY: 1. Lig"}, 10: set()}
    проверка("все команды в одном турнире — уверенно",
             raskladka.vote("Liga e Kampioneve", [1, 2, 3, 4], играли)[:2], ("уверенно", кл))
    проверка("команды играют в обоих — спорно («İTALYA KUPASI»)",
             raskladka.vote("İTALYA KUPASI", [5, 6, 7], играли)[0], "спорно")
    проверка("второй набрал половину первого — спорно",
             raskladka.vote("UEFA Şampiyonlar Ligi", [1, 3], {1: {кл, лл}, 3: {кл}})[0], "спорно")
    проверка("команда без игр не мешает", raskladka.vote("Trendyol 1.Lig", [9, 10], играли)[:2],
             ("уверенно", "TURKEY: 1. Lig"))
    проверка("одна команда и одно слово — спорно", raskladka.vote("Tur", [8], играли)[0], "спорно")
    проверка("одна команда, два слова, один турнир — уверенно",
             raskladka.vote("Youth League", [3], играли)[:2], ("уверенно", кл))
    проверка("игр нет ни у кого — спорно", raskladka.vote("Lliga Catalana", [10], играли)[:2], ("спорно", ""))
    for текст in ("Final", "13", "1/2 Finale", "Superliga", "»"):
        проверка(f"«{текст}» — не лига", raskladka.vote(текст, [1, 2], играли)[0], "не лига")
    проверка("стадии — один турнир", raskladka.base("EUROPE: Champions League - League phase"), кл)
    проверка("стадии одного вида спорта — один турнир",
             raskladka.group("EUROPE: Champions League - League phase", "F"), raskladka.group(кл, "F"))
    проверка("футбольная и баскетбольная лига с одним названием — разные",
             raskladka.group(кл, "F") == raskladka.group(кл, "B"), False)


# --- сквозная проверка на базе ---------------------------------------------

ЛЧ_Ф, ЛЧ_Б = "EUROPE: Champions League", "EUROPE: Champions League"
ЛИГИ = (  # канон, вид спорта, написания в словаре лиг
    ("EUROPE: Champions League", "B", []),              # баскетбольная тёзка — заведена раньше футбольной
    ("EUROPE: Champions League", "F", []),
    ("EUROPE: Champions League - League phase", "F", []),
    ("TURKEY: 1. Lig", "F", []),
    ("ITALY: Serie A", "F", ["Serie A"]),
    ("ITALY: Coppa Italia", "F", ["Coppa Italia"]),
    ("ENGLAND: Premier League", "F", ["Premier League"]),
    ("SPAIN: Liga F Women", "F", ["Liga F"]),
    ("EUROPE: UEFA Nations League", "F", ["UEFA Liga nacija (M)"]),
    ("GERMANY: BBL", "B", []),
)
КОМАНДЫ = {  # канон: (чистые написания, куски, в каких лигах играла — номер строки ЛИГИ)
    "Shakhtar": (["Shakhtar Donetsk"], ["Liga e Kampioneve Shakhtar Donetsk"], [2]),
    "PSV": (["PSV Eindhoven"], ["Liga e Kampioneve PSV Eindhoven"], [2, 1]),
    "Liverpool": ([], ["Liga e Kampioneve Liverpoool"], [1, 6]),
    "Antalyaspor": (["Antalyaspor A.Ş"], ["TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 6.HAFTA  ANTALYASPOR A.Ş"], [3]),
    "Bursaspor": (["Bursaspor"], ["TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 13.HAFTA  BURSASPOR"], [3]),
    "Cagliari": (["Cagliari"], ["İTALYA KUPASI FUTBOL KARŞILAŞMASI CAGLIARI"], [4, 5]),
    "Udinese": (["Udinese"], ["İTALYA KUPASI FUTBOL KARŞILAŞMASI SON 16 TURU UDINESE"], [4, 5]),
    "Ipswich": (["Ipswich"], ["PREMIER LEAGUE (T26/27): Ipswich"], [6]),
    "Espanyol W": ([], ["Liga F (T26/27): Espanyol"], [7]),
    "Sunderland": (["Sunderland"], ["Ligová fáze: Sunderland"], [6]),
}


def база(имя: str):
    os.environ["STREAMS_DB"] = str(TMP / f"{имя}.db")
    conn = db.connect()
    db.init_db(conn)
    лига_id = []
    for n, (канон, вид, написания) in enumerate(ЛИГИ):
        лига_id.append(conn.execute("INSERT INTO leagues (slug, canonical_name, sport) VALUES (?, ?, ?)",
                                    (f"liga-{n}", канон, вид)).lastrowid)
        for alias in написания:
            conn.execute("INSERT INTO league_aliases (league_id, alias) VALUES (?, ?)", (лига_id[n], alias))
    # книга знаний: слова, которые разбор уже срезал у пар (по ним чистка узнаёт кусок без делителя)
    for слова_книги, рядом in (("Liga e Kampioneve", ["shakhtar", "psv"]),):
        conn.execute("INSERT INTO dictionary_errors (alias, lang, class, answered_by, seen_with) "
                     "VALUES (?, 'sq', ?, 'программа', ?)",
                     (слова_книги, pipeline.KNOWN_HOME, json.dumps(рядом, ensure_ascii=False)))
    соперник = conn.execute("INSERT INTO teams (canonical_name, slug) VALUES ('Соперник', 'sopernik')").lastrowid
    for n, (канон, (чистые, куски, играла)) in enumerate(КОМАНДЫ.items()):
        tid = conn.execute("INSERT INTO teams (canonical_name, slug) VALUES (?, ?)", (канон, f"team-{n}")).lastrowid
        for alias in чистые + куски:
            conn.execute("INSERT INTO team_aliases (team_id, alias, lang) VALUES (?, ?, NULL)", (tid, alias))
        for лига in играла:
            conn.execute("INSERT INTO events (sport, league_id, team_home_id, team_away_id, start_utc, start_kyiv) "
                         "VALUES (?, ?, ?, ?, '2026-12-01T18:00', '2026-12-01T20:00')",
                         (ЛИГИ[лига][1], лига_id[лига], tid, соперник))
    conn.commit()
    return conn


def написания(conn, таблица: str) -> set:
    return {r[0] for r in conn.execute(f"SELECT alias FROM {таблица}")}


def сквозная() -> None:
    print("Сквозная: показ ничего не пишет, запись раскладывает, повтор ничего не меняет")
    conn = база("skvoz")
    до = raskladka.counts(conn)
    итог = raskladka.plan(conn)
    по_куску = {p["кусок"]: p for p in итог["куски"]}
    лиги = {v["текст"]: v for v in итог["лиги"].values()}

    def вердикт(текст: str) -> tuple:
        v = лиги.get(текст) or {}
        return v.get("вердикт"), v.get("лига")

    проверка("показ базу не меняет", raskladka.counts(conn), до)
    проверка("все куски найдены", sorted(set(k for _, куски, _ in КОМАНДЫ.values() for k in куски) - set(по_куску)), [])
    проверка("«Liga e Kampioneve» — уверенно, турнир без стадии", вердикт("Liga e Kampioneve"), ("уверенно", ЛЧ_Ф))
    проверка("…и это футбольная лига, а не баскетбольная тёзка",
             conn.execute("SELECT sport FROM leagues WHERE id = ?", (лиги["Liga e Kampioneve"]["id"],)).fetchone()[0], "F")
    проверка("«TRENDYOL 1.LİG» — уверенно", вердикт("TRENDYOL 1.LİG"), ("уверенно", "TURKEY: 1. Lig"))
    проверка("«İTALYA KUPASI» — спорно, владельцу", вердикт("İTALYA KUPASI")[0], "спорно")
    проверка("«PREMIER LEAGUE» — уже в словаре, точное написание допишем",
             (вердикт("PREMIER LEAGUE"), лиги["PREMIER LEAGUE"]["дописать"]),
             (("в словаре", "ENGLAND: Premier League"), ["PREMIER LEAGUE"]))
    проверка("«Ligová fáze» — не лига, стадия", вердикт("Ligová fáze")[0], "не лига")
    ливерпуль = по_куску["Liga e Kampioneve Liverpoool"]
    проверка("Р1б: опечатка сайта «Liverpoool» — новое имя команды",
             (ливерпуль["чистое"], ливерпуль.get("новое_имя")), ("Liverpoool", True))
    проверка("Р1б: женской команде голое имя не кладём", по_куску["Liga F (T26/27): Espanyol"]["чистое"], "")
    проверка("что снимаем", sorted(p["команда"] for p in итог["куски"] if p["снять"]),
             ["Antalyaspor", "Bursaspor", "Ipswich", "Liverpool", "PSV", "Shakhtar", "Sunderland"])

    сделано = raskladka.apply(conn, итог)
    после = raskladka.counts(conn)
    команды, лиги_словарь = написания(conn, "team_aliases"), написания(conn, "league_aliases")
    проверка("сделано", сделано, {"лиг записано": 3, "имён записано": 1, "кусков снято": 7, "в книгу": 7})
    проверка("написаний команд: минус 7 кусков, плюс 1 имя", после["написаний команд"] - до["написаний команд"], -6)
    проверка("написаний лиг: плюс 3", после["написаний лиг"] - до["написаний лиг"], 3)
    проверка("лиги в словаре лиг", {"Liga e Kampioneve", "TRENDYOL 1.LİG", "PREMIER LEAGUE"} <= лиги_словарь, True)
    проверка("спорная лига сама не записана", "İTALYA KUPASI" in лиги_словарь, False)
    проверка("стадия в словарь лиг не попала", "Ligová fáze" in лиги_словарь, False)
    проверка("разложенные куски из словаря команд сняты",
             sorted(a for a in команды if "Kampioneve" in a or "TRENDYOL" in a or "Ipswich" in a and a != "Ipswich"
                    or "Ligová" in a), [])
    проверка("чистые имена на месте",
             {"Shakhtar Donetsk", "Antalyaspor A.Ş", "Bursaspor", "Liverpoool", "Ipswich", "Sunderland"} <= команды, True)
    проверка("кусок со спорной лигой не тронут — ждёт владельца",
             "İTALYA KUPASI FUTBOL KARŞILAŞMASI CAGLIARI" in команды, True)
    проверка("кусок без команды не тронут",
             "Liga F (T26/27): Espanyol" in команды, True)
    строка = conn.execute("SELECT e.*, t.canonical_name AS team FROM dictionary_errors e "
                          "JOIN teams t ON t.id = e.team_id WHERE e.class = ? AND e.alias LIKE 'TRENDYOL%6.HAFTA%'",
                          (dictionary.PIECE,)).fetchone()
    заметка = json.loads(строка["note"])
    проверка("книга знаний: команда, имя, лига", (строка["team"], строка["truth"], строка["led_to"]),
             ("Antalyaspor", "Antalyaspor A.Ş", "TURKEY: 1. Lig"))
    проверка("книга знаний: текст лиги и слова", (заметка["лига_текст"], sorted(w for w, _ in заметка["слова"])),
             ("TRENDYOL 1.LİG", ["6.HAFTA", "FUTBOL", "KARŞILAŞMASI"]))
    стадия = conn.execute("SELECT led_to, truth, note FROM dictionary_errors WHERE class = ? AND alias LIKE 'Ligová%'",
                          (dictionary.PIECE,)).fetchone()
    проверка("книга знаний: у стадии имя есть, лиги нет, текст сохранён",
             (стадия["led_to"], стадия["truth"], json.loads(стадия["note"])["лига_текст"]), (None, "Sunderland", "Ligová fáze"))
    проверка("словарь команд запись «кусок» не читает как карантин", dictionary.quarantined(conn), set())

    повтор = raskladka.plan(conn)
    проверка("повтор: снимать больше нечего", sum(1 for p in повтор["куски"] if p["снять"]), 0)
    проверка("повтор: запись ничего не меняет", (raskladka.apply(conn, повтор), raskladka.counts(conn)),
             ({"лиг записано": 0, "имён записано": 0, "кусков снято": 0, "в книгу": 0}, после))

    print("Слово владельца по спорной лиге — после первой записи")
    итог = raskladka.plan(conn, answers={"italya kupasi": "ITALY: Coppa Italia"})
    v = next(v for v in итог["лиги"].values() if v["текст"] == "İTALYA KUPASI")
    проверка("ответ владельца делает лигу уверенной", (v["вердикт"], v["лига"]), ("уверенно", "ITALY: Coppa Italia"))
    сделано = raskladka.apply(conn, итог)
    проверка("лига записана", conn.execute(
        "SELECT l.canonical_name FROM league_aliases a JOIN leagues l ON l.id = a.league_id "
        "WHERE a.alias = 'İTALYA KUPASI'").fetchone()[0], "ITALY: Coppa Italia")
    проверка("два куска Кубка Италии разложены", сделано["кусков снято"], 2)
    conn.close()
    conn = база("slovo-net")
    итог = raskladka.plan(conn, answers={"Liga e Kampioneve": "Нет такой лиги", "İTALYA KUPASI": "-"})
    вердикты = {v["текст"]: v["вердикт"] for v in итог["лиги"].values()}
    проверка("лиги из ответа в базе нет — спорно, ничего не пишем", вердикты["Liga e Kampioneve"], "спорно")
    проверка("ответ «-» — не лига, куски оставить", вердикты["İTALYA KUPASI"], "оставить")
    raskladka.apply(conn, итог)
    проверка("после записи куски с ответом «-» на месте",
             "İTALYA KUPASI FUTBOL KARŞILAŞMASI CAGLIARI" in написания(conn, "team_aliases"), True)
    conn.close()

    print("Имя в куске записано за другой командой — ошибочная привязка, а не опечатка")
    conn = база("chuzhoe")
    чужая = conn.execute("INSERT INTO teams (canonical_name, slug) VALUES ('Liverpool Montevideo', 'liv-m')").lastrowid
    conn.execute("INSERT INTO team_aliases (team_id, alias, lang) VALUES (?, 'Liverpoool', 'es')", (чужая,))
    conn.commit()
    итог = raskladka.plan(conn)
    кусок = next(p for p in итог["куски"] if p["кусок"] == "Liga e Kampioneve Liverpoool")
    проверка("имя не берём, кусок не трогаем, в показ — чьё имя",
             (кусок["чистое"], кусок["снять"], кусок.get("чужое_имя")), ("", False, ["Liverpoool", ["Liverpool Montevideo"]]))
    conn.close()

    print("Турнир победил по играм копии базы, а в этой базе такой лиги нет")
    conn = база("kopiya")
    уверенные = {k: v for k, v in raskladka.plan(conn)["лиги"].items()
                 if v["вердикт"] == "уверенно" and v["счёт"]}
    проверка("в заготовке есть лига, решённая голосованием", bool(уверенные), True)
    ключ, было = next(iter(уверенные.items()))
    conn.close()
    копии = TMP / "kopii"
    копии.mkdir(exist_ok=True)
    shutil.copy(TMP / "kopiya.db", копии / "staraya.db")
    conn = db.connect()
    conn.execute("DELETE FROM events")
    conn.execute("UPDATE leagues SET sport = 'X'")      # турниры копии здесь уже не найти
    conn.commit()
    стало = raskladka.plan(conn, str(копии))["лиги"][ключ]
    проверка("показ не падает, текст — спорно, писать некуда",
             (стало["вердикт"], стало["id"], "в этой базе нет" in стало["лига"]), ("спорно", None, True))
    до_записи = написания(conn, "league_aliases")
    raskladka.apply(conn, raskladka.plan(conn, str(копии)))
    проверка("запись такой текст в словарь лиг не кладёт",
             было["текст"] in написания(conn, "league_aliases") - до_записи, False)
    conn.close()

    print("Книга знаний с классом «кусок» едет файлом словаря туда и обратно")
    conn = база("fayl")
    raskladka.apply(conn, raskladka.plan(conn))
    import dict_sync
    файл = TMP / "dictionaries.json"
    dict_sync.export(conn, файл)
    в_файле = [r for r in json.loads(файл.read_text(encoding="utf-8"))["dictionary_errors"]
               if r["class"] == dictionary.PIECE]
    проверка("в файле 7 раскладок", len(в_файле), 7)
    conn.close()
    другая = база("fayl-2")
    другая.execute("DELETE FROM dictionary_errors")
    dict_sync.load(другая, файл)
    проверка("в другой базе после загрузки те же 7", raskladka.counts(другая)["записей «кусок» в книге"], 7)
    другая.close()


def main() -> int:
    правило_1()
    правило_2()
    правило_3()
    правило_4()
    сквозная()
    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
