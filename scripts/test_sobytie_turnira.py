# -*- coding: utf-8 -*-
r"""Книга 196 (06.12.2026): турнир узнаётся по СОБЫТИЮ — «Next Gen ATP Finals».

Жалоба владельца 06.12: Next Gen ATP Finals 10.12 15:00 стоял на витрине
пятью строками пяти сайтов (#13000 «NEXT GEN ATP FINALS 2026», #13059 «ATP -
Next Gen Popodnevna sesija, dan 2», #13045 «ATP Next Gen Finals: Реджо
Калабрия», #13001 «Tenis: Turniej Next Gen ATP Finals w Reggio Calabrii»,
#13062 «2026 Next Gen ATP Finals: Round Robin, Day 2»). `broadcast.key` на
всех пяти отвечал «не узнан»; и после публикации турнира в эталоне («Next
Gen Finals - <город>») ключ получила бы одна строка из пяти.

Правила (`app/broadcast.py`, `_by_event`, `_event_marks`, `_same_event`):
  С1. событие ищется в заголовке и в заголовке без слов тура: «Next Gen ATP
      Finals» = «Next Gen Finals»;
  С2. событие узнаётся по отличительной части имени: «Next Gen» без
      «Finals» (`_event_marks`, М1–М3);
  С3. тур турнира говорят эталон сбора, словарь владельца
      (`tournament_tours` в `data/markers.json`) и выученные города —
      турнир узнаётся и до того, как эталон его опубликовал;
  С4. турнир с более общим событием уходит: «Next Gen ATP Finals» — не
      «Finals - Turin»;
  С5. эталон главнее словаря, словарь главнее памяти;
  С6. слово, приклеенное дефисом («Semi-Finals»), — не событие;
  Д1–Д3. турнир словаря, который эталон ведёт под другим написанием города,
      — тот же турнир (`_same_event`).
Заголовки — живые, из сборов 03–05.12 (десять сайтов) и 10–18.11.
В сеть не ходит. Запуск: python scripts/test_sobytie_turnira.py
"""
from __future__ import annotations

import inspect
import json
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

from app import broadcast, live, pipeline, sport  # noqa: E402
from app.parsers import Program  # noqa: E402
from app.reference import Reference  # noqa: E402
import parse_live  # noqa: E402

KYIV = ZoneInfo("Europe/Kyiv")
зелёных = красных = 0


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def матч(лига: str, начало: str = "2026-12-10T15:00", местные: dict | None = None) -> dict:
    return {"sport": "T", "home": "Fonseca J.", "away": "Tien L.", "league": лига,
            "start_kyiv": начало, "leagues": местные or {}}


# (сайт, канал, заголовок, лига) — как на страницах сайтов
ЖИВЫЕ = [
    ("sporttv.pt", "SPORT.TV6", "NEXT GEN ATP FINALS 2026", "NEXT GEN ATP FINALS"),                    # #13000
    ("tvarenasport.com", "Arena Tenis", "Popodnevna sesija, dan 2", "ATP - Next Gen"),                 # #13059
    ("tvarenasport.com", "Arena Tenis", "Večernja sesija, dan 1", "ATP - Next Gen"),
    ("maxsport.live", "MAX Sport 1", "ATP Next Gen Finals: Реджо Калабрия", ""),                       # #13045
    ("teleman.pl", "Polsat Sport 2", "Tenis: Turniej Next Gen ATP Finals w Reggio Calabrii",
     "Turniej Next Gen ATP Finals w Reggio Calabrii"),                                                 # #13001
    ("tvpassport.com", "TSN2", "2026 Next Gen ATP Finals: Round Robin, Day 2",
     "2026 Next Gen ATP Finals"),                                                                      # #13062
    ("epg.cyta.com.cy", "Cytavision Sports5 HD", "NEXT GEN ATP FINALS (Match 1)", "2026 NEXT GEN ATP FINALS"),
    ("cosmotetv.gr", "Magenta Sport 6", "Τένις: 2026 Next Gen ATP Finals (Ζ)", ""),
    ("ziggosport.nl", "Ziggo Sport 1", "Next Gen ATP Finals 2026 in Reggio Calabria", ""),
    ("oneplay.cz", "Premier Sport 1", "ATP: Next Gen ATP Finals (2. den - dvouhra)", "ATP"),
    ("tvmatchen.nu", "TV4 Tennis", "Next Generation ATP Finals", "ATP"),
    ("tvmatsit.com", "MTV Max", "Next Generation ATP Finals", "ATP"),
]


