# -*- coding: utf-8 -*-
"""Книга 198: третий состав — своя метка, не основа и не второй состав.

Очередь 06.12.2026 («третий состав буквой «C» и греческой «Γ»»). Замер 06.12:
в эталоне каждого из 12 сборов стоят десять испанских третьих составов («Real
Madrid C», «Sevilla FC C») и два с «III» (Ludogorets, Werder Bremen). «Real
Madrid C» читался как основа (категория пустая, похожесть с «Real Madrid»
100), «Werder Bremen III» — как второй состав. В словаре сервера греческое
«Ρεάλ Μαδρίτης Γ» лежало за Real Madrid C, а у Real Madrid W греческого
написания не было вовсе (так у пяти клубов): зеркало эталона пишет одной
буквой и женскую команду, и третий состав.

Правила Т1–Т5 — у `names._THIRD_RE`, С14 — `dictionary.women_for_third`.
Имена ниже — живые: из эталона 12 сборов и из словаря сервера. Проверяется:

  * Т1 на живых именах и ловушки (Т2, Т3, В5, В9);
  * Т4: пара с двумя метками, турнир метку состава не даёт;
  * сверка: основа и второй состав с третьим не сводятся, третий с третьим —
    сводится; Д1 и Д2 для буквы «C»;
  * С14: запись «Γ» за третьим составом словарь не читает, раздел «третий»
    чистки переносит её к женской команде и ничего не удаляет.

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_tretiy_sostav.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

TMP = Path(tempfile.mkdtemp(prefix="tretiy-sostav-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, dictionary, names, reference  # noqa: E402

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


def эталон(home, away, league, start, fs, **местные):
    return {"home": home, "away": away, "league": league, "sport": "F",
            "start_kyiv": start, "fs_id": fs, "names": местные}


def игра(home, away, league, start):
    return {"home": home, "away": away, "sport": "F", "league": league,
            "start_kyiv": start}


def сведено(game, ref, лиги=None):
    a = canon.align([game], [ref], лиги or {})
    return [r.get("fs_id") for x, r, _ in a["sure"] if x is game]


#: правило → живые имена и их категория
ПРАВИЛА = {
    "Т1: латинская «C» отдельным словом в конце — эталон 12 сборов": {
        "Real Madrid C": "C", "Atl. Madrid C": "C", "Sevilla FC C": "C",
        "Betis C": "C", "Tenerife C": "C", "Real Sociedad C": "C",
        "Eibar C": "C", "Las Palmas C": "C", "Alaves C": "C",
        "Villarreal C": "C", "Ruggell C": "C"},
    "Т1: то же на языках словаря": {
        "Реал Мадрид C": "C", "Атл. Мадрид C": "C", "Atlético de Madrid C": "C",
        "FC Séville C": "C", "Deportivo Alavés C": "C", "Real Madryt C": "C",
        "Севілья C": "C", "Siviglia C": "C"},
    "Т1: «III» в конце, в скобках и в середине имени": {
        "Ludogorets III": "C", "Werder Bremen III": "C", "CSKA Sofia III": "C",
        "ΤΣΣΚΑ Σόφιας III": "C", "Вердер III": "C", "Betis (C)": "C",
        "Legia III Warszawa": "C"},
    "Т1 + В1: пол и возраст после метки": {
        "Sroda III W": "W C", "UJ Krakow III W": "W C",
        "Polonia Środa Wlkp. III W": "W C", "Real Madrid C U19": "U19 C"},
}
ЛОВУШКИ = {
    "В5: точка после буквы — инициал": {
        "Burel C.": "", "Alcaraz C.": "", "Wong C.": "", "Gauff C.": "",
        "McNally C.": ""},
    "Т2: кириллическая «С» и цифра «3» — не метка": {
        "Суиндън С": "", "Rodina Moscow 3": "", "España. Partido 3": ""},
    "Т3: греческая «Γ» — женская пометка, не третий состав": {
        "Ρεάλ Μαδρίτης Γ": "W", "Κόλο Κόλο Γ": "W", "Σεβίλλη Γ": "W"},
    "второй состав и основа — как были": {
        "Real Madrid B": "B", "Ρεάλ Μαδρίτης Β": "B", "Korona II Kielce": "B",
        "Werder Bremen II": "B", "Jong Ajax": "B", "Willem II": "",
        "Real Madrid": "", "Racing Club": "", "Atletico-MG": ""},
}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    names.set_overrides({})

    print("Правило Т1 на живых именах")
    for правило, имена in ПРАВИЛА.items():
        проверка(f"{правило} ({len(имена)})", категории(имена), [])

    print("Ловушки: что третьим составом НЕ является")
    for правило, имена in ЛОВУШКИ.items():
        проверка(f"{правило} ({len(имена)})", категории(имена), [])

    print("Т4: пара и турнир")
    проверка("пара третьих составов",
             names.pair_category("Real Madrid C", "Atl. Madrid C"), "C")
    проверка("у пары обе метки — «B C»",
             names.pair_category("Getafe B", "Betis C"), "B C")
    проверка("имя без метки состава",
             (names.without_squad("Sevilla FC C"), names.without_squad("Реал Мадрид C"),
              names.without_squad("Legia III Warszawa")),
             ("Sevilla FC", "Реал Мадрид", "Legia Warszawa"))
    проверка("турнир «Serie C», «Group C» метку состава паре не даёт",
             (canon._league_marks({"league": "ITALY: Serie C"}),
              canon._league_marks({"league": "Лига чемпионов. Group C"})), ([], []))
    проверка("турнир даёт пол и возраст, как раньше",
             (canon._league_marks({"league": "Euro U21 Women"}),), (["U21", "W"],))
    проверка("мост «лига + время»: буква турнира — не состав пары",
             (canon._bridge_category({"home": "Pisa", "away": "Lucchese"}, "ITALY: Serie C"),
              canon._bridge_category({"home": "Bari", "away": "Palermo"}, "ITALY: Serie B"),
              canon._bridge_category({"home": "Real Madrid C", "away": "Getafe B"},
                                     "SPAIN: Segunda RFEF - Group C")),
             ("", "", "B C"))
    проверка("мост: пол из турнира остаётся",
             canon._bridge_category({"home": "Arsenal", "away": "Chelsea"},
                                    "ENGLAND: WSL Women"), "W")
    проверка("запись эталона с третьим составом метки записи не даёт",
             (reference._entry_marks({"home": "Real Madrid C", "away": "Betis C"}),
              reference._entry_marks({"home": "Arsenal W", "away": "Chelsea W"})),
             ("", "W"))

    print("Буквы: состав — в категории, не в имени")
    проверка("«Реал Мадрид C» и «Real Madrid C» по категории равны",
             names.category("Реал Мадрид C") == names.category("Real Madrid C"), True)
    проверка("третий состав, второй и основа — три разные категории",
             len({names.category("Real Madrid C"), names.category("Real Madrid B"),
                  names.category("Real Madrid")}), 3)

    print("Сверка с эталоном")
    когда = "2026-12-06T13:00"
    третий = эталон("Real Madrid C", "Atl. Madrid C", "SPAIN: Segunda RFEF - Group 5",
                    когда, "rm-c")
    проверка("основа «Real Madrid — Atl. Madrid» с матчем третьих составов не сводится",
             сведено(игра("Real Madrid", "Atl. Madrid", "LaLiga", когда), третий), [])
    проверка("второй состав «Real Madrid B — Atl. Madrid B» с третьим не сводится",
             сведено(игра("Real Madrid B", "Atl. Madrid B", "", когда), третий), [])
    проверка("третий состав с третьим сводится",
             сведено(игра("Real Madrid C", "Atletico Madrid C", "", когда), третий), ["rm-c"])
    проверка("«III» у сайта и у эталона — одна игра",
             сведено(игра("Werder Bremen III", "Vatan Sport", "", когда),
                     эталон("Werder Bremen III", "Vatan Sport", "GERMANY: Oberliga Bremen",
                            когда, "wb3")), ["wb3"])
    проверка("«Werder Bremen II» с матчем «Werder Bremen III» не сводится",
             сведено(игра("Werder Bremen II", "Vatan Sport", "", когда),
                     эталон("Werder Bremen III", "Vatan Sport", "GERMANY: Oberliga Bremen",
                            когда, "wb3")), [])
    основа = эталон("Real Madrid", "Atl. Madrid", "SPAIN: LaLiga", когда, "rm")
    проверка("основа с основой сводится, как раньше",
             сведено(игра("Real Madrid", "Atletico Madrid", "LaLiga", когда), основа), ["rm"])

    print("Доводка Д1–Д3 для буквы «C»")
    rfef = {"Segunda Federación": "SPAIN: Segunda RFEF - Group 5"}
    проверка("Д1: турнир сайта тот же, что у третьих составов, — сайт метку не написал",
             сведено(игра("Real Madrid", "Atl. Madrid", "Segunda Federación", когда),
                     третий, rfef), ["rm-c"])
    derby = эталон("Derby", "Hull", "ENGLAND: Championship", когда, "derby",
                   de=["Derby County", "Hull City"])
    проверка("Д2: «Derby C — Hull C» — буква это County и City",
             (canon._reserve_same({"home": "Derby C", "away": "Hull C"}, derby, "C"),
              сведено(игра("Derby C", "Hull C", "", когда), derby)), (True, ["derby"]))
    проверка("Д2: по правилу `names.reserve_initial`",
             (names.reserve_initial("Derby C", "Derby County"),
              names.reserve_initial("Manchester C W", "Manchester City W"),
              names.reserve_initial("Gauff C", "Gauff C."),
              names.reserve_initial("Real Madrid C", "Real Madrid"),
              names.reserve_initial("Betis (C)", "Betis Club"),
              names.reserve_initial("Werder III", "Werder Illertissen")),
             (True, True, True, False, False, False))
    проверка("Д2: «Manchester C W — Arsenal W» — женская Manchester City",
             сведено(игра("Manchester C W", "Arsenal W", "", когда),
                     эталон("Manchester City W", "Arsenal W", "ENGLAND: WSL", когда, "mcw")),
             ["mcw"])
    проверка("Д3: метка «C» только у сайта, сокращением не объясняется — разные игры",
             canon._reserve_same({"home": "Real Madrid C", "away": "Atl. Madrid C"}, основа, "C"),
             False)
    проверка("Д2 для «B» — как было",
             canon._reserve_same(
                 {"home": "Werder B", "away": "B. Monchengladbach"},
                 эталон("Werder Bremen", "B. Monchengladbach", "GERMANY: Bundesliga",
                        когда, "werder")), True)

    print("С14: греческая «Γ» за командой третьего состава")
    проверка("признак `women_for_third`",
             (dictionary.women_for_third("Ρεάλ Μαδρίτης Γ", "Real Madrid C"),
              dictionary.women_for_third("Ρεάλ Μαδρίτης Γ", "Real Madrid W"),
              dictionary.women_for_third("Реал Мадрид C", "Real Madrid C"),
              dictionary.women_for_third("Sroda III W", "Sroda III W"),
              dictionary.women_for_third("Ρεάλ Μαδρίτης Β", "Real Madrid B")),
             (True, False, False, False, False))
    conn = db.connect()
    db.init_db(conn)
    dictionary.remember_team(conn, "Ρεάλ Μαδρίτης Γ", "Real Madrid C", lang="el")
    dictionary.remember_team(conn, "Реал Мадрид C", "Real Madrid C", lang="ru")
    dictionary.remember_team(conn, "Μπέτις Γ", "Betis C", lang="el")
    dictionary.remember_team(conn, "Реал Мадрид (Ж)", "Real Madrid W", lang="ru")
    словарь = dictionary.team_overrides(conn)
    проверка("запись «Γ» за третьим составом словарь не читает, остальные читает",
             (словарь.get("Ρεάλ Μαδρίτης Γ"), словарь.get("Μπέτις Γ"),
              словарь.get("Реал Мадрид C"), словарь.get("Реал Мадрид (Ж)")),
             (None, None, "Real Madrid C", "Real Madrid W"))
    import dict_clean
    всего = conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0]
    строки: list[str] = []
    итог = dict_clean.third(conn, False, строки.append)
    проверка("чистка «третий» без --apply только показывает",
             (итог, dictionary.team_overrides(conn).get("Ρεάλ Μαδρίτης Γ")),
             ("переехало 1, без женской команды 1", None))
    dict_clean.third(conn, True, строки.append)
    conn.commit()
    словарь = dictionary.team_overrides(conn)
    проверка("с --apply запись переехала к женской команде",
             словарь.get("Ρεάλ Μαδρίτης Γ"), "Real Madrid W")
    проверка("запись клуба без женской команды осталась и не читается",
             (словарь.get("Μπέτις Γ"),
              conn.execute("SELECT count(*) FROM team_aliases WHERE alias = 'Μπέτις Γ'").fetchone()[0]),
             (None, 1))
    проверка("ничего не удалено",
             conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0], всего)
    проверка("повторный прогон ничего не переносит",
             dict_clean.third(conn, True, строки.append), "переехало 0, без женской команды 1")
    conn.close()

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
