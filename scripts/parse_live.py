# -*- coding: utf-8 -*-
r"""Разобрать страницы, скачанные живым обходом, и показать матчи.

Работает по тому, что оставил `crawl_fetch.py`: папка со страницами и
`report.json` рядом. К сайтам не обращается — только читает файлы, поэтому
запускать можно сколько угодно и где угодно.

Смысл в том, чтобы обход возвращал не «62 файла», а прямой ответ: столько-то
матчей, вот они, вот на каких каналах. Тогда по одному артефакту с GitHub
видно, годится площадка или нет.

Запуск:
    python scripts/parse_live.py
    python scripts/parse_live.py --dir recon/raw_live --md recon/raw_live/matches.md
"""

from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from datetime import date as _date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import (broadcast, canon, channel_grid, daytime, db, dictionary,  # noqa: E402
                 etalon_guard, leagues, live, merge, names, pipeline, redo,
                 silence, sport, store)
from app import fallback_read                               # noqa: E402
from app import fallback_many                               # noqa: E402
from app import channel_spelling                            # noqa: E402
from app import played                                      # noqa: E402
from app import etalon_live                                 # noqa: E402
from app import mojibake                                    # noqa: E402
from app import viewer                                      # noqa: E402
from app import etalon_prev                                 # noqa: E402
from app.parsers import get as parser_for                   # noqa: E402
from app.parsers import flashscore_mobi                     # noqa: E402
from app.parsers.flashscore_mobi import LOCALES as FS_LOCALES  # noqa: E402
from app.reference import Reference                         # noqa: E402

DEFAULT_DIR = ROOT / "recon" / "raw_live"
PLAN = ROOT / "data" / "crawl_plan.json"
#: итог прошлого удачного полного обхода — по нему судим, не просел ли этот
PREVIOUS = ROOT / "results" / "games.json"
#: игр меньше — прогон провальный (аудит 07.09, A4): под `--strict` код 2,
#: результат не коммитится. Порог — не меньше MIN_GAMES и не меньше половины
#: прошлого прогона С ТЕМ ЖЕ ОКНОМ: утро на 6 суток и вечер на 2 суток
#: сравниваются каждый со своим
MIN_GAMES = 100
DROP_SHARE = 0.5

#: книга 139: сколько разных команд у одного среза едет в итог сбора
BESIDE_CAP = 8

#: сайты без честного флага эфира: их парсеры считают эфиром первый показ
#: пары, но каждый день выгрузки парсится отдельно и соседних дней не видит.
#: Поздний показ той же пары из другого дня снимаем здесь.
REPEAT_GUESS_DOMAINS = {"trtspor.com.tr", "allente.no", "programetv.ro",
                        "oneplaysport.cz", "ert.gr", "rtrs.tv", "ipko.tv",
                        "trt.net.tr", "mediaklikk.hu", "sports.kz",
                        "movistarplus.es", "tv.orf.at",
                        "programme-tv.net", "rtl.de", "bbc.co.uk",
                        "beinsports.com.tr", "raspored.hrt.hr", "tv8.com.tr",
                        "tv.sport1.de", "raiplay.it", "trtavaz.com.tr", "tvpassport.com",
                        # novasports.gr выведен 22.09: (Ζ)/LIVE — честные
                        # пометки эфира и на будущих днях (ручка admin-ajax)
                        "jupiter.err.ee", "tvguidetonight.com.au",
                        # tv2.no: флаг `live` у сайта про «идёт сейчас»,
                        # а не про прямой эфир; atv признака не ставит
                        # вовсе
                        "tv2.no", "atv.com.tr",
                        # vsetv: признака эфира у сайта нет вовсе;
                        # у kolla.tv флаги live и repeat всегда пустые
                        "vsetv.com", "kolla.tv", "dagenstv.com",
                        # РТС признака эфира не ставит вовсе; у ΣΚΑΪ
                        # пометка LIVE — про эфир канала, а не про матч
                        "rts.rs", "skai.gr",
                        # Kanal 1 пишет «Vysielame» всем строкам подряд.
                        # port.hu выведен 06.10: флаги is_live_mp/is_repeat
                        # честные, строки без флагов разбор помечает
                        # live_guess (ветка hu-live — сливать её раньше)
                        "kanal1sport.sk", "webtv.sk",
                        # литовский телегид tv3.lt эфир не помечает
                        "tv3.lt",
                        # Al Kass: пометки эфира нет, большая часть
                        # сетки — повторы прошлых матчей
                        "alkass.net"}


def previous_counts(path: Path = PREVIOUS) -> dict[str, int]:
    """Сколько игр давали прошлые прогоны, по окнам: `{"2": 507, "6": 1300}`.
    Память едет в самом games.json (поле `по_окнам`) — отдельного файла нет."""
    try:
        prev = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    counts = {str(k): int(v) for k, v in (prev.get("по_окнам") or {}).items()
              if str(v).isdigit()}
    if prev.get("окно") and prev.get("игр"):
        counts[str(prev["окно"])] = int(prev["игр"])
    return counts


def previous_payload(path: Path = PREVIOUS) -> dict:
    """games.json прошлого полного сбора целиком (эталон, игры, просадки) —
    для сторожа эталона (`app/etalon_guard.py`); файла нет — пустой словарь."""
    try:
        prev = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return prev if isinstance(prev, dict) else {}


def silence_keys(payload: dict, previous: dict, parsed: dict, full: bool) -> list[dict]:
    """Книга 123 (сторож «канал замолчал», `app/silence.py`): дописывает в
    итог разбора счёт игр по каналам и записи о молчащих каналах.
    Правило 1: полный сбор (`full`) — счёт считается заново, тишина
    сверяется с прошлым сбором.
    Правило 2: дозабор и скан одной даты — оба ключа переносятся из прошлого
    сбора как есть (М5): неполный сбор тишину не судит и счёт не портит.
    Возвращает записи о молчащих каналах."""
    if full:
        payload[silence.COUNTS_KEY] = silence.channel_counts(payload.get("games") or [])
        # книга 215 (М7): «было» — только игры прошлого сбора, что ещё впереди
        # книга 216 (М8): и только в пределах окна этого сбора
        payload[silence.SILENT_KEY] = silence.check(payload[silence.COUNTS_KEY], previous, parsed,
                                                    now_utc=str(payload.get("собрано") or ""),
                                                    window_days=int(payload.get("окно") or 0))
        payload[silence.JUDGED_KEY] = str(payload.get("собрано") or "")        # М9
    else:
        payload[silence.COUNTS_KEY] = previous.get(silence.COUNTS_KEY) or {}
        payload[silence.SILENT_KEY] = previous.get(silence.SILENT_KEY) or []
        # книга 216 (М9): перенос — вместе с меткой сбора, который судил
        payload[silence.JUDGED_KEY] = str(previous.get(silence.JUDGED_KEY)
                                          or previous.get("собрано") or "")
    return payload[silence.SILENT_KEY]


def too_few(count: int, days: int, previous: dict[str, int]) -> str:
    """Почему прогон провальный по числу игр; пустая строка — норма."""
    floor, tail = MIN_GAMES, ""
    last = previous.get(str(days), 0)
    if last:
        floor = max(floor, int(last * DROP_SHARE))
        tail = f" (прошлый прогон с окном {days} сут. дал {last})"
    if count < floor:
        return f"::error::игр всего {count} — меньше порога {floor}{tail}"
    return ""


def plan_days(plan_path: Path) -> int:
    if not plan_path.exists():
        return 2
    return json.loads(plan_path.read_text(encoding="utf-8")).get("days", 2)


def source_settings(plan_path: Path) -> dict[str, dict]:
    """Пояс и список нужных каналов по каждому сайту — из плана обхода."""
    if not plan_path.exists():
        return {}
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    return {s["domain"]: {"tz": s.get("timezone"),
                          # книга 174 (Н6): множество, у которого `in` знает
                          # другое написание того же имени
                          "include": channel_spelling.Listed(s.get("include") or []),
                          # разбор, одолженный у другого сайта (23.09)
                          "parser": s.get("parser") or ""}
            for s in plan.get("sources", [])}


#: Насколько поздний показ ещё считаем повтором той же игры. Больше суток с
#: запасом — но заметно меньше, чем перерыв между первым и ответным матчем.
LATE_REPEAT = timedelta(hours=30)


# Пороги «показ в час матча или повтор» (repeat_after: футбол 3 ч, прочее 4 ч; REPEAT_DEPTH
# 60 ч, LIVE_NEAR ±3 ч, ROUND_SAME_TIME — заглушка тура) живут в
# `app/reference.py`: по ним же очередь «Вид спорта» отличает повтор от
# матча (`app/sport_question.py`). Смысл каждого — там.
from app.reference import (LIVE_NEAR, LIVE_SHOW_AFTER,  # noqa: E402
                           LIVE_SHOW_BEFORE, REPEAT_DEPTH,
                           ROUND_SAME_TIME, repeat_after)


def add_reference(programs: list, reference: list,
                  reference_full: list | None) -> None:
    """Строки справочника → эталон. `reference` — кортежи (дом, гости,
    киевское время) для сверки футбольного live; `reference_full` — полные
    записи flashscore (с fs_id) для games.json (None — не нужен)."""
    from zoneinfo import ZoneInfo as _Z
    for prg in programs:
        pair = (prg.match_raw or "").strip()
        if " - " not in pair or prg.start is None:
            continue
        home, _, away = pair.partition(" - ")
        begin = prg.start.astimezone(_Z("Europe/Kyiv"))
        # live-подтверждение остаётся футбольным: правила про повторы
        # топ-лиг и порог rich считают только футбол
        if prg.sport_raw in ("Soccer", ""):
            reference.append((home.strip(), away.strip(), begin))
        # полный эталон уезжает в games.json: по нему импорт закрепляет
        # канонические английские имена (app/canon.py); с 6б в нём и
        # баскетбол с теннисом
        if reference_full is not None:
            reference_full.append({
                "sport": {"Basketball": "B",
                          "Tennis": "T"}.get(prg.sport_raw, "F"),
                "home": home.strip(), "away": away.strip(),
                "league": (prg.league_raw or "").strip(),
                "fs_id": (prg.extra or {}).get("fs_id", ""),
                "start_kyiv": begin.strftime("%Y-%m-%dT%H:%M"),
                # книга 186, Ж4: идущий матч, начало которого неизвестно
                # (стоит время разбора), — пометка едет в итог сбора
                **({etalon_live.NO_CLOCK: True}
                   if (prg.extra or {}).get(etalon_live.NO_CLOCK) else {}),
            })


def local_reference(reference_full: list) -> dict:
    """Местные написания пар эталона (поле `names`: `{"hu": [дом, гости]}`)
    для сверки угаданного эфира, по дням: `{дата: [(дом, гости, время,
    письменность, вид спорта)]}`. Написание, совпавшее с английским или с
    уже взятой локалью, не повторяем: проверка идёт на каждую строку."""
    from app.canon import _SCRIPT_OF_LANG, local_pairs
    по_дням: dict = {}
    for rec in reference_full:
        try:
            when = datetime.strptime(rec["start_kyiv"], "%Y-%m-%dT%H:%M") \
                .replace(tzinfo=daytime.KYIV)
        except (KeyError, ValueError):
            continue
        seen = {(rec.get("home") or "", rec.get("away") or "")}
        # пометки пола и возраста — уже наши: «Italia D» → «Italia W» (13.10)
        for lang, home, away in local_pairs(rec):
            if (home, away) in seen:
                continue
            seen.add((home, away))
            по_дням.setdefault(when.date(), []).append(
                (home, away, when, _SCRIPT_OF_LANG.get(lang, "lat"),
                 rec.get("sport") or "F"))
    return по_дням


def in_local_reference(home: str, away: str, start, sport: str,
                       по_дням: dict) -> bool:
    """Пара строки есть среди местных написаний эталона: та же письменность
    (греческое — с греческим, латиница — с латиницей), тот же вид спорта,
    в пределах ±`LIVE_NEAR`, обе команды, в любом порядке."""
    return local_reference_time(home, away, start, sport, по_дням) is not None


def local_reference_time(home: str, away: str, start, sport: str,
                         по_дням: dict):
    """Начало матча по эталону для строки (местные написания, правила
    `in_local_reference`): ближайшее к строке, None — эталон пары не знает."""
    from app.canon import _script
    script = _script(f"{home} {away}")
    день = start.date()
    best = None
    for д in (день - timedelta(days=1), день, день + timedelta(days=1)):
        for h, a, t, sc, sp in по_дням.get(д, []):
            if sc != script or sp != sport or abs(start - t) > LIVE_NEAR:
                continue
            if (names.same_team(home, h) and names.same_team(away, a)) \
                    or (names.same_team(home, a) and names.same_team(away, h)):
                if best is None or abs(start - t) < abs(start - best):
                    best = t
    return best


#: Книга 189: два матча одной пары по эталону — РАЗНЫЕ матчи, если их начала
#: дальше друг от друга, чем столько (чемпионат 30.11 и кубок 03.12 у
#: Universitatea Craiova — Dinamo). Показ сверяется только с показами своего
#: матча: ближе полусуток одна пара дважды не играет
MATCH_APART = timedelta(hours=12)

#: показы одной пары у сайта, начавшиеся почти одновременно (разные каналы
#: одного вещателя ведут один эфир) — одинаково близки к матчу
SAME_SHOW = timedelta(minutes=15)


def _channel_of(r) -> str:
    """Канал строки для правила 4 `nearest_shows` — как написан на сайте."""
    program = getattr(r, "program", None)
    return " ".join((getattr(program, "channel_raw", "") or "").lower().split())


def _title_of(r) -> str:
    """Заголовок передачи для правила 4 `nearest_shows` — как на сайте."""
    program = getattr(r, "program", None)
    return " ".join((getattr(program, "title", "") or "").lower().split())


def _extra(r) -> dict:
    """Пометки разбора у строки (`program.extra`); нет — заводим."""
    program = getattr(r, "program", None)
    if program is None:
        return {}
    if getattr(program, "extra", None) is None:
        program.extra = {}
    return program.extra


def nearest_shows(found: list, kickoff_of, guessed_of,
                  key_of=None) -> tuple[list, list]:
    """Эфир — показ, ближайший к началу матча (13.10, вопрос владельца:
    Италия W — Беларусь W). У сайта без честного флага одна пара бывает
    дважды рядом с матчем: Rai Sport в 17:25 крутил запись ПЕРВОГО матча
    («Bielorussia - Italia»), а Rai 2 в 19:05 — живой ответный (эталон
    19:15). Правила списком:
    1. В группы идут все эфирные показы с началом матча по эталону
       (`kickoff_of`) — и честные, и угаданные; СНИМАЮТСЯ только угаданные
       (`guessed_of`): честная пометка сайта главнее. До 20.10 честные в
       группы не попадали, и угаданная эталоном студия «Før HB Køge -
       Brøndby IF» 19:30 на TV 2 Sport жила рядом с честным эфиром 19:55 и
       склеивалась с ним (проверка перед выкладкой, сбор #301).
    2. Пара у сайта — `key_of`, по умолчанию `show_key` (команды в любом
       порядке, вид спорта); разбор передаёт ключ по матчу эталона, когда
       тот известен: у студии и у эфира того же матча имена разные.
    3. Из показов пары живой — ближайший к началу матча; показы, начавшиеся
       не дальше `SAME_SHOW` от него, — тоже (одновременный эфир на двух
       каналах). Остальные — записи.
    4. (25.10, Al Kass: Eight начал в 17:00 трансляцию матча 17:30, который
       One начал в 17:30 — Eight снимался как запись.) Если и лучший показ
       угадан (у сайта честного флага нет), то ТА ЖЕ ПЕРЕДАЧА (одинаковый
       заголовок) на ДРУГОМ канале, начатая в окне эфира — от
       `LIVE_SHOW_BEFORE` до начала матча до `LIVE_SHOW_AFTER` после (как у
       `Reference.confirm`), — тот же эфир на соседнем канале, не запись;
       оба показа помечаются `extra["same_show"]`, и фильтр позднего показа
       (`late_show`) их не трогает. Другой заголовок — другая передача:
       предматчевая студия movistar «La Casa del Fútbol Previa: Sevilla -
       Osasuna» 21:30 перед «LALIGA EA SPORTS: Sevilla - Osasuna» 21:54 —
       и на том же канале M+ LALIGA, и на соседнем M+ LALIGA HDR (две
       проверки на сборе #339) — запись, как в правиле 3. Показ раньше окна
       (Rai Sport 17:25 при матче 19:15) — запись. При ЧЕСТНОМ лучшем
       показе правило не действует: угаданная студия 19:30 рядом с честным
       эфиром 19:55 — запись (правило 1).
    5. (книга 189, жалоба владельца 28.11: кубковый Universitatea Craiova —
       Dinamo 03.12 снимался из-за показа матча чемпионата 30.11.) Показы
       пары сравниваются только внутри ОДНОГО матча эталона: показы, чьи
       начала матча (`kickoff_of`) разошлись больше чем на `MATCH_APART`,
       — показы разных матчей, каждый судится в своей группе
       (`_by_match`).
    Возвращает (оставленные, снятые с текстом причины)."""
    key_of = key_of or show_key
    groups: dict[tuple, list] = {}
    for item in found:
        domain, r = item
        kick = kickoff_of(r)
        if kick is not None:
            groups.setdefault(key_of(domain, r), []).append(
                (abs(r.start_kyiv - kick), item, kick))
    drop: dict[int, str] = {}
    for rows in (part for group in groups.values() for part in _by_match(group)):   # 5
        if len(rows) < 2:
            continue
        best = min(rows, key=lambda x: x[0])
        best_guessed = guessed_of(best[1][0], best[1][1])
        best_channel = _channel_of(best[1][1])
        best_title = _title_of(best[1][1])
        for gap, item, kick in rows:
            if not guessed_of(item[0], item[1]):
                continue                      # честный эфир не снимаем
            if abs(item[1].start_kyiv - best[1][1].start_kyiv) <= SAME_SHOW:
                continue                      # правило 3: одновременный эфир
            if best_guessed and _channel_of(item[1]) != best_channel \
                    and _title_of(item[1]) == best_title \
                    and -LIVE_SHOW_AFTER <= kick - item[1].start_kyiv \
                    <= LIVE_SHOW_BEFORE:
                for r in (item[1], best[1][1]):   # правило 4: тот же эфир
                    _extra(r)["same_show"] = True
                continue
            drop[id(item)] = (
                f"у сайта есть показ ближе к началу матча "
                f"({kick.strftime('%d.%m %H:%M')}): "
                f"{best[1][1].start_kyiv.strftime('%d.%m %H:%M')}")
    kept = [item for item in found if id(item) not in drop]
    gone = [(item, drop[id(item)]) for item in found if id(item) in drop]
    return kept, gone