def склейка(заголовок: str, лига: str) -> str:
    """Заголовок, лига и рубрика одной строкой — так их читает `parse_live`
    перед `broadcast.key`."""
    return " ".join(x for x in (заголовок, лига) if x)


КЛЮЧ = ("ATP", "Next Gen Finals - Reggio Calabria")
ТУРИН = матч("ATP - SINGLES: Finals - Turin (Italy), hard (indoor)", "2026-11-15T15:00",
             {"ru": "ATP - ОДИНОЧНЫЙ РАЗРЯД: Итоговый турнир - Турин (Италия), хард (в помещении)"})
# выученное из эталона прошлых сборов — как в `data/dictionaries.json`
ПАМЯТЬ = {"Finals - Turin": {"tours": ["ATP"], "words": ["finals - turin", "finals - torino",
                                                         "итоговый турнир - турин"]},
          "Finals - Indian Wells": {"tours": ["WTA"], "words": ["finals - indian wells",
                                                                "turnaj mistryň - indian wells"]}}


def ключи(известные: dict) -> set:
    return {broadcast.key(склейка(заголовок, лига), известные) for _сайт, _канал, заголовок, лига in ЖИВЫЕ}


print("1. Живые заголовки десяти сайтов — один ключ (жалоба владельца 06.12)")
до = broadcast.tournaments([], learned=ПАМЯТЬ)
проверка("турнира ещё нет в эталоне: ключ даёт словарь владельца (`tournament_cities` + `tournament_tours`)",
         ключи(до), {КЛЮЧ})
проверка("имя сведённой строки — без тире",
         broadcast.tournament(склейка(*ЖИВЫЕ[0][2:]), до), "ATP Next Gen Finals Reggio Calabria")
проверка("город турнира (`broadcast.city`) — тот же у всех заголовков",
         {broadcast.city(склейка(заголовок, лига), до) for _с, _к, заголовок, лига in ЖИВЫЕ}, {КЛЮЧ[1]})
после = broadcast.tournaments([матч("ATP - SINGLES: Next Gen Finals - Reggio Calabria (Italy), hard (indoor)")],
                              learned=ПАМЯТЬ)
проверка("эталон опубликовал турнир тем же именем — тот же ключ, турнир идёт",
         (ключи(после), broadcast.played(КЛЮЧ, после)), ({КЛЮЧ}, True))

print("2. Эталон пишет турнир иначе, чем словарь, — всё равно один ключ (`_same_event`, Д1–Д3)")
for лига, ждём in (
        ("ATP - SINGLES: Next Gen Finals - Reggio di Calabria (Italy), hard (indoor)",
         ("ATP", "Next Gen Finals - Reggio di Calabria")),
        ("ATP - SINGLES: Next Gen ATP Finals - Reggio Emilia (Italy), hard (indoor)",
         ("ATP", "Next Gen ATP Finals - Reggio Emilia")),
        ("ATP - SINGLES: Next Gen Finals (Italy), hard (indoor)", ("ATP", "Next Gen Finals"))):
    иначе = broadcast.tournaments([матч(лига)], learned=ПАМЯТЬ)
    проверка(f"Д1, Д2: «{лига[15:50]}…» — ключ один, и это турнир эталона",
             (ключи(иначе), broadcast.played(ждём, иначе), "Next Gen Finals - Reggio Calabria" in иначе["cities"]),
             ({ждём}, True, False))
проверка("Д3: имя угадано — строка словаря остаётся как есть",
         broadcast._same_event({"Next Gen Finals - Reggio Calabria": {"ATP"}},
                               {"Next Gen Finals - Reggio Calabria": {"ATP"}}), {})
проверка("Д1: другой тур или другое событие — не тот турнир; два подходящих — не гадаем",
         (broadcast._same_event({"Next Gen Finals - Reggio Calabria": {"ATP"}},
                                {"Next Gen Finals - Jeddah": {"WTA"}, "Finals - Turin": {"ATP"}}),
          broadcast._same_event({"Next Gen Finals - Reggio Calabria": {"ATP"}},
                                {"Next Gen Finals - Jeddah": {"ATP"}, "Next Gen Finals - Milan": {"ATP"}})),
         ({}, {}))

print("3. Правила события по одному (`_by_event`)")
проверка("С1: слово тура внутри имени события — «Next Gen ATP Finals» = «Next Gen Finals»",
         (broadcast.key("NEXT GEN ATP FINALS 2026", до), broadcast._without_tour("Next Gen  ATP Finals: WTA")),
         (КЛЮЧ, "Next Gen Finals:"))
