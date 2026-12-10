# -*- coding: utf-8 -*-
r"""Книга 207: кусок заголовка БЕЗ делителя не становится написанием команды.

Находка 07.12.2026: ipko.tv пишет «Futboll: Liga e Kampioneve Liverpoool -
Porto», trtspor.com.tr — «KADINLAR CUMHURBAŞKANLIĞI KUPASI BASKETBOL
KARŞILAŞMASI FENERBAHÇE TARFİN-GALATASARAY ÇAĞDAŞ FAKTORİNG»: лига и слова
заголовка стоят перед хозяевами без делителя, и в словарь команд ложилось
«Liga e Kampioneve Liverpoool» (#317031), «Europa League Anderlecht»
(#317034), «…Basketbol Karşılaşması Fenerbahçe Tarfin W» (#317028). Пару игры
разбор от таких слов чистит общими правилами (книги 136, 157, 164) — учёба
словаря ими не пользовалась. Правила К7–К10 — `app/canon.py`, раздел
«Книга 207».

Заголовки ниже — живые: сборы 07–10.12.2026 и словарь сервера (копия 07.12).

Запуск: venv\Scripts\python.exe scripts/test_kusok_bez_delitelya.py — без сети.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="kusok-bez-delitelya-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")
os.environ.pop("STREAMS_LOCAL", None)

from app import canon, db, names, pipeline, site_lang  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


#: словарь лиг, как на сервере: канон и написания сайтов
ЛИГИ = {
    "EUROPE: Europa League": ["Europa League", "UEFA Avrupa Ligi"],
    "EUROPE: Conference League": ["Conference League"],
    "SPAIN: LaLiga": ["La Liga", "LaLiga EA Sports"],
    "ITALY: Serie A": ["Serie A"],
    "FRANCE: Ligue 1": ["Ligue 1"],
    "TURKEY: Super Lig": ["Trendyol Süper Lig"],
    "AUSTRIA: Bundesliga": ["Salzburg"],            # лига-город: одно слово не режется
}
#: книга знаний: слова, срезанные разбором у пар (класс, слова, язык, рядом с кем)
КНИГА = [
    (pipeline.KNOWN_HOME, "Liga e Kampioneve", "sq", ["liverpool", "psv"], "программа"),
    (pipeline.KNOWN_HOME, "Albi Mall Superliga", "sq", ["ballkani", "llapi"], "программа"),
    (pipeline.KNOWN_HOME, "Procredit Superliga", "sq", ["bashkimi", "peja"], "программа"),
    (pipeline.KNOWN_HOME, "Superliga", "sq", ["drita", "llapi"], "программа"),
    (pipeline.KNOWN_HOME, "Liga e Kombeve", "sq", [], "владелец"),
    # срезалось рядом с ОДНОЙ командой — часть её имени, правилом не стало
    (pipeline.KNOWN_HOME, "SV Waldhof", "de", ["mannheim"], "программа"),
    (pipeline.KNOWN_HOME, "LA LAGUNA", "pt", ["tenerife"], "программа"),
    (pipeline.KNOWN_AWAY, "Das Spiel", "de", ["österreich", "irland"], "программа"),
]


def база(имя: str):
    os.environ["STREAMS_DB"] = str(TMP / f"{имя}.db")
    conn = db.connect()
    db.init_db(conn)
    for n, (канон, написания) in enumerate(ЛИГИ.items()):
        lid = conn.execute("INSERT INTO leagues (slug, canonical_name, sport) VALUES (?, ?, 'F')",
                           (f"liga-{n}", канон)).lastrowid
        for alias in написания:
            conn.execute("INSERT INTO league_aliases (league_id, alias) VALUES (?, ?)", (lid, alias))
    for cls, слова, lang, рядом, кто in КНИГА:
        conn.execute("INSERT INTO dictionary_errors (alias, lang, class, answered_by, seen_with) "
                     "VALUES (?, ?, ?, ?, ?)", (слова, lang, cls, кто, json.dumps(рядом, ensure_ascii=False)))
    conn.commit()
    return conn


def эталон(home: str, away: str, league: str = "", **местные) -> dict:
    return {"home": home, "away": away, "league": league, "names": {k: list(v) for k, v in местные.items()}}


def учёба(знания, заголовок: str, сайт: str, ref: dict, игра: tuple[str, str], лига: str = "") -> tuple[str, str]:
    """Что учёба берёт из сырого заголовка: `_entry_pairs` → `learn_sides`."""
    game = {"home": игра[0], "away": игра[1], "league": лига}
    for source, h, a in canon._entry_pairs({"entries": [{"raw_title": заголовок, "source": сайт}]}):
        return canon.learn_sides(h, a, ref, game, source, знания)
    return ("нет пары", "нет пары")


#: заголовок, сайт, матч эталона, имена игры, лига игры, что учится (хозяева, гости), пояснение
ЖИВЫЕ = (
    ("Futboll: Liga e Kampioneve Liverpoool - Porto", "ipko.tv",
     эталон("Liverpool", "FC Porto", "EUROPE: Champions League"), ("Liverpool FC", "FC Porto"), "",
     ("Liverpoool", "Porto"), "К7в, книга знаний: «Liga e Kampioneve» (#317031)"),
    ("Futboll: Liga e Kampioneve PSV - Atletico Madrid", "ipko.tv",
     эталон("PSV", "Atl. Madrid", "EUROPE: Champions League"), ("PSV Eindhoven", "Atlético Madrid"), "",
     ("PSV", "Atletico Madrid"), "К7в: вторая игра той же лиги (#317032)"),
    ("Futboll: Europa League Anderlecht - Hoffenheim", "ipko.tv",
     эталон("Anderlecht", "Hoffenheim", "EUROPE: Europa League"), ("Anderlecht", "TSG Hoffenheim"), "Liga Europy UEFA",
     ("Anderlecht", "Hoffenheim"), "К7б, словарь лиг: «Europa League» (#317034)"),
    ("Futboll: Conference League Hajduk Split - Nordsjaelland", "ipko.tv",
     эталон("Hajduk Split", "Nordsjaelland", "EUROPE: Conference League"), ("Hajduk", "Nordsjaelland"), "",
     ("Hajduk Split", "Nordsjaelland"), "К7б: имя из двух слов остаётся целым (#317037)"),
    ("Basketboll: Procredit Superliga Bashkimi - Sigal Prishtina", "ipko.tv",
     эталон("Bashkimi", "Sigal Prishtina", "KOSOVO: Superliga"), ("Bashkimi", "Sigal Prishtina"), "",
     ("Bashkimi", "Sigal Prishtina"), "К7в: спонсор и лига перед хозяевами (#317038)"),
    ("Futboll: La Liga Real Madrid - Osasuna", "ipko.tv",
     эталон("Real Madrid", "Osasuna", "SPAIN: LaLiga"), ("Real", "Osasuna"), "LaLiga EA Sports",
     ("Real Madrid", "Osasuna"), "К7б: «La Liga» срезана, «Real Madrid» цел"),
    ("OTP Bank Liga: Vasas FC - Újpest FC mérkőzés", "port.hu",
     эталон("Vasas", "Ujpest", "HUNGARY: OTP Bank Liga"), ("Vasas FC", "Újpest"), "OTP Bank Liga",
     ("Vasas FC", "Újpest FC"), "К7а, слово стадии после гостей: «mérkőzés»"),
    ("UEFA Labdarúgó Európa Liga: Lech Poznan - Ferencvárosi TC mérkőzés", "port.hu",
     эталон("Lech Poznan", "Ferencvaros", "EUROPE: Europa League"), ("Lech Poznan", "Ferencváros"), "",
     ("Lech Poznan", "Ferencvárosi TC"), "К7а: то же у другой игры"),
    ("UEFA AVRUPA KONFERANS LİGİ FUTBOL KARŞILAŞMASI KAIRAT ALMATY - UNIV. CRAIOVA", "trt.net.tr",
     эталон("Kairat Almaty", "Univ. Craiova", "EUROPE: Conference League"), ("Kairat", "Craiova"), "",
     ("KAIRAT ALMATY", "UNIV. CRAIOVA"), "К8 и К10: за словом «матч» — ровно имя команды"),
    ("UEFA AVRUPA LİGİ FUTBOL KARŞILAŞMASI MILAN - SUNDERLAND", "trt.net.tr",
     эталон("AC Milan", "Sunderland", "EUROPE: Europa League", tr=("Milan", "Sunderland")),
     ("AC Milan", "Sunderland AFC"), "",
     ("MILAN", "SUNDERLAND"), "К8 и К10: имя сходится с турецким написанием эталона"),
)

#: то, что резать НЕЛЬЗЯ: (заголовок, сайт, матч эталона, имена игры, лига игры,
#: сторона (0 — хозяева, 1 — гости) и её имя целиком)
НЕ_РЕЗАТЬ = (
    ("LIVE: Telekom Baskets Bonn - Asisa Joventut", "magentatv.de",
     эталон("Bonn", "Joventut Badalona", "EUROPE: Champions League"), ("Bonn", "Joventut"), "Telekom Baskets",
     (0, "Telekom Baskets Bonn"), "поле лиги игры — не лига: имя команды цело"),
    ("LIVE: Hapoel IBI Tel Aviv - ASVEL Villeurbanne", "magentatv.de",
     эталон("Hapoel Tel Aviv", "Lyon-Villeurbanne", "EUROPE: Euroleague"), ("Hapoel Tel Aviv", "ASVEL"), "",
     (0, "Hapoel IBI Tel Aviv"), "спонсор внутри имени"),
    ("Borussia Dortmund - FC Augsburg", "oneplay.cz",
     эталон("Dortmund", "Augsburg", "GERMANY: Bundesliga"), ("Dortmund", "Augsburg"), "",
     (0, "Borussia Dortmund"), "полное имя клуба длиннее имени эталона"),
    ("LA LAGUNA TENERIFE - LONDON LIONS", "sporttv.pt",
     эталон("Tenerife", "London Lions", "EUROPE: Champions League"), ("Tenerife", "London Lions"), "",
     (0, "LA LAGUNA TENERIFE"), "слова книги знаний рядом с одной командой — не правило"),
    ("SV Waldhof Mannheim - Jahn Regensburg", "magentatv.de",
     эталон("Mannheim", "Regensburg", "GERMANY: 3. Liga"), ("Mannheim", "Regensburg"), "",
     (0, "SV Waldhof Mannheim"), "то же: «SV Waldhof» — часть имени"),
    ("Red Bull Salzburg - Sturm Graz", "tv.orf.at",
     эталон("Salzburg", "Sturm Graz", "AUSTRIA: Bundesliga"), ("Salzburg", "Sturm Graz"), "",
     (0, "Red Bull Salzburg"), "лига-город «Salzburg» в словаре лиг имя не режет"),
    ("Sevilla - Real Madrid Das Spiel", "tv.orf.at",
     эталон("Sevilla", "Real Madrid Das Spiel", "WORLD: Club Friendly"), ("Sevilla", "Real Madrid Das Spiel"), "",
     (1, "Real Madrid Das Spiel"), "слова книги знаний стоят в имени команды у эталона (К9)"),
)


def main() -> int:
    conn = база("znaniya")
    names.set_overrides({})
    знания = canon.title_know(conn)

    print("Знания разбора для учёбы (`title_know`)")
    проверка("словарь лиг: написание, канон и его часть после двоеточия",
             all(key in знания.leagues for key in ("europa league", "europe: europa league", "la liga", "serie a")), True)
    проверка("книга знаний: правила — слова рядом с двумя командами и слова владельца",
             sorted(знания.book[pipeline.KNOWN_HOME]),
             ["albi mall superliga", "liga e kampioneve", "liga e kombeve", "procredit superliga", "superliga"])
    проверка("слова рядом с одной командой правилом не стали («SV Waldhof», «LA LAGUNA»)",
             any(w in знания.book[pipeline.KNOWN_HOME] for w in ("sv waldhof", "la laguna")), False)
    проверка("лишнее после гостей", sorted(знания.book[pipeline.KNOWN_AWAY]), ["das spiel"])

    print("Живые заголовки: учится имя, а не кусок (К7–К10)")
    for заголовок, сайт, ref, игра, лига, ждём, что in ЖИВЫЕ:
        вышло = учёба(знания, заголовок, сайт, ref, игра, лига)
        проверка(f"{сайт}: {что} — «{заголовок[:60]}»", вышло, ждём)
        старое = учёба(None, заголовок, сайт, ref, игра, лига)
        if старое == вышло:
            проверка(f"{сайт}: без знаний разбора было иначе — «{заголовок[:40]}»", "то же", "иначе")

    print("Имена, которые резать нельзя (К9)")
    for заголовок, сайт, ref, игра, лига, (сторона, имя), что in НЕ_РЕЗАТЬ:
        вышло = учёба(знания, заголовок, сайт, ref, игра, лига)
        проверка(f"{сайт}: {что} — «{заголовок}»", вышло[сторона], имя)
        проверка(f"{сайт}: обе стороны те же, что без знаний разбора — «{заголовок[:40]}»",
                 вышло, учёба(None, заголовок, сайт, ref, игра, лига))
    проверка("срез оставил имя со строчной буквы («e Turqise Basaksehir») — не верим, сторона как была",
             учёба(знания, "Superliga e Turqise Basaksehir - Kayserispor", "ipko.tv",
                   эталон("Basaksehir", "Kayserispor", "TURKEY: Super Lig"), ("Basaksehir", "Kayserispor"), ""),
             учёба(None, "Superliga e Turqise Basaksehir - Kayserispor", "ipko.tv",
                   эталон("Basaksehir", "Kayserispor", "TURKEY: Super Lig"), ("Basaksehir", "Kayserispor"), ""))
    проверка("слово лиги внутри имени клуба («Liga de Quito») правила разбора не режут",
             canon.reader_clean("Real Madrid", "Liga de Quito", знания, site_lang.of("movistarplus.es")),
             ("Real Madrid", "Liga de Quito"))

    print("К8: слово «матч» — граница имени (`match_cut`)")
    tr, hu = frozenset({"tr"}), frozenset({"hu", "en"})
    проверка("хозяева: имя после последнего слова",
             canon.match_cut("KADINLAR CUMHURBAŞKANLIĞI KUPASI BASKETBOL KARŞILAŞMASI FENERBAHÇE TARFİN", True, tr),
             "FENERBAHÇE TARFİN")
    проверка("турецкие «I/ı/İ» — одна буква: «Karşılaşması» строчными",
             canon.match_cut("Basketbol Karşılaşması Fenerbahçe Tarfin", True, tr), "Fenerbahçe Tarfin")
    проверка("гости: имя до первого слова", canon.match_cut("Újpest FC mérkőzés", False, hu), "Újpest FC")
    проверка("с языками сайта слово чужого языка не годится", canon.match_cut("Újpest FC mérkőzés", False, tr),
             "Újpest FC mérkőzés")
    проверка("без языков — слова всех языков (так ищет учёба)", canon.match_cut("Újpest FC mérkőzés", False), "Újpest FC")
    проверка("учёба: турецкое слово у албанского сайта (ipko.tv, канал TRT Spor) — граница",
             canon.reader_clean("Basketbol Karşılaşması Fenerbahçe Tarfin", "Galatasaray", знания,
                                site_lang.of("ipko.tv"))[0], "Fenerbahçe Tarfin")
    проверка("за словом ничего нет — сторона как была", canon.match_cut("Futbol Karşılaşması", True, tr),
             "Futbol Karşılaşması")
    проверка("слова нет — сторона как была", canon.match_cut("Fenerbahçe Beko", True, tr), "Fenerbahçe Beko")
    раздел = json.loads((ROOT / "data" / "markers.json").read_text(encoding="utf-8"))["match_word"]
    языки = {lang for key in раздел if not key.startswith("_") for lang in key.split()}
    свои = {lang for langs in site_lang.SITE_LANGS.values() for lang in langs}
    проверка("раздел match_word: ключи кучек — языки наших сайтов", sorted(языки - свои), [])
    проверка("в разделе нет коротких общих слов («game», «spiel», «match», «jogo»)",
             sorted(w for w in canon.match_words() if w in ("game", "spiel", "match", "jogo", "maç")), [])

    print("К7: правила идут по кругу, скобка закрывается, двоеточие после заголовка — делитель")
    чистка = lambda h, a, langs=None, own=(): canon.reader_clean(h, a, знания, langs, own)  # noqa: E731
    проверка("за словом «матч» — тур: «…KARŞILAŞMASI 9.HAFTA BOLUSPOR»",
             чистка("TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 9.HAFTA BOLUSPOR", "BANDIRMASPOR", tr)[0], "BOLUSPOR")
    проверка("пометка эфира после гостей, скобка имени закрыта",
             чистка("Реал (Мадрид)", "Атлетико (Мадрид). Прямая трансляция", frozenset({"ru"}))[1], "Атлетико (Мадрид)")
    проверка("«Premier League (T26/27): Fulham»: имя за двоеточием",
             чистка("Europa League (T26/27): Fulham", "Arsenal", frozenset({"es"}))[0], "Fulham")
    проверка("двоеточие без срезанного заголовка не трогаем", чистка("Nogomet: Rijeka", "Hajduk")[0], "Nogomet: Rijeka")
    проверка("лига матча эталона — своя лига, даже если её нет в словаре",
             чистка("Kupa e Skocise Hibernian", "Rangers", frozenset({"sq"}), ("Kupa e Skocise",))[0], "Hibernian")

    print("К10: неполный срез у бывшего «заголовка слитно» не учится")
    ref = эталон("Corum", "Amedspor", "TURKEY: Super Lig")
    проверка("«Superliga e Turqise Corum»: книга знает одно слово «Superliga» — «e Turqise Corum» не учится",
             учёба(знания, "Futboll: Superliga e Turqise Corum - Amedspor", "ipko.tv", ref, ("Corum", "Amedspor")),
             ("", "Amedspor"))
    проверка("и без знаний разбора не училось (К5)",
             учёба(None, "Futboll: Superliga e Turqise Corum - Amedspor", "ipko.tv", ref, ("Corum", "Amedspor")),
             ("", "Amedspor"))

    print("Имя самой игры учится без слов заголовка (`game_sides`)")
    ref = эталон("Fenerbahce W", "Galatasaray W", "TURKEY: Cup Women")
    game = {"home": "Kadınlar Cumhurbaşkanlığı Kupası Basketbol Karşılaşması Fenerbahçe Tarfin W",
            "away": "Galatasaray W", "league": "", "entries": [{"source": "ipko.tv"}, {"source": "trtspor.com.tr"}]}
    проверка("ipko.tv, канал TRT Spor: «…Basketbol Karşılaşması Fenerbahçe Tarfin W» (#317028)",
             canon.game_sides(game, ref, знания), ("Fenerbahçe Tarfin W", "Galatasaray W"))
    game["home"] = "KARŞILAŞMASI FENERBAHÇE TARFİN W"
    проверка("trtspor.com.tr: «KARŞILAŞMASI FENERBAHÇE TARFİN W» (#316874)",
             canon.game_sides(game, ref, знания), ("FENERBAHÇE TARFİN W", "Galatasaray W"))
    проверка("без знаний разбора имя игры как было", canon.game_sides(game, ref, None),
             ("KARŞILAŞMASI FENERBAHÇE TARFİN W", "Galatasaray W"))
    game = {"home": "Real Madrid", "away": "Liga de Quito", "league": "", "entries": [{"source": "movistarplus.es"}]}
    проверка("чистое имя игры не меняется", canon.game_sides(game, эталон("Real Madrid", "LDU Quito"), знания),
             ("Real Madrid", "Liga de Quito"))
    game = {"home": "Telekom Baskets Bonn", "away": "Joventut", "league": "Telekom Baskets",
            "entries": [{"source": "magentatv.de"}]}
    проверка("«Telekom Baskets Bonn» с лигой игры «Telekom Baskets» — имя цело",
             canon.game_sides(game, эталон("Bonn", "Joventut Badalona"), знания), ("Telekom Baskets Bonn", "Joventut"))

    print("Чистка словаря видит куски без делителя (`edge_piece`, `title_piece`, `title_clean`)")
    for alias, team, чистое in (
            ("Liga e Kampioneve Liverpoool", "Liverpool", "Liverpoool"),
            ("Europa League Anderlecht", "Anderlecht", "Anderlecht"),
            ("Procredit Superliga Rahoveci", "Rahoveci", "Rahoveci"),
            ("Kadınlar Cumhurbaşkanlığı Kupası Basketbol Karşılaşması Fenerbahçe Tarfin W", "Fenerbahce W",
             "Fenerbahçe Tarfin W"),
            ("UEFA ŞAMPİYONLAR LİGİ FUTBOL KARŞILAŞMASI ATLETICO MADRID", "Atl. Madrid", "ATLETICO MADRID"),
            ("TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 9.HAFTA  BOLUSPOR", "Boluspor", "BOLUSPOR"),
            ("Újpest FC mérkőzés", "Ujpest", "Újpest FC"),
            ("Атлетико (Мадрид). Прямая трансляция", "Atl. Madrid", "Атлетико (Мадрид)"),
            ("La Liga (T26/27): Real Betis", "Betis", "Real Betis"),
            ("Ligová fáze Wales", "Wales", "Wales")):
        проверка(f"«{alias[:60]}» → {team}: кусок, чистое «{чистое}»",
                 (canon.title_piece(alias, team, know=знания), canon.edge_piece(alias, team, знания)), (True, чистое))
        проверка(f"«{alias[:40]}»: без знаний разбора — как было до книги 207",
                 canon.title_piece(alias, team), bool(canon._piece_run(alias, team)[0]))
    for alias, team in (("Real Madrid", "Real Madrid"), ("Liga de Quito", "LDU Quito"),
                        ("Telekom Baskets Bonn", "Bonn"), ("Borussia Dortmund", "Dortmund"),
                        ("Hapoel IBI Tel Aviv", "Hapoel Tel Aviv"), ("Red Bull Salzburg", "Salzburg"),
                        ("SV Waldhof Mannheim", "Mannheim"), ("La Laguna Tenerife", "Tenerife"),
                        ("Paris Basketball", "Paris"), ("Sheffield Wednesday", "Sheffield Wed"),
                        ("Serie A", "Serie A"), ("Fenerbahçe Beko", "Fenerbahce")):
        проверка(f"«{alias}» → {team}: настоящее имя, не кусок", canon.title_piece(alias, team, know=знания), False)
    проверка("чистому написанию из одного имени можно верить («Europa League Anderlecht»)",
             canon.title_clean("Europa League Anderlecht", "Anderlecht", know=знания), ("Anderlecht", True))
    проверка("написанию длиннее имени команды — нельзя («…Fenerbahçe Tarfin W»)",
             canon.title_clean("Basketbol Karşılaşması Fenerbahçe Tarfin W", "Fenerbahce W", know=знания),
             ("Fenerbahçe Tarfin W", False))

    print("Сквозная: `apply` пишет в словарь имя, а не кусок")
    время = "2026-12-10T19:45"
    игры = [
        {"home": "Anderlecht", "away": "TSG Hoffenheim", "league": "Liga Europy UEFA", "sport": "F",
         "start_kyiv": время,
         "entries": [{"source": "ipko.tv", "raw_title": "Futboll: Europa League Anderlecht - Hoffenheim"},
                     {"source": "oneplay.cz", "raw_title": "RSC Anderlecht - TSG 1899 Hoffenheim"}]},
        {"home": "Kadınlar Cumhurbaşkanlığı Kupası Basketbol Karşılaşması Fenerbahçe Tarfin W",
         "away": "Galatasaray W", "league": "", "sport": "B", "start_kyiv": время,
         "entries": [{"source": "ipko.tv", "raw_title":
                      "Kadınlar Cumhurbaşkanlığı Kupası Basketbol Karşılaşması Fenerbahçe Tarfin-Galatasaray Çağdaş Faktoring"}]},
    ]
    матчи = [
        {"home": "Anderlecht", "away": "Hoffenheim", "league": "EUROPE: Europa League", "sport": "F",
         "start_kyiv": время, "fs_id": "test207a"},
        {"home": "Fenerbahce W", "away": "Galatasaray W", "league": "TURKEY: Cup Women", "sport": "B",
         "start_kyiv": время, "fs_id": "test207b"},
    ]
    aligned = canon.align(игры, матчи, {})
    проверка("обе пары сведены уверенно", len(aligned["sure"]), 2)
    canon.apply(conn, aligned)
    записано = {r["alias"] for r in conn.execute("SELECT alias FROM team_aliases")}
    куски = sorted(a for a in записано if "League" in a or "Karşılaşması" in a or "Kupası" in a)
    проверка("кусков заголовка в словаре нет", куски, [])
    проверка("полные имена второго сайта в словаре есть", {"RSC Anderlecht", "TSG 1899 Hoffenheim"} <= записано, True)
    проверка("имя игры TRT записано чистым", "Fenerbahçe Tarfin W" in записано, True)
    conn.close()

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
