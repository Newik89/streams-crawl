# -*- coding: utf-8 -*-
"""Книга 193: сайт спутал соперника с похожим по имени клубом.

Жалоба владельца 06.12.2026 (#13010 и #13065, «одна и та же игра»):
tv24.co.uk подписал матч Лиги Европы 10.12 на TNT Sports 4 «Omonia Nicosia v
Celta Vigo». У эталона в этот час Omonia — Celtic, а Celta Vigo в ту же
минуту играет с Marseille. Мост по лиге пару находил, но стена словаря
(книга 120, Н2) её снимала: «Celta Vigo» словарь твёрдо знает другой
командой. Игра стояла на витрине второй строкой.

Правило `canon._rival_mixup` (С1–С9) в последнем ходе сверки
(`canon._minute_pass`). Проверяется:

  * игра жалобы сводится с матчем эталона (`HOW_MIXUP`), со стеной словаря;
  * каждое условие С1–С9 по отдельности возвращает игру в «мимо»;
  * прежние решения сверки правило не трогает;
  * `apply`: спутанное имя словарь НЕ учит — ни молча, ни очередью.

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_sopernik_pohozhee_imya.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="sopernik-pohozhee-test-"))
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
    # своя база на сценарий: прошлую Windows держит открытой до конца
    свежая_база.n = getattr(свежая_база, "n", 0) + 1
    os.environ["STREAMS_DB"] = str(TMP / f"test{свежая_база.n}.db")
    conn = db.connect()
    db.init_db(conn)
    return conn


СПУТАЛ = canon.HOW_MIXUP
ПОКАЗ = "2026-12-10T19:00"          # начало показа у tv24.co.uk
МАТЧ = "2026-12-10T19:45"           # начало матча у эталона
ЛЕ = "EUROPE: Europa League - League phase"
#: словарь лиг: подпись сайта → лига по словарю
ЛИГИ = {"UEFA Europa League Football": ЛЕ,
        "Premiership": "SCOTLAND: Premiership"}
#: стена словаря (книга 120): эти имена словарь знает твёрдо — как на сервере
СЛОВАРЬ = {"Celta Vigo": "Celta Vigo", "Omonia Nicosia": "Omonia",
           "Marseille": "Marseille", "Celtic": "Celtic"}


def игра(home, away, league="UEFA Europa League Football", sport="F", start=ПОКАЗ):
    return {"home": home, "away": away, "league": league, "sport": sport,
            "start_kyiv": start}


def эталон(home, away, league=ЛЕ, sport="F", start=МАТЧ, fs=""):
    return {"home": home, "away": away, "league": league, "sport": sport,
            "start_kyiv": start, "fs_id": fs or f"{home}-{away}"}


#: матчи эталона из жалобы: свой и тот, где на самом деле играет Celta Vigo
OMONIA = эталон("Omonia", "Celtic", fs="xQdsgRqI")
MARSEILLE = эталон("Marseille", "Celta Vigo", fs="marseille")
#: соседи по лиге и часу — чтобы правило выбирало не из одного матча
СОСЕДИ = [эталон("Rennes", "Din. Zagreb"), эталон("Jagiellonia", "Crystal Palace"),
          эталон("AC Milan", "Sunderland", start="2026-12-10T22:00")]
ВЕЧЕР = [OMONIA, MARSEILLE] + СОСЕДИ


def где(aligned: dict, game: dict) -> str:
    for key in ("sure", "ask"):
        if any(g is game for g, _, _ in aligned[key]):
            return key
    return "missed" if any(g is game for g in aligned["missed"]) else "нигде"


def пара(aligned: dict, game: dict) -> str | None:
    for g, ref, _ in aligned["sure"]:
        if g is game:
            return ref.get("fs_id")
    return None


def итог(g, refs, лиги=None):
    """(куда легла игра, с каким матчем эталона, пометка решения)."""
    a = canon.align([g], refs, ЛИГИ if лиги is None else лиги)
    return где(a, g), пара(a, g), g.get("канон_как")


def moderation(conn, raw):
    return conn.execute("SELECT status, answered_by, suggestion FROM moderation "
                        "WHERE kind = 'team' AND raw_value = ?",
                        (raw,)).fetchall()


def алиас(conn, raw):
    row = conn.execute("SELECT t.canonical_name FROM team_aliases a JOIN teams t "
                       "ON t.id = a.team_id WHERE a.alias = ?", (raw,)).fetchone()
    return row[0] if row else None


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    names.set_overrides(СЛОВАРЬ)

    print("Жалоба #13010 / #13065: Omonia Nicosia v Celta Vigo (tv24.co.uk)")
    проверка("стена словаря стоит: «Celta Vigo» словарь знает твёрдо",
             names.known_team("Celta Vigo"), "Celta Vigo")
    g = игра("Omonia Nicosia", "Celta Vigo")
    проверка("словарь с парой эталона спорит (книга 120, Н2)",
             bool(canon.dictionary_disputes(g, OMONIA)), True)
    проверка("имена похожи, но не одинаковы: буквами пара не решается",
             canon.MIXUP_LIKE <= names.similarity("Celta Vigo", "Celtic") < canon.SURE,
             True)
    проверка("игра сведена с матчем эталона Omonia — Celtic, решение программы",
             итог(g, ВЕЧЕР), ("sure", "xQdsgRqI", СПУТАЛ))
    g = игра("Celta Vigo", "Omonia Nicosia")
    проверка("твёрдая сторона — гости (матч эталона записан наоборот)",
             итог(g, [эталон("Celtic", "Omonia", fs="naoborot"),
                      эталон("Celta Vigo", "Marseille")] + СОСЕДИ),
             ("sure", "naoborot", СПУТАЛ))
    g = игра("Omonia Nicosia", "Celta Vigo", start=МАТЧ)
    проверка("показ в минуту матча — тоже сводится",
             итог(g, ВЕЧЕР), ("sure", "xQdsgRqI", СПУТАЛ))
    g = игра("Omonia Nicosia", "Celta Vigo")
    проверка("Celta Vigo в этот вечер не играет вовсе — сводится так же",
             итог(g, [OMONIA] + СОСЕДИ), ("sure", "xQdsgRqI", СПУТАЛ))

    print("Условия С1–С9: каждое по отдельности возвращает «мимо»")
    start = canon._parse(ПОКАЗ)
    near = [(r, canon._parse(r["start_kyiv"])) for r in ВЕЧЕР]
    проверка("само правило на игре жалобы отдаёт матч эталона",
             canon._rival_mixup(dict(игра("Omonia Nicosia", "Celta Vigo"), league_canon=ЛЕ),
                                near, start, ЛИГИ) is OMONIA, True)
    проверка("С1: соперник не объявлен («TBA») — правило молчит",
             canon._rival_mixup(игра("Omonia Nicosia", "TBA"), near, start, ЛИГИ), None)
    names.set_overrides({})
    сборные = [эталон("Austria", "Germany", league="WORLD: Friendly International",
                      fs="avstriya")]
    g = игра("Australia", "Germany", league="WORLD: Friendly International")
    проверка("С2: две сборные (Australia вместо Austria) — ведёт книга 103, правило молчит",
             (canon._rival_mixup(g, [(сборные[0], canon._parse(МАТЧ))], start, {}),
              итог(g, сборные, {})[2] == СПУТАЛ), (None, False))
    names.set_overrides(СЛОВАРЬ)
    проверка("С3: у игры нет лиги — правило молчит",
             итог(игра("Omonia Nicosia", "Celta Vigo", league=""), ВЕЧЕР)[0], "missed")
    проверка("С3: лига эталона другая (чемпионат Шотландии) — «мимо»",
             итог(игра("Omonia Nicosia", "Celta Vigo"),
                  [эталон("Omonia", "Celtic", league="SCOTLAND: Premiership")] + СОСЕДИ)[0],
             "missed")
    проверка("С4: матч эталона через 2 часа после начала показа — «мимо»",
             итог(игра("Omonia Nicosia", "Celta Vigo"),
                  [эталон("Omonia", "Celtic", start="2026-12-10T21:00")] + СОСЕДИ)[0],
             "missed")
    проверка("С4: матч эталона начался за час до показа — «мимо»",
             итог(игра("Omonia Nicosia", "Celta Vigo"),
                  [эталон("Omonia", "Celtic", start="2026-12-10T18:00")] + СОСЕДИ)[0],
             "missed")
    g = игра("Olympiakos Nicosia", "Celta Vigo")
    проверка("С5: твёрдой стороны нет («Olympiakos Nicosia» — не Omonia) — правило молчит",
             (canon._rival_mixup(g, [(r, canon._parse(r["start_kyiv"]))
                                     for r in [OMONIA] + СОСЕДИ], start, ЛИГИ),
              итог(g, [OMONIA] + СОСЕДИ)[0]), (None, "missed"))
    names.set_overrides(dict(СЛОВАРЬ, **{"Real Madrid": "Real Madrid"}))
    проверка("С6: соперник не похож (Real Madrid вместо Celtic) — «мимо»",
             итог(игра("Omonia Nicosia", "Real Madrid"), ВЕЧЕР)[0], "missed")
    names.set_overrides(dict(СЛОВАРЬ, **{"Celtic": "Celtic", "Celta Vigo": "Celta Vigo"}))
    двое = [OMONIA, эталон("Omonia", "Celta", fs="vtoroy",
                            league="EUROPE: Europa League - Play Offs")]
    g = игра("Omonia Nicosia", "Celtra")
    names.set_overrides(dict(СЛОВАРЬ, **{"Celtra": "Celtra FC"}))
    проверка("С7: похожих матчей в окне эфира два — не знаем, правило молчит",
             (canon._rival_mixup(g, [(r, canon._parse(МАТЧ)) for r in двое], start, ЛИГИ),
              итог(g, двое)[2] == СПУТАЛ), (None, False))
    проверка("С7: каждый из двух по отдельности правило бы взяло",
             [canon._rival_mixup(g, [(r, canon._parse(МАТЧ))], start, ЛИГИ) is r
              for r in двое], [True, True])
    names.set_overrides(СЛОВАРЬ)
    проверка("С8: у эталона женский матч (Omonia W — Celtic W) — «мимо»",
             итог(игра("Omonia Nicosia", "Celta Vigo"),
                  [эталон("Omonia W", "Celtic W")] + СОСЕДИ)[0], "missed")
    проверка("С8: теннис — правило молчит",
             canon._rival_mixup(игра("Omonia Nicosia", "Celta Vigo", sport="T"),
                                near, start, ЛИГИ), None)
    проверка("С9: у эталона второй состав (Omonia B — Celtic) — «мимо»",
             итог(игра("Omonia Nicosia", "Celta Vigo"),
                  [эталон("Omonia B", "Celtic")] + СОСЕДИ)[0], "missed")

    print("Прежние решения сверки правило не трогает")
    g = игра("Marseille", "Celta Vigo", start=МАТЧ)
    проверка("свой матч Celta Vigo по-прежнему решают буквы, без пометки",
             итог(g, ВЕЧЕР), ("sure", "marseille", None))
    g = игра("Omonia Nicosia", "Celtic", start=МАТЧ)
    проверка("верная подпись Omonia — Celtic — буквы, без пометки",
             итог(g, ВЕЧЕР), ("sure", "xQdsgRqI", None))
    names.set_overrides({})
    g = игра("Omonia Nicosia", "Selltik FK")
    a = canon.align([g], ВЕЧЕР, ЛИГИ)
    проверка("незнакомое словарю написание берёт прежнее правило, не это",
             (где(a, g), пара(a, g), g.get("канон_как") != СПУТАЛ),
             ("sure", "xQdsgRqI", True))

    print("Словарь: спутанное имя не учится")
    conn = свежая_база()
    dictionary.remember_team(conn, "Celta Vigo", "Celta Vigo")
    dictionary.remember_team(conn, "Celtic", "Celtic")
    names.set_overrides(dictionary.team_overrides(conn))
    g = игра("Omonia Nicosia", "Celta Vigo")
    a = canon.align([g], ВЕЧЕР, ЛИГИ)
    проверка("игра сведена на словаре из базы", (где(a, g), пара(a, g), g.get("канон_как")),
             ("sure", "xQdsgRqI", СПУТАЛ))
    canon.apply(conn, a)
    проверка("«Celta Vigo» осталась именем своей команды", алиас(conn, "Celta Vigo"),
             "Celta Vigo")
    проверка("у Celtic написания «Celta Vigo» нет",
             conn.execute("SELECT COUNT(*) FROM team_aliases a JOIN teams t ON t.id = a.team_id "
                          "WHERE a.alias = 'Celta Vigo' AND t.canonical_name = 'Celtic'"
                          ).fetchone()[0], 0)
    проверка("в очередь «Названия» строка «Celta Vigo» не легла",
             moderation(conn, "Celta Vigo"), [])
    проверка("твёрдая сторона учится как раньше: «Omonia Nicosia» → Omonia",
             алиас(conn, "Omonia Nicosia"), "Omonia")
    conn.close()
    names.set_overrides({})

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    raise SystemExit(main())