проверка("С2: отличительная часть — «Next Gen», «Next Generation» без «Finals»; без тура или с чужим туром — ничей",
         (broadcast.key("ATP - Next Gen Popodnevna sesija, dan 2", до), broadcast.key("ATP Next Generation", до),
          broadcast.key("Next Gen Popodnevna sesija", до), broadcast.key("WTA - Next Gen", до)),
         (КЛЮЧ, КЛЮЧ, ("", ""), ("", "")))
проверка("С3: турнира нет в эталоне сбора — тур говорит память: «Nitto ATP Finals» за неделю до сетки (сборы "
         "10–11.11), «WTA. Итоговый турнир»; без памяти — не узнан",
         (broadcast.key("Nitto ATP Finals ATP", до), broadcast.key("Теннис. WTA. Итоговый турнир", до),
          broadcast.key("Nitto ATP Finals ATP", broadcast.tournaments([], learned={}))),
         (("ATP", "Finals - Turin"), ("WTA", "Finals - Indian Wells"), ("", "")))
проверка("С3: как раньше — «Finals» без тура ничей, оба тура сразу — не сводим",
         (broadcast.key("Davis Cup Finals 2026", до), broadcast.key("ATP & WTA Finals", до)),
         (("", ""), ("", "")))
в_турине = broadcast.tournaments([ТУРИН], learned=ПАМЯТЬ)
проверка("С4: идёт итоговый турнир в Турине, а заголовок — «Next Gen ATP Finals»: это не Турин",
         (broadcast.key("NEXT GEN ATP FINALS 2026", в_турине), broadcast.key("ATP - Next Gen", в_турине),
          broadcast.key("Nitto ATP Finals", в_турине), broadcast.key("ATP FINALS 2026 - FINAL", в_турине)),
         (КЛЮЧ, КЛЮЧ, ("ATP", "Finals - Turin"), ("ATP", "Finals - Turin")))
эр_рияд = broadcast.tournaments([матч("WTA - SINGLES: Finals - Riyadh (Saudi Arabia), hard (indoor)")],
                                learned=ПАМЯТЬ)
проверка("С5: итоговый турнир переехал — эталон главнее памяти: «WTA Finals» → город из эталона",
         broadcast.key("WTA Finals", эр_рияд), ("WTA", "Finals - Riyadh"))
словарь_новее = broadcast.tournaments([], learned=ПАМЯТЬ)
словарь_новее["events"]["Finals - Riyadh"] = словарь_новее["events"]["Finals - Indian Wells"]
словарь_новее["dict_tours"]["Finals - Riyadh"] = {"WTA"}
проверка("С5: эталона ещё нет — словарь владельца главнее памяти",
         broadcast._by_event("WTA Finals", словарь_новее, "WTA"), ["Finals - Riyadh"])
проверка("С6: «Semi-Finals», «Quarter-Finals» — часть другого слова, не итоговый турнир; «ATP-Finals» и "
         "«Nitto-ATP-Finals» — он",
         (broadcast.key("ATP 500 - Semi-Finals", до), broadcast.key("ATP Quarter-Finals", до),
          broadcast.key("ATP-Finals", до), broadcast.key("Tennis: Nitto-ATP-Finals", до),
          broadcast.key("ATP-Finals: Semi-Finals", до)),
         (("", ""), ("", ""), ("ATP", "Finals - Turin"), ("ATP", "Finals - Turin"), ("ATP", "Finals - Turin")))

print("4. Отличительная часть события (`_event_marks`, М1–М3)")
проверка("М1, М2: «Finals» внутри «Next Gen Finals» — остаток «next gen» и старшинство",
         broadcast._event_marks({"А": {"next gen finals", "next-gen-finals"}, "Б": {"finals", "итоговый турнир"}}),
         ({"А": {"next gen", "next-gen"}}, {"А": {"Б"}}))
проверка(f"М2: остаток короче {broadcast.MARK_MIN} букв или в середине — частью не становится, старшинство есть",
         broadcast._event_marks({"А": {"cup finals", "next finals gen"}, "Б": {"finals"}}),
         ({}, {"А": {"Б"}}))
проверка("М3: одно и то же событие у двух турниров («Finals - Turin», «Finals - Indian Wells») — ничего",
         broadcast._event_marks({"А": {"finals", "turnaj mistrů"}, "Б": {"finals", "turnaj mistryň"}}), ({}, {}))
