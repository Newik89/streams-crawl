# -*- coding: utf-8 -*-
"""Книга 204: любители клуба «(Am.)» / «(Ερασ.)» — его вторая команда.

Очередь 07.12.2026 («пределы книги 198: третий состав цифрой «3», любители
«(Am.)» / «(Ερασ.)»»). Замер 07.12 по 36 сборам (25.11–07.12) и по словарю
сервера (138905 написаний):

  * у сайтов пометки любителей нет ни разу; в эталоне она есть: венгерское
    зеркало пишет «(Am.)», греческое «(Ερασ.)», английское имя — то с «(Am)»
    («Wolfsberger AC (Am)»), то без пометки вовсе: «Austria Vienna» в AUSTRIA:
    2. Liga — любители (по-русски «Аустрия II»), «Austria Vienna» в Bundesliga
    — основа. В словаре 110 таких написаний у 41 команды, все — любители;
  * старый код пометку не читал (категория пустая), а русское «Аустрия II» с
    сайта с записью эталона «Austria Vienna — Wacker Innsbruck» не сводил:
    метка только у сайта, стена;
  * третий состав цифрой «3»: одна команда на весь словарь («Rodina Moscow
    3»), в эталоне и у сайтов за 36 сборов её нет, цифра «3» в конце имени у
    сайтов — день турнира. Правила нет, предел остаётся (ловушка ниже).

Правила Л1–Л3 — у `names._AMATEUR_RE`, Д4 — `canon._reserve_same`. Имена ниже
— живые: из эталона 36 сборов и из словаря сервера. Проверяется:

  * Л1 на живых именах, со страной после пометки, с полом и возрастом;
  * ловушки: страна в скобках, штат в скобках, слово «Amateure», цифра «3»;
  * сверка (`canon.align`): сайт с пометкой любителей и с «II» сводится с
    записью любителей (Д4) и не сводится с основой; основа без пометки с
    записью «(Am)» — только в том же турнире (Д1);
  * словарь: написание любителей за командой без пометки заново не учится,
    «Moldova (Am.)» за сборной Молдавии словарь не читает (С13).

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_lyubiteli_vtoraya_komanda.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

TMP = Path(tempfile.mkdtemp(prefix="lyubiteli-test-"))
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
    "Л1: венгерское «(Am.)» — зеркало эталона и словарь сервера": {
        "Austria Wien (Am.)": "B", "First Wien (Am.)": "B", "FAC Wien (Am.)": "B",
        "Hartberg (Am.)": "B", "St. Pölten (Am.)": "B", "LASK (Am.)": "B",
        "Wolfsberger AC (Am.)": "B", "Austria Lustenau (Am.)": "B",
        "Málta (Am.)": "B", "Dolnoslaski (Am.)": "B", "Istanbul B. (Am.)": "B"},
    "Л1: греческое «(Ερασ.)»": {
        "Αούστρια Βιέννης (Ερασ.)": "B", "Φερστ Βιέννης (Ερασ.)": "B",
        "Τιμ Βιέννης (Ερασ.)": "B", "ΛΑΣΚ Λιντζ (Ερασ.)": "B",
        "Μάλτα (Ερασ.)": "B", "Carpathians (Ερασ.)": "B"},
    "Л1: «(Am)» без точки — английское имя и остальные зеркала": {
        "Wolfsberger AC (Am)": "B", "Austria Vienna (Am)": "B", "Austria (Am)": "B",
        "Wolfsberger (Am)": "B", "Волфсбергер (Am)": "B", "Вольфсберг (Am)": "B",
        "Аустрия Виена (Am)": "B"},
    "Л1: после пометки греческое зеркало ставит страну": {
        "Βόλφσμπεργκερ (Ερασ.) (Αυτ)": "B", "Αούστρια Βιέννης (Ερασ.) (Αυτ)": "B"},
    "Л1 + В1: пол и возраст после пометки": {
        "Hartberg (Am.) U19": "U19 B", "Austria Wien (Am.) W": "W B"},
}
ЛОВУШКИ = {
    "страна и штат в скобках — не пометка": {
        "Αούστρια Βιέννης (Αυτ)": "", "Аустрия (Авт)": "", "Miami (OH)": "",
        "Illinois (Chi.)": "", "Xavier (LA) W": "W"},
    "Л2: слово «Amateure» без скобок — не пометка": {
        "Wolfsberger AC Amateure": "", "Amstetten": "", "Am. Samoa": ""},
    "предел: цифра «3» третьим составом не считается": {
        "Rodina Moscow 3": "", "Родина 3": "",
        "ATP - Next Gen Večernja sesija, dan 3": "",
        "2026 Next Gen ATP Finals: Round Robin, Day 3": ""},
    "основа, второй и третий составы — как были": {
        "Austria Wien": "", "Austria Vienna": "", "Аустрия II": "B",
        "SK Rapid II": "B", "Sturm Graz II": "B", "Real Madrid C": "C",
        "Willem II": ""},
}


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    names.set_overrides({})

    print("Правило Л1 на живых именах")
    for правило, имена in ПРАВИЛА.items():
        проверка(f"{правило} ({len(имена)})", категории(имена), [])

    print("Ловушки: что пометкой любителей НЕ является")
    for правило, имена in ЛОВУШКИ.items():
        проверка(f"{правило} ({len(имена)})", категории(имена), [])

    print("Имя без пометки")
    проверка("пометка снимается, страна в скобках остаётся",
             (names.without_squad("Austria Wien (Am.)"),
              names.without_squad("Wolfsberger AC (Am)"),
              names.without_squad("Βόλφσμπεργκερ (Ερασ.) (Αυτ)"),
              names.without_squad("Hartberg (Am.) U19")),
             ("Austria Wien", "Wolfsberger AC", "Βόλφσμπεργκερ (Αυτ)", "Hartberg"))
    проверка("любители, «II» и основа: любители — та же категория, что «II»",
             (names.category("Austria Wien (Am.)") == names.category("Austria Wien II"),
              names.category("Austria Wien (Am.)") == names.category("Austria Wien")),
             (True, False))
    проверка("пара: любители против основы другого клуба",
             names.pair_category("Austria Wien (Am.)", "Innsbruck"), "B")

    print("Сверка с эталоном: запись любителей, английское имя без пометки")
    когда = "2026-12-12T16:30"
    любители = эталон("Austria Vienna", "Wacker Innsbruck", "AUSTRIA: 2. Liga", когда, "am",
                      el=["Αούστρια Βιέννης (Ερασ.)", "Βάκερ Ίνσμπρουκ"],
                      hu=["Austria Wien (Am.)", "Innsbruck"],
                      bg=["Аустрия Виена", "Вакер Инсбрук"],
                      ru=["Аустрия II", "Ваккер"], hr=["Austria", "Innsbruck"])
    проверка("Д4: русский сайт пишет «Аустрия II», как русское зеркало эталона",
             сведено(игра("Аустрия II", "Ваккер", "", когда), любители), ["am"])
    проверка("Д4: венгерский сайт пишет «(Am.)»",
             сведено(игра("Austria Wien (Am.)", "Innsbruck", "", когда), любители), ["am"])
    проверка("Д4: греческий сайт пишет «(Ερασ.)»",
             сведено(игра("Αούστρια Βιέννης (Ερασ.)", "Βάκερ Ίνσμπρουκ", "", когда), любители),
             ["am"])
    проверка("Д4: сайт пишет «Austria Wien II»",
             сведено(игра("Austria Wien II", "Wacker Innsbruck", "", когда), любители), ["am"])
    проверка("Д4: стороны сайта перевёрнуты",
             сведено(игра("Wacker Innsbruck", "Austria Wien II", "", когда), любители), ["am"])
    проверка("сайт без пометки с этой записью сводится, как раньше",
             сведено(игра("Austria Wien", "Wacker Innsbruck", "", когда), любители), ["am"])
    проверка("третий состав с записью любителей не сводится: «III» — не «II»",
             сведено(игра("Austria Wien III", "Wacker Innsbruck", "", когда), любители), [])

    print("Сверка с эталоном: запись основы — стена стоит")
    основа = эталон("LASK", "Austria Vienna", "AUSTRIA: Bundesliga", когда, "main",
                    el=["ΛΑΣΚ Λιντζ", "Αούστρια Βιέννης"], hu=["LASK", "Austria Wien"],
                    bg=["ЛАСК", "Аустрия Виена"], ru=["ЛАСК", "Аустрия"])
    проверка("«LASK — Austria Wien (Am.)» с матчем основы не сводится",
             сведено(игра("LASK", "Austria Wien (Am.)", "", когда), основа), [])
    проверка("«ЛАСК — Аустрия II» с матчем основы не сводится",
             сведено(игра("ЛАСК", "Аустрия II", "", когда), основа), [])
    проверка("основа с основой сводится, как раньше",
             сведено(игра("LASK", "Austria Wien", "", когда), основа), ["main"])
    проверка("Д4 по правилу `canon._reserve_same`",
             (canon._reserve_same({"home": "Аустрия II", "away": "Ваккер"}, любители),
              canon._reserve_same({"home": "Ваккер", "away": "Аустрия II"}, любители),
              canon._reserve_same({"home": "ЛАСК", "away": "Аустрия II"}, основа),
              canon._reserve_same({"home": "Austria Wien III", "away": "Innsbruck"},
                                  любители, "C")),
             (True, True, False, False))

    print("Сверка с эталоном: английское имя с «(Am)»")
    wac = эталон("Eggendorf", "Wolfsberger AC (Am)", "WORLD: Club Friendly", когда, "wac",
                 hu=["Eggendorf", "Wolfsberger AC (Am.)"],
                 el=["Έγκεντορφ", "Βόλφσμπεργκερ (Ερασ.) (Αυτ)"],
                 de=["Eggendorf", "Wolfsberger AC (Am)"], hr=["Eggendorf", "Wolfsberger (Am)"])
    проверка("сайт пишет «Wolfsberger AC II» — это та же вторая команда",
             сведено(игра("Eggendorf", "Wolfsberger AC II", "", когда), wac), ["wac"])
    проверка("сайт пишет «Wolfsberger AC (Am)»",
             сведено(игра("Eggendorf", "Wolfsberger AC (Am)", "", когда), wac), ["wac"])
    проверка("Д3: основа «Wolfsberger AC» без турнира с матчем любителей не сводится",
             сведено(игра("Eggendorf", "Wolfsberger AC", "", когда), wac), [])
    проверка("Д1: турнир сайта тот же — сайт пометку просто не написал",
             сведено(игра("Eggendorf", "Wolfsberger AC", "Testspiel", когда), wac,
                     {"Testspiel": "WORLD: Club Friendly"}), ["wac"])
    вена = эталон("First Vienna", "TWL Elektra", "AUSTRIA: Wien", когда, "fv",
                  el=["Φερστ Βιέννης (Ερασ.)", "ΤΒΛ Ελέκτρα"], hu=["First Wien (Am.)", "TWL Elektra"],
                  ru=["Ферст Вена II", "ТВЛ Электра"])
    проверка("чужая пара со вторым составом в тот же час с любителями не сводится",
             сведено(игра("FC FELGUEIRAS", "FC PORTO B", "Liga Portugal 2", когда), вена), [])

    print("Словарь: написание любителей")
    проверка("за командой без пометки написание любителей заново не учится",
             (canon._learnable("Austria Wien (Am.)", "Austria Vienna"),
              canon._learnable("Αούστρια Βιέννης (Ερασ.)", "Austria Vienna"),
              canon._learnable("Austria Wien", "Austria Vienna")),
             (False, False, True))
    проверка("за командой с «(Am)» — учится",
             (canon._learnable("Wolfsberger AC (Am.)", "Wolfsberger AC (Am)"),
              canon._learnable("Βόλφσμπεργκερ (Ερασ.) (Αυτ)", "Wolfsberger AC (Am)"),
              canon._learnable("Wolfsberger AC II", "Wolfsberger AC (Am)"),
              canon._learnable("Wolfsberger AC", "Wolfsberger AC (Am)")),
             (True, True, True, False))
    conn = db.connect()
    db.init_db(conn)
    dictionary.remember_team(conn, "Moldova (Am.)", "Moldova", lang="hu")
    dictionary.remember_team(conn, "Молдова", "Moldova", lang="ru")
    dictionary.remember_team(conn, "Wolfsberger AC (Am.)", "Wolfsberger AC (Am)", lang="hu")
    словарь = dictionary.team_overrides(conn)
    проверка("С13: «Moldova (Am.)» за сборной Молдавии словарь не читает",
             (словарь.get("Moldova (Am.)"), словарь.get("Молдова"),
              словарь.get("Wolfsberger AC (Am.)")),
             (None, "Moldova", "Wolfsberger AC (Am)"))
    conn.close()

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