def _by_match(rows: list) -> list[list]:
    """Книга 189, правило 5 `nearest_shows`: показы пары у сайта — по матчам
    эталона. `rows` — (разрыв до начала матча, показ, начало матча); показы
    идут в одну часть, пока начала их матчей не дальше `MATCH_APART` друг
    от друга (по порядку начал)."""
    parts: list[list] = []
    for row in sorted(rows, key=lambda x: x[2]):
        if parts and row[2] - parts[-1][-1][2] <= MATCH_APART:
            parts[-1].append(row)
        else:
            parts.append([row])
    return parts


def mark_borrowed(programs: list, borrowed: str) -> None:
    """Строка помнит одолженный разбор (`parsers.get(domain, borrowed)`):
    он пишет свои пометки на СВОЁМ языке — датский разбор tvsporten.dk у
    шведского tvmatchen.nu и финского tvmatsit.com ставит эфиру «direkte».
    Язык разбора добавляется к языку сайта (`pipeline.classify`, книга 084;
    сравнение на сборе #343: 19 потерь без этого)."""
    if not borrowed:
        return
    for p in programs:
        if getattr(p, "extra", None) is None:
            p.extra = {}
        p.extra.setdefault("borrowed", borrowed)


#: канал похож на спортивный — по слову в имени (сито очереди «Вид спорта»)
_SPORTY_CHANNEL = re.compile(r"sport|спорт|ספורט|deportes|esporte", re.I)


#: спортивный источник: доля строк с парой, у которых вид спорта нашёлся
SPORTY_SHARE = 0.8
#: …и не меньше стольких строк с парой, чтобы доля что-то значила
SPORTY_LEAST = 10


def sporty_sites(maybe: list) -> set[str]:
    """Сайты — спортивные вещатели: среди их строк с парой вид спорта нашёлся
    почти у всех (`SPORTY_SHARE` при ≥ `SPORTY_LEAST` строк) — Al Kass,
    movistar, Sport Klub. У общего телегида (raiplay, tvheute, hrt) доля
    мала: там строка с парой и «турниром» — чаще сериал («Il Paradiso delle
    Signore»), новости («NACHRICHTEN») или детская передача («Mališani»).
    Первый же сбор правилом 3 без этого сита положил владельцу в очередь
    161 такую строку (25.10 вечер)."""
    всего: dict[str, int] = {}
    решено: dict[str, int] = {}
    for domain, r in maybe:
        key = _bare_domain(domain)
        всего[key] = всего.get(key, 0) + 1
        if r.ok:
            решено[key] = решено.get(key, 0) + 1
    return {key for key, n in всего.items()
            if n >= SPORTY_LEAST and решено.get(key, 0) / n >= SPORTY_SHARE}


def worth_asking(domain: str, r, sporty: set | None = None) -> bool:
    """Строка с парой и временем, которой вид спорта не дали ни склейка, ни
    эталон, ни израильский мост, — отдать человеку (очередь «Вид спорта») или
    снять молча? Правило владельца 04.09: не убивать молча. Но без сита в
    очередь ехали 1543 строки — передачи BBC, скачки, биржевые сводки, —
    поэтому спрашиваем только про похожее на спорт. Правила списком:
    1. в имени канала есть слово «sport» (и его переводы) — спросить;
    2. строка выглядит израильской (`canon.looks_israeli`: клубы и лиги
       Израиля) — спросить;
    3. (25.10, Al Kass: «Gulf U-17 Cup: Egypt - Kuwait» на каналах One, Four,
       Eight — слова «sport» в именах нет) сайт — спортивный вещатель
       (`sporty_sites`), он сам назвал турнир (`league_raw`), и пара команд
       прочитана — спросить: это соревнование, которого словарь ещё не
       знает, а не передача. У общего телегида «турнир» — рубрика или
       название сериала, его не спрашиваем (25.10 вечер: 161 лишняя строка);
    4. иначе — снять молча, как раньше."""
    program = r.program
    if _SPORTY_CHANNEL.search(program.channel_raw or ""):
        return True
    if canon.looks_israeli({"home": r.home, "away": r.away,
                            "league": r.league or program.league_raw or ""}):
        return True
    return bool(_bare_domain(domain) in (sporty or set())
                and (program.league_raw or "").strip() and r.home and r.away)


def reference_index(reference: list) -> dict:
    """Эталон, разложенный по дням: перебирать 5 тысяч записей на каждую
    строку слишком долго."""
    по_дням: dict = {}
    for r in reference or []:
        try:
            when = datetime.fromisoformat(r.get("start_kyiv") or "")
        except ValueError:
            continue
        по_дням.setdefault(when.date(), []).append((r, when))
    return по_дням


def round_placeholder(ref: dict, when, индекс: dict) -> bool:
    """Время записи эталона — заглушка тура: у её лиги в этот день не меньше
    `ROUND_SAME_TIME` матчей ровно в эту минуту (flashscore ставит весь тур
    на одно время, пока лига не назначила его по матчам)."""
    league = ref.get("league") or ""
    if not league:
        return False
    same = sum(1 for r, t in индекс.get(when.date(), [])
               if t == when and (r.get("league") or "") == league)
    return same >= ROUND_SAME_TIME


def site_said_live(game) -> bool:
    """У игры есть строка, которую эфиром пометил сам сайт (`site_flag` =
    live, ставит `parsers.site_says`), а не угадал разбор."""
    from app.parsers import SITE_FLAG, SITE_LIVE
    return any((getattr(getattr(e.payload, "program", None), "extra", None)
                or {}).get(SITE_FLAG) == SITE_LIVE for e in game.entries)


def played_before(home: str, away: str, league: str, start,
                  индекс: dict, site_live: bool = False,
                  sport: str = "") -> dict | None:
    """Запись эталона, повтором которой является показ, или None.

    Правила по порядку:

    1. Соперник ещё не назван («Francia — TBC») — судить не по чему: по
       одной стороне легко принять показ за повтор прошлого матча команды.
    2. Та же пара есть в эталоне в пределах ±`LIVE_NEAR` от строки — строка
       показывает этот матч вживую, это не повтор, даже если та же пара
       встречалась и раньше (сбор #205: эталон держал Instituto — Boca
       Juniors и 09.10, и 10.10, и живой эфир 10.10 снимался «записью»).
    3. Та же пара в эталоне раньше строки на `repeat_after`…`REPEAT_DEPTH`
       (футбол 3–60 ч, баскетбол и теннис 4–60 ч) — матч уже сыгран, показ
       — повтор. Раньше — тот же матч в своём окне (студия, разброс
       сеток), больше шестидесяти — уже новая встреча тех же команд.
    4. Исключение из правила 3: сайт сам пометил показ эфиром (`site_live`),
       а время эталона — заглушка тура (`round_placeholder`). Тогда прав,
       скорее всего, сайт: Arena (tvarenasport.ba) ставит Sloga — Zrinjski
       на вс 11.10 16:00 «Uživo», а flashscore держит весь тур WWIN liga на
       сб 10.10 18:00 (самопроверка #205, 06.10).
    """
    if not индекс or not start:
        return None
    if names.is_placeholder(home) or names.is_placeholder(away):
        return None                                          # правило 1
    # эталон лежит в наивном киевском времени, а время строки — со смещением;
    # сравнивать их напрямую нельзя (обход 11.09 упал именно на этом)
    start = start.replace(tzinfo=None)
    день = start.date()

    def same_pair(r) -> bool:
        # вид спорта игры известен — матч эталона другого вида не в счёт:
        # баскетбольное дерби тех же клубов через 3 ч после футбольного —
        # не повтор футбола (независимая проверка 12.10)
        if sport and (r.get("sport") or "F") != sport:
            return False
        пара = {"home": home, "away": away, "league": league,
                "sport": r.get("sport", "F")}
        return canon._pair_score(пара, r) >= names.SIMILAR_ENOUGH

    for д in (день - timedelta(days=1), день, день + timedelta(days=1)):
        for r, when in индекс.get(д, []):
            if abs(start - when) <= LIVE_NEAR and same_pair(r):
                return None                                  # правило 2
    for д in (день, день - timedelta(days=1), день - timedelta(days=2)):
        for r, when in индекс.get(д, []):
            if repeat_after(r.get("sport", "F")) < start - when <= REPEAT_DEPTH \
                    and same_pair(r):
                if site_live and round_placeholder(r, when, индекс):
                    continue                                 # правило 4
                return r                                     # правило 3
    return None


def already_played(home: str, away: str, start, индекс: dict) -> bool:
    """Этот матч уже сыгран — значит показ является повтором
    (правила — `played_before`)."""
    return played_before(home, away, "", start, индекс) is not None


def drop_reference_repeats(games: list, reference: list) -> tuple[list, list]:
    """Снять показы матчей, которые УЖЕ сыграны.

    Канал крутит запись: `Fenerbahçe - AS Řím` стоит в сетке 11.09 в 10:00,
    а сам матч по flashscore был 10.09 в 19:45. Это не расписание, а повтор
    — на витрину он не идёт (разбор владельца 10.09: из 485 нерешённых строк
    67 оказались именно такими, в основном oneplaysport.cz и beIN).

    Матч эталона ПОЗЖЕ строки не трогаем: это либо анонс будущей игры, либо
    расхождение дат у сайта — другой случай, отдельный разбор. Правила —
    `played_before`. Возвращает (оставленные игры, [(снятая игра, запись
    эталона)]) — снятое уходит в журнал поимённо.
    """
    if not reference:
        return games, []
    # индекс по дню: перебирать 5 тысяч записей на каждую игру слишком долго
    по_дням = reference_index(reference)
    оставили, снятые = [], []
    for g in games:
        матч = played_before(g.home, g.away, g.first.league or "", g.start,
                             по_дням, site_live=site_said_live(g),
                             sport=g.sport or "")
        if матч is None:
            оставили.append(g)
        else:
            снятые.append((g, матч))
    return оставили, снятые


def drop_late_repeats(games: list) -> tuple[list, list]:
    """Убрать поздние повторы, которые видно только по соседнему сайту.

    Сайт без честного флага эфира помечает эфиром свой самый ранний показ
    пары. Но матч мог пройти ещё раньше — и это видно по другому источнику:
    01.09 `Barcelona - Rayo Vallecano` попал в ленту четыре раза (00:30,
    05:00, 09:45, 13:00), хотя игра была накануне вечером.

    Поэтому уже после склейки смотрим: если та же пара с тем же видом спорта
    была раньше (в пределах 30 часов, чтобы не снести ответный матч через
    неделю), а поздняя запись целиком собрана из «угаданных» источников —
    это повтор, в ленту он не идёт.

    Возвращает (оставленные, [(снятая игра, та же пара раньше)]).
    """
    kept: list = []
    removed: list = []
    for game in sorted(games, key=lambda g: g.start):
        guessed_only = all(guessed(e.source, e.payload) for e in game.entries)
        # две сессии одного турнира в день — не повтор: у сведённой
        # трансляции («ATP Beijing») имя одно на весь турнир (04.10)
        if game.first.away == broadcast.SESSION:
            kept.append(game)
            continue
        earlier = next((e for e in kept if _looks_repeat(e, game)), None) \
            if guessed_only else None
        if earlier is not None:
            removed.append((game, earlier))
            continue
        kept.append(game)
    return kept, removed


#: окно «в одно время»: начала двух игр на одном канале ближе этого — канал
#: не может показывать обе (футбольный матч идёт два часа)
МУЛЬТИКАСТ_ОКНО = timedelta(minutes=15)
#: каналы-исключения из мультикаста — в данных, не в коде (книга 088)
MULTICAST_KEEP_FILE = ROOT / "data" / "multicast_keep.json"