проверка("у настоящих данных: часть есть только у Next Gen, общее событие — оба итоговых турнира",
         (sorted(до["marks"]), до["wider"]),
         ([КЛЮЧ[1]], {КЛЮЧ[1]: {"Finals - Turin", "Finals - Indian Wells"}}))

print("5. Стадия показа (`broadcast.show_stage`): тур внутри имени события")
ИМЯ = "ATP Next Gen Finals Reggio Calabria"
проверка("имя турнира — не финал; в день финала стадия видна; полуфинал — полуфинал",
         [broadcast.show_stage(ИМЯ, заголовок, до) for заголовок in (
             "NEXT GEN ATP FINALS 2026", "2026 Next Gen ATP Finals: Round Robin, Day 2",
             "ATP Next Gen Finals: Реджо Калабрия", "NEXT GEN ATP FINALS 2026 - FINAL",
             "Next Gen ATP Finals: Semifinals")],
         ["", "", "", "Final", "Semifinals"])
проверка("итоговый турнир — как было (книга 160)",
         [broadcast.show_stage("ATP Finals Turin", заголовок, в_турине) for заголовок in (
             "Nitto ATP Finals", "ATP FINALS 2026 - FINAL", "Turneul Campionilor Tenis: ATP Finals Torino")],
         ["", "Final", ""])

print("6. Настоящий путь разбора (`pipeline.classify` → `tournament_whole`)")
# эталон богат теннисом (40 матчей), но сетки на 10.12 в нём ещё нет
БОГАТЫЙ = [матч("CHALLENGER MEN - SINGLES: Temuco (Chile), hard", f"2026-12-06T{4 + i % 6:02d}:00")
           for i in range(40)]
M, виды = live.load(), sport.load()


def разбор(сайт: str, канал: str, заголовок: str, лига: str, эталон: list):
    p = Program(channel_raw=канал, title=заголовок, league_raw=лига, live_raw="live",
                start=datetime(2026, 12, 10, 15, 0, tzinfo=KYIV), source_url=f"https://{сайт}/")
    row = pipeline.classify(p, M, виды, reference=Reference(эталон))
    узнано = (row.program.extra or {}).get(pipeline.TOURNAMENT) or {}
    return row.ok, row.away, узнано.get("тур"), узнано.get("город")


broadcast._LEARNED = ПАМЯТЬ                  # разбор читает выученное из файла словаря; здесь — подмена
строки = [разбор(сайт, канал, заголовок, лига, БОГАТЫЙ) for сайт, канал, заголовок, лига in ЖИВЫЕ]
проверка("строка со значком эфира за четыре дня до сетки: трансляция турнира, тур и город узнаны",
         set(строки), {(True, broadcast.SESSION, "ATP", КЛЮЧ[1])})
с_сеткой = БОГАТЫЙ + [матч("CHALLENGER WOMEN - SINGLES: Limoges (France), hard (indoor)", "2026-12-10T18:00"),
                      матч("ATP - SINGLES: Next Gen Finals - Reggio di Calabria (Italy), hard (indoor)")]
проверка("сетка на 10.12 вышла, город эталон пишет иначе: строка остаётся эфиром, турнир — из эталона",
         разбор(*ЖИВЫЕ[0], с_сеткой), (True, broadcast.SESSION, "ATP", "Next Gen Finals - Reggio di Calabria"))
broadcast._LEARNED = None

print("7. Детекторы: словарь и вызовы")
данные = json.loads((ROOT / "data" / "markers.json").read_text(encoding="utf-8"))
города = {k for k in данные["tournament_cities"] if k != "_"}
туры = {k: v for k, v in данные["tournament_tours"].items() if k != "_"}
проверка("`tournament_tours`: каждый турнир есть в `tournament_cities`, имя двойное, туры — из трёх известных",
         [k for k, v in туры.items() if k not in города or not broadcast._name_parts(k)[0]
          or not v or set(v) - {"ATP", "WTA", "Challenger"}], [])
проверка("`parse_live` сводит строки тем же `broadcast.key`; `key` и `city` ищут событие через `_by_event`",
         ("broadcast.key(заголовок, known_tournaments)" in inspect.getsource(parse_live),
          "_by_event(text, known, named)" in inspect.getsource(broadcast.key),
          "_by_event(text, known, named)" in inspect.getsource(broadcast.city)),
         (True, True, True))

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
