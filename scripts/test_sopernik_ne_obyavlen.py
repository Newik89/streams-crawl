# -*- coding: utf-8 -*-
r"""Книга 187 (28.11.2026): строка командного турнира с необъявленным соперником.

Находка 28.11 (проверка сбора 16:15): рядом с финалом Кубка Дэвиса «Italy —
Spain» 29.11 16:00 встала лишняя игра «Czechia — À communiquer» (TVA Sports 2,
tvpassport.com): сайт заранее вписал в финал Чехию, а «à communiquer»
программа не знала как «соперник не объявлен». Вторая строка сайта, «Final:
Czechia vs. TBA» (TSN2), снималась «угаданным эфиром без эталона». Правила:
  1. словарь «соперник не объявлен» на языках сайтов — раздел `rival_unknown`
     файла `data/markers.json`; сторона сравнивается ЦЕЛИКОМ, без регистра и
     надстрочных знаков, перед фразой может стоять слово «команда/соперник»
     (`names.is_placeholder`, правило 2);
  2. `parse_live.unnamed_rival`, правила 1–5: строка командного турнира с
     такой стороной — показ встречи, которая идёт в этот час по эталону,
     либо строка турнира без пары; страну, которую эталон во встрече знает,
     ведёт книга 149;
  3. самопроверка, проверка 14: сторона пары командного турнира — не страна
     и не «соперник не объявлен» (новое написание — в словарь).
Часть 4 — сквозной разбор живого среза `kniga/slices/sbor-572-idushchie-i-final`
— проверяется случаем книги 187 (ожидания «разбор»); здесь — правила.
В сеть не ходит. Запуск: python scripts/test_sopernik_ne_obyavlen.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="sopernik-net-"))
os.environ["STREAMS_DB"] = str(TMP / "t.db")

from app import broadcast, names, pipeline  # noqa: E402
from app.parsers import Program, site_says  # noqa: E402
import audit_run  # noqa: E402
import kniga  # noqa: E402
import parse_live  # noqa: E402

KYIV = ZoneInfo("Europe/Kyiv")
зелёных = красных = 0
ЛИГА = "TEAMS - MEN: Davis Cup - World Group (World)"


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


print("1. Словарь «соперник не объявлен» (`names.is_placeholder`)")
ВЖИВУЮ = ["À communiquer", "équipes à communiquer", "Teams TBA", "TBA", "TBC", "TBD", "Adversário a Designar"]
проверка("написания, виденные на сайтах 09–28.11 (tvpassport.com, movistarplus.es, raiplay.it, rtp.pt)",
         [n for n in ВЖИВУЮ if not names.is_placeholder(n)], [])
проверка("без регистра и надстрочных знаков: «A COMMUNIQUER», «a communiquer», «Adversario a designar»",
         [names.is_placeholder(n) for n in ("A COMMUNIQUER", "a communiquer", "Adversario a designar", "à  communiquer")],
         [True] * 4)
проверка("пометки пола и возраста стороне не мешают: «À communiquer W», «TBD U19»",
         [names.is_placeholder("À communiquer W"), names.is_placeholder("TBD U19")], [True, True])
словарь = json.loads((ROOT / "data" / "markers.json").read_text(encoding="utf-8"))["rival_unknown"]
фразы = [w for куча in словарь["фразы"].values() for w in куча]
проверка("в словаре — языки сайтов: не меньше двадцати куч, в каждой есть фразы",
         (len(словарь["фразы"]) >= 20, all(словарь["фразы"].values())), (True, True))
проверка("каждая фраза словаря узнаётся — на всех языках и письменностях",
         [w for w in фразы if not names.is_placeholder(w)], [])
проверка("каждая фраза узнаётся и со словом «команда/соперник» перед ней",
         [f"{слово} {w}" for слово in ("Opponent", "Équipes", "Adversário", "Соперник") for w in фразы
          if not names.is_placeholder(f"{слово} {w}")], [])
проверка("прежние формы целы: «Winner QF1», «Победитель пары 2», «Por determinar», «?»",
         [names.is_placeholder(n) for n in ("Winner QF1", "Победитель пары 2", "Por determinar", "?")], [True] * 4)
НЕ_ЗАГЛУШКИ = ["Czechia", "Italy", "Spain", "Real Madrid", "Team", "Teams", "Rival", "Communiquer FC", "Designar",
               "Offen", "Naknadno", "Später", "Atlético de Madrid", "A", "tournament", "Davis Cup", "Finale",
               "À communiquer FC", "TBA United", ""]
проверка("сторона сравнивается ЦЕЛИКОМ: имена команд, одиночные слова и куски фраз — не «соперник не объявлен»",
         [n for n in НЕ_ЗАГЛУШКИ if names.is_placeholder(n)], [])
проверка("одиночных обычных слов в словаре нет (кроме сокращений): у каждой фразы два слова либо точка, либо это tbc/tbd/tba",
         [w for w in фразы if " " not in w and "." not in w and w not in ("tbc", "tbd", "tba")], [])
# ложные срабатывания: все имена эталона живого среза на всех языках (английский и два десятка локалей)
СРЕЗ = "sbor-572-idushchie-i-final"
with zipfile.ZipFile(kniga.SLICES / f"{СРЕЗ}.zip") as z:
    прошлый = json.loads(z.read(kniga.ПРОШЛЫЙ).decode("utf-8"))
имена = set()
for запись in прошлый["эталон"]:
    имена.update([запись.get("home") or "", запись.get("away") or ""])
    for пара in (запись.get("names") or {}).values():
        имена.update(пара)
проверка("ни одно имя команды эталона живого сбора (все языки) не принято за «соперник не объявлен»",
         (len(имена) > 20000, sorted(n for n in имена if names.is_placeholder(n))), (True, []))
проверка("словаря нет или он битый — работает прежний шаблон, не падаем",
         (names._rival_unknown(TMP / "нет.json"), names._PLACEHOLDER_RE.match("tbc") is not None), (None, True))

print("2. Строка командного турнира с необъявленным соперником (`parse_live.unnamed_rival`)")


def когда(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=KYIV)


def показ(start: str, home: str, away: str, заголовок: str, домен: str = "tvpassport.com",
          канал: str = "TVA Sports 2", вид: str = "T", эфир: bool = True):
    """Строка сайта с парой; `эфир` — сайт сам пометил её прямым эфиром, иначе эфир угадан."""
    program = Program(channel_raw=канал, title=заголовок, start=когда(start), live_raw="live" if эфир else "")
    if эфир:
        program = site_says(program, True)
    else:
        program.extra["live_guess"] = True
    return домен, pipeline.Row(program=program, ok=True,
                               live_marker="live" if эфир else pipeline.REFERENCE_MARKER,
                               home=home, away=away, sport=вид, league="Coupe Davis",
                               start_kyiv=когда(start), start_utc=когда(start))


def встреча(home: str, away: str, start: str, fs: str) -> dict:
    return {"sport": "T", "league": ЛИГА, "home": home, "away": away, "start_kyiv": start, "fs_id": fs}


ФИНАЛ = встреча("Italy", "Spain", "2026-11-29T16:00", "44QTiZeS")
ЭТАЛОН = [ФИНАЛ, {"sport": "T", "league": "ATP - SINGLES: Finals - Turin (World), hard (indoor)", "home": "Sinner J.",
                  "away": "Zverev A.", "start_kyiv": "2026-11-29T16:00", "fs_id": "atp1"}]
ФРАНЦ = "Tennis: Coupe Davis 2026: Finale: Czechia contre À communiquer"
АНГЛ = "2026 Davis Cup Tennis: Final: Czechia vs. TBA"

найдено = [показ("2026-11-29T16:00", "Czechia", "À communiquer", ФРАНЦ),
           показ("2026-11-29T16:00", "Czechia", "TBA", АНГЛ, канал="TSN2", эфир=False)]
итог = parse_live.unnamed_rival(найдено, ЭТАЛОН)
тва, тсн = (r for _d, r in найдено)
проверка("правило 4: обе живые строки tvpassport.com 28.11 — показ финала: пара и лига эталона",
         [(r.home, r.away, r.league) for r in (тва, тсн)], [("Italy", "Spain", ЛИГА)] * 2)
проверка("правило 4: строки помечены показом встречи — `fold_ties` сведёт их в игру финала",
         [parse_live.tie_mark(r) for r in (тва, тсн)], [("44QTiZeS", "Davis Cup")] * 2)
проверка("правило 4: эфир подтверждён эталоном — фильтр «угаданный эфир без эталона» строку TSN2 не снимет",
         [(r.program.extra.get(pipeline.TOURNAMENT) or {}).get("эталон") for r in (тва, тсн)], [True, True])
проверка("счёт: к встрече — 2, строкой турнира — 0", итог, (2, 0))

позже = [показ("2026-11-29T19:30", "Czechia", "À communiquer", ФРАНЦ)]
parse_live.unnamed_rival(позже, ЭТАЛОН)
проверка("правило 4 (К5): показ через три с половиной часа после начала единственной встречи суток — та же встреча",
         (позже[0][1].home, позже[0][1].away), ("Italy", "Spain"))

без_встречи = [показ("2026-11-27T16:00", "Czechia", "À communiquer", ФРАНЦ),
               показ("2026-11-27T16:00", "TBD", "TBD", "Davis Cup Finals: TBD vs TBD", "site.test", "X")]
итог = parse_live.unnamed_rival(без_встречи, ЭТАЛОН)
проверка("правило 5: встречи в эталоне нет (пары ещё не названы) — название турнира и служебная сторона, лига турнира",
         [(r.home, r.away, r.league, parse_live.tie_mark(r)) for _d, r in без_встречи],
         [("Davis Cup", broadcast.SESSION, ЛИГА, ("", ""))] * 2)
проверка("правило 5: такая строка для сведения — строка без пары (`broadcast.no_pair`), счёт (0, 2)",
         (broadcast.no_pair(без_встречи[0][1].home, без_встречи[0][1].away), итог), (True, (0, 2)))

верно = [показ("2026-11-29T16:00", "Italie", "À communiquer", "Tennis: Coupe Davis 2026: Finale: Italie contre À communiquer")]
итог = parse_live.unnamed_rival(верно, ЭТАЛОН)
проверка("правило 3: страну эталон во встрече знает (сайт назвал участника верно) — строку не трогаем, её ведёт книга 149",
         (верно[0][1].home, верно[0][1].away, итог), ("Italie", "À communiquer", (0, 0)))
parse_live.next_tie_games(верно, ЭТАЛОН)
проверка("  …и книга 149 помечает её показом той же встречи: в игру финала она сойдётся",
         parse_live.tie_mark(верно[0][1]), ("44QTiZeS", "Davis Cup"))

мимо = [показ("2026-11-29T16:00", "Sinner J.", "TBD", "ATP Finals Turin: Sinner vs TBD"),                       # правило 2
        показ("2026-11-29T16:00", "Czechia", "TBA", "Football: Czechia vs. TBA", вид="F"),                        # правило 1
        показ("2026-11-29T16:00", "Italy", "Spain", "Davis Cup Final: Italy vs Spain"),                           # правило 1
        показ("2026-11-29T16:00", "Davis Cup", broadcast.SESSION, "Davis Cup Final")]                             # правило 1
итог = parse_live.unnamed_rival(мимо, ЭТАЛОН)
проверка("не трогаем: одиночный турнир («Sinner — TBD»), другой вид спорта, пара без заглушки, строка без пары",
         ([(r.home, r.away) for _d, r in мимо], итог),
         ([("Sinner J.", "TBD"), ("Czechia", "TBA"), ("Italy", "Spain"), ("Davis Cup", broadcast.SESSION)], (0, 0)))

ДВЕ = [встреча("Great Britain", "Germany", "2026-11-26T11:00", "qf3"), встреча("Austria", "Spain", "2026-11-26T11:30", "qf4")]
две = [показ("2026-11-26T11:00", "Czechia", "TBA", АНГЛ)]
итог = parse_live.unnamed_rival(две, ДВЕ)
проверка("в этот час у турнира две встречи — не гадаем, чью показывает сайт: строка турнира без пары",
         ((две[0][1].home, две[0][1].away), итог), (("Davis Cup", broadcast.SESSION), (0, 1)))
проверка("пустой эталон — строка турнира без пары с лигой из словаря, не падаем",
         [(r.home, r.away) for _d, r in [показ("2026-11-29T16:00", "Czechia", "TBA", АНГЛ)]
          if parse_live.unnamed_rival([(_d, r)], []) == (0, 1)], [("Davis Cup", broadcast.SESSION)])

print("3. Самопроверка, проверка 14: сторона пары командного турнира — не страна и не «соперник не объявлен»")


def сайт(*строки) -> dict:
    s = audit_run.Site(domain="site.test")
    s.rows = [(r, None) for _d, r in строки]
    return {"site.test": s}


новое = сайт(показ("2026-11-29T16:00", "Czechia", "Noch zu benennen", "Davis Cup Finale: Czechia - Noch zu benennen"),
             показ("2026-11-29T16:00", "Czechia", "Noch zu benennen", "Davis Cup Finale: Czechia - Noch zu benennen", канал="B"),
             показ("2026-11-29T16:00", "Italy", "Spain", "Davis Cup Final: Italy vs Spain"),
             показ("2026-11-29T16:00", "Czechia", "TBA", АНГЛ),
             показ("2026-11-29T16:00", "Sinner J.", "Zverev A.", "ATP Finals Turin: Sinner vs Zverev"),
             показ("2026-11-29T16:00", "Davis Cup", broadcast.SESSION, "Davis Cup Final"))
строки = audit_run.check_team_sides(новое, {"эталон": ЭТАЛОН})
проверка("новое написание названо один раз, с сайтом, турниром и числом строк",
         (len(строки), "site.test" in строки[0], "Noch zu benennen" in строки[0], "Davis Cup" in строки[0], "2 строк" in строки[0]),
         (1, True, True, True, True))
чистые = сайт(показ("2026-11-29T16:00", "Italy", "Spain", "Davis Cup Final: Italy vs Spain"),
              показ("2026-11-29T16:00", "Czechia", "TBA", АНГЛ),
              показ("2026-11-29T16:00", "Czechia", "À communiquer", ФРАНЦ),
              показ("2026-11-29T16:00", "Sinner J.", "Zverev A.", "ATP Finals Turin: Sinner vs Zverev"),
              показ("2026-11-29T16:00", "Davis Cup", broadcast.SESSION, "Davis Cup Final"),
              показ("2026-11-29T16:00", "Davis Cup", "finále", "Davis Cup - finále"))
проверка("страны, знакомая заглушка, одиночный турнир и строки без пары подозрений не дают",
         audit_run.check_team_sides(чистые, {"эталон": ЭТАЛОН}), [])
проверка("эталона нет — проверка молчит", audit_run.check_team_sides(новое, None), [])

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
