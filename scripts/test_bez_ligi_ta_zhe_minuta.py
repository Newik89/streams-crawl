"""Книга 223: лиги у строки сайта нет вовсе — одна сторона дословно, начало
минута в минуту.

Жалоба владельца 21.12.2026 (#14366 и #14367: «одна и та же игра … нужно
запомнить, что это одна и та же команда»): cosmotetv.gr подписал матч
«Μπάσκετ: Μπελεντίγιεσι - Αναντολού Εφές (Ζ)» — лиги нет, только слово вида
спорта. «Μπελεντίγιεσι» («Belediyesi», вторая половина имени клуба Çayırova
Belediyesi) буквами не читается (10), а правило книги 192 молчало: без лиги
неоткуда взять страну (М2). Строка стояла второй игрой рядом с настоящей
«Cayirova — Anadolu Efes» (TURKEY: Super Lig, та же минута).

Правило М11 в `canon._firm_side_minute`. Проверяется:

  * жалоба сводится (`HOW_NO_LEAGUE`), живые пары замера 21.12 на 40 сборах —
    тоже;
  * каждое условие М11 по отдельности возвращает игру в «мимо»: начало не
    минута в минуту; твёрдая сторона похожа, но не дословно; подпись лиги
    есть, но словарю не знакома;
  * ложная пара замера (болгарская передача «УЕФА Лига Европа / … - обзори»
    против клуба «CE Europa») не сводится;
  * прочие условия книги 192 (два кандидата, пол, второй состав) держат и
    здесь;
  * `apply`: слабая сторона учится ответом «ответила программа».

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_bez_ligi_ta_zhe_minuta.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="bez-ligi-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, dictionary, names  # noqa: E402

зелёных = красных = 0
БЕЗ_ЛИГИ = canon.HOW_NO_LEAGUE
ВРЕМЯ = "2026-12-26T19:30"


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def игра(home, away, league="", sport="B", start=ВРЕМЯ):
    return {"home": home, "away": away, "league": league, "sport": sport,
            "start_kyiv": start}


def эталон(home, away, league, sport="B", start=ВРЕМЯ, fs="", местные=None):
    return {"home": home, "away": away, "league": league, "sport": sport,
            "start_kyiv": start, "fs_id": fs or f"{home}-{away}",
            "names": местные or {}}


#: запись эталона из сбора #717 (21.12.2026) — как есть
CAYIROVA = эталон("Cayirova", "Anadolu Efes", "TURKEY: Super Lig", fs="8EAZHXcC",
                  местные={"el": ["Καϊρόβα", "Αναντολού Εφές"],
                           "tr": ["Çayırova", "Anadolu Efes"],
                           "ru": ["Cayirova", "Анадолу Эфес"],
                           "hr": ["Cayirova", "Anadolu Efes"]})
СОСЕД = эталон("Nancy", "Paris", "FRANCE: LNB")


def итог(g, refs, лиги=None):
    a = canon.align([g], refs, лиги or {})
    пара = next((ref.get("fs_id") for x, ref, _ in a["sure"] if x is g), None)
    return пара, g.get("канон_как")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    names.set_overrides({})

    print("Жалоба #14366 / #14367: Μπελεντίγιεσι — Αναντολού Εφές")
    проверка("буквами хозяева не читаются — решают не буквы",
             names.similarity("Μπελεντίγιεσι", "Καϊρόβα") < canon.SURE, True)
    проверка("строка без лиги сведена с матчем эталона, пометка программы",
             итог(игра("Μπελεντίγιεσι", "Αναντολού Εφές"), [CAYIROVA, СОСЕД]),
             ("8EAZHXcC", БЕЗ_ЛИГИ))

    print("Живые пары замера 21.12 (40 сборов)")
    проверка("primaplay.ro: UBT Cluj — Siauliai = Cluj-Napoca — Siauliai",
             итог(игра("UBT Cluj", "Siauliai", start="2026-12-16T19:00"),
                  [эталон("Cluj-Napoca", "Siauliai", "EUROPE: Eurocup",
                          start="2026-12-16T19:00", fs="cluj")]),
             ("cluj", БЕЗ_ЛИГИ))
    проверка("ziggosport.nl, футбол: STVV — Ajax = St. Truiden — Ajax",
             итог(игра("STVV", "Ajax", sport="F", start="2026-12-10T22:00"),
                  [эталон("St. Truiden", "Ajax", "EUROPE: Conference League",
                          sport="F", start="2026-12-10T22:00", fs="stvv")])[0],
             "stvv")

    print("Условия М11: каждое по отдельности возвращает «мимо»")
    проверка("начало не минута в минуту (показ на 5 минут раньше матча)",
             итог(игра("Μπελεντίγιεσι", "Αναντολού Εφές", start="2026-12-26T19:25"),
                  [CAYIROVA, СОСЕД]), (None, None))
    проверка("твёрдая сторона похожа, но записана не теми же буквами",
             итог(игра("Μπελεντίγιεσι", "Αναντολου Εφες Κωνσταντινούπολη"),
                  [CAYIROVA, СОСЕД]), (None, None))
    проверка("подпись лиги есть, словарю не знакома — правило молчит, как раньше",
             итог(игра("Μπελεντίγιεσι", "Αναντολού Εφές", league="Κάποια λίγκα"),
                  [CAYIROVA, СОСЕД]), (None, None))
    europa = эталон("CE Europa", "Malaga", "SPAIN: Copa del Rey", sport="F",
                    start="2026-12-15T20:00", местные={"bg": ["Европа", "Малага"]})
    проверка("передача tv.dir.bg «УЕФА Лига Европа / … - обзори» — не клуб «Europa»",
             canon._firm_side_minute(
                 игра("УЕФА Лига Европа", "УЕФА Лига на конференциите - обзори",
                      sport="F", start="2026-12-15T20:00"),
                 [(europa, canon._parse("2026-12-15T20:00"))],
                 canon._parse("2026-12-15T20:00"), {}), None)

    print("Прочие условия книги 192 держат и без лиги")
    проверка("М4: в окне эфира два матча с твёрдой стороной — не знаем",
             итог(игра("Μπελεντίγιεσι", "Αναντολού Εφές"),
                  [CAYIROVA, эталон("Tofas", "Anadolu Efes", "TURKEY: Cup",
                                    start="2026-12-26T20:00",
                                    местные={"el": ["Τόφας", "Αναντολού Εφές"]})]),
             (None, None))
    проверка("М3: твёрдая сторона считается по местам (Efes дома — не то)",
             итог(игра("Μπελεντίγιεσι", "Αναντολού Εφές"),
                  [эталон("Anadolu Efes", "Tofas", "TURKEY: Super Lig")]),
             (None, None))
    проверка("М6: у эталона женский матч, у сайта пола нет",
             итог(игра("Μπελεντίγιεσι", "Anadolu Efes"),
                  [эталон("Cayirova W", "Anadolu Efes W", "TURKEY: KBSL")]),
             (None, None))
    проверка("М3: тот же час, другой вид спорта — не кандидат",
             итог(игра("Μπελεντίγιεσι", "Αναντολού Εφές", sport="F"),
                  [CAYIROVA]), (None, None))
    проверка("М1: вместо соперника заглушка — правило молчит",
             итог(игра("TBA", "Αναντολού Εφές"), [CAYIROVA])[1], None)
    names.set_overrides({"Μπελεντίγιεσι": "Fenerbahce"})
    проверка("М9: словарь знает слабую сторону другой командой — стена",
             итог(игра("Μπελεντίγιεσι", "Αναντολού Εφές"), [CAYIROVA]),
             (None, None))
    names.set_overrides({})

    print("apply: слабая сторона — «ответила программа»")
    os.environ["STREAMS_DB"] = str(TMP / "test1.db")
    conn = db.connect()
    db.init_db(conn)
    g = игра("Μπελεντίγιεσι", "Αναντολού Εφές")
    canon.apply(conn, canon.align([g], [CAYIROVA, СОСЕД], {}))
    строки = conn.execute("SELECT status, answered_by FROM moderation "
                          "WHERE kind = 'team' AND raw_value = 'Μπελεντίγιεσι'").fetchall()
    проверка("строка очереди «Названия» закрыта программой",
             [(r["status"], r["answered_by"]) for r in строки],
             [("done", f"{dictionary.PROGRAM_MARK}: "
                       + БЕЗ_ЛИГИ.split(": ", 1)[1])])
    row = conn.execute("SELECT t.canonical_name FROM team_aliases a JOIN teams t "
                       "ON t.id = a.team_id WHERE a.alias = 'Μπελεντίγιεσι'").fetchone()
    проверка("написание легло в словарь", row[0] if row else None, "Cayirova")

    print(f"\nитог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    raise SystemExit(main())
