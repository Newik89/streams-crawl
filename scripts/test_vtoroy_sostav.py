# -*- coding: utf-8 -*-
"""Книга 195: второй состав читается на языке сайта.

Слово владельца 06.12.2026 («да» на разбор 05.12), жалобы #12482 и #12579:
ert.gr пишет «Αστέρας Τρίπολης Β’», эталон — «Asteras Tripolis B»;
livesoccertv.com пишет «Ajax II», эталон — «Jong Ajax». Пары сходились на
100, мешала только категория: `names.category` знала второй состав лишь
латиницей в конце имени.

Правила В1–В9 — у `names._RESERVE_RE`. Имена ниже — живые: из эталона на 19
языках и со страниц сайтов двух сборов (замер 06.12, `архив/окно-58/
vtoroy-sostav.md` кухни). Проверяется:

  * каждое правило В1–В9 на живых именах;
  * ловушки: имена, которые вторым составом НЕ являются;
  * пара целиком: метка хозяев не теряется, пол и возраст не страдают;
  * буквы: «Ajax II» и «Jong Ajax» — одна команда, «Willem II» — не «Willem»
    второго состава;
  * сверка: игры жалоб сводятся с матчами эталона;
  * доводка Д1–Д3 (`canon._reserve_same`): четыре пары, которые сравнение
    старого и нового кода на четырёх сборах показало потерянными, и их
    ловушки.

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_vtoroy_sostav.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="vtoroy-sostav-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, names  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def категории(имена: dict[str, str]) -> list[tuple[str, str, str]]:
    """Имена, у которых категория не та: (имя, вышло, ждём)."""
    return [(n, names.category(n), w) for n, w in имена.items()
            if names.category(n) != w]


#: правило → живые имена и их категория
ПРАВИЛА = {
    "В1: пометка пола или возраста после метки состава": {
        "Lulea 2 W": "W B", "Tenerife B W": "W B", "Порту (Б) U19": "U19 B",
        "Club Brugge II W": "W B", "Werder W II": "W B"},
    "В2: метка отдельным словом в конце — латиница": {
        "Leuven B": "B", "Lorient II": "B", "Fenerbahce 2": "B",
        "VITÓRIA SC B": "B", "SPORTING CP B": "B", "Real Sociedad B": "B",
        "RC Celta B": "B", "TSG Hoffenheim II": "B", "VfB Stuttgart II": "B",
        "Hannover 96 II": "B", "Schalke 04 II": "B", "1. FSV Mainz 05 II": "B",
        "Young Lions II": "B", "Ajax II": "B", "PSV II": "B",
        # книга 198: «III» — третий состав, своя метка «C»
        "Werder Bremen III": "C", "Sroda III W": "W C"},
    "В2: греческая «Β», «ІІ» кириллицей": {
        "Μπενφίκα Β": "B", "Ρεάλ Σοσιεδάδ Β": "B", "Θέλτα Βίγκο Β": "B",
        "Σπόρτινγκ Β": "B", "Лор'ян ІІ": "B",
        "Αννόβερο 96 II": "B"},
    "В3: греческая «Β» с апострофом (ert.gr)": {
        "Αστέρας Τρίπολης Β’": "B", "Αστέρας Τρίπολης Β'": "B",
        "Αστέρας Τρίπολης Β´": "B"},
    "В4: метка в скобках (русский эталон)": {
        "Бенфика (Б)": "B", "Порту (Б)": "B", "Бенфика (Б) U19": "U19 B"},
    "В6: точка перед меткой": {
        "Asteras T. B": "B", "Спортінг Х. B": "B", "Tanjong P. II": "B",
        "Fortuna Kolín n. R. II": "B"},
    "В7: слово второго состава в начале": {
        "Jong Ajax": "B", "Jong Almere City": "B", "Jong PSV": "B",
        "Йонг Аякс": "B", "Γιόνγκ Άγιαξ": "B", "Γιονγκ Ουτρέχτης": "B",
        "Γιόνγκ PSV Αϊντχόβεν": "B"},
    "В8: номер состава в середине (польская запись)": {
        "Korona II Kielce": "B", "Legia II Warszawa": "B"},
    "В9: римская цифра — часть имени клуба": {
        "Willem II": "", "Willem II Tilburg": "", "Вилем II": "",
        "Виллем II": "", "Віллем ІІ": "", "ווילם II": "", "Willem II U21": "U21",
        "Вилем II U21": "U21"},
}

#: ловушки: вторым составом НЕ являются
ЛОВУШКИ = {
    "В5: точка после буквы — инициал или сокращение": {
        "Malla B.": "", "Munk Mesa B.": "", "Burel C.": "",
        "Kunitsyn A./Seleznev B.": "", "Steaua Roșie B.": "", "Dinamo B.": "",
        "Μάντσεστερ Γ.": ""},
    "В2: русская «Б» без скобок — сокращение города (Айнтрахт Брауншвейг)": {
        "Айнтрахт Б": "", "Айнтрахт Б U19": "U19", "Айнтрахт Б U23": "U23"},
    "число в имени клуба — не метка": {
        "Schalke 04": "", "1. FSV Mainz 05": "", "Hannover 96": "",
        "TSV 1860 München": "", "Munich 1860 U19": "U19",
        "Berliner AK 07 U19": "U19", "Sarpsborg 08": "", "Fleury 91": "",
        "Basket 25 Bydgoszcz": "", "Raptors 905": "", "Proleter 023": ""},
    "похожие слова и буквы": {
        "Police XI": "", "BDF XI": "", "Young Boys": "", "Young Africans": "",
        "Boca Juniors": "", "Хавант энд В": "", "Брага Б-Карло": "",
        "Βέρντερ Βρέμης": "", "Jong": "", "Jongeren": ""},
    "пол и возраст прежние": {
        "Arsenal W": "W", "Φέρο Γ": "W", "Австралия (Ж)": "W",
        "Spain U21": "U21", "Benfica Sub-23": "U23"},
}


def эталон(home, away, league, start, fs, **местные):
    return {"home": home, "away": away, "league": league, "sport": "F",
            "start_kyiv": start, "fs_id": fs, "names": местные}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    names.set_overrides({})

    print("Правила В1–В9 на живых именах")
    for правило, имена in ПРАВИЛА.items():
        проверка(f"{правило} ({len(имена)})", категории(имена), [])

    print("Ловушки")
    for ловушка, имена in ЛОВУШКИ.items():
        проверка(f"{ловушка} ({len(имена)})", категории(имена), [])

    print("Пара целиком")
    проверка("метка хозяев не теряется (movistarplus.es)",
             (names.pair_category("Real Sociedad B", "CD Leganés"),
              names.pair_category("RC Celta B", "RCD Mallorca")), ("B", "B"))
    проверка("метка гостей — как раньше (canal11.pt, sporttv.pt)",
             (names.pair_category("LEÇA FC", "VITÓRIA SC B"),
              names.pair_category("SCU TORREENSE", "SPORTING CP B")), ("B", "B"))
    проверка("«Ajax II» сайта и «Jong Ajax» эталона — одна категория",
             names.pair_category("Den Bosch", "Ajax II"),
             names.pair_category("Den Bosch", "Jong Ajax"))
    проверка("ert.gr «Β’» и эталонное «B» — одна категория",
             names.pair_category("Ελλάς Σύρου", "Αστέρας Τρίπολης Β’"),
             names.pair_category("Ellas Syrou", "Asteras Tripolis B"))
    проверка("женская пара — без второго состава",
             names.pair_category("Arsenal W", "Chelsea W"), "W")
    проверка("пара с Willem II — обычная",
             names.pair_category("Willem II", "Den Bosch"), "")

    print("Буквы: имя без метки состава")
    проверка("«Ajax II» и «Jong Ajax» — одна команда",
             (names.similarity("Ajax II", "Jong Ajax"),
              names.same_team("Ajax II", "Jong Ajax")), (100, True))
    проверка("«Β’» и «Β» — одна команда",
             names.same_team("Αστέρας Τρίπολης Β’", "Αστέρας Τρίπολης Β"), True)
    проверка("второй состав и основа — разные команды",
             (names.same_team("Бенфика (Б)", "Бенфика"),
              names.same_team("Jong Ajax", "Ajax"),
              names.same_team("Μπενφίκα Β", "Μπενφίκα")), (False, False, False))
    проверка("«Willem II» и «Willem II Tilburg» — одна команда",
             names.same_team("Willem II", "Willem II Tilburg"), True)

    print("Сверка: игры жалоб сводятся с эталоном")
    asteras = эталон("Ellas Syrou", "Asteras Tripolis B", "GREECE: Super League 2",
                     "2026-12-05T13:00", "buwsPWN0",
                     el=["Ελλάς Σύρου", "Αστέρας Τρίπολης Β"])
    g = {"home": "Ελλάς Σύρου", "away": "Αστέρας Τρίπολης Β’", "sport": "F",
         "league": "", "start_kyiv": "2026-12-05T13:00"}
    a = canon.align([g], [asteras])
    проверка("#12482: ert.gr «Ελλάς Σύρου – Αστέρας Τρίπολης Β’»",
             [r.get("fs_id") for x, r, _ in a["sure"] if x is g], ["buwsPWN0"])
    ajax = эталон("Den Bosch", "Jong Ajax", "NETHERLANDS: Eerste Divisie",
                  "2026-12-06T17:45", "4tCK5tyR", el=["Ντεν Μπος", "Γιόνγκ Άγιαξ"])
    g = {"home": "Den Bosch", "away": "Ajax II", "sport": "F", "league": "",
         "start_kyiv": "2026-12-06T17:45"}
    a = canon.align([g], [ajax])
    проверка("#12579: livesoccertv.com «Den Bosch vs Ajax II»",
             [r.get("fs_id") for x, r, _ in a["sure"] if x is g], ["4tCK5tyR"])
    основа = эталон("Den Bosch", "Ajax", "NETHERLANDS: KNVB Beker",
                    "2026-12-06T17:45", "osnova")
    g = {"home": "Den Bosch", "away": "Ajax II", "sport": "F", "league": "",
         "start_kyiv": "2026-12-06T17:45"}
    a = canon.align([g], [основа])
    проверка("с матчем ОСНОВЫ того же клуба дубль не сводится",
             [r.get("fs_id") for x, r, _ in a["sure"] if x is g], [])
    willem = эталон("Willem II", "Den Bosch", "NETHERLANDS: Eerste Divisie",
                    "2026-12-06T17:45", "willem")
    g = {"home": "Willem II", "away": "Den Bosch", "sport": "F", "league": "",
         "start_kyiv": "2026-12-06T17:45"}
    a = canon.align([g], [willem])
    проверка("Willem II — Den Bosch сводится как раньше",
             [r.get("fs_id") for x, r, _ in a["sure"] if x is g], ["willem"])

    print("Доводка Д1–Д3: метку второго состава сайт и эталон пишут по-разному")
    def сведено(game, ref, лиги=None):
        a = canon.align([game], [ref], лиги or {})
        return [r.get("fs_id") for x, r, _ in a["sure"] if x is game]

    qsl2 = {"Jetour League": "QATAR: QSL 2"}
    rayyan = эталон("Al Rayyan 2", "Al Bidda", "QATAR: QSL 2", "2026-11-30T16:15", "rayyan2")
    def alkass():
        return {"home": "/Al rayan", "away": "Al bidaa", "sport": "F",
                "league": "Jetour League", "start_kyiv": "2026-11-30T15:45"}
    проверка("Д1: alkass.net «/Al rayan — Al bidaa», турнир тот же — сайт метку не написал",
             сведено(alkass(), rayyan, qsl2), ["rayyan2"])
    проверка("Д1: тот же заголовок, турнир словарю не известен — стена стоит",
             сведено(alkass(), rayyan), [])
    barca = эталон("Barcelona B", "Terrassa", "SPAIN: Segunda RFEF - Group 2",
                   "2026-11-28T18:30", "barcaB")
    def movistar(лига):
        return {"home": "Barcelona Atlètic", "away": "Terrassa", "sport": "F",
                "league": лига, "start_kyiv": "2026-11-28T18:25"}
    проверка("Д1: movistarplus.es «Barcelona Atlètic — Terrassa» — дубль под своим именем",
             сведено(movistar("Segunda Federación"), barca,
                     {"Segunda Federación": "SPAIN: Segunda RFEF - Group 2"}), ["barcaB"])
    проверка("Д1: словарь привязал ярлык к другой группе той же лиги — турнир тот же",
             сведено(movistar("Segunda Federación"), barca,
                     {"Segunda Federación": "SPAIN: Segunda RFEF - Group 1"}), ["barcaB"])
    проверка("Д1: турнир сайта другой (кубок) — основа с дублем не сводится",
             сведено({"home": "Barcelona", "away": "Terrassa", "sport": "F",
                      "league": "Copa del Rey", "start_kyiv": "2026-11-28T18:25"}, barca,
                     {"Copa del Rey": "SPAIN: Copa del Rey"}), [])
    werder = эталон("Werder Bremen", "B. Monchengladbach", "GERMANY: Bundesliga",
                    "2026-11-27T21:30", "werder")
    def arena(home):
        return {"home": home, "away": "B. Monchengladbach", "sport": "F",
                "league": "Njemačka liga", "start_kyiv": "2026-11-27T21:30"}
    проверка("Д2: tvarenasport.ba «Werder B» — буква «B» это Bremen",
             сведено(arena("Werder B"), werder), ["werder"])
    проверка("Д2: «Werder II» и «Werder (B)» — сокращением не бывают",
             (сведено(arena("Werder II"), werder), сведено(arena("Werder (B)"), werder)),
             ([], []))
    проверка("Д2: буква и слово — по правилу `names.reserve_initial`",
             [names.reserve_initial(a, b) for a, b in (
                 ("Werder B", "Werder Bremen"), ("Βέρντερ Β", "Βέρντερ Βρέμης"),
                 ("WERDER B U19", "Werder Bremen U19"),
                 ("Benfica B", "Benfica"), ("Benfica B", "Benfica Lisbon"),
                 ("Werder B", "Werder B"), ("Werder II", "Werder Bremen"),
                 ("Werder (B)", "Werder Bremen"), ("Werder", "Werder Bremen"))],
             [True, True, True, False, False, False, False, False, False])
    проверка("Д2: стороны перевёрнуты — метка сверяется с другой стороной эталона",
             canon._reserve_same({"home": "B. Monchengladbach", "away": "Werder B"}, werder),
             True)
    проверка("Д3: «Benfica B — Porto» и матч основы «Benfica — Porto» — разные игры",
             сведено({"home": "Benfica B", "away": "Porto", "sport": "F", "league": "",
                      "start_kyiv": "2026-12-06T17:45"},
                     эталон("Benfica", "Porto", "PORTUGAL: Liga Portugal",
                            "2026-12-06T17:45", "benfica")), [])

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    raise SystemExit(main())