def multicast_keep(path: Path | None = None) -> set[tuple[str, str]]:
    """Пары (сайт, канал), которые мультикаст не трогает (`data/
    multicast_keep.json`, правило 5 `drop_multicast`). Нет файла — пусто."""
    try:
        data = json.loads((path or MULTICAST_KEEP_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {((x.get("сайт") or "").strip().lower().removeprefix("www."),
             (x.get("канал") or "").strip())
            for x in data.get("каналы") or [] if isinstance(x, dict)}


def drop_multicast(games: list, keep: set | None = None) -> tuple[list, list]:
    """Мультикаст — не канал игры (владелец 22.10.2026: «не может один канал
    показывать сразу 3 игры, а если и так — это мультикаст, мультикаст не
    интересен»; #7453/#7452/#7274 — OneSoccer у четырёх матчей CPL 25.10 в
    одно время: на canpl.ca это приложение, а не канал).

    Правила по порядку:
    1. Судим по одному сайту и одному каналу: разные сайты, давшие одному
       каналу разные игры, — спор сайтов, а не мультикаст.
    2. Две и больше РАЗНЫХ игр с парой, начала которых у этого канала ближе
       `МУЛЬТИКАСТ_ОКНО`, — мультикаст: строки этого канала этого сайта у
       всех таких игр снимаются.
    3. Трансляции турниров без пары (`broadcast.SESSION`, «ATP Lyon —
       tournament») не в счёт: канал тенниса меняет корты.
    4. Игра, у которой не осталось строк, уходит целиком; прочие каналы
       игры остаются.
    5. Каналы-исключения (`keep`, по умолчанию `data/multicast_keep.json`,
       слово владельца 26.10: Canal 11 у canal11.pt) не снимаются вовсе.

    Возвращает (игры, [(игра, снятая строка, сколько игр разом)])."""
    if keep is None:
        keep = multicast_keep()
    by_channel: dict = {}
    for game in games:
        if game.first.away == broadcast.SESSION:                 # правило 3
            continue
        for e in game.entries:
            if ((e.source or "").lower().removeprefix("www."), e.channel) in keep:
                continue                                         # правило 5
            by_channel.setdefault((e.source, e.channel), []).append((game, e))
    drop: dict = {}                                     # id(entry) → сколько
    for (source, channel), items in by_channel.items():          # правило 1
        for game, e in items:
            same = {id(g) for g, x in items
                    if g is not game and abs(x.start - e.start) <= МУЛЬТИКАСТ_ОКНО}
            if same:                                             # правило 2
                drop[id(e)] = len(same) + 1
    removed: list = []
    kept: list = []
    for game in games:
        removed += [(game, e, drop[id(e)]) for e in game.entries if id(e) in drop]
        game.entries = [e for e in game.entries if id(e) not in drop]
        if game.entries:                                         # правило 4
            kept.append(game)
    return kept, removed


#: книга 152: имя фильтра в журнале снятого (ключ «снято» в games.json)
СНЯТО_ВТОРАЯ_ЧАСТЬ = "вторая строка того же канала у той же игры"


def one_row_per_channel(games: list) -> tuple[list, list]:
    """Книга 152: канал одного сайта стоит у игры ОДИН раз.

    Находка 16.11: digisport.ro пишет матч двумя строками — первый тайм
    `14:30 LIVE Liga a 2-a: Bihor Oradea-Gloria Bistrita`, вставка новостей
    `15:15 Stirile Digi Sport`, второй тайм `15:30 LIVE` с тем же заголовком.
    Обе строки сайт пометил эфиром, обе в окне склейки — и Digi Sport 1
    стоял у игры дважды, второй раз со сдвигом +60 минут. Замер по витрине
    сбора #491 (игры с парой), лишних строк 31: digisport.ro 12 (таймы
    через 60–65 мин), tvmatsit.com 8 (блоки по два часа), sporttv.pt 3
    (блоки по два часа), dr.dk 2 (таймы через 55–60 мин), novasports.gr 2
    (30 и 120 мин), sport5.co.il 2 (две строки в одну минуту с разными
    подписями), teleman.pl 1, tv24.co.uk 1; в сборе #475 ещё rtcg.me.

    Правила по порядку:
      1. Судим внутри одной игры по одному сайту и одному каналу. Разные
         сайты про один канал не сравниваем.
      2. Трансляции турниров без пары (`broadcast.SESSION`) не трогаем: у
         турнира в день несколько сессий, это разные показы (как в
         `drop_late_repeats` и `drop_multicast`).
      3. Строк такого канала у игры две и больше — остаётся самая ранняя:
         начало трансляции, как его пишет сайт. Самая ранняя строка игры
         поэтому остаётся всегда, и время начала игры не меняется.
      4. Остальные строки канала — продолжение той же трансляции (второй
         тайм, вторая часть после вставки) либо её повтор: они снимаются и
         идут в журнал. Игра и канал у игры остаются.

    Возвращает (игры, [(игра, снятая строка, оставленная строка)])."""
    removed: list = []
    for game in games:
        if game.first.away == broadcast.SESSION:                 # правило 2
            continue
        groups: dict = {}
        for e in game.entries:                                   # правило 1
            groups.setdefault((_bare_domain(e.source), e.channel), []).append(e)
        drop: set[int] = set()
        for rows in groups.values():
            if len(rows) < 2:
                continue
            keep = min(rows, key=lambda e: e.start)              # правило 3
            for e in rows:                                       # правило 4
                if e is not keep:
                    drop.add(id(e))
                    removed.append((game, e, keep))
        if drop:
            game.entries = [e for e in game.entries if id(e) not in drop]
    return games, removed


def unique_rows(found: list) -> tuple[list, int]:
    """Строки без копий: одна передача сайта — (домен, канал, начало,
    заголовок) — одна строка, сколько бы его страниц её ни показали.

    Копии бывают законные: страницы дней перекрываются (dr.dk: передача
    01:50 есть и на странице 09.10, и на 10.10), а адрес `/schedule` у
    diemaxtra — копия Diema Sport (самопроверка #205, 06.10). Без этого у
    игры было два одинаковых канала. Возвращает (строки, сколько убрано)."""
    seen: set = set()
    out: list = []
    for domain, r in found:
        key = ((domain or "").removeprefix("www."), r.program.channel_raw,
               r.start_kyiv, r.program.title)
        if key in seen:
            continue
        seen.add(key)
        out.append((domain, r))
    return out, len(found) - len(out)


#: имена фильтров повторов в журнале снятого (ключ «снято» в games.json)
СНЯТО_ОЧЕРЕДЬ = "очередь: матч уже сыгран"
#: книга 112: название лиги есть у нескольких видов спорта («Superliga» —
#: и футбол, и баскетбол), эталон искали во всех — пары нет ни в одном
СНЯТО_СПОРНАЯ_ЛИГА = ("лига есть в нескольких видах спорта, "
                      "пары нет в эталоне ни одного из них")
#: меньше стольких матчей в эталоне — эталон беден, по нему не снимаем
ЭТАЛОН_БОГАТ = 100
СНЯТО_ПОЗДНИЙ_ПОКАЗ = "поздний показ у сайта без флага"
СНЯТО_НЕ_БЛИЖАЙШИЙ = "показ пары дальше от матча, чем другой показ у сайта"
СНЯТО_НЕТ_В_ЭТАЛОНЕ = "угаданный эфир без эталона"
#: полная программа канала у другого сайта в это время — другое (книга 085)
СНЯТО_ЧУЖАЯ_СЕТКА = "полная программа канала у другого сайта: в это время там другое"
СНЯТО_НЕТ_В_ЭТАЛОНЕ_БТ = "угаданный эфир без эталона (баскет/теннис)"
СНЯТО_ГРЯЗНЫЕ_МИНУТЫ = "угаданный эфир не на ровной минуте"
#: книга 241: показ матча с парой, а турнира строки в эталоне этих дней нет.
#: Начало имени — как у `store.СНЯТО_ЗАПИСЬ`: по нему заливка гасит отметку,
#: заведённую из этой строки раньше
СНЯТО_ТУРНИР_НЕ_ИДЁТ = "запись: турнир строки сейчас не идёт"
#: заставка перед матчем: эфирный блок начинается за столько минут до
#: начала по эталону — и «нечётная» минута тогда не признак записи
#: (сбор #249: movistarplus ставит ЛЧ на 19:38/21:53 при начале 19:45/22:00,
#: Liga Endesa — за 9 мин, mediaklikk M4 Sport — за 2–3 мин; а студия
#: «Previa Euroliga» — за 14 мин, это не эфир; книга 050)
ЗАСТАВКА = timedelta(minutes=10)


def odd_minute_record(start: datetime, kickoff: datetime | None) -> bool:
    """Угаданный эфир на «грязной» минуте — запись? Правила по порядку:
    1. начало на :00/:05/…/:55 — не запись (прямые трансляции так стоят);
    2. показ за 0–ЗАСТАВКА до начала ТОГО ЖЕ матча по эталону — заставка
       перед эфиром, не запись (сбор #249: 12 живых ЛЧ/ЛЕ/Liga Endesa у
       movistarplus и 8 матчей M4 Sport у mediaklikk снимались);
    3. иначе — запись: повтор стартует, где кончился прошлый блок
       (`Man Utd - Ipswich` в 00:17 у movistarplus, владелец 02.09)."""
    if start.minute % 5 == 0:
        return False
    if kickoff is not None and timedelta(0) <= kickoff - start <= ЗАСТАВКА:
        return False
    return True
СНЯТО_СЫГРАН = "повтор по flashscore: матч уже сыгран"
#: книга 180: матч сыгран больше 60 часов назад — помнит память сборов
СНЯТО_СТАРЫЙ_ПОВТОР = "повтор: матч сыгран несколько дней назад"
СНЯТО_ПОЗДНИЙ_ПОВТОР = "поздний повтор: пара была раньше у другого сайта"
СНЯТО_МУЛЬТИКАСТ = "мультикаст: канал сайта показывает несколько игр разом"


def contested_league(r, спорные: dict) -> set:
    """Книга 112: виды спорта, у которых есть лига с названием этой строки;
    пусто — название не спорное. Смотрим лигу строки, сырую лигу и рубрику
    сайта, каждую — как есть и без хвостов тура и сезона (`leagues.clean`)."""
    program = r.program
    for name in (getattr(r, "league", ""), program.league_raw,
                 program.sport_raw):
        for form in (name or "", leagues.clean(name or "")):
            key = " ".join(form.lower().split())
            if key and key in спорные:
                return set(спорные[key])
    return set()


def honest_live(domain: str, r) -> bool:
    """Книга 113, К1: сайт САМ пометил строку прямым эфиром. Пометка есть
    (`live_marker`), это не слово эталона и эфир не угадан программой."""
    marker = getattr(r, "live_marker", "") or ""
    return bool(marker) and marker != pipeline.REFERENCE_MARKER \
        and not guessed(domain, r)


#: книга 117: строка старше стольких суток от сегодняшнего дня (по Киеву)
#: отбрасывается сразу. Вчерашний день остаётся: ночной матч начался до
#: полуночи и ещё идёт, а фильтры повторов смотрят вчерашние показы
PAST_DAYS = 1


def drop_past(programs: list, today) -> tuple[list, int]:
    """Книга 117 (слово владельца 14.11.2026: «зачем нам прошедшие, нам нужно
    только которые будут или идут»; повод — tring.al держит на странице
    календаря матчи с 1 мая, 667 строк). Правила:
    1. строка с днём начала (по Киеву) раньше вчерашнего — отбрасывается;
    2. вчерашняя, сегодняшняя и будущая — остаются;
    3. строка без времени — остаётся (её судьбу решает отсев, как раньше).
    Возвращает (оставшиеся строки, сколько отброшено)."""
    edge = today - timedelta(days=PAST_DAYS)
    kept = []
    for program in programs:
        start = daytime.to_kyiv(getattr(program, "start", None))
        if start is not None and start.date() < edge:
            continue
        kept.append(program)
    return kept, len(programs) - len(kept)


def long_past(r, now: datetime | None = None) -> bool:
    """Книга 113: игра началась больше трёх часов назад (или времени нет) —
    на витрину ей уже незачем (`unconfirmed.KEEP_HOURS`)."""
    from app import unconfirmed
    start = getattr(r, "start_kyiv", None)
    if start is None:
        return True
    now = now or datetime.now(start.tzinfo)
    return start < now - timedelta(hours=unconfirmed.KEEP_HOURS)


def unconfirmed_row(domain: str, r, виды: set) -> dict:
    """Книга 113: строка для красной строки витрины (ключ «без_эталона» в
    games.json; читает `app/unconfirmed.py`)."""
    program = r.program
    return {"домен": domain, "канал": program.channel_raw or "",
            "home": r.home, "away": r.away,
            "league": r.league or program.league_raw or "",
            "start_kyiv": (r.start_kyiv.strftime("%Y-%m-%dT%H:%M")
                           if r.start_kyiv else ""),
            "raw_title": (program.title or "")[:200],
            "url": (program.source_url or "")[:500],
            "виды": sorted(виды)}


def removed_row(фильтр: str, domain: str, r, почему: str) -> dict:
    """Строка, снятая фильтром повторов, — поимённо для журнала разбора
    (принцип владельца «ничто не теряется молча»). `r` — строка отсева
    (`.program`, `.start_kyiv`)."""
    program = getattr(r, "program", None)
    when = getattr(r, "start_kyiv", None)
    return {"фильтр": фильтр, "домен": domain,
            "канал": getattr(program, "channel_raw", "") or "",
            "заголовок": (getattr(program, "title", "") or "")[:200],
            "start_kyiv": when.strftime("%Y-%m-%dT%H:%M") if when else "",
            "почему": почему}


def sport_key(имя: str) -> tuple:
    """Ключ команды для правила «вид спорта по командам»: чтение имени
    ВМЕСТЕ с полом и возрастом («Mechelen W» — другая команда, чем
    «Mechelen», и вид спорта у них может быть разный)."""
    return ((names.readings(имя) or ("",))[0], names.category(имя))


def country_pairs(reference: list[dict]) -> dict:
    """Пары сборных эталона за всё его окно: {две страны} → виды спорта, в
    которых эталон знает матч этих стран (пол и возраст не в счёт)."""
    out: dict[frozenset, set] = {}
    for ref in reference:
        pair = frozenset((names.country_of(ref.get("home") or ""),
                          names.country_of(ref.get("away") or "")))
        if len(pair) == 2 and "" not in pair:
            out.setdefault(pair, set()).add(ref.get("sport") or "F")
    return out


def sport_by_teams(home: str, away: str, однозначные: dict,
                   пары_стран: dict | None = None) -> str:
    """Вид спорта строки по КОМАНДАМ, без оглядки на время: клуб играет в
    одном виде спорта. `однозначные` — ключ команды (`sport_key`) → буква
    вида, только для команд с одним видом; `пары_стран` — пары сборных
    эталона (`country_pairs`). Правила:

      1. обе стороны должны быть известны и сойтись в одной букве — по одной
         стороне не решаем;
      2. (книга 106) сборная — не клуб: она играет во всех видах спорта
         сразу. Если ОБЕ стороны — страны из справочника
         (`names.country_of`), по командам не решаем (одна — это клуб-тёзка:
         «Andorra — Tenerife» — баскетбол Испании). Решает пара: эталон
         знает матч этих двух стран в своём окне и только в одном виде
         спорта («Argentina - Uruguay», товарищеский: его повторы у movistar
         — футбол, дальше их снимут фильтры записей) → этот вид; не знает —
         правило молчит. Матч НАШЕГО вида у сборных
         эталон знает по паре и времени (весь мировой футбол, баскетбол и
         теннис дня — шаг «по эталону flashscore»); пары там нет — это
         другой вид или запись: «Francie - JAR», «Wales - Nový Zéland» на
         Nova Sport — регби, а по командам вышли бы футболом, раз справочник
         стран теперь знает и ЮАР, и Новую Зеландию (проверка GitHub 13.11).
         Такая строка идёт владельцу в очередь «Вид спорта», как и раньше.

    Пусто — не решено."""
    страны = [names.country_of(имя or "") for имя in (home, away)]
    if all(страны):
        виды = (пары_стран or {}).get(frozenset(страны), set())
        return next(iter(виды)) if len(виды) == 1 else ""
    буквы = {однозначные.get(sport_key(имя or "")) for имя in (home, away)}
    if len(буквы) != 1 or None in буквы:
        return ""
    return буквы.pop()


def sift(rows: list, keep, снято: list, фильтр: str, почему: str) -> list:
    """Оставить строки `(сайт, строка)`, для которых `keep(сайт, строка)`
    истинно; остальные записать в `снято` поимённо."""
    kept = []
    for domain, r in rows:
        if keep(domain, r):
            kept.append((domain, r))
        else:
            снято.append(removed_row(фильтр, domain, r, почему))
    return kept


def _ref_text(r: dict) -> str:
    """Запись эталона одной строкой: «Instituto - Boca Juniors 09.10 01:30
    (fs_id Cv4icMr4)»."""
    try:
        when = datetime.fromisoformat(r.get("start_kyiv") or "").strftime("%d.%m %H:%M")
    except ValueError:
        when = r.get("start_kyiv") or "?"
    return (f"{r.get('home', '')} - {r.get('away', '')} {when} "
            f"(fs_id {r.get('fs_id') or '—'})")


def _bare_domain(domain: str) -> str:
    return (domain or "").removeprefix("www.")


def guessed(domain: str, result) -> bool:
    """Эфир у строки угадан, а не помечен сайтом: у всего сайта честного
    флага нет (`REPEAT_GUESS_DOMAINS`) или разбор пометил угаданной именно
    эту строку (`extra["live_guess"]`) — у digisport.ro флаг есть, но не у
    всех строк (06.10). Угаданный эфир сверяется с эталоном и чистится от
    повторов; помеченный честно — нет.

    Порядок правил (06.10, аудит меток эфира, ветка live-flags):
    1. Сайт сам пометил строку эфиром или повтором (`extra["site_flag"]`,
       ставит `parsers.site_says`) — не угадана, даже если весь сайт в
       `REPEAT_GUESS_DOMAINS`: часть строк сайта честная, часть нет.
    2. Разбор пометил строку угаданной (`extra["live_guess"]`) — угадана.
    3. Сайт целиком в `REPEAT_GUESS_DOMAINS` — угадана."""
    program = getattr(result, "program", None)
    extra = getattr(program, "extra", None) or {}
    if extra.get("site_flag"):
        return False
    return bool(extra.get("live_guess")) \
        or _bare_domain(domain) in REPEAT_GUESS_DOMAINS


#: книга 147: с такого числа строк судим, что пометка сайта значит «сейчас в
#: эфире», а не «прямая трансляция» (`now_flag_sites`)
NOW_FLAG_MIN = 3
#: книга 147: под этим ключом в `program.extra` остаётся снятая пометка сайта
NOW_FLAG = "сейчас_в_эфире"


def now_flag_sites(classified: list, crawl_day) -> set[str]:
    """Книга 147: сайты, у которых пометка эфира значит «идёт сейчас».

    primaplay.ro пишет «Vezi LIVE» у передачи, которая идёт в минуту обхода
    (ссылка «смотреть канал»), а не у прямых трансляций: 16.11 в 07:30 так
    помечен утренний повтор «TENIS ATP: TURNEUL CAMPIONILOR», и он прошёл на
    витрину трансляцией турнира, а настоящие сессии 12:30 и 21:30 стояли без
    пометки. Список таких сайтов руками не ведём — сайт выдаёт себя сам.
    `classified` — [(домен, [строки `pipeline.Row` всех его страниц])],
    `crawl_day` — день обхода (дата). Правила:
      1. сайты из `REPEAT_GUESS_DOMAINS` не смотрим: им и так не верят;
      2. помечено эфиром словом САЙТА (не эталона) не меньше `NOW_FLAG_MIN`
         строк;
      3. ни одна помеченная строка не начинается позже дня обхода: честный
         сайт помечает и завтрашние трансляции;
      4. при этом на дни после дня обхода у сайта есть не меньше
         `NOW_FLAG_MIN` матчей БЕЗ пометки, которые эталон подтвердил эфиром
         (`by_reference`): будущие прямые эфиры у сайта есть, а пометки на
         них нет.
    Все четыре — пометка сайта значит «сейчас в эфире»."""
    marked: dict[str, int] = {}
    marked_later: dict[str, int] = {}
    unmarked_later: dict[str, int] = {}
    for domain, rows in classified:
        bare = _bare_domain(domain)
        if bare in REPEAT_GUESS_DOMAINS:                                  # 1
            continue
        for r in rows:
            if r.start_kyiv is None:
                continue
            later = r.start_kyiv.date() > crawl_day
            marker = getattr(r, "live_marker", "") or ""
            if marker and marker != pipeline.REFERENCE_MARKER:
                marked[bare] = marked.get(bare, 0) + 1                    # 2
                if later:
                    marked_later[bare] = marked_later.get(bare, 0) + 1    # 3
            elif later and r.ok and r.by_reference:
                unmarked_later[bare] = unmarked_later.get(bare, 0) + 1    # 4
    return {bare for bare, n in marked.items()
            if n >= NOW_FLAG_MIN and not marked_later.get(bare)
            and unmarked_later.get(bare, 0) >= NOW_FLAG_MIN}


def unmark_now_flag(programs: list, extras: list[dict]) -> None:
    """Книга 147: снять пометку «сейчас в эфире» со строк сайта перед
    повторным разбором. `extras` — `program.extra` каждой строки, как он был
    ДО первого разбора (разбор дописывает туда своё: «турнир», «live_guess»).
    Снятая пометка остаётся под ключом `NOW_FLAG` — видно, что она была."""
    from app.parsers import SITE_FLAG, SITE_LIVE
    for program, extra in zip(programs, extras):
        program.extra = dict(extra)
        if program.extra.get(SITE_FLAG) == SITE_LIVE:
            program.extra.pop(SITE_FLAG)
        if program.live_raw:
            program.extra[NOW_FLAG] = program.live_raw
            program.live_raw = ""


#: книга 149: насколько показ встречи сборных может отстоять от её начала в
#: эталоне (встреча идёт два дня, а день в эталоне бывает сдвинут на сутки)
TIE_SPAN = timedelta(days=3)
#: книга 149: ключ пометки «следующая игра встречи» в `extra[TOURNAMENT]`
TIE_KEY = "встреча"
#: книга 181: ключ пометки «показ встречи эталона» в `program.extra` строки:
#: {"ключ": ключ встречи (`broadcast.tie_key`), "турнир": название турнира}
SAME_TIE = "та_же_встреча"


def same_tie(r, ключ: str, турнир: str, эталон: bool = False) -> None:
    """Книга 181: пометить строку показом встречи эталона — ключ встречи и
    название её турнира. `эталон` — эфир строки подтверждён эталоном
    (следующая игра встречи, правило 5а `next_tie_games`): фильтры поздних
    показов и записей её не судят — как трансляцию турнира (книга 138)."""
    extra = _extra(r)
    extra[SAME_TIE] = {"ключ": ключ, "турнир": турнир}
    if эталон:
        extra[pipeline.TOURNAMENT] = {**(extra.get(pipeline.TOURNAMENT) or {}), "эталон": True}


def tie_mark(r) -> tuple[str, str]:
    """Книга 181: (ключ встречи, название турнира) строки, помеченной
    `same_tie`; не помечена — ("", "")."""
    program = getattr(r, "program", None)
    mark = (getattr(program, "extra", None) or {}).get(SAME_TIE) or {}
    return mark.get("ключ") or "", mark.get("турнир") or ""


def fold_ties(games: list) -> tuple[list, int]:
    """Книга 181: строки одной встречи командного турнира — одна игра.

    Встречу сборных (Кубок Дэвиса) сайты ставят несколькими строками —
    первая игра, вторая, пара — и зовут кто парой стран на своём языке, кто
    названием турнира. Строки, в которых разбор узнал показ одной встречи
    эталона (`same_tie`: правила К4 и К5 `broadcast.team_tie`, правила 4 и
    5а `next_tie_games`), должны лечь в одну игру и там, где склейка их не
    свела: имена на языке, которого нет в справочнике стран («Italie —
    Tchéquie», tvpassport.com 27.11 — отдельная игра рядом с матчем), или
    показ дальше окна склейки от предыдущего. Правила:
      1. ключ встречи — у строки (`tie_mark`); игра без таких строк не
         трогается;
      2. игры с одним ключом вливаются в самую раннюю из них
         (`merge.absorb`): начало игры — её самая ранняя строка;
      3. вторые строки того же канала потом снимает `one_row_per_channel`
         (в журнал снятого), канал остаётся у игры один раз.
    Возвращает (игры, сколько игр влито)."""
    main: dict[str, object] = {}
    out, folded = [], 0
    for game in sorted(games, key=lambda g: g.start):
        keys = sorted({tie_mark(e.payload)[0] for e in game.entries} - {""})   # 1
        target = next((main[k] for k in keys if k in main), None)
        if target is None:
            out.append(game)
            target = game
        else:
            merge.absorb(target, game)                                          # 2
            folded += 1
        for k in keys:
            main.setdefault(k, target)
    return out, folded


def tie_field(game) -> dict:
    """Книга 181: поле итога `broadcast.TIE` — название командного турнира,
    встречу которого показывает игра (её строки помечены `same_tie`). Игра
    без таких строк и строка турнира без пары поля не несут."""
    турниры = sorted({tie_mark(e.payload)[1] for e in game.entries} - {""})
    if len(турниры) != 1 or game.away == broadcast.SESSION:
        return {}
    return {broadcast.TIE: турниры[0]}


def _tie_of(r, ties: list) -> dict | None:
    """Книга 149: командная встреча эталона, которую показывает строка.
    Страны строки (те стороны, что нашлись в справочнике стран) должны быть
    среди двух стран встречи, начало встречи — не дальше `TIE_SPAN` от
    показа. Подошла ровно одна встреча — она; иначе None."""
    mine = {c for c in (names.country_of(r.home), names.country_of(r.away)) if c}
    if not mine or r.start_kyiv is None:
        return None
    start = r.start_kyiv.replace(tzinfo=None)
    fit = [tie for tie in ties
           if mine <= tie["страны"] and abs(start - tie["начало"]) <= TIE_SPAN]
    return fit[0] if len(fit) == 1 else None


def next_tie_games(found: list, reference_full: list) -> int:
    """Книга 149: следующая игра командной встречи — строкой турнира.

    Командный теннисный турнир (Кубок Билли Джин Кинг, Кубок Дэвиса) —
    встреча сборных из нескольких игр, часто на два дня. Сайт ставит каждую
    игру отдельной передачей с той же парой стран и пометкой эфира; эталон
    знает встречу одной записью — началом первого дня. Следующие передачи
    снимались как «матч уже сыгран» (teleman.pl 21.11: три прямых эфира
    Польша — Швеция) или вставали второй строкой той же пары (srf.ch:
    Thailand — Schweiz 07:00 и 11:05). Слово владельца 16.11: «если там тоже
    написана пометка Live — они показывают следующую игру: просто строкой с
    названием турнира на то время, которое указано на сайте». Правила:
      1. только теннис, строка с парой, хоть одна сторона — страна из
         справочника (`names.country_of`): в теннисе страны играют только
         командные турниры;
      2. встреча узнаётся по эталону (`_tie_of`): запись командного турнира
         (`broadcast.team_tournament`) с теми же странами. Не узнана —
         строка не трогается;
      3. начало встречи — самый ранний показ этой встречи у всех сайтов;
      4. показ не позже окна склейки (`merge.WINDOW_MINUTES`) от начала —
         сама встреча: строка с парой остаётся; лига и пометки сборных («W»)
         — из эталона (книга 165: Japan — Argentina у sport5.co.il 21.11, а
         у эталона встреча стоит на 22.11 — сверка по времени её не узнаёт);
      5. показ позже, и сайт САМ пометил его прямым эфиром (`honest_live`) —
         следующая игра встречи: строка становится трансляцией турнира
         (название турнира из эталона и служебная сторона
         `broadcast.SESSION`), лига — лига эталона, время — как у сайта;
      5а. (книга 181, слово владельца 27.11) такой показ в часы самой
         встречи по эталону (`broadcast.tie_show`: не позже `TIE_LONG` от её
         начала) — та же встреча в тот же вечер: пара остаётся, строка
         садится к матчу, а не второй строкой «Davis Cup» («Италия - Чехия»
         21:00 у nova.bg при встрече 17:00). Строкой турнира (правило 5)
         остаётся показ другого дня;
      6. показ позже без честной пометки сайта не трогаем: его судят
         фильтры повторов, как раньше.
    Строки правил 4 и 5а, стоящие в часы встречи по эталону, помечаются её
    показом (`same_tie`) — их сводит в одну игру `fold_ties`.
    Меняет строки `found` на месте, возвращает число строк по правилу 5."""
    ties = team_ties(reference_full)
    if not ties:
        return 0
    shows: dict[str, list] = {}
    for domain, r in found:
        if r.sport != "T" or not r.home or not r.away \
                or r.away == broadcast.SESSION:                           # 1
            continue
        tie = _tie_of(r, ties)                                            # 2
        if tie is not None:
            shows.setdefault(tie["ключ"], []).append((domain, r, tie))
    turned = 0
    for rows in shows.values():
        first = min(r.start_kyiv for _d, r, _t in rows)                   # 3
        for domain, r, tie in rows:
            # книга 181: показ стоит в часы самой встречи по эталону
            идёт = broadcast.tie_show(tie["начало"], r.start_kyiv.replace(tzinfo=None))
            своя = r.start_kyiv - first <= timedelta(minutes=merge.WINDOW_MINUTES)
            if not своя and not honest_live(domain, r):
                continue                                                  # 6
            if своя or идёт:
                # 4. Сама встреча. Книга 165: эталон её знает (хоть и ставит,
                # бывает, на соседний день — тогда сверка по времени молчит):
                # лига и пометки сборных («W») берутся из эталона уже здесь.
                # 5а (книга 181). Следующая игра встречи в её же часы — та
                # же встреча: пара остаётся, эфир подтверждён эталоном
                r.league = tie["лига"]
                if tie["метки"]:
                    r.home = leagues.with_category(r.home, tie["метки"])
                    r.away = leagues.with_category(r.away, tie["метки"])
                if идёт:
                    same_tie(r, tie["ключ"], tie["турнир"], эталон=not своя)
                continue
            r.home, r.away = tie["турнир"], broadcast.SESSION             # 5
            r.league = tie["лига"]
            r.program.extra[pipeline.TOURNAMENT] = {TIE_KEY: tie["ключ"],
                                                    "эталон": True}
            turned += 1
    return turned


def team_ties(reference_full: list) -> list[dict]:
    """Книга 149: встречи командных теннисных турниров в эталоне — записи
    турнира (`broadcast.team_tournament`), у которых обе стороны — страны.
    На встречу: турнир, лига, пометки сборных («W»), две страны, начало
    (наивное киевское время) и ключ (`broadcast.tie_key`)."""
    ties = []
    for ref in reference_full or []:
        name = broadcast.team_tournament(ref.get("league") or "") \
            if ref.get("sport") == "T" else ""
        countries = {c for c in (names.country_of(ref.get("home") or ""),
                                 names.country_of(ref.get("away") or "")) if c}
        if not name or len(countries) != 2:
            continue
        try:
            start = datetime.fromisoformat(ref.get("start_kyiv") or "")
        except ValueError:
            continue
        ties.append({"турнир": name, "лига": ref.get("league") or "",
                     # книга 165: пометки пола и возраста сборных у эталона («W»)
                     "метки": names.category(ref.get("home") or ""),
                     "страны": countries, "начало": start,
                     "ключ": broadcast.tie_key(ref)})
    return ties


def _row_title(r) -> str:
    """Что сайт написал о строке сам: заголовок, лига, рубрика — по ним
    узнаётся командный турнир (`broadcast.team_show`)."""
    return " ".join(x for x in (r.program.title, r.program.league_raw,
                                r.program.sport_raw) if x)


def unnamed_rival(found: list, reference_full: list) -> tuple[int, int]:
    """Книга 187: строка командного турнира с необъявленным соперником.

    Находка 28.11 (проверка сбора 16:15): рядом с финалом Кубка Дэвиса
    «Italy — Spain» 29.11 16:00 встала лишняя игра «Czechia — À communiquer»
    (TVA Sports 2, tvpassport.com) — сайт заранее вписал в финал Чехию, а она
    проиграла полуфинал. Вторая строка того же сайта, «Final: Czechia vs.
    TBA» (TSN2), снималась «угаданным эфиром без эталона», и финал остался
    без обоих каналов. В командном теннисном турнире играют страны, и строка
    «страна — соперник не объявлен» — показ турнира, а не новая пара. Правила:
      1. только теннис; у строки пара, вторая сторона не служебная; хоть
         одна сторона — «соперник не объявлен» (`names.is_placeholder`:
         «TBA», «À communiquer», словарь на языках сайтов); обе такие
         («TBD vs TBD») — тем более;
      2. сайт называет командный турнир (`broadcast.team_show`, К1–К3).
         Строку одиночного турнира («Sinner — TBD») не трогаем;
      3. названную страну эталон знает во встрече турнира рядом с показом
         (`_tie_of`) — сайт назвал участника верно: строку ведёт книга 149
         (`next_tie_games`), здесь не трогаем;
      4. иначе названная сторона — догадка сайта или пары ещё нет, и строка
         судится как строка без пары. В час показа у турнира по эталону
         ровно одна встреча (`broadcast.team_tie`, К4–К5) — строка показывает
         её: пара и лига из эталона, пометка `same_tie` (эфир подтверждён
         эталоном — фильтр «угаданный эфир без эталона» строку не снимает,
         `fold_ties` сводит её в игру встречи);
      5. встречи в эталоне нет — название турнира и служебная сторона
         (`broadcast.SESSION`), лига турнира: сайты сходятся в одну строку
         «Davis Cup», как прочие строки турнира без пары (книга 176).
    Меняет строки `found` на месте. Возвращает (строк по правилу 4, строк
    по правилу 5)."""
    ties = team_ties(reference_full)
    к_встрече = без_пары = 0
    for _domain, r in found:
        if r.sport != "T" or not r.home or not r.away \
                or r.away == broadcast.SESSION:                           # 1
            continue
        if not (names.is_placeholder(r.home) or names.is_placeholder(r.away)):   # 1
            continue
        турнир, лига = broadcast.team_show(_row_title(r), reference_full)  # 2
        if not турнир:
            continue
        if _tie_of(r, ties) is not None:                                  # 3
            continue
        встреча = broadcast.team_tie(турнир, r.start_kyiv, reference_full)
        if встреча:                                                       # 4
            r.home, r.away = встреча.get("home") or "", встреча.get("away") or ""
            r.league = встреча.get("league") or лига
            same_tie(r, broadcast.tie_key(встреча), турнир, эталон=True)
            к_встрече += 1
        else:                                                             # 5
            r.home, r.away = турнир, broadcast.SESSION
            r.league = лига
            без_пары += 1
    return к_встрече, без_пары


def show_key(domain: str, r) -> tuple:
    """Пара у сайта для поиска позднего показа: сайт, вид спорта и команды
    в любом порядке. Вид спорта — чтобы футбольное дерби не сделало
    баскетбольное того же вечера «поздним показом» (как в `_looks_repeat`)."""
    return (_bare_domain(domain), r.sport or "",
            tuple(sorted((r.home.lower(), r.away.lower()))))


def first_shows(found: list) -> dict[tuple, datetime]:
    """Первый показ каждой пары у каждого сайта (ключ — `show_key`).

    Считается по ВСЕМ эфирным строкам пары у сайта — и по угаданным, и по
    помеченным эфиром самим сайтом (`site_flag=live`). У сайтов со страницей
    на канал и смешанными пометками (tvpassport, ORF, HRT, err, webtv) иначе
    угаданный показ на ДРУГОМ канале позже помеченного эфира сам считался
    первым и в 150 минутах склейки вклеивался в живую игру лишним каналом
    (проверка 06.10). Снимаются потом только угаданные строки (`guessed`)."""
    firsts: dict[tuple, datetime] = {}
    for domain, r in found:
        key = show_key(domain, r)
        if key not in firsts or r.start_kyiv < firsts[key]:
            firsts[key] = r.start_kyiv
    return firsts


def late_show(domain: str, r, firsts: dict[tuple, datetime],
              kickoff_of=None) -> datetime | None:
    """Угаданный эфир позже первого показа той же пары у сайта — запись:
    вернёт время первого показа (`firsts` — из `first_shows`). Не трогаем
    (None):
      1. строку, которую сайт пометил сам;
      2. первый показ пары;
      3. показ, признанный тем же эфиром на соседнем канале (`nearest_shows`,
         правило 4: Al Kass One 17:30 после Eight 17:00 — не поздний показ);
      4. (книга 189) показ у начала СВОЕГО матча: у него есть начало матча
         по эталону (`kickoff_of`), а первый показ пары у сайта начался
         раньше этого матча больше чем на `MATCH_APART` — тот показ был
         показом другого матча этой пары (чемпионат 30.11 перед кубком
         03.12) или записью, этому матчу он не «первый»;
      5. (книга 237) показ, начавшийся не позже чем через `SAME_SHOW` после
         первого: два канала одного вещателя ведут один эфир и начинают его
         с разницей в минуты (ipko.tv 02.01: Tring Sport 2 в 19:55 и Sport 3
         в 20:00, матч NBA в 20:00) — как правило 3 у `nearest_shows`.
         Запись через считаные минуты после начала первого показа не
         начинается. До книги 237 такой показ выживал, только пока сайт
         писал пару на двух каналах по-разному."""
    if not guessed(domain, r) or _extra(r).get("same_show"):             # 1, 3
        return None
    first = firsts[show_key(domain, r)]
    if r.start_kyiv <= first + SAME_SHOW:                                # 2, 5
        return None
    kick = kickoff_of(r) if kickoff_of is not None else None
    if kick is not None and kick - first > MATCH_APART:                  # 4
        return None
    return first


def _marks(game) -> set:
    """Пометки пола и возраста игры («», «U21», «W») — по всем её записям."""
    return {names.pair_category(e.home, e.away) for e in game.entries}


def _looks_repeat(earlier, later) -> bool:
    """Та же игра, показанная позже: пара совпала, а разрыв больше окна
    склейки, но меньше 30 часов."""
    gap = later.start - earlier.start
    if not (timedelta(minutes=merge.WINDOW_MINUTES) < gap <= LATE_REPEAT):
        return False
    a, b = earlier.first, later.first
    if a.sport and b.sport and a.sport != b.sport:
        return False
    # книга 133 (сбор 15.11): пол и возраст — стена. Товарищеский «Italia U21
    # — Belgio U21» (16.11) — не поздний повтор вчерашнего «Belgio — Italia»
    # взрослых сборных. Раньше его спасал мусор в имени вчерашней строки
    # («Italia - 15/11/2026»); с чистыми именами пары стали «одинаковыми».
    # Сравниваем по всем записям игр: у части сайтов метки может не быть
    if not (_marks(earlier) & _marks(later)):
        return False
    direct = min(names.similarity(a.home, b.home),
                 names.similarity(a.away, b.away))
    swapped = min(names.similarity(a.home, b.away),
                  names.similarity(a.away, b.home))
    return max(direct, swapped) >= names.SIMILAR_ENOUGH


def row_league_canon(r, лиги: dict | None) -> str:
    """Лига строки по словарю лиг (`leagues.canon_map` и переводы базы):
    лига строки, потом сырая лига сайта, каждая — как есть и без хвостов
    тура и сезона (`leagues.clean`). Пусто — словарь подписи не знает."""
    if not лиги:
        return ""
    program = getattr(r, "program", None)
    for name in (getattr(r, "league", ""), getattr(program, "league_raw", "")):
        for form in (name or "", leagues.clean(name or "")):
            found = лиги.get(leagues._norm_key(form))
            if found:
                return found
    return ""


def ref_pair_score(r, ref: dict, лиги: dict | None = None) -> int:
    """Похожесть пары строки с записью эталона — для поиска вида спорта.

    Книга 221 (жалоба владельца 20.12, «Сельта Фортуна — Эльденсе»; его
    слово: «так это вторая лига SEGUNDA» — какой это состав, говорит лига
    строки). Правила по порядку:
      1. пара сверяется без лиги, как раньше (`canon._pair_score`): сошлась
         (≥ SIMILAR_ENOUGH) — это ответ, вторая попытка не нужна;
      2. не сошлась, а категории пары и записи эталона расходятся ТОЛЬКО
         меткой состава («B», «C» — `canon.SQUAD_MARKS`) — пара сверяется
         ещё раз, вместе с лигой строки по словарю (`row_league_canon`).
         Тогда работает правило Д1 книги 195 (`canon._reserve_same`): метка
         только у эталона, а лига строки — тот же турнир, что у записи
         эталона, — значит, сайт метку просто не написал или зовёт дубль
         собственным именем. ntvplus.tv «Сельта Фортуна — Эльденсе»,
         «Сегунда» = SPAIN: LaLiga2, эталон «Celta Vigo B — Eldense»;
      3. словарь лигу строки не знает или турнир другой — стена «основной
         состав ≠ дубль» стоит, ответ прежний.
    Раньше строка без вида спорта сверялась с эталоном без своей лиги, и
    правило Д1 для неё не работало: стороны сходились на 100, а строка ехала
    на витрину красной, без перевода."""
    пара = {"home": r.home, "away": r.away}
    score = canon._pair_score(пара, ref)                              # 1
    if score >= names.SIMILAR_ENOUGH:
        return score
    моя = set(names.pair_category(r.home, r.away).split())
    его = set(names.pair_category(ref.get("home"), ref.get("away")).split())
    if not (моя ^ его) or not (моя ^ его) <= set(canon.SQUAD_MARKS):
        return score
    лига = row_league_canon(r, лиги)
    if not лига:
        return score                                                  # 3
    return max(score, canon._pair_score(dict(пара, league_canon=лига), ref))  # 2


def ref_sport_of(r, reference_full: list, floor: int | None = None,
                 лиги: dict | None = None) -> str:
    """Вид спорта по эталону flashscore для строки: пара сошлась (с местными
    написаниями, ≥ `floor`, по умолчанию SIMILAR_ENOUGH) в ±3 ч. Пусто —
    эталон пару не знает. `лиги` — словарь лиг для правила книги 221
    (`ref_pair_score`)."""
    floor = names.SIMILAR_ENOUGH if floor is None else floor
    ours = r.start_kyiv.replace(tzinfo=None)
    for ref in reference_full:
        if not ref.get("start_kyiv"):
            continue
        try:
            ref_start = datetime.fromisoformat(ref["start_kyiv"])
        except ValueError:
            continue
        if abs((ours - ref_start).total_seconds()) > 3 * 3600:
            continue
        if ref_pair_score(r, ref, лиги) >= floor:
            return ref.get("sport", "F")
    return ""


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=str(DEFAULT_DIR))
    ap.add_argument("--plan", default=str(PLAN))
    ap.add_argument("--md", default="", help="куда записать отчёт для человека")
    ap.add_argument("--days", type=int, default=0,
                    help="окно в сутках; 0 — взять из плана обхода")
    ap.add_argument("--date", default="",
                    help="скан одной даты ГГГГ-ММ-ДД: в отчёт идут только "
                         "игры этого дня (календарь владельца, 05.09)")
    ap.add_argument("--all", action="store_true",
                    help="показать всё, что отдали сайты, а не только окно")
    ap.add_argument("--strict", action="store_true",
                    help="код 2, если игр подозрительно мало — для полного "
                         "обхода без фильтров (MIN_GAMES, DROP_SHARE)")
    ap.add_argument("--previous", default=str(PREVIOUS),
                    help="games.json прошлого полного сбора: память разбора и "
                         "эталон для обхода одного сайта (книга 184); срез "
                         "книги случаев несёт свой")
    args = ap.parse_args()
    # итог прошлого полного сбора читается один раз — отсюда и память разбора
    # (страницы, сыгранные матчи, счёт игр), и эталон для обхода одного сайта
    прошлый_путь = Path(args.previous)
    прошлый_итог = previous_payload(прошлый_путь)

    folder = Path(args.dir)
    report = folder / "report.json"
    if not report.exists():
        print(f"нет {report} — сначала обход (scripts/crawl_fetch.py)")
        return 1

    settings = source_settings(Path(args.plan))
    markers, sports = live.load(), sport.load()

    # Подтверждённые владельцем имена — если база под рукой. В GitHub Actions
    # её нет (`data/*.db` не уезжает в git), и это не беда: там работает
    # словарь слов `data/aliases.json`, он в репозитории есть.
    league_canon: dict[str, str] = {}
    try:
        conn = db.connect()
        try:
            names.set_overrides(dictionary.team_overrides(conn))
            league_canon = dictionary.league_overrides(conn)
        finally:
            conn.close()
    except sqlite3.Error as e:
        print(f"словарь имён из базы не подключён ({e}) — работаем по aliases.json")
    # книга 221: лига строки по словарю — файл словаря (есть и на GitHub),
    # поверх него переводы базы, если она под рукой
    лиги_словаря = leagues.canon_map()
    лиги_словаря.update({leagues._norm_key(k): v for k, v in league_canon.items()})
    report_data = json.loads(report.read_text(encoding="utf-8"))
    rows = report_data["строки"]
    # дозабор (схема сбоев, шаг 5; app/redo.py, Д7): разбираем все страницы
    # (старые — контекст склейки и повторов), а в games.json кладём только
    # записи со страниц, которые дозабор перекачал и которые открылись —
    # их узнаём по ИМЕНИ ФАЙЛА из раздела «дозабор» отчёта
    redo_mode = bool(redo.games_mark(report_data))
    redone = redo.redone_files(report_data)

    found: list = []
    maybe: list = []          # пара есть, вида спорта нет — решает склейка
    other_rows: list = []     # другой вид спорта — во вкладку «Other Sport» (03.10)
    # слово чужого вида спорта, оказавшееся именем команды («Le Mans» —
    # клуб, а не гонка; `app/sport.py`, 06.10): слово → сколько строк
    team_words: dict[str, int] = {}
    pages: list = []          # (сайт, передачи со страницы) — до отсева
    problems: list[str] = []
    parsed_counts: dict[str, int] = {}   # сырых строк от парсера по сайтам:
    # «расписание есть, а строк 0» — признак сломанной разметки (этап 6д)
    reference: list = []      # эталон живых матчей (справочники, для сверки live)
    reference_full: list = []  # тот же flashscore, но с именами и fs_id — в games.json
    locale_names: dict[str, dict] = {}    # fs_id → {язык: [home, away]} (6е, A2)
    locale_leagues: dict[str, dict] = {}  # fs_id → {язык: лига как её пишут там}
    fs_programs: list = []    # строки всех страниц flashscore.mobi — до settle
    снято: list[dict] = []    # строки, снятые фильтрами повторов, поимённо
    не_матч: list[dict] = []  # книга 213: строки-передачи (`pipeline.not_a_match`)
    # книга 117: сколько прошедших строк (старше вчерашнего дня) отброшено
    # сразу после разбора страницы, по сайтам
    прошедшие: dict[str, int] = {}
    # книга 125 (запасное чтение, `app/fallback_read.py`): память «какой канал
    # на какой странице» из прошлого сбора и счёт страниц, которые свой
    # разборщик не прочитал
    память_страниц: dict = dict(прошлый_итог.get(fallback_read.PAGES_KEY) or {})
    запасное: dict = {}
    # книга 171 (`app/fallback_many.py`): страницы с НЕСКОЛЬКИМИ каналами,
    # которые общий способ в тени читает так же, как свой разборщик (память
    # из прошлого сбора), и вердикты тени по страницам этого сбора
    память_многих: dict = dict(прошлый_итог.get(fallback_many.MANY_KEY) or {})
    тень_многих: dict = {}
    # книга 174 (`app/channel_spelling.py`, Н4): {сайт: {написание канала на
    # сайте: имя из списка владельца}} — детектор; канал такой строке находит
    # сервер при заливке (Н5)
    написания: dict = {}
    сегодня_киев = daytime.today("Europe/Kyiv")
    for row in rows:
        name = row.get("файл")
        if not name or not (folder / name).exists():
            # дальний день, которого у сайта просто нет, — не проблема
            # разбора, в «Не разобрано» ему не место (владелец 23.09)
            if row.get("итог") != store.SHORT_DEPTH_VERDICT:
                problems.append(f"{row['domain']} {row.get('channel') or 'сетка'}: "
                                f"{row['итог']} — {row['почему']}")
            continue
        # в пробе (`dispatch --urls`) домен — хост адреса, с `www.`
        setting = (settings.get(row["domain"])
                   or settings.get(row["domain"].removeprefix("www."), {}))
        # своего разбора нет — берём подобранный из готовых (`autoparse.py`)
        parse = parser_for(row["domain"], setting.get("parser") or "")
        if parse is None:
            problems.append(f"{row['domain']}: своего парсера нет")
            continue
        extra = {}
        if setting.get("include"):
            extra["channels"] = setting["include"]
        day = _date.fromisoformat(row["day"]) if row.get("day") else None
        # книга 188 (`app/mojibake.py`): страница читается один раз, битые знаки
        # (текст, который сайт отдал в двойной кодировке) чинятся до разбора
        page = mojibake.read_page(folder / name, _bare_domain(row["domain"]))
        try:
            programs = parse(
                page,
                day=day, tz=setting.get("tz"), url=row["url"], **extra)
        except TypeError:                 # парсер без фильтра каналов
            programs = parse(page,
                             day=day, tz=setting.get("tz"), url=row["url"])
        except Exception as e:            # noqa: BLE001
            # Один сломавшийся парсер не должен уносить весь отчёт: сайт
            # меняет разметку, и тогда падает разбор именно его страницы.
            # Пишем причину в «Не разобрано» и идём дальше (01.09, когда
            # источников стало полсотни).
            problems.append(f"{row['domain']}: парсер упал — "
                            f"{type(e).__name__}: {e}")
            # книга 128 (З9): упавший разборщик — тот же случай, что «ноль
            # строк»: страницу ниже прочитает запасное чтение
            programs = []
        if redo_mode and name in redone:
            redo.tag_programs(programs)          # Д7: страница перекачана дозабором
        bare = _bare_domain(row["domain"])
        # книга 174, Н4: канал написан на сайте иначе, чем в списке владельца,
        # — запоминаем написание (строки не меняются)
        channel_spelling.note(programs, setting.get("include"), написания.setdefault(bare, {}))
        parsed_counts[bare] = parsed_counts.get(bare, 0) + len(programs)
        # книга 125. «разобрано» выше считает только строки СВОЕГО разборщика:
        # по нему судят здоровье сайта, запасное чтение этот счёт не трогает
        if programs:
            # З3: разборщик работает — запоминаем канал страницы
            fallback_read.remember(память_страниц, row["domain"], row["url"], programs)
            # книга 171, М1–М2: каналов на странице несколько — сверяем в тени
            # общий способ со своим разборщиком и запоминаем, сошлось ли
            if (len({p.channel_raw for p in programs}) > 1 and row["domain"] not in FS_LOCALES
                    and bare not in ("sporteventz.com", "flashscore.mobi")):
                fallback_many.shadow(
                    память_многих, тень_многих, row["domain"], row["url"],
                    page,
                    day or сегодня_киев, setting.get("tz"), programs, setting.get("include"))
        elif (row.get("итог") == "расписание есть" and row["domain"] not in FS_LOCALES
              and bare not in ("sporteventz.com", "flashscore.mobi")):
            # З1–З4: страница открылась, свой разборщик дал ноль строк — читаем
            # её «глазами»; на витрину строки идут, только если канал страницы
            # известен из памяти и пару подтвердит эталон
            канал = память_страниц.get(fallback_read.page_key(row["domain"], row["url"])) or ""
            # З7: сайт с одним каналом называет его сам (`CHANNEL` в модуле
            # разборщика) — для него это штатный второй способ, без счёта
            свой_канал, свой_пояс = fallback_read.declared(parse)
            прочитано = fallback_read.read(
                page,
                day or сегодня_киев, setting.get("tz") or свой_пояс,
                канал or свой_канал, row["url"])
            # книга 171, М5: канал страницы неизвестен, но страница в памяти
            # «несколько каналов, общий способ в тени сходился» — читаем им
            многие = (None if канал or свой_канал else
                      память_многих.get(fallback_read.page_key(row["domain"], row["url"])))
            if многие:
                прочитано = fallback_many.read(
                    page,
                    day or сегодня_киев, setting.get("tz"), многие, row["url"],
                    setting.get("include"), row["domain"])
                fallback_read.count(запасное, bare, len(прочитано), "несколько каналов")
                programs = прочитано
            else:
                if not свой_канал:
                    fallback_read.count(запасное, bare, len(прочитано), канал)
                if канал or свой_канал:
                    programs = прочитано
        if row["domain"] in FS_LOCALES:
            # языковая версия эталона (6е, A2): на витрину не идёт и live не
            # подтверждает — отдаёт только имена по fs_id, ниже они лягут в
            # записи английского эталона полем `names`
            for prg in programs:
                fs_id = (prg.extra or {}).get("fs_id") or ""
                pair = (prg.match_raw or "").strip()
                if not fs_id or " - " not in pair:
                    continue
                home, _, away = pair.partition(" - ")
                lang = (prg.extra or {}).get("lang") or FS_LOCALES[row["domain"]]
                locale_names.setdefault(fs_id, {})[lang] = [home.strip(), away.strip()]
                if (prg.league_raw or "").strip():
                    locale_leagues.setdefault(fs_id, {})[lang] = prg.league_raw.strip()
            continue
        if _bare_domain(row["domain"]) in ("sporteventz.com",
                                           "flashscore.mobi"):
            # справочники (решения владельца 02–02.09): их строки на
            # витрину не идут, а служат ЭТАЛОНОМ живых матчей — угаданный
            # футбольный live без пары здесь считается записью.
            # flashscore.mobi — главный: весь мировой футбол дня (~370
            # матчей), канонические английские написания. Через отсев их
            # не гоняем: у строки календаря нет маркера эфира, и pipeline
            # срезал её раньше, чем отдавал пару (поймано 02.09 —
            # эталон приходил пустым).
            # flashscore.mobi копим до конца цикла: матч у полуночи стоит на
            # страницах двух дней, и одно время ему выбирается по всем
            # страницам сразу (`flashscore_mobi.settle`, сбор #205)
            if _bare_domain(row["domain"]) == "flashscore.mobi":
                fs_programs += programs
            else:
                add_reference(programs, reference, None)
            continue
        # Страницы сайтов разбираются ПОСЛЕ цикла: эталон flashscore едет в
        # том же обходе, и вид спорта строки решается уже с ним на руках
        # (`sport.Sports.decide`, правило 2; владелец 06.10)
        mark_borrowed(programs, setting.get("parser") or "")
        # книга 117 (слово владельца 14.11): прошедшие строки не нужны —
        # «только которые будут или идут». Отбрасываем сразу, счёт — в журнал
        programs, старых = drop_past(programs, сегодня_киев)
        if старых:
            прошедшие[bare] = прошедшие.get(bare, 0) + старых
        pages.append((row["domain"], programs))

    if mojibake.stats_line():
        print(mojibake.stats_line())                 # книга 188
    if viewer.stats_line():
        print(viewer.stats_line())                   # книга 214

    # Эталон flashscore: один матч — одна запись и одно время (сбор #205:
    # 103 матча стояли дважды с разницей в сутки, и живой эфир Instituto —
    # Boca Juniors 10.10 снимался «повтором» несуществующего матча 09.10)
    if fs_programs:
        прочтения: dict[str, set] = {}
        for prg in fs_programs:
            прочтения.setdefault((prg.extra or {}).get("fs_id") or "",
                                 set()).add(prg.start)
        разошлись = sum(1 for k, v in прочтения.items() if k and len(v) > 1)
        settled = flashscore_mobi.settle(fs_programs)
        # Книга 186 (`app/etalon_live.py`, Ж2–Ж4): идущий матч стоит на
        # странице с минутой игры вместо часов — начало ему возвращает
        # эталон прошлого полного сбора; не нашлось — запись помечается
        # «без часов» и время игре не диктует
        вернули, без_часов = etalon_live.restore(
            settled, прошлый_итог.get("эталон"))
        add_reference(settled, reference, reference_full)
        print(f"эталон flashscore: строк со страниц {len(fs_programs)}, "
              f"матчей {len(settled)}; у {разошлись} страницы разошлись "
              f"во времени — оставлено одно (flashscore_mobi.settle)")
        if вернули or без_часов:
            print(f"идущие матчи без часов начала: {вернули + без_часов} — "
                  f"начало взято у эталона прошлого сбора: {вернули}, "
                  f"осталось без часов (время игре не диктуют): {без_часов}")

    # Книга 184 (`app/etalon_prev.py`): обход по списку сайтов (`--only`)
    # страниц эталона не качает — берёт эталон прошлого полного сбора
    # (З1–З3). `край_эталона` — последний день, который занятый эталон
    # покрывает целиком (З4); эталон свой — None
    заём = etalon_prev.borrow(report_data, reference_full, прошлый_итог)
    край_эталона = заём.edge
    if заём.records:
        reference_full = заём.records
        reference += etalon_prev.football(заём.records)
        print(f"эталон занят у прошлого полного сбора (собран {заём.mark['собрано']} "
              f"UTC): записей {len(reference_full)}, целиком покрыты дни по "
              f"{заём.mark['край']} — обход шёл по списку сайтов, своих страниц "
              f"эталона в нём нет")
    elif заём.why:
        print(f"эталон у прошлого полного сбора не занят: {заём.why} — "
              f"разбор идёт без эталона")

    def _за_краем(day) -> bool:
        # книга 184, З4: день позже края занятого эталона — правила «пары нет
        # в эталоне — снять» строку этого дня не трогают
        return etalon_prev.beyond(day, край_эталона)

    # Имена локалей — к записям эталона по fs_id (6е, A2). Без английской
    # записи местное имя не к чему привязать, такие (3–4 в день) пропадают.
    if locale_names:
        attached = 0
        for ref in reference_full:
            extra_names = locale_names.get(ref.get("fs_id") or "")
            if extra_names:
                # книга 184, З6: у занятой записи прежние языки остаются
                etalon_prev.add_names(ref, extra_names,
                                      locale_leagues.get(ref["fs_id"], {}))
                attached += 1
        print(f"локали эталона: имена у {len(locale_names)} матчей, "
              f"приложены к {attached} записям эталона")

    # Отсев и вид спорта каждой строки. Эталон главнее всего, что написано
    # на странице и что знают словари (владелец 02.10, #4335/#4336/#4328:
    # подсказка пары и лига из словаря умеют врать; владелец 06.10, #4710:
    # слово «Le Mans» отправляло футбол в автоспорт). Правила — по номерам в
    # `sport.Sports.decide`; здесь строки только раскладываются по судьбам
    if прошедшие:
        print(f"прошедших строк отброшено сразу: {sum(прошедшие.values())} — "
              + ", ".join(f"{сайт} {n}" for сайт, n in
                          sorted(прошедшие.items(), key=lambda x: -x[1])[:8]))
    judge = Reference(reference_full)
    # книга 180 (`app/played.py`): память сыгранных матчей прошлых сборов
    память_сыгранных: dict = played.load(прошлый_итог)
    league_sports, pair_sports = leagues.sports_map(), leagues.pair_sports()
    by_rule: dict[int, int] = {}       # номер правила → сколько строк
    # книга 122: сколько строк какого сайта взяли пару из заголовка вместо
    # пары разборщика — сигнал «сайт сменил запись, разборщик пора поправить»
    из_заголовка: dict[str, int] = {}
    # книги 133 и 136: у пары срезаны лишние слова снаружи — {сайт: {(где,
    # слова, по чему): [раз, пример]}}; едет в итог сбора, сервер кладёт
    # подтверждённое эталоном в книгу знаний
    срезы: dict[str, dict] = {}
    # книга 182: студии, внутри которых идёт матч, — взяты показом матча
    студии: list[str] = []
    def _classify(domain: str, programs: list, guess_site: bool) -> list:
        return pipeline.run(programs, markers, sports, league_sports,
                            pair_sports, judge, domain=domain,
                            # книга 138, Т5: сайт эфир не помечает вовсе
                            guess_site=guess_site)

    # книга 147: `program.extra` до разбора — разбор дописывает туда своё, а
    # страницы сайта с пометкой «сейчас в эфире» разбираются второй раз
    до_разбора = [[dict(p.extra or {}) for p in programs] for _d, programs in pages]
    разбор = [(domain, programs,
               _classify(domain, programs,
                         # книга 173, З10: страницу прочитало запасное чтение
                         fallback_read.blind(programs)
                         or _bare_domain(domain) in REPEAT_GUESS_DOMAINS))
              for domain, programs in pages]
    try:
        день_обхода = _date.fromisoformat(str(report_data.get("начат_киев") or "")[:10])
    except ValueError:
        день_обхода = сегодня_киев
    сейчас_в_эфире = now_flag_sites([(d, rs) for d, _p, rs in разбор], день_обхода)
    if сейчас_в_эфире:
        снято_пометок = 0
        for i, (domain, programs, _old) in enumerate(разбор):
            if _bare_domain(domain) not in сейчас_в_эфире:
                continue
            unmark_now_flag(programs, до_разбора[i])
            снято_пометок += sum(1 for p in programs if (p.extra or {}).get(NOW_FLAG))
            разбор[i] = (domain, programs, _classify(domain, programs, True))
        print("пометка эфира только у передач дня обхода — это «сейчас в эфире», "
              f"а не прямая трансляция: {', '.join(sorted(сейчас_в_эфире))} "
              f"(пометок снято {снято_пометок}; эфир этих сайтов подтверждает эталон)")
    for domain, _programs, строки_сайта in разбор:
        for r in строки_сайта:
            if (r.program.extra or {}).get(pipeline.TITLE_PAIR):
                сайт = _bare_domain(domain)
                из_заголовка[сайт] = из_заголовка.get(сайт, 0) + 1
            срез = (r.program.extra or {}).get(pipeline.TRIMMED)
            if срез:
                ключ = (срез["где"], срез["срезано"], срез["по"])
                запись = срезы.setdefault(_bare_domain(domain), {}).setdefault(
                    ключ, [0, f"{срез['было']} → {r.home} - {r.away}", set(), set()])
                запись[0] += 1
                # книга 139: рядом с какими командами стояли срезанные слова
                for куда, команда in zip(запись[2:], срез.get(pipeline.BESIDE) or ()):
                    if команда:
                        куда.add(" ".join(команда.casefold().split()))
            if r.ok and (r.program.extra or {}).get(pipeline.STUDIO):
                студии.append(f"{_bare_domain(domain)} {r.program.channel_raw} {r.when} "
                              f"«{r.program.title}» → {r.home} - {r.away}")
            if r.sport_rule:
                by_rule[r.sport_rule] = by_rule.get(r.sport_rule, 0) + 1
            if r.team_word:
                слово = r.team_word.lower()
                team_words[слово] = team_words.get(слово, 0) + 1
            if r.ok:
                found.append((domain, r))
            elif r.needs_review and r.reason == "вид спорта не определён" \
                    and r.home and r.away and r.start_kyiv:
                # Сайт назвал пару, но не сказал, что за игра: `ert.gr` пишет
                # `Κρουζέιρο – Φλαμένγκο` без слова «футбол». Такую строку не
                # выбрасываем — отдаём склейке кандидатом: если та же пара в
                # то же время нашлась на другом сайте с известным видом
                # спорта, вид берётся оттуда (решение владельца 01.09).
                maybe.append((domain, r))
            elif r.reason.startswith("другой вид спорта") and r.start_kyiv:
                # не футбол/баскет/теннис — не выбрасываем, а отдаём
                # отдельным списком во вкладку «Other Sport» (владелец 03.10)
                other_rows.append((domain, r))
            elif r.start_kyiv and pipeline.not_a_match(
                    r.reason, r.program.title or "", r.home, r.away):
                # книга 213: строка — передача, а не матч, и это видно по
                # самому заголовку (стоп-слово, имя канала или названия лиг
                # вместо команд). Отдаём поимённо: сервер по этому списку
                # гасит прежнюю отметку, заведённую из этой же строки старым
                # кодом (`store.not_match_rows`)
                не_матч.append({
                    "домен": domain,
                    "канал": r.program.channel_raw or "",
                    "заголовок": (r.program.title or "")[:200],
                    "start_kyiv": r.start_kyiv.strftime("%Y-%m-%dT%H:%M"),
                    "причина": r.reason[:120]})
    if студии:
        print("студия, внутри которой идёт матч, взята показом матча "
              f"(книга 182): {len(студии)} — " + "; ".join(студии[:BESIDE_CAP]))
    if by_rule:
        print("вид спорта по правилам (номера — `sport.Sports.decide`): "
              + ", ".join(f"№{n} — {by_rule[n]}" for n in sorted(by_rule)))
    if team_words:
        print("слово чужого вида спорта оказалось именем команды — строка "
              f"не ушла в «Other Sport»: {sum(team_words.values())} — "
              + ", ".join(f"{w} ×{n}" for w, n in sorted(team_words.items())))

    # Кандидаты без вида спорта: оставляем тех, кто сошёлся с настоящей игрой.
    # Сравнивает `app/merge.py` — там и допуск по времени (±150 минут, сетка
    # ставит блок раньше матча), и пословное сравнение имён. Часовые пояса
    # разных сайтов уже сведены к киевскому времени в `app/daytime.py`, так
    # что сравнение честное.
    if maybe:
        known = [merge.Entry(source=d, channel=r.program.channel_raw,
                             home=r.home, away=r.away, start=r.start_kyiv,
                             sport=r.sport, payload=r) for d, r in found]
        taken = 0
        for domain, r in maybe:
            probe = merge.Entry(source=domain, channel=r.program.channel_raw,
                                home=r.home, away=r.away, start=r.start_kyiv,
                                sport="", payload=r)
            for other in known:
                if other.sport and merge._same_game(probe, other,
                                                    names.SIMILAR_ENOUGH):
                    # донор и сам может ошибаться: movistar держал «India —
                    # Uruguay» баскетболом (строку потом сняли как повтор без
                    # эталона), а flashscore знает товарищеский матч сборных —
                    # ивритская строка sport5 уезжала в баскет (регресс
                    # 02.10). Эталон знает пару — его слово главнее донора
                    ref_sport = ref_sport_of(r, reference_full,
                                             лиги=лиги_словаря)
                    if ref_sport and ref_sport != other.sport:
                        r.sport = ref_sport
                        r.sport_word = ("по эталону flashscore "
                                        f"(донор {other.source} спорил)")
                    else:
                        r.sport = other.sport
                        r.sport_word = f"по совпадению с {other.source}"
                    r.ok, r.needs_review = True, False
                    found.append((domain, r))
                    taken += 1
                    break
        if taken:
            print(f"вид спорта восстановлен по совпадению: {taken} строк(и)")
        # вторая попытка — по эталону flashscore: у cyta строка «Asteras
        # AKTOR - Iraklis» приходит совсем голой (ни лиги, ни слова спорта),
        # и на других сайтах пары может не быть. Эталон знает весь футбол,
        # баскет и теннис дня — берём вид спорта из него (поймано владельцем
        # 03.09 по греческой Суперлиге на Novasports Prime)
        from_ref = 0
        for domain, r in maybe:
            if r.ok:
                continue
            for ref in reference_full:
                if not ref.get("start_kyiv"):
                    continue
                try:
                    ref_start = datetime.fromisoformat(ref["start_kyiv"])
                except ValueError:
                    continue
                # эталон в наивном киевском времени, строка — со смещением
                ours = r.start_kyiv.replace(tzinfo=None)
                if abs((ours - ref_start).total_seconds()) > 3 * 3600:
                    continue
                # и с местными написаниями эталона (6е, A2): «Брюж» дотягивается
                # до болгарского «Клуб Брюж», а до английского
                # «Club Brugge» — нет (#669, #676, MAX Sport)
                # книга 221: вместе с лигой строки, если мешает только метка
                # состава (`ref_pair_score`)
                if ref_pair_score(r, ref, лиги_словаря) >= names.SIMILAR_ENOUGH:
                    r.sport = ref.get("sport", "F")
                    r.sport_word = "по эталону flashscore"
                    r.ok, r.needs_review = True, False
                    found.append((domain, r))
                    from_ref += 1
                    break
        if from_ref:
            print(f"вид спорта восстановлен по эталону: {from_ref} строк(и)")

        # Ещё одна попытка — по КОМАНДАМ эталона, без оглядки на время.
        # Клуб играет в одном виде спорта: раз «Kasımpaşa» и «Amedspor»
        # известны эталону как футбольные, то и строка beIN про них —
        # футбол, даже если сам матч идёт в записи. Владелец 10.09: «есть
        # названия, которые ты по логике уже должен знать». Берём только
        # однозначные имена: «Barcelona» — и футбол, и баскетбол, такие
        # пропускаем
        # ключ — чтение имени ВМЕСТЕ с полом и возрастом: «Mechelen W» —
        # другая команда, чем «Mechelen», и спорт у них может быть разный
        # (мужской Mechelen — футбол, женский — баскетбол; так женский
        # баскет cyta записывался футболом, #3535, владелец 28.09)
        _ключ_вида = sport_key

        по_командам: dict[tuple, set] = {}
        for ref in reference_full:
            вид = ref.get("sport") or "F"
            for сторона in ("home", "away"):
                имя = (ref.get(сторона) or "").strip()
                if имя:
                    ключ = _ключ_вида(имя)
                    if ключ[0]:
                        по_командам.setdefault(ключ, set()).add(вид)
        # плюс команды НАШЕЙ базы: эталон покрывает только дни обхода, а в
        # базе накоплено больше (владелец 10.09 — «сопоставь с расписанием»)
        for имя, вид in leagues.team_sports().items():
            ключ = _ключ_вида(имя)
            if ключ[0]:
                по_командам.setdefault(ключ, set()).add(вид)
        # Ключ считается по очищенному имени, и разные клубы могут сойтись в
        # один: «Paris FC» (футбол) и «Paris Basketball» дают «PARIS». Такой
        # ключ выбрасываем — по нему вид спорта не определить
        однозначные = {k: next(iter(v)) for k, v in по_командам.items()
                       if len(v) == 1}
        from_team = 0
        пары_стран = country_pairs(reference_full)
        for domain, r in maybe:
            if r.ok:
                continue
            буква = sport_by_teams(r.home, r.away, однозначные, пары_стран)
            if not буква:
                continue
            r.sport = буква
            r.sport_word = "по командам эталона"
            r.ok, r.needs_review = True, False
            found.append((domain, r))
            from_team += 1
        if from_team:
            print(f"вид спорта восстановлен по командам эталона: "
                  f"{from_team} строк(и)")
        # третья попытка — иврит (6е, задание 03.09): израильскую строку
        # буквы к эталону не подведут (локали he у flashscore нет), ведут
        # лига и время — мост общий с canon.align. Без лиги
        # игру выдают сами клубы (Хапоэль, Маккаби, Бейтар…)
        from_il = 0
        for domain, r in maybe:
            if r.ok:
                continue
            probe = {"home": r.home, "away": r.away,
                     "league": r.league or r.program.league_raw or ""}
            if canon._script(f"{r.home} {r.away}") != "he" \
                    or not canon.looks_israeli(probe):
                continue
            ours = r.start_kyiv.replace(tzinfo=None)
            il = []
            for ref in reference_full:
                try:
                    ref_start = datetime.fromisoformat(
                        ref.get("start_kyiv") or "")
                except ValueError:
                    continue
                israeli = (ref.get("league") or "").upper() \
                    .startswith("ISRAEL")
                if israeli and abs((ours - ref_start).total_seconds()) \
                        <= 3 * 3600:
                    il.append(ref)
            pick, verdict = canon.il_pick(probe, il)
            if pick is not None:
                r.sport = pick.get("sport", "F")
                r.sport_word = "израильский матч эталона"
                r.ok, r.needs_review = True, False
                found.append((domain, r))
                from_il += 1
        if from_il:
            print(f"вид спорта восстановлен по израильскому эталону: "
                  f"{from_il} строк(и)")

    # Правило владельца 04.09: строку с парой и временем, которую не поняли
    # ни склейка, ни эталон, ни израильский мост, — НЕ убивать молча, а
    # отдать человеку (очередь «Вид спорта» в модерации; кейс Эйлат —
    # Герцлия: 5 израильских кандидатов в ±3 ч, буквы не решили).
    # Но только с похожих на спорт строк (`worth_asking`, правила списком):
    # без этого сита в очередь ехали 1543 строки — передачи BBC, скачки,
    # биржевые сводки
    sporty = sporty_sites(maybe)
    unsolved = [(domain, r) for domain, r in maybe
                if not r.ok and worth_asking(domain, r, sporty)]
    # Повтор в очередь не кладём: канал крутит запись вчерашнего матча, и
    # спрашивать про него вид спорта незачем (10.09: из 485 нерешённых
    # строк 67 были именно такими, в основном beIN и oneplaysport)
    # `reference` — кортежи (дом, гости, время) для сверки live, а
    # индексу нужны записи целиком: `reference_full` (обход 11.09
    # упал на этой путанице)
    индекс_эталона = reference_index(reference_full)
    было = len(unsolved)
    в_очередь = []
    # Книга 112 (слово владельца 13.11): лига строки есть у нескольких видов
    # спорта — значит, пару искали в эталоне КАЖДОГО из них (попытки выше:
    # другой сайт, эталон всех видов, команды эталона). Не нашли — это не
    # вопрос владельцу, а строка без подтверждения: снимаем с записью в
    # журнал. Каждый следующий сбор проверит её заново — эталон дальних
    # дней наполняется ближе к игре. При бедном эталоне не снимаем.
    спорные = leagues.contested() if len(reference_full) >= ЭТАЛОН_БОГАТ else {}
    # Книга 113 (слово владельца 13.11): такая строка с ЧЕСТНОЙ пометкой
    # прямого эфира от сайта не снимается, а едет красной строкой на витрину
    # владельца (`app/unconfirmed.py`, К1) — он удалит её сам. Эфир угадан
    # программой или пометки нет — снята, как в книге 112.
    # Заодно: строку со спорной лигой, не прошедшую сито `worth_asking`,
    # раньше теряли молча — теперь она проходит тот же путь (красная строка
    # или запись в журнал)
    без_эталона: list[dict] = []
    мимо_сита = [(domain, r) for domain, r in maybe
                 if not r.ok and r.home and r.away
                 and not worth_asking(domain, r, sporty)
                 and contested_league(r, спорные)]
    мимо = {id(r) for _d, r in мимо_сита}
    for domain, r in unsolved + мимо_сита:
        матч = played_before(r.home, r.away, "", r.start_kyiv, индекс_эталона)
        # книга 184, З4: за краем занятого эталона «эталон этой пары не знает»
        # ничего не значит — строка идёт дальше, как при бедном эталоне
        if матч is None and contested_league(r, спорные) \
                and not _за_краем(r.start_kyiv.date()):
            виды = contested_league(r, спорные)
            # прошедшую игру красной не показываем (сбор 12.11 принёс от
            # tring.al строки за 17.10) — она уходит в журнал снятого
            if honest_live(domain, r) and not long_past(r):
                без_эталона.append(unconfirmed_row(domain, r, виды))
                continue
            снято.append(removed_row(
                СНЯТО_СПОРНАЯ_ЛИГА, domain, r,
                f"название лиги есть в видах {', '.join(sorted(виды))}; "
                "эталон этой пары не знает ни в одном"))
        elif id(r) in мимо:
            continue        # сыгранный матч мимо сита — как раньше, молча
        elif матч is None:
            в_очередь.append((domain, r))
        else:
            снято.append(removed_row(СНЯТО_ОЧЕРЕДЬ, domain, r,
                                     f"эталон: {_ref_text(матч)}"))
    unsolved = в_очередь
    if было - len(unsolved):
        print(f"из очереди убрано повторов: {было - len(unsolved)} "
              f"(матч уже сыгран)")
    if unsolved:
        print(f"не разобрано — уйдёт в модерацию: {len(unsolved)} строк(и)")


    # книга 149: следующая игра командной встречи (Кубок Билли Джин Кинг,
    # Кубок Дэвиса) с честной пометкой эфира — строкой турнира на своё время
    следующих = next_tie_games(found, reference_full)
    if следующих:
        print(f"командные встречи в теннисе: следующих игр встречи строкой "
              f"турнира — {следующих}")
    # книга 187: строка командного турнира с необъявленным соперником
    # («Czechia vs. TBA», «Czechia contre À communiquer») — показ встречи,
    # которая идёт в этот час по эталону, либо строка турнира без пары
    к_встрече, без_пары = unnamed_rival(found, reference_full)
    if к_встрече or без_пары:
        print(f"командные турниры: строк с необъявленным соперником — "
              f"{к_встрече + без_пары}: сведено со встречей эталона {к_встрече}, "
              f"строкой турнира без пары {без_пары}")

    # Топовая лига от «угадаек» без подтверждения эталоном — запись.
    # Повторы АПЛ/ЛаЛиги/ЛЧ крутят днём все европейские пакеты (Spurs -
    # Newcastle в 14:30 у tv2.no, Dinamo Zagreb - Viking в 12:55 у TRT и
    # movistar — поймано владельцем 02.09). Настоящий матч топ-турнира
    # всегда есть в справочнике sporteventz; нишевые лиги (кубок Греции на
    # ERT) правило не трогает — их повторы днём не гоняют, а в справочнике
    # их может не быть.
    # местные написания эталона той же письменности (как `canon._sides`):
    # угадайку ERT «Β. Ιρλανδία – Ελλάδα» английские имена не узнавали, и
    # честный live U21 снимался как «повтор без эталона» (01.10). Греческое
    # сравниваем с греческим flashscore, иврит/кириллицу — со своими.
    # Латиницу тоже (07.10, сбор #205): «Ferencvárosi TC - DVSC» у port.hu
    # английское «Ferencvaros - Debrecen» не узнавало, а венгерское
    # «Debreceni VSC» узнаёт. Футбол и баскет/теннис — каждый со своими
    # Скан даты берёт эталон и за ДЕНЬ ДО неё (`crawl_fetch.targets`) —
    # чтобы фильтр «матч уже сыгран» видел вчерашний матч. Угаданный эфир
    # дня подтверждают только матчи, начавшиеся в сам день (по Киеву):
    # иначе ночной повтор «Frosinone — Sassuolo» 00:30 (port.hu) сходил за
    # эфир матча 16.10 21:45 — полный сбор снимает его фильтром «пара уже
    # шла у другого сайта», а скан строк вчерашнего дня не разбирает (12.10)
    confirm_full, confirm = reference_full, reference
    if args.date:
        confirm_full = [x for x in reference_full
                        if (x.get("start_kyiv") or "")[:10] >= args.date]
        confirm = [(h, a, t) for h, a, t in reference
                   if t.strftime("%Y-%m-%d") >= args.date]
    reference_local = local_reference(confirm_full)

    def _in_reference_local(r, sport: str) -> bool:
        return in_local_reference(r.home, r.away, r.start_kyiv, sport,
                                  reference_local)

    def _confirmed(r) -> bool:
        # правило (в) починки №13 (20.10): «не уверен — спроси эталон» — та
        # же лестница, что у отсева и вида спорта (`Reference.confirm`): пара
        # целиком или одна сторона твёрдо, матч начинается рядом с показом.
        # Скан даты: окно эфира (−15 мин … +1 ч) до вчерашних матчей не
        # дотягивается, правило «эфир дня — матчами самого дня» цело
        return judge.confirm(r.home, r.away, r.start_kyiv, r.sport) is not None

    def _in_reference(r) -> bool:
        # пословно, а не побуквенно: «Millwall FC - Newcastle United» у
        # oneplaysport — тот же матч, что «Millwall - Newcastle» эталона,
        # а точное сравнение убивало живую строку как запись (#728, 03.09)
        if _in_reference_local(r, "F") or _confirmed(r):
            return True
        for h, a, t in confirm:
            if abs((r.start_kyiv - t).total_seconds()) > 3 * 3600:
                continue
            if (names.same_team(r.home, h) and names.same_team(r.away, a))                     or (names.same_team(r.home, a)
                        and names.same_team(r.away, h)):
                return True
        return False

    top_league = re.compile(
        r"(?i)premier ?league|la ?liga|serie ?a\b|bundesliga|ligue ?1"
        r"|champions|şampiyonlar|liga de campeones|лига чемпионов|европ"
        r"|europa|conference|чемпионат (испании|англии|италии|германии)"
        r"|d[üu]nya kupas|world cup|кубок мира|coppa italia|copa del rey"
        r"|dfb.pokal|fa cup|кубок (италии|испании|германии|англии)")
    before = len(found)
    # Только футбол: эталоны футбольные, баскет и теннис им не проверить.
    # Пока эталон был бедным (sporteventz, ~20 матчей) правило касалось
    # лишь топ-лиг; с flashscore.mobi (весь мировой футбол дня, ~370)
    # сверяется КАЖДЫЙ угаданный футбольный live — утренние повторы
    # Eliteserien и 1. Lig уходят так же, как АПЛ. Богат ли эталон,
    # проверяем по размеру: сломается mobi — вернёмся к мягкому правилу.
    rich = len(reference) >= 100
    found = sift(found, lambda domain, r: (
        not guessed(domain, r)
        or r.sport != "F"
        or not (rich or top_league.search(f"{r.league} {r.program.league_raw}"))
        or _за_краем(r.start_kyiv.date())             # книга 184, З4
        or _in_reference(r)),
        снято, СНЯТО_НЕТ_В_ЭТАЛОНЕ,
        "эфир угадан, а пары нет в эталоне в ±3 ч — запись")
    if before - len(found):
        kind = "все лиги, эталон полный" if rich else "топ-лиги"
        print(f"повторы без эталона ({kind}): убрано {before - len(found)}")

    # 22.09 (#3368/#3369/#3370): та же страховка для БАСКЕТА и ТЕННИСА —
    # Кубок Дэвиса и «Уимблдон» с Джоковичем шли записями: сверка выше
    # касалась только футбола, а у novasports/beIN будущий эфир не помечен
    # ((Ζ)/LIVE сайт вешает только на идущее сейчас). Эталон B/T лежит в
    # reference_full (flashscore.mobi, с 6б); беден эталон спорта — правило
    # для этого спорта молчит, как футбольное до rich.
    from datetime import datetime as _dt_kls
    from zoneinfo import ZoneInfo as _Kyiv
    reference_bt = []
    for rec in confirm_full:        # скан даты — только матчи самого дня
        if rec.get("sport") in ("B", "T"):
            try:
                t = _dt_kls.strptime(rec["start_kyiv"], "%Y-%m-%dT%H:%M") \
                    .replace(tzinfo=_Kyiv("Europe/Kyiv"))
            except (KeyError, ValueError):
                continue
            reference_bt.append((rec["home"], rec["away"], t, rec["sport"]))
    rich_bt = {s: sum(1 for *_x, sp in reference_bt if sp == s) >= 40
               for s in ("B", "T")}

    def _in_reference_bt(r) -> bool:
        # местные написания эталона — как у футбола (07.10); и «спроси
        # эталон» (правило (в)) — тоже как у футбола
        if _in_reference_local(r, r.sport) or _confirmed(r):
            return True
        # книга 138: трансляция турнира одним куском — пары у неё нет по
        # определению; эфир подтверждён, если рядом с показом в эталоне
        # начинается матч этого турнира (`pipeline.tournament_whole`)
        if ((r.program.extra or {}).get(pipeline.TOURNAMENT) or {}).get("эталон"):
            return True
        for h, a, t, sp in reference_bt:
            if sp != r.sport:
                continue
            if abs((r.start_kyiv - t).total_seconds()) > 3 * 3600:
                continue
            if (names.same_team(r.home, h) and names.same_team(r.away, a)) \
                    or (names.same_team(r.home, a)
                        and names.same_team(r.away, h)):
                return True
        return False

    before = len(found)
    found = sift(found, lambda domain, r: (
        not guessed(domain, r)
        or r.sport not in ("B", "T")
        or not rich_bt.get(r.sport)
        or _за_краем(r.start_kyiv.date())             # книга 184, З4
        or _in_reference_bt(r)),
        снято, СНЯТО_НЕТ_В_ЭТАЛОНЕ_БТ,
        "эфир угадан, а пары нет в эталоне в ±3 ч — запись")
    if before - len(found):
        print("повторы без эталона (баскет/теннис): "
              f"убрано {before - len(found)}")

    # книга 241: показ теннисного матча С ПАРОЙ, а турнир строки сейчас не
    # идёт — запись, даже если сайт написал «Live» (`broadcast.pair_show_off`)
    известные_турниры = broadcast.tournaments(reference_full)

    def _турнир_не_идёт(domain, r) -> bool:
        if r.sport != "T" or broadcast.is_title("T", r.home, r.away):
            return False
        extra = r.program.extra or {}
        if pipeline.TOURNAMENT in extra or SAME_TIE in extra:
            return False                      # трансляция турнира, встреча сборных
        if _за_краем(r.start_kyiv.date()) or _in_reference_bt(r):
            return False
        return bool(broadcast.pair_show_off(
            r.program.title, r.program.league_raw, r.program.match_raw,
            r.start_kyiv, известные_турниры, firm=not guessed(domain, r)))

    before = len(found)
    found = sift(found, lambda domain, r: not _турнир_не_идёт(domain, r),
                 снято, СНЯТО_ТУРНИР_НЕ_ИДЁТ,
                 "турнир строки узнан, а в эталоне этих дней его матчей нет — запись")
    if before - len(found):
        print(f"теннис, турнир не идёт: убрано {before - len(found)}")

    # Ближайший к матчу показ — эфир, остальные показы пары у сайта рядом с
    # матчем — записи (`nearest_shows`, 13.10: запись первого матча 17:25
    # у Rai Sport и живой ответный 19:05 у Rai 2 — оба в ±3 ч эталона)
    def _kickoff(r):
        sport = r.sport or "F"
        times = []
        local = local_reference_time(r.home, r.away, r.start_kyiv, sport,
                                     reference_local)
        if local is not None:
            times.append(local)
        # матч, которым эталон подтвердил показ (правило (в)): его начало —
        # тоже кандидат, иначе строка, прошедшая сверку мостом «одна сторона»,
        # осталась бы без времени матча и без проверки заставки
        got = judge.confirm(r.home, r.away, r.start_kyiv, sport)
        if got is not None:
            times.append(got.start.replace(tzinfo=r.start_kyiv.tzinfo))
        pool = ([(h, a, t) for h, a, t in confirm] if sport == "F" else
                [(h, a, t) for h, a, t, sp in reference_bt if sp == sport])
        for h, a, t in pool:
            if abs((r.start_kyiv - t).total_seconds()) > 3 * 3600:
                continue
            if (names.same_team(r.home, h) and names.same_team(r.away, a)) \
                    or (names.same_team(r.home, a)
                        and names.same_team(r.away, h)):
                times.append(t)
        return min(times, key=lambda t: abs(r.start_kyiv - t)) if times else None

    группы_матча: dict[tuple, tuple] = {}

    def _show_group(domain: str, r) -> tuple:
        # ключ группы — пара по именам (`show_key`), но показы ОДНОГО матча
        # эталона сводятся в группу первого из них: у студии «Før HB Køge -
        # Brøndby IF» и у эфира «HB Køge - Brøndby IF» имена разные, а матч
        # один (правило 2 `nearest_shows`, 20.10). Показ вне окна эталона
        # (Al Ittihad 19:55 при начале 21:00, книга 051) остаётся со своим
        # именным ключом — и попадает в ту же группу, что одноимённый показ
        # 20:55, как и до 20.10
        key = show_key(domain, r)
        got = judge.confirm(r.home, r.away, r.start_kyiv, r.sport)
        if got is not None and got.entry.get("fs_id"):
            матч = (_bare_domain(domain), r.sport or "", "fs:" + got.entry["fs_id"])
            key = группы_матча.setdefault(матч, key)
        return key

    found, ушли = nearest_shows(found, _kickoff, guessed, _show_group)
    for (domain, r), почему in ушли:
        снято.append(removed_row(СНЯТО_НЕ_БЛИЖАЙШИЙ, domain, r, почему))
    if ушли:
        print(f"показы пары дальше от матча, чем другой показ сайта: "
              f"убрано {len(ушли)}")

    # Поздний показ — ПОСЛЕ сверки с эталоном (13.10, вопрос владельца:
    # Италия W — Беларусь W на Rai 2): запись первого матча 17:25 у
    # Rai Sport сама снята как «эфир без эталона», но успевала стать
    # «первым показом» пары и снимала живой эфир 19:05 как повтор.
    # Первым показом пары считается только строка, оставшаяся эфиром.
    # Межфайловые повторы у источников без честного флага (см. константу):
    # та же пара (в любом порядке команд) позже первого показа — запись.
    # Первый показ — по всем эфирным строкам сайта, снимается только
    # угаданное (`first_shows`)
    firsts = first_shows(found)

    def _late_show(domain: str, r) -> bool:
        # книга 138: трансляция турнира одним куском, эфир которой
        # подтвердил эталон (рядом с показом начинается матч турнира), —
        # не повтор первой сессии: сессии у турнира каждый день, а зовёт
        # их сайт одинаково («Tenis ATP Torino 2026», ipko.tv)
        if ((r.program.extra or {}).get(pipeline.TOURNAMENT) or {}).get("эталон"):
            return False
        first = late_show(domain, r, firsts, _kickoff)      # книга 189: свой матч
        if first is None:
            return False
        снято.append(removed_row(
            СНЯТО_ПОЗДНИЙ_ПОКАЗ, domain, r,
            f"та же пара у этого сайта раньше: {first.strftime('%d.%m %H:%M')}"))
        return True

    found = [(domain, r) for domain, r in found if not _late_show(domain, r)]

    # «Грязные» минуты у угаданного эфира — признак записи: прямые
    # трансляции начинаются на :00/:05/…/:55, а повтор в сетке стартует
    # где закончился прошлый блок (`Man Utd - Ipswich` в 00:17 и
    # `Crystal Palace - Man City` в 03:47 у movistarplus — поймано
    # владельцем на витрине 02.09). Честно помеченных сайтов не касается.
    # Кроме заставки — `odd_minute_record` (книга случаев 050)
    # книга 146: трансляция турнира, эфир которой подтвердил эталон, — не
    # запись и на неровной минуте (у неё нет пары, а значит и «начала матча»)
    found = sift(found, lambda domain, r: (
        not guessed(domain, r)
        or bool(((r.program.extra or {}).get(pipeline.TOURNAMENT) or {}).get("эталон"))
        or not odd_minute_record(r.start_kyiv, _kickoff(r))),
        снято, СНЯТО_ГРЯЗНЫЕ_МИНУТЫ,
        "эфир угадан, начало не на :00/:05/…/:55 и не заставка перед матчем — запись")

    # Сетки отдают сразу две недели вперёд. Обрезаем по правилу владельца
    # «сегодня и не больше 6 дней вперёд» (01.09), а НЕ по окну скачивания:
    # недельная сетка уже привезла дальние дни одним запросом, выбрасывать
    # их — терять понедельник бесплатно (поймано владельцем 03.09 по
    # sporttv.pt). Окно `days` управляет только числом СКАЧИВАЕМЫХ страниц.
    # С `--all` видно всё, что пришло.
    def in_window(day: _date) -> bool:
        if args.date:
            return day == _date.fromisoformat(args.date)
        if args.all:
            return True
        # окно витрины — киевские сутки: игры идут с киевским временем, а
        # часы GitHub (UTC) в 22:30 ещё во вчерашнем дне Киева
        first = daytime.today("Europe/Kyiv")
        return first <= day <= first + timedelta(days=6)

    found = [x for x in found if in_window(x[1].start_kyiv.date())]

    found.sort(key=lambda x: x[1].start_kyiv)
    found, копий = unique_rows(found)
    if копий:
        print(f"одна передача с нескольких страниц сайта — копий убрано: {копий}")

    # Другой вид спорта — тем же окном дней, без склейки: одна строка на
    # (сайт, канал, заголовок, время). Это отдельный список для вкладки
    # «Other Sport» админки, с футболом/баскетом/теннисом не смешивается
    # (владелец 03.10); вид спорта словами — из раздела «другие» markers.json
    other_rows = [x for x in other_rows if in_window(x[1].start_kyiv.date())]
    if redo_mode:
        # дозабор (Д7): только строки с перекачанных страниц
        other_rows = [x for x in other_rows if redo.program_redone(x[1].program)]
    seen_other: set = set()
    other_out: list[dict] = []
    for domain, r in sorted(other_rows, key=lambda x: x[1].start_kyiv):
        key = (domain, r.program.channel_raw or "", (r.program.title or "")[:200],
               r.start_kyiv)
        if key in seen_other:
            continue
        seen_other.add(key)
        other_out.append({
            "домен": domain,
            "канал": r.program.channel_raw or "",
            "заголовок": (r.program.title or "")[:200],
            "лига": (r.program.league_raw or "")[:120],
            # страница, где строка найдена, — для ссылки «открыть расписание
            # канала» на вкладке Other Sport (владелец 04.10)
            "url": r.program.source_url or "",
            "вид": r.sport_group or "другое",
            "слово": r.reason.split(":", 1)[-1].strip()[:60],
            "start_kyiv": r.start_kyiv.strftime("%Y-%m-%dT%H:%M"),
            "start_utc": (r.start_utc.strftime("%Y-%m-%dT%H:%M")
                          if r.start_utc else ""),
            **redo.marker(redo_mode),
        })
    if other_out:
        kinds = len({x["вид"] for x in other_out})
        print(f"другой вид спорта: {len(other_out)} строк(и), видов {kinds} — "
              f"во вкладку «Other Sport»")

    # Трансляция турнира без пары игроков: каждый сайт зовёт её по-своему
    # («China Open - Beijing», «ATP 500 - BEIJING», «BEIJING 2026 - QUARTOS DE
    # FINAL»), и склейка по буквам их не сводит. Узнаём тур и город по
    # словарю и эталону — строка получает общее имя «ATP Beijing», и сайты
    # ложатся одной строкой со всеми каналами (владелец 04.10,
    # `app/broadcast.py`). Не узнали — остаётся как написал сайт
    known_tournaments = broadcast.tournaments(reference_full)
    сведено, не_узнаны = 0, set()
    # книга 176: строки, чьё имя — сведённое название турнира (id строки);
    # игра из таких строк уходит в итог с меткой `broadcast.MERGED`
    командных, сведённые_строки = 0, set()
    for domain, r in found:
        if r.sport != "T" or not broadcast.is_title("T", r.home, r.away):
            continue
        if TIE_KEY in ((r.program.extra or {}).get(pipeline.TOURNAMENT) or {}):
            сведённые_строки.add(id(r))
            continue        # книга 149: следующая игра встречи уже названа
        заголовок = " ".join(x for x in (r.program.title, r.program.league_raw,
                                         r.program.sport_raw) if x)
        ключ = broadcast.key(заголовок, known_tournaments)
        имя = broadcast.tournament(заголовок, known_tournaments)
        if имя:
            r.home, r.away = имя, broadcast.SESSION
            # книга 146: у сведённой строки название турнира — само имя; лига
            # первого по времени сайта («tenis Tenis Ziua 6») ей не подпись.
            # Книга 148: подпись — название турнира у эталона, одно на все
            # дни турнира (и на те, на которые сетки в эталоне ещё нет);
            # турнира в эталоне нет — пусто
            r.league = (known_tournaments.get("leagues") or {}).get(ключ, "")
            сведено += 1
            сведённые_строки.add(id(r))
            continue
        # книга 176: командный турнир (Кубок Дэвиса) тура и города не несёт —
        # его название на языке сайта знает словарь лиг (`broadcast.team_show`)
        # К0: только строка без пары — показ матча («страна — страна и слово
        # стадии») сводит с матчем эталон
        командный, лига = (broadcast.team_show(заголовок, reference_full)
                           if broadcast.no_pair(r.home, r.away) else ("", ""))
        if командный:
            # книга 178, К4: у эталона в этот час ровно одна встреча турнира
            # — строка её и показывает: пара и лига из эталона, строка
            # садится к матчу. Книга 181, К5: встреча началась раньше и ещё
            # идёт — строка показывает её следующую игру. Встречи нет (пары
            # ещё не названы) — название турнира и служебная сторона
            встреча = broadcast.team_tie(командный, r.start_kyiv, reference_full)
            if встреча:
                r.home, r.away = встреча.get("home") or "", встреча.get("away") or ""
                r.league = встреча.get("league") or лига
                # книга 181: строки одной встречи сойдутся в одну игру (`fold_ties`)
                same_tie(r, broadcast.tie_key(встреча), командный)
            else:
                r.home, r.away = командный, broadcast.SESSION
                r.league = лига
                сведённые_строки.add(id(r))
            командных += 1
        else:
            не_узнаны.add((domain, (r.program.title or "")[:70]))
    if сведено or командных or не_узнаны:
        print(f"трансляции турниров без пары: сведено по туру и городу {сведено}; "
              f"по названию командного турнира {командных}; "
              f"город не узнан у {len(не_узнаны)} заголовков"
              + ("".join(f"\n   • {d}: {t}" for d, t in sorted(не_узнаны)[:12])
                 if не_узнаны else ""))

    # Одна игра, найденная на трёх сайтах, — одна строка с тремя каналами
    # (ТЗ разд. 9). Разбор по сайтам ниже сохраняем: по нему видно, откуда
    # что пришло, и проверяется сама склейка.
    # Лигу показываем канонически (`ENGLAND: Premier League`), а не так, как
    # её назвал сайт. Канона ещё нет — оставляем сырое имя: оно попадёт в
    # очередь названий и станет каноном после подтверждения.
    games = merge.merge([
        merge.Entry(source=domain, channel=r.program.channel_raw,
                    home=r.home, away=r.away, start=r.start_kyiv,
                    sport=r.sport,
                    league=league_canon.get(r.league, r.league), payload=r)
        for domain, r in found])

    # книга 181: строки одной встречи командного турнира — одна игра, и там,
    # где склейка их не свела (имена не на том языке, показ дальше окна)
    games, встреч_сведено = fold_ties(games)
    if встреч_сведено:
        print(f"встречи командных турниров: игр влито в игру своей встречи — {встреч_сведено}")

    games, повторы = drop_reference_repeats(games, reference_full)
    for g, матч in повторы:
        for e in g.entries:
            # fs_id — заливке: строка на СТАРОМ времени перенесённой эталоном
            # игры не повтор, а сетка сайта, которую он ещё не обновил
            # (`store.moved_repeat_rows`, #7999)
            снято.append({**removed_row(СНЯТО_СЫГРАН, e.source, e.payload,
                                        f"эталон: {_ref_text(матч)}"),
                          "fs_id": матч.get("fs_id") or ""})
    if повторы:
        print(f"повторы сняты по flashscore: {len(повторы)} (матч уже сыгран, "
              f"канал крутит запись)"
              + "".join(f"\n   • {g.start.strftime('%d.%m %H:%M')} {g.home} — "
                        f"{g.away} [{', '.join(g.channels)}] ← {_ref_text(матч)}"
                        for g, матч in повторы))

    # книга 180: повтор матча, сыгранного больше 60 часов назад, — эталон
    # этого сбора его уже не держит, помнит память сборов (`app/played.py`)
    # книга 184, З4: игру позже края занятого эталона память не судит — её
    # правило П2 ждёт подтверждения эталоном, а эталона на этот день нет
    _судимые, старые = played.drop_replays(
        # книги 208, 210 (П6, П7): память судит и вчерашний матч — у любой игры
        [g for g in games if not _за_краем(g.start.date())], память_сыгранных, judge)
    сняты_памятью = {id(g) for g, _матч in старые}
    games = [g for g in games if id(g) not in сняты_памятью]
    for g, матч in старые:
        for e in g.entries:
            снято.append(removed_row(СНЯТО_СТАРЫЙ_ПОВТОР, e.source, e.payload,
                                     f"память сборов: {_ref_text(матч)}"))
    if старые:
        print(f"повторы сыгранных матчей сняты по памяти сборов: {len(старые)}"
              + "".join(f"\n   • {g.start.strftime('%d.%m %H:%M')} {g.home} — "
                        f"{g.away} [{', '.join(g.channels)}] ← {_ref_text(матч)}"
                        for g, матч in старые))

    games, late = drop_late_repeats(games)
    for g, earlier in late:
        for e in g.entries:
            снято.append(removed_row(
                СНЯТО_ПОЗДНИЙ_ПОВТОР, e.source, e.payload,
                f"та же пара раньше: {earlier.start.strftime('%d.%m %H:%M')} "
                f"[{', '.join(earlier.channels)}]"))
    if late:
        print(f"поздние повторы сняты: {len(late)} (та же пара уже была раньше "
              f"у другого сайта)"
              + "".join(f"\n   • {g.start.strftime('%d.%m %H:%M')} {g.home} — "
                        f"{g.away} [{', '.join(g.channels)}] ← "
                        f"{earlier.start.strftime('%d.%m %H:%M')}"
                        for g, earlier in late))

    # Полная программа канала главнее чужой строки про этот канал (слово
    # владельца 26.10, #7042): сайт показывает игру на одном канале, а его
    # сплошная сетка другого канала в это время занята другой передачей —
    # строку агрегатора «игра на том канале» не берём (`app/channel_grid.py`)
    games, чужие = channel_grid.drop_contradicted(
        games, channel_grid.Grids(pages, channel_grid.load_map()),
        reference_full)
    for g, e, b in чужие:
        снято.append(removed_row(СНЯТО_ЧУЖАЯ_СЕТКА, e.source, e.payload,
                                 f"у {b} сплошная программа «{e.channel}», "
                                 f"а игра у него на другом канале"))
    if чужие:
        print(f"строк, которые опровергла полная программа канала: {len(чужие)}"
              + "".join(f"\n   • {e.start.strftime('%d.%m %H:%M')} {g.home} — "
                        f"{g.away}: «{e.channel}» ({e.source}) ← программа {b}"
                        for g, e, b in чужие))

    # Книга 167: один канал в одну минуту показывает одну игру — запись с
    # именами на непрочитанной письменности (арабский yallakora.com) вливается
    # в игру, которую тот же канал показывает по другому сайту
    games, влитые = channel_grid.fold_same_channel(games, channel_grid.load_map())
    if влитые:
        print(f"влито по каналу и минуте: {len(влитые)} (имена на непрочитанной "
              f"письменности, тот же канал в ту же минуту у другого сайта)"
              + "".join(f"\n   • {имена} → {g.start.strftime('%d.%m %H:%M')} "
                        f"{g.home} — {g.away} [{', '.join(g.channels)}]"
                        for имена, g in влитые))

    games, мульти = drop_multicast(games)
    for g, e, n in мульти:
        снято.append(removed_row(СНЯТО_МУЛЬТИКАСТ, e.source, e.payload,
                                 f"«{e.channel}» у {e.source}: {n} игр в "
                                 f"{e.start.strftime('%d.%m %H:%M')}"))
    if мульти:
        разом = sorted({(e.source, e.channel, e.start.strftime('%d.%m %H:%M'), n)
                        for _, e, n in мульти})
        print(f"мультикаст снят: строк {len(мульти)} (канал сайта показывает "
              f"несколько игр разом)"
              + "".join(f"\n   • {s}: {c} {t} — игр {n}" for s, c, t, n in разом))

    # Книга 152: канал одного сайта стоит у игры один раз — сайт пишет матч
    # двумя строками (первый тайм, вставка, второй тайм), и канал стоял у
    # игры дважды со сдвигом на час (digisport.ro, dr.dk)
    games, части = one_row_per_channel(games)
    for g, e, keep in части:
        снято.append(removed_row(
            СНЯТО_ВТОРАЯ_ЧАСТЬ, e.source, e.payload,
            f"«{e.channel}» у {e.source} уже стоит у этой игры: строка "
            f"{keep.start.strftime('%d.%m %H:%M')}"))
    if части:
        print(f"вторые строки того же канала у той же игры сняты: {len(части)}"
              + "".join(f"\n   • {g.home} — {g.away}: «{e.channel}» ({e.source}) "
                        f"{e.start.strftime('%d.%m %H:%M')} ← осталась "
                        f"{keep.start.strftime('%d.%m %H:%M')}"
                        for g, e, keep in части))

    # Журнал снятого (владелец: «ничто не теряется молча»): каждая строка,
    # снятая фильтром повторов, — поимённо, тем же окном дней, что витрина
    снято = [x for x in снято if not x["start_kyiv"]
             or in_window(_date.fromisoformat(x["start_kyiv"][:10]))]
    if снято:
        по_фильтрам: dict[str, int] = {}
        for x in снято:
            по_фильтрам[x["фильтр"]] = по_фильтрам.get(x["фильтр"], 0) + 1
        print(f"снято фильтрами повторов (в окне витрины): {len(снято)} — "
              + "; ".join(f"{k}: {v}" for k, v in по_фильтрам.items())
              + " (поимённо — matches.md и games.json «снято»)")

    lines = ["# Матчи с живого обхода", "",
             f"Игр: **{len(games)}** (строк с сайтов: {len(found)}). "
             f"Время киевское.", "",
             "| Когда | Матч | Лига | Каналы |", "|---|---|---|---|"]
    print(f"строк с сайтов: {len(found)}, игр после склейки: {len(games)}\n")
    for g in games:
        when = g.start.strftime("%d.%m %H:%M")
        mark = " ×" + str(len(g.entries)) if len(g.entries) > 1 else ""
        print(f"  {when}  {g.home[:22].ljust(22)} — {g.away[:22].ljust(22)}"
              f" {g.league[:26].ljust(26)}{mark}")
        lines.append(f"| {when} | {g.home} — {g.away} | {g.league} | "
                     f"{', '.join(g.channels)} |")

    lines += ["", "## Строки по сайтам", "",
              "| Когда | Сайт | Канал | Матч | Лига |", "|---|---|---|---|---|"]
    for domain, r in found:
        lines.append(f"| {r.when} | {domain} | {r.program.channel_raw} | "
                     f"{r.home} — {r.away} | {r.league} |")
    if снято:
        lines += ["", "## Снято фильтрами повторов", "",
                  "| Когда | Сайт | Канал | Заголовок | Фильтр | Почему |",
                  "|---|---|---|---|---|---|"]
        for x in sorted(снято, key=lambda x: (x["start_kyiv"], x["домен"])):
            lines.append(f"| {x['start_kyiv'].replace('T', ' ')} | {x['домен']} | "
                         f"{x['канал']} | {x['заголовок'][:80]} | {x['фильтр']} | "
                         f"{x['почему']} |")
    if problems:
        print("\nне разобрано:")
        lines += ["", "## Не разобрано", ""]
        for text in problems:
            print("  •", text)
            lines.append(f"- {text}")

    out = Path(args.md) if args.md else folder / "matches.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")

    if redo_mode:
        # дозабор (Д7): в games.json — только докачанное: у игр — записи с
        # перекачанных и открывшихся страниц (игра без них выбрасывается),
        # «на разбор» — тоже только с них. Склейка и повторы уже посчитаны
        # по всем страницам — старые страницы были только контекстом
        было_игр = len(games)
        games = redo.keep_redone_games(games)
        unsolved = [(d, r) for d, r in unsolved if redo.program_redone(r.program)]
        print(f"дозабор: в games.json только докачанное — игр {len(games)} из "
              f"{было_игр} (страниц перекачано и открылось: {len(redone)})")

    # Машиночитаемый двойник отчёта: его забирает `scripts/games_import.py`
    # и кладёт игры в базу для сайта (этап 4). Человеку — matches.md, коду — это.
    window = args.days or plan_days(Path(args.plan))
    previous = previous_counts(прошлый_путь)
    verdict = (too_few(len(games), window, previous)
               if args.strict and not args.date else "")
    # Книга 114 (аудит 13.11): сторож эталона и запись «сайт просел на дату»
    # (`app/etalon_guard.py`). Судим только полный плановый сбор: у скана
    # даты и дозабора эталон неполный по делу.
    # Э: эталон пустой или урезанный — сбор красный, результат не кладётся,
    #    витрина остаётся на прошлом сборе, владельцу уходит тревога.
    # С: просадки сайтов по датам — пока только запись в games.json
    просадки: list[dict] = []
    if args.strict and not args.date and not redo_mode:
        прошлый = прошлый_итог
        сегодня = daytime.today("Europe/Kyiv")
        эталон_плох = etalon_guard.etalon_error(etalon_guard.etalon_verdict(
            reference_full, прошлый.get("эталон") or [], сегодня))
        verdict = эталон_плох or verdict
        просадки = etalon_guard.site_drops(
            [{"start_kyiv": g.start.strftime("%Y-%m-%dT%H:%M"),
              "entries": [{"source": e.source,
                           "start_kyiv": e.start.strftime("%Y-%m-%dT%H:%M")}
                          for e in g.entries]} for g in games],
            прошлый, сегодня, window)
        if просадки:
            print(f"сайт просел на дату (только запись): {len(просадки)}")
            for x in просадки[:20]:
                print(f"   {x['сайт']} {x['дата']}: было {x['было']}, "
                      f"стало {x['стало']}, сборов подряд {x['подряд']}")
    # «собрано» — ВСЕГДА в UTC: заливка (`store.log_run`) и возраст файла
    # (`crawl_fetch.age_hours`) считают метку UTC-часами. На GitHub так и
    # было само собой, а сервер (mojtv, киевский пояс) писал местное время —
    # и его сборы показывались на 3 часа позже, ломая порядок «Last 3 runs»
    # (жалоба владельца 26.09)
    payload = {"собрано": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
               "игр": len(games),
               # окно этого прогона и память «сколько игр давало каждое
               # окно» — для порога провала следующего (A4)
               "окно": 0 if args.date else window,
               "по_окнам": (previous if args.date
                            else {**previous, str(window): len(games)}),
               "оценка": verdict,
               "эталон": reference_full,
               # книга 184, З5: эталон не свой, а занят у прошлого полного
               # сбора — когда тот собран, сколько записей, край
               **({etalon_prev.KEY: заём.mark} if заём.records else {}),
               "разобрано": parsed_counts,
               # другой вид спорта — отдельным списком во вкладку «Other
               # Sport» админки (владелец 03.10)
               "другие_виды": other_out,
               # нерешённые строки — человеку в модерацию (правило 04.09)
               "на_разбор": [{
                   "домен": domain,
                   "канал": r.program.channel_raw or "",
                   "home": r.home, "away": r.away,
                   "league": r.league or r.program.league_raw or "",
                   "start_kyiv": (r.start_kyiv.strftime("%Y-%m-%dT%H:%M")
                                  if r.start_kyiv else ""),
                   "raw_title": (r.program.title or "")[:200],
                   # адрес страницы, где строка найдена: в вопросе очереди
                   # владелец открывает по нему сразу канал и дату (08.10)
                   "url": (r.program.source_url or "")[:500],
                   **redo.marker(redo_mode),
               } for domain, r in unsolved],
               # строки, снятые фильтрами повторов, поимённо (сайт, канал,
               # заголовок, время, фильтр, почему) — заливка ключ не читает
               "снято": снято,
               # книга 213: строки, которые разбор счёл передачей, а не
               # матчем, — по ним сервер гасит прежние отметки той же строки
               "не_матч": не_матч,
               # книга 113: прямой эфир со спорной лигой без эталона —
               # красной строкой на витрину владельца, не в игры
               "без_эталона": без_эталона,
               # книга 117: прошедшие строки, отброшенные сразу, — счётом
               "прошедшие": прошедшие,
               # книга 122: {сайт: строк} — пара взята из заголовка, а не у
               # разборщика (его пару эталон не знает)
               "пара_из_заголовка": из_заголовка,
               # книги 133 и 136: {сайт: [{где, срезано, по, раз, пример}]} —
               # у пары срезаны лишние слова (по эталону или по книге знаний);
               # книга 139: «с кем» — рядом с какими разными командами
               # («перед» — после слов перед хозяевами, «после» — перед
               # словами после гостей), не больше `BESIDE_CAP` на сбор
               pipeline.TRIMMED: {
                   сайт: [{"где": где, "срезано": слова, "по": по,
                           "раз": раз, "пример": пример,
                           "с кем": {"перед": sorted(перед)[:BESIDE_CAP],
                                     "после": sorted(после)[:BESIDE_CAP]}}
                          for (где, слова, по), (раз, пример, перед, после)
                          in sorted(записи.items())]
                   for сайт, записи in sorted(срезы.items())},
               # книга 123: счёт игр по каналам сайтов и молчащие каналы —
               # заполняются ниже (`silence_keys`)
               # книга 114: просадки «сайт, дата» против прошлого сбора —
               # пока только запись (слово владельца: неделю наблюдаем)
               "просадки": просадки,
               "games": [{
                   # игра целиком из «угаданных» источников: при заливке её
                   # сверяют с УЖЕ лежащими в базе событиями той же пары —
                   # прошлый прогон мог видеть настоящий эфир (этап 6б)
                   "guess": int(all(guessed(e.source, e.payload)
                                    for e in g.entries)),
                   "sport": g.sport,
                   "league": g.league,
                   "home": g.home,
                   "away": g.away,
                   "start_kyiv": g.start.strftime("%Y-%m-%dT%H:%M"),
                   "start_utc": (g.first.payload.start_utc.strftime("%Y-%m-%dT%H:%M")
                                 if getattr(g.first.payload, "start_utc", None)
                                 else ""),
                   # книга 176: имя игры — сведённое название турнира, а не
                   # заголовок сайта: заливка переименует прежнюю строку базы
                   **({broadcast.MERGED: 1}
                      if g.away == broadcast.SESSION
                      and any(id(e.payload) in сведённые_строки for e in g.entries)
                      else {}),
                   # книга 181: игра — встреча командного турнира (его
                   # название): заливка сделает прежнюю строку этого турнира
                   # без пары матчем (`store.tie_named`)
                   **tie_field(g),
                   # дозабор (Д7): пары имён и время выброшенных старых
                   # записей — заливка узнаёт по ним уже влитую игру
                   **redo.links_field(g),
                   "entries": [{
                       "source": e.source,
                       "channel": e.channel,
                       # время САМОЙ строки сайта (время игры — по самой
                       # ранней строке): «время?» заливка ставит каналу по
                       # его времени, а не по времени склейки (#8223, 28.10:
                       # одна строка teleman на 15:55 красила все 20 каналов)
                       "start_kyiv": e.start.strftime("%Y-%m-%dT%H:%M"),
                       "url": getattr(getattr(e.payload, "program", None),
                                      "source_url", "") or "",
                       "raw_title": getattr(getattr(e.payload, "program", None),
                                            "title", "") or "",
                       # дозабор (Д7): запись с перекачанной страницы
                       **redo.marker(redo_mode and redo.program_redone(
                           getattr(e.payload, "program", None))),
                   } for e in g.entries],
               } for g in games]}
    # дозабор (схема сбоев, шаг 5; app/redo.py, Д7): отчёт с разделом
    # «дозабор» → в games.json «режим»: «дозабор» — по нему сервер вливает
    # итог «только добавить», ничего не гася; и только помеченное. Прочим
    # отчётам — ничего
    payload.update(redo.games_mark(report_data))
    # книга 125: память каналов страниц — следующему сбору; счёт страниц, не
    # прочитанных своим разборщиком, — серверу для уведомления
    fallback_read.own_rows(запасное, parsed_counts)       # З6: сайт целиком без строк?
    payload[fallback_read.PAGES_KEY] = память_страниц
    payload[fallback_many.MANY_KEY] = память_многих             # книга 171, М2
    # книга 180: записи эталона, подтвердившие игры этого сбора, — в память
    # сыгранных матчей следующим сборам
    played.remember(память_сыгранных, games, judge)
    payload[played.KEY] = played.dump(память_сыгранных)
    payload[channel_spelling.KEY] = {сайт: пары for сайт, пары in написания.items() if пары}
    for строка_написания in channel_spelling.words(payload[channel_spelling.KEY]):
        print(f"написание канала отличается от списка: {строка_написания}")
    if тень_многих:
        сошлось = sorted({k.split("|", 1)[0] for k, ok in тень_многих.items() if ok})
        print(f"запасное чтение, страницы с несколькими каналами: в тени сверено "
              f"{len(тень_многих)}, общий способ сошёлся со своим разборщиком у "
              f"{len(сошлось)}: {', '.join(сошлось) or '—'}")
        # книга 175, К2: у кого общий способ читает и пометку эфира
        с_пометкой = sorted({k.split("|", 1)[0] for k, v in память_многих.items()
                             if тень_многих.get(k) and fallback_many.live_way(v)})
        print(f"запасное чтение, пометка эфира общим способом сошлась у "
              f"{len(с_пометкой)}: {', '.join(с_пометкой) or '—'}")
    payload[fallback_read.COUNT_KEY] = запасное
    for сайт, счёт in sorted(запасное.items()):
        print(f"запасное чтение: {сайт} — страниц без строк своего разборщика "
              f"{счёт['страниц']}, строк расписания на них {счёт['строк']}, "
              f"канал известен у {счёт['канал_известен']}")
    # книга 123: сторож «канал замолчал» судит только полный плановый сбор
    # (как сторож эталона выше); дозабор и скан даты счёт переносят как есть
    молчат = silence_keys(payload, прошлый_итог, parsed_counts,
                          full=bool(args.strict and not args.date and not redo_mode))
    if молчат:
        print(f"каналы молчат (страницы читаются, игр нет): {len(молчат)}")
        for x in молчат[:20]:
            print(f"   {x['сайт']} — {x['канал']}: было игр {x['было']}, "
                  f"сборов подряд {x['подряд']}")
    if redo_mode:
        payload = redo.only_redone(payload)
    games_out = out.parent / "games.json"
    games_out.write_text(json.dumps(payload, ensure_ascii=False, indent=1),
                         encoding="utf-8")
    print(f"\nотчёт: {out}\nигры для базы: {games_out}")
    if verdict:
        print(verdict)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
