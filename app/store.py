# -*- coding: utf-8 -*-
"""Игры в базе: запись склеенных игр, срок жизни, выборка для сайта.

Обход отдаёт `games.json` (его пишет `scripts/parse_live.py`), сюда он
попадает через `scripts/games_import.py`. Здесь три обязанности:

  - `save_games()` — влить свежие игры в `events` / `event_channels`.
    Игра, которой в этом прогоне не было, НЕ удаляется (ТЗ разд. 10):
    из базы её убирает только срок жизни.
  - `purge_expired()` — убрать игры, у которых время вышло. Правило одно:
    начало + грейс по виду спорта (или свой `grace_minutes` у игры).
  - `schedule()` — готовые строки для публичной страницы.

Свежая строка от сайта считается точнее лежащей в базе: время и лига
обновляются, если пришли лучше. Канал, пропавший из источника, после первого
же неподтверждения (`MISS_LIMIT`, `event_channels.miss_count`; когда сбор вправе
считать канал пропавшим — правила в `app/miss.py`) не исчезает молча: на витрине
он остаётся перечёркнутым «снят» (владелец 22.09, случай #3354), а в API не
отдаётся. Вернулся в расписание — заливка сбросит счётчик, канал оживёт сам.
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import sqlite3
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from . import broadcast, channel_owner, channel_page, league_words, merge, miss, names, redo

# Грейс после начала, минуты (ТЗ разд. 10). Число-уговор, не измерение;
# правится в админке («Настройки»), здесь только значения по умолчанию.
GRACE_MINUTES = {"F": 130, "B": 190, "T": 240}
DEFAULT_GRACE = 240          # незнакомый спорт живёт по самому долгому правилу
#: Канал гаснет (на витрине — перечёркнут «снят») после стольких обходов
#: подряд, доказавших, что ЕГО сайт канал больше не показывает (что считать
#: доказательством — правила `app/miss.py`).
#: Было 3; владелец 03.10: «да» на один — неверный канал уходит сразу
#: (#2579: maxsport.live перенёс матч с MAX Sport 4 на MAX Sport 1).
MISS_LIMIT = 1
#: подсветка нового (правка владельца 12.09: «вчерашние игры уже не новые,
#: новые — только каналы, которые к ним добавились»): игра зелёная лишь
#: полсуток после первого появления, канальный бейдж живёт двое суток
FRESH_GAME_HOURS = 12        # сколько часов игра считается «новой»
FRESH_CHANNEL_HOURS = 48     # сколько часов «новым» считается добавленный канал
OTHER_SPORT_GRACE_MIN = 180  # начавшееся на вкладке «Other Sport» держим 3 часа
#: канал «добавился», если появился у игры хотя бы на столько позже неё
#: самой — иначе каждый канал свежей игры носил бы бейдж
FRESH_CHANNEL_GAP = timedelta(hours=3)

def human_url(source_url: str | None, base_url: str | None, *,
              domain: str = "", start_kyiv: str | None = None,
              tz: str | None = None, channel: str | tuple = "") -> str:
    """Ссылка кнопки ↗ «Открыть расписание канала» — страница канала на
    день игры на сайте. Правила — `app/channel_page.py` (13.10: машинный
    адрес Sport Klub вёл человека на ошибку 401). `channel` — имя канала
    или несколько (`site_names`): словари сайтов знают имя, как его пишет
    САЙТ, а на витрине стоит имя владельца («YES Sport 3» ← «Sport1 4»)."""
    return channel_page.link(source_url, domain=domain or "",
                             base_url=base_url or "", start_kyiv=start_kyiv,
                             tz=tz, channel=channel or "")


def site_names(conn: sqlite3.Connection) -> dict[tuple[int, int], list[str]]:
    """Имена канала, как их пишет сайт: (источник, канал) → [список
    каналов источника, написания этого источника]; (None, канал) — общие
    написания без сайта. Одним проходом на всю витрину, а не запросом на
    каждый канал."""
    out: dict[tuple, list[str]] = {}
    for r in conn.execute("SELECT source_id, channel_id, raw_name FROM source_channels "
                          "WHERE channel_id IS NOT NULL ORDER BY include DESC, id"):
        out.setdefault((r[0], r[1]), []).append(r[2] or "")
    for r in conn.execute("SELECT source_id, channel_id, alias FROM channel_aliases "
                          "ORDER BY id"):
        out.setdefault((r[0], r[1]), []).append(r[2] or "")
    return out


def channel_names(names: dict, source_id, channel_id, shown: str) -> tuple:
    """Имена для `human_url` по порядку: как на этом сайте, имя витрины,
    общие написания."""
    return tuple(n for n in (*names.get((source_id, channel_id), ()), shown,
                             *names.get((None, channel_id), ())) if n)


def grace_map(conn: sqlite3.Connection) -> dict[str, int]:
    """Грейсы с учётом правок владельца в админке (`settings`: grace_F …)."""
    from . import db as _db
    out = dict(GRACE_MINUTES)
    for sport in out:
        value = _db.get_setting(conn, f"grace_{sport}")
        if value.isdigit():
            out[sport] = int(value)
    return out


def _iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%d %H:%M")


def db_time(text: str) -> str:
    # Время в БАЗЕ — всегда «ГГГГ-ММ-ДД ЧЧ:ММ» (через пробел): поиск игры
    # (`_find_event`) и окна сравнивают его как ТЕКСТ. В файлах сбора время
    # пишется через «T» («2026-10-17T19:30») — в базу оно идёт только через
    # эту функцию. 12.10.2026: ночная чистка записала #5904 с «T», заливка
    # скана даты не нашла его в окне («T» > « » по алфавиту) и завела дубль
    # #6039, а каналы #5904 погасли
    return (text or "").replace("T", " ").replace("Z", "").strip()[:16]


def normalize_times(conn: sqlite3.Connection) -> int:
    # Самопочинка: время с «T», записанное в базу в обход `db_time`, — к
    # общему виду, и время UTC — к киевскому (киевское главное: по нему
    # витрина сортирует и показывает). Зовётся на каждом заборе
    # (`games_import`, до «файл не менялся») и в начале заливки. 12.10:
    # #5904 с «T» стояла в конце дня на витрине (сортировка текстом), а её
    # UTC отстал на час — старая ночная чистка двигала только киевское
    from zoneinfo import ZoneInfo
    n = 0
    for column in ("start_kyiv", "start_utc"):
        n += conn.execute(
            f"UPDATE events SET {column} = substr(replace({column}, 'T', ' '), 1, 16) "
            f"WHERE {column} LIKE '%T%'").rowcount
    kyiv = ZoneInfo("Europe/Kyiv")
    for row in conn.execute("SELECT id, start_kyiv, start_utc FROM events").fetchall():
        try:
            want = _iso(datetime.fromisoformat(row["start_kyiv"]).replace(tzinfo=kyiv)
                        .astimezone(timezone.utc))
        except (TypeError, ValueError):
            continue
        if (row["start_utc"] or "") != want:
            n += conn.execute("UPDATE events SET start_utc = ? WHERE id = ?",
                              (want, row["id"])).rowcount
    if n:
        conn.commit()
    return n


def _parse_dt(text: str) -> datetime:
    return datetime.fromisoformat(text.replace("Z", "").strip())


def grace_for(sport: str, own: int | None,
              table: dict[str, int] | None = None) -> int:
    return own if own else (table or GRACE_MINUTES).get(sport or "", DEFAULT_GRACE)


# ── запись ───────────────────────────────────────────────────────────────────

@dataclass
class SaveStats:
    new: int = 0
    updated: int = 0
    channels: int = 0
    repeats: int = 0    # guess-игры, чья пара уже лежала в базе раньше
    time_off: int = 0   # строки, прилипшие к игре flashscore вопреки времени сайта
    titles_gone: int = 0  # отметки заголовков турниров, которых сайт больше не показывает
    #: книга 148: двойники сведённой трансляции турнира, влитые в неё
    titles_folded: int = 0
    #: книга 181: прежние строки турнира без пары, влитые во встречу
    ties_folded: int = 0
    gone: int = 0       # отметки каналов, погашенные этим сбором (`app/miss.py`)
    #: отметки игр-сирот — игр, которых в файле нет вовсе (сайт перенёс матч
    #: на другой день, #5104); те же правила `app/miss.py`
    orphans_gone: int = 0
    #: строки агрегаторов, не взятые потому, что у канала есть свой сайт
    #: (`app/channel_owner.py`), и строка для журнала по сайтам
    not_own: int = 0
    not_own_note: str = ""
    #: снятые прежние отметки тех же агрегаторов по тем же каналам
    not_own_dropped: int = 0
    #: книга 169: игры файла, которые не заведены второй игрой, — свой сайт
    #: канала показывает их на том же канале в ту же минуту
    #: (`channel_owner.Хозяева.тот_же_показ`), и убранные прежние двойники
    same_show: int = 0
    same_show_folded: int = 0
    #: время игр, записанное в базу с «T», приведено к общему виду (`db_time`)
    times_fixed: int = 0
    #: отметки, отозванные мультикастом (`multicast_rows`): канал сайта
    #: показывает несколько игр разом — сайт сам сказал, что это не канал игры
    multicast_gone: int = 0
    #: книга 213: отметки, отозванные списком «не_матч» (`not_match_rows`):
    #: строку, из которой отметка заведена, разбор теперь считает передачей
    not_match_gone: int = 0
    #: книга 217: отметки, отозванные потому, что у того же сайта на том же
    #: канале в минуту игры идёт не матч (другой вид спорта, запись, заставка)
    other_sport_gone: int = 0
    #: книга 217, для журнала заливки: какие отметки погашены —
    #: «#номер игры «канал сайта» (сайт)», по одной на отметку
    other_sport_rows: list = field(default_factory=list)
    #: строки сайта со старой датой, севшие к перенесённой эталоном игре
    #: (`_moved_event`), и тени таких игр, влитые в игру эталона
    moved: int = 0
    ghosts: int = 0
    #: отметки каналов, оставленные у перенесённой игры с «время?»: строку
    #: на старом времени разбор снял как повтор (`_keep_moved`, #7999)
    moved_kept: int = 0


def _хозяева_канала(conn: sqlite3.Connection, games: list[dict],
                    now: datetime) -> channel_owner.Хозяева:
    """Первый проход по файлу: чьи каналы и на какую глубину дали свои сайты.

    Идём только по строкам официальных источников — у остальных строк чей
    канал, спросим во втором проходе (`Хозяева.пропустить`)."""
    хозяева = channel_owner.Хозяева(conn, now)
    if not хозяева.официальные:
        return хозяева
    srcs = _sources_by_domain(conn)
    for game in games:
        день = (game.get("start_kyiv") or "")[:10]
        if not день:
            continue
        for entry in game.get("entries", []):
            source = srcs.get(entry.get("source") or "")
            if source is None or not хозяева.свой(source["id"]):
                continue
            channel_id = _channel_id(conn, entry.get("channel") or "?", source)
            if channel_id is not None:
                хозяева.учесть(source["id"], channel_id, день)
    return хозяева


def _sources_by_domain(conn: sqlite3.Connection) -> dict[str, sqlite3.Row]:
    # и под именем с `www.`: в файле пробы (`dispatch --urls`) источник
    # записан хостом адреса — без этого отметки каналов молча терялись
    # (грабля «проба — только посмотреть», проверка sporting.pt 13.10)
    out: dict[str, sqlite3.Row] = {}
    for r in conn.execute("SELECT id, domain, country FROM sources"):
        out[r["domain"]] = r
    for domain, r in list(out.items()):
        out.setdefault("www." + domain, r)
    return out


def _is_latin(name: str) -> bool:
    """Написано ли имя латиницей. Половины букв хватает: `Bodø/Glimt` и
    `Málaga` — латиница, `Кремонезе` — нет."""
    letters = [c for c in (name or "") if c.isalpha()]
    if not letters:
        return False
    latin = sum(1 for c in letters if "A" <= c.upper() <= "Z")
    return latin * 2 >= len(letters)


def _find_event(conn: sqlite3.Connection, game: dict) -> sqlite3.Row | None:
    """Ищем игру среди лежащих в базе теми же правилами, какими склеивали
    строки между сайтами (`app/merge.py`): спорт + обе команды + окно времени."""
    start = _parse_dt(game["start_kyiv"])
    lo = _iso(start - timedelta(minutes=merge.WINDOW_MINUTES))
    hi = _iso(start + timedelta(minutes=merge.WINDOW_MINUTES))
    incoming = merge.Entry(source="", channel="", home=game["home"],
                           away=game["away"], start=start,
                           sport=game.get("sport", ""))
    # replace: время, записанное с «T» в обход `db_time`, тоже в окне
    for row in conn.execute(
            "SELECT id, sport, team_home_auto, team_away_auto, start_kyiv, flags "
            "FROM events WHERE replace(start_kyiv, 'T', ' ') BETWEEN ? AND ?",
            (lo, hi)):
        stored = merge.Entry(source="", channel="",
                             home=row["team_home_auto"] or "",
                             away=row["team_away_auto"] or "",
                             start=_parse_dt(row["start_kyiv"]),
                             sport=row["sport"] or "")
        if merge._same_game(stored, incoming, names.SIMILAR_ENOUGH):
            return row
    return None


def _linked_event(conn: sqlite3.Connection, game: dict) -> sqlite3.Row | None:
    """Дозабор (`app/redo.py`, Д7): игра базы по «связям» игры файла — парам
    имён и времени её выброшенных старых записей (`redo.LINKS_KEY`). Те же
    правила, что `_find_event`; нет связей или ни одна не нашлась — None."""
    for link in game.get(redo.LINKS_KEY) or []:
        if not isinstance(link, dict) or not link.get("home") or not link.get("away"):
            continue
        try:
            found = _find_event(conn, {"home": str(link["home"]), "away": str(link["away"]),
                                       "start_kyiv": str(link.get("start_kyiv") or ""),
                                       "sport": game.get("sport", "")})
        except (ValueError, TypeError):
            continue
        if found is not None:
            return found
    return None


def _fs_event(conn: sqlite3.Connection, game: dict) -> sqlite3.Row | None:
    """Игра базы с той же меткой flashscore, что дала этой игре сверка с
    эталоном (`game["fs_id"]` ставит `games_import` по уверенной паре
    `canon.align`). Ищется ПЕРВОЙ: имена на разных языках и время сайта,
    расходящееся с эталоном, сюда не мешают. Разбор владельца 12.10: скан
    даты завёл дубли «Нюкасъл Юнайтед — Астън Вила» рядом с «Newcastle United
    FC — Aston Villa FC» (#5756) и Lokomotiv — Krasnodar рядом с #5904, а
    каналы прежних игр погасли. Кандидат должен быть ровно один."""
    fs = (game.get("fs_id") or "").strip()
    if not fs:
        return None
    rows = conn.execute(
        "SELECT id, sport, team_home_auto, team_away_auto, start_kyiv "
        "FROM events WHERE flags = ?", (f"fs:{fs}",)).fetchall()
    return rows[0] if len(rows) == 1 else None


def _fs_twin(conn: sqlite3.Connection, game: dict,
             team_ids: dict[str, int]) -> sqlite3.Row | None:
    """Игра с меткой flashscore в тот же киевский день и с теми же командами
    по канону — даже если время у сайта вне окна склейки.

    Кейс #2483/#2400 (14.09): `tvarenasport.com` написал «Dresden - Hertha
    13:00 uzivo», эталон — 20:30; строка легла двойней на 14:00, и владелец
    видел игру без каналов. Время игры — по flashscore (владелец 04.09),
    поэтому канал прилипает к игре эталона, а на витрине горит красной
    пометкой «время у сайта расходится». Не подтвердит его обход ближе к
    дате — погаснет обычным счётчиком пропусков. Кандидат должен быть ровно
    один: две игры тех же команд в один день (кубок + лига) — не гадаем."""
    home = _team_id(team_ids, game["home"])
    away = _team_id(team_ids, game["away"])
    if not home or not away or home == away:
        return None
    day = _iso(_parse_dt(game["start_kyiv"]))[:10]
    sport = game.get("sport") or ""
    rows = [r for r in conn.execute(
        "SELECT id, sport, team_home_auto, team_away_auto, start_kyiv FROM events "
        "WHERE substr(start_kyiv, 1, 10) = ? AND flags LIKE '%fs:%' AND "
        "((team_home_id = ? AND team_away_id = ?) OR "
        " (team_home_id = ? AND team_away_id = ?))",
        (day, home, away, away, home))
        if not sport or not r["sport"] or r["sport"] == sport]
    return rows[0] if len(rows) == 1 else None


def _entry_pairs(conn: sqlite3.Connection, game: dict,
                 srcs: dict[str, sqlite3.Row]) -> set[tuple[int, int]]:
    """Пары (сайт, канал) строк игры — как их опознает заливка ниже."""
    out = set()
    for entry in game.get("entries", []):
        source = srcs.get(entry.get("source") or "")
        if source is None:
            continue
        channel_id = _channel_id(conn, entry.get("channel") or "?", source)
        if channel_id is not None:
            out.add((source["id"], channel_id))
    return out


#: окно поиска игры по каналам, когда ни одна команда не сошлась: уже окна
#: склейки (150 мин) — один канал показывает игры одну за другой, и через
#: два часа на нём уже другая. Сошлась хоть одна команда — окно склейки
#: целиком: начало склеенной игры берётся по самой ранней строке, а это
#: бывает студия за час до матча (#9459 «Manchester City — Liga e Kampioneve
#: Leipzig» 21:00 по TNT Sports против #8782 «RB Leipzig — Manchester City»
#: 22:00 по эталону: двойник забрал 20 каналов, у настоящей 16 погасли)
CHANNELS_WINDOW_MINUTES = 30


def _pick_by_marks(pairs: set[tuple[int, int]], rows: list[tuple[int, int, int]],
                   near: set[int] | None = None, side: set[int] | None = None) -> int | None:
    """Игра базы по отметкам (сайт, канал) игры файла; `rows` — (игра,
    сайт, канал) ВСЕ отметки игр в окне ±CHANNELS_WINDOW_MINUTES. Своя,
    когда: (а) у неё большинство отметок игры файла — не меньше двух и не
    меньше половины (как `proverka._most_channels`); или (б) ВСЕ её
    отметки есть у игры файла (#9196: одна отметка teleman/SportKlub, сбор
    назвал игру «Bàsquet Girona» вместо «FIATC Girona» — заливка завела
    двойника). Это одна игра: имя сменилось (словарь, большинство строк —
    книга 094), а канал в тот же час тот же. Игра подходит, если она рядом
    по времени (`near`, ±CHANNELS_WINDOW_MINUTES) или с ней сошлась хоть одна
    команда (`side`): клуб два матча за вечер не играет, а соседняя по
    времени игра на тех же каналах — другая пара. `near`/`side` None —
    без этого ограничения. Из нескольких — с наибольшим совпадением."""
    if not pairs:
        return None
    marks: dict[int, set] = {}
    for event_id, source_id, channel_id in rows:
        marks.setdefault(event_id, set()).add((source_id, channel_id))
    best, best_common = None, 0
    for event_id, mine in marks.items():
        if near is not None and side is not None \
                and event_id not in near and event_id not in side:
            continue
        common = len(mine & pairs)
        majority = common >= 2 and 2 * common >= len(pairs)
        whole = common >= 1 and mine <= pairs
        if (majority or whole) and common > best_common:
            best, best_common = event_id, common
    return best


def _channels_event(conn: sqlite3.Connection, game: dict,
                    srcs: dict[str, sqlite3.Row]) -> sqlite3.Row | None:
    """Игра базы по отметкам каналов, когда по именам не нашлась
    (`_pick_by_marks`): того же вида спорта, рядом по времени
    (±CHANNELS_WINDOW_MINUTES) или в окне склейки с одной сошедшейся командой."""
    pairs = _entry_pairs(conn, game, srcs)
    if not pairs:
        return None
    start = _parse_dt(game["start_kyiv"])
    lo = _iso(start - timedelta(minutes=merge.WINDOW_MINUTES))
    hi = _iso(start + timedelta(minutes=merge.WINDOW_MINUTES))
    sport = game.get("sport") or ""
    rows, near, side = [], set(), set()
    mine = [n for n in (game.get("home") or "", game.get("away") or "") if n]
    for r in conn.execute(
            "SELECT e.id, ec.source_id, ec.channel_id, e.start_kyiv, "
            "e.team_home_auto, e.team_away_auto FROM events e "
            "JOIN event_channels ec ON ec.event_id = e.id "
            "WHERE replace(e.start_kyiv, 'T', ' ') BETWEEN ? AND ? "
            "AND (? = '' OR e.sport IS NULL OR e.sport = '' OR e.sport = ?)",
            (lo, hi, sport, sport)):
        rows.append((r[0], r[1], r[2]))
        if r[0] in near or r[0] in side:
            continue
        if abs(_parse_dt(r[3]) - start) <= timedelta(minutes=CHANNELS_WINDOW_MINUTES):
            near.add(r[0])
        elif any(names.same_team(a, b) for a in mine for b in (r[4] or "", r[5] or "") if b):
            side.add(r[0])
    best = _pick_by_marks(pairs, rows, near, side)
    if best is None:
        return None
    return conn.execute("SELECT id, sport, team_home_auto, team_away_auto, start_kyiv, flags "
                        "FROM events WHERE id = ?", (best,)).fetchone()


#: «перенос» (#5104, вторая половина; слово владельца 24.10 после #7836):
#: насколько далеко от строки сайта ищем перенесённую эталоном игру
MOVED_SPAN = timedelta(hours=50)


def _moved_event(conn: sqlite3.Connection, game: dict,
                 pairs: set[tuple[int, int]],
                 team_ids: dict[str, int]) -> sqlite3.Row | None:
    """Игра, которую эталон ПЕРЕНЁС, а сайт ещё пишет по-старому.

    Кейс #7836/#6792 (24.10): flashscore перенёс Toulouse — Troyes с субботы
    на воскресенье, игра #6792 уехала на 25.10 со всеми каналами, а
    tvarenasport.ba ещё показывал субботу — его строка завела на 24.10 вторую
    игру с одним каналом, и владелец увидел, что каналы «пропали». Правила:
    1. Кандидат — игра с меткой flashscore, начало в пределах ±`MOVED_SPAN`
       от времени сайта, но дальше окна склейки (ближе — обычный поиск).
    2. У кандидата уже есть отметка ЭТОГО ЖЕ сайта и ЭТОГО ЖЕ канала (`pairs`
       — пары (сайт, канал) строки): сайт показывал эту игру, а теперь пишет
       другую дату — это перенос (слово владельца: «те же команды … у того же
       сайта/канала = перенос — отметку переводить, а не плодить второе
       событие»).
    3. Те же команды: по канону (id), а без канона — по именам
       (`names.same_team`), в любом порядке; спорт не спорит.
    4. Кандидат ровно один — иначе не гадаем (кубок + лига в одну неделю).
    Время игры остаётся эталонным, канал — с пометкой «время?» (`time_off`):
    не подтвердит сайт новую дату — погаснет обычным счётчиком."""
    if not pairs:
        return None
    start = _parse_dt(game["start_kyiv"])
    window = timedelta(minutes=merge.WINDOW_MINUTES)
    home_id = _team_id(team_ids, game["home"])
    away_id = _team_id(team_ids, game["away"])
    sport = game.get("sport") or ""
    # правило 2 — первым: только игры, где уже есть отметка этого сайта и
    # канала (их единицы; сравнивать команды со всеми играми окна — дорого)
    cands: dict[int, sqlite3.Row] = {}
    for source_id, channel_id in pairs:
        for r in conn.execute(
                "SELECT e.id, e.sport, e.team_home_auto, e.team_away_auto, "
                "e.team_home_id, e.team_away_id, e.start_kyiv, e.flags "
                "FROM events e JOIN event_channels ec ON ec.event_id = e.id "
                "WHERE ec.source_id = ? AND ec.channel_id = ? "
                "AND e.flags LIKE '%fs:%' "
                "AND replace(e.start_kyiv, 'T', ' ') BETWEEN ? AND ?",
                (source_id, channel_id,
                 _iso(start - MOVED_SPAN), _iso(start + MOVED_SPAN))):
            cands[r["id"]] = r
    found = []
    for r in cands.values():
        if abs(_parse_dt(r["start_kyiv"]) - start) <= window:
            continue                                    # правило 1
        if sport and r["sport"] and r["sport"] != sport:
            continue                                    # правило 3
        if home_id and away_id and r["team_home_id"] and r["team_away_id"]:
            same = {home_id, away_id} == {r["team_home_id"], r["team_away_id"]}
        else:
            h, a = r["team_home_auto"] or "", r["team_away_auto"] or ""
            same = ((names.same_team(game["home"], h) and names.same_team(game["away"], a))
                    or (names.same_team(game["home"], a)
                        and names.same_team(game["away"], h)))
        if same:
            found.append(r)
    return found[0] if len(found) == 1 else None        # правило 4


def _same_show(conn: sqlite3.Connection, game: dict, found,
               хозяева: channel_owner.Хозяева, srcs: dict[str, sqlite3.Row],
               start_kyiv: str, по_эталону: bool, add_only: bool,
               stats: "SaveStats") -> sqlite3.Row | None:
    """Книга 169: игра файла — тот же показ, что свой сайт канала уже ведёт
    на этом канале в эту минуту под другим написанием команд.

    Повод (20.11.2026): mojtv.hr «Trabzon — Eyup», Sport Klub 4, 22.11 18:00
    завёл игру #11500 рядом с #10852 «TRABZONSPOR — EYUPSPOR» от sportklub.hr
    на том же канале в ту же минуту. Имена не сошлись, а правило «свой сайт
    важнее» единственную строку игры бережёт — вышла вторая строка витрины.
    Правила по порядку:
      1. Игру, найденную по метке или канону эталона (`по_эталону`), не
         судим: она своя и так.
      2. Игра не нашлась — спрашиваем `Хозяева.тот_же_показ` (правила там):
         нашлась пара — строки идут к ней, и правило 3 «свой сайт важнее» их
         не берёт (у пары живой канал своего сайта); новой игры нет.
      3. Игра нашлась, но это прежний двойник — у неё нет живых отметок,
         кроме тех, что правило 3 и не пустило бы: спрашиваем так же; пара
         есть — эти отметки снимаем, двойник без живых отметок убираем (как
         тень в `_fold_ghost`). Дозабор (`add_only`) ничего не снимает —
         двойника не трогает.
    Вернёт игру-пару (её и считать найденной) или None."""
    if not хозяева.официальные:
        return None
    if по_эталону or (found is not None and add_only):                # правила 1, 3
        return None
    строки = sorted(_entry_pairs(conn, game, srcs))
    if found is not None:                                              # правило 3
        наши = set(строки)
        if any((r["source_id"], r["channel_id"]) not in наши for r in conn.execute(
                "SELECT source_id, channel_id FROM event_channels "
                "WHERE event_id = ? AND miss_count = 0", (found["id"],))):
            return None
    пара = хозяева.тот_же_показ(conn, строки, _parse_dt(start_kyiv),
                               game.get("sport") or "",
                               found["id"] if found is not None else None)
    if пара is None:
        return None
    stats.same_show += 1
    if found is not None:
        for source_id, channel_id in строки:
            stats.not_own_dropped += conn.execute(
                "DELETE FROM event_channels WHERE event_id = ? "
                "AND source_id = ? AND channel_id = ?",
                (found["id"], source_id, channel_id)).rowcount
        if not conn.execute("SELECT 1 FROM event_channels WHERE event_id = ? "
                            "AND miss_count = 0 LIMIT 1", (found["id"],)).fetchone():
            conn.execute("DELETE FROM events WHERE id = ?", (found["id"],))
            stats.same_show_folded += 1
    return conn.execute("SELECT id, sport, team_home_auto, team_away_auto, start_kyiv, flags "
                        "FROM events WHERE id = ?", (пара,)).fetchone()


def _fold_ghost(conn: sqlite3.Connection, ghost_id: int, main_id: int,
                pairs: set[tuple[int, int]]) -> bool:
    """Тень перенесённой игры (её завела строка сайта со старой датой) —
    в игру эталона. Отметки тех же (сайт, канал) переводятся, а не стираются:
    у главной их только что подтвердила эта строка, у тени остаётся лишняя
    копия — её место занято, и она уходит. Чужие отметки тени (другие сайты)
    не трогаем; осталась тень пустой — убираем её, как двойню по метке
    (`canon_backfill`). Вернёт True, если тень убрана."""
    for source_id, channel_id in pairs:
        conn.execute("UPDATE OR IGNORE event_channels SET event_id = ? WHERE event_id = ? "
                     "AND source_id = ? AND channel_id = ?",
                     (main_id, ghost_id, source_id, channel_id))
        conn.execute("DELETE FROM event_channels WHERE event_id = ? AND source_id = ? "
                     "AND channel_id = ?", (ghost_id, source_id, channel_id))
    left = conn.execute("SELECT COUNT(*) FROM event_channels WHERE event_id = ?",
                        (ghost_id,)).fetchone()[0]
    if left:
        return False
    conn.execute("DELETE FROM events WHERE id = ?", (ghost_id,))
    return True


def _moved_label(moved_from: str | None) -> str:
    """«24.10 18:15» из времени базы; пусто — не переносили."""
    try:
        return _parse_dt(moved_from).strftime("%d.%m %H:%M") if moved_from else ""
    except (TypeError, ValueError):
        return ""


def _earlier_show(conn: sqlite3.Connection, game: dict) -> bool:
    """Та же пара уже лежит в базе с началом на 3–30 часов раньше — новая
    guess-игра почти наверняка повтор вчерашнего эфира. Дедуп внутри одного
    прогона этого не видит: файлы соседних дней парсятся порознь (этап 6б,
    зацепка из ОТЛОЖЕНО: ERT2 крутила `Greece - Poland` наутро после матча)."""
    start = _parse_dt(game["start_kyiv"])
    lo = _iso(start - timedelta(hours=30))
    hi = _iso(start - timedelta(hours=3))
    for row in conn.execute(
            "SELECT team_home_auto, team_away_auto, sport FROM events "
            "WHERE start_kyiv BETWEEN ? AND ?", (lo, hi)):
        if game.get("sport") and row["sport"] and game["sport"] != row["sport"]:
            continue
        h, a = row["team_home_auto"] or "", row["team_away_auto"] or ""
        if ((names.same_team(game["home"], h) and names.same_team(game["away"], a))
                or (names.same_team(game["home"], a)
                    and names.same_team(game["away"], h))):
            return True
    return False


def _channel_id(conn: sqlite3.Connection, raw: str,
                source: sqlite3.Row | None) -> int | None:
    """Канал опознаём парой (написание, сайт); новый заводим со страной
    источника — без страны нельзя (`dictionary.remember_channel`)."""
    source_id = source["id"] if source else None
    row = conn.execute(
        "SELECT channel_id FROM channel_aliases WHERE alias = ? "
        "AND (source_id IS ? OR source_id = ?)",
        (raw, source_id, source_id)).fetchone()
    if row:
        return row["channel_id"]
    # книга 174, Н5: своего синонима у написания нет — прежде чем заводить
    # новый канал, ищем по написанию канал списка этого сайта («МАТЧ! АРЕНА
    # (HD)» с двумя пробелами — тот же канал, что с одним)
    from . import channel_spelling
    same = channel_spelling.resolve(conn, raw, source)
    if same is not None:
        return same
    country = (source["country"] if source else "") or "??"
    from . import channel_rules, dictionary
    # каноническое имя — сразу по правилам владельца (`app/channel_rules.py`):
    # раньше новый канал рождался с сырым именем и до ручного прогона
    # `channel_names.py` висел на витрине как есть — ивритом (#3039, 19.09)
    return dictionary.remember_channel(conn, raw, channel_rules.apply(raw, country),
                                       country, source_id)


def _team_id(overrides_ids: dict[str, int], raw: str) -> int | None:
    return overrides_ids.get((raw or "").strip())


def pair_book(team_names: dict[str, str]) -> tuple:
    """Книга 229: что словарь знает об игроках — для показа пары, которую он
    целиком не знает. (фамилии игроков — `tennis_pair.surname_index`; пары,
    известные словарю целиком). `team_names` — `dictionary.team_overrides`."""
    from . import tennis_pair
    canonicals = set(team_names.values())
    return (tennis_pair.surname_index(canonicals),
            frozenset(c for c in canonicals if tennis_pair.split_pair(c)))


#: книга 231, В5: хвост женской пары — « W» в конце стороны («Perez/Schuurs W»)
_PAIR_WOMEN_TAIL = " W"


def pair_shown(team_names: dict[str, str], raw: str | None, book: tuple,
               soft: bool = False, index: tuple | None = None) -> str:
    """Книга 229: имя теннисной пары для ВИТРИНЫ, собранное из игроков.

    Правила:
      В1. Спрашивают, только когда словарь не знает сторону целиком (у игры
          нет `team_*_id` и написания нет в `team_names`).
      В2. Сторона — пара (`tennis_pair.split_pair`, П1–П3), и ОБА игрока
          словарь знает ТВЁРДО: кусок — написание словаря, хозяин — игрок
          (П5а). По одной фамилии (П5б) имя не собираем: ничего не угадываем.
      В3. Словарь знает ту же пару в другом порядке — берётся его порядок (П5).
      В4. Меняется только показ. `team_home_auto` / `team_away_auto` в базе
          остаются текстом сайта: по ним `save_games` узнаёт ту же игру на
          следующем сборе, и трогать их — плодить двойников.
    Книга 231 (слово владельца 24.12.2026: «да, делай отдельной книгой»):
      В5. Женская пара с хвостом « W» («Dabrowski/Stefani W»): хвост снимается
          перед чтением и ВОЗВРАЩАЕТСЯ к собранному имени («Dabrowski G./
          Stefani L. W») — « W» не теряем. Пару без хвоста словарь знает
          целиком — берётся его запись, тоже с хвостом.
      В6. `soft` — мягкое чтение: кусок из одной фамилии узнаётся, когда в
          словаре РОВНО ОДИН игрок с такой фамилией (П5б: «Kozyreva/
          Zvonareva» → «Kozyreva M./Zvonareva V.»). Фамилию двух игроков
          («Cash») не читаем. Витрина ПОКАЗЫВАЕТ мягкое имя, но «названной»
          игру считает только при твёрдом (`soft=False`): мягкая остаётся в
          «Names to fix» — владелец видит её и может поправить.
    Книга 234 (слово владельца 27.12.2026: «делай правило чтения одной фамилии»):
      В7. При мягком чтении кусок, не узнанный по В6, читается правилами
          одиночной стороны (`tennis_pair.side_player`, Ф3–Ф5; `index` —
          `tennis_pair.reading_index`): фамилия из местного написания
          («Μπάμπος»), инициал с фамилией («J. Cash»), часть составной фамилии
          («Bucsa/Melichar» → «Bucsa C./Melichar-Martinez N.»).
    Пара не собралась — пустая строка, витрина показывает как раньше."""
    from . import tennis_pair
    raw = (raw or "").strip()
    tail = ""
    if raw.endswith(_PAIR_WOMEN_TAIL):                                  # В5
        raw, tail = raw[:-len(_PAIR_WOMEN_TAIL)].strip(), _PAIR_WOMEN_TAIL
    if not raw or not tennis_pair.split_pair(raw):
        return ""
    whole = team_names.get(raw) if tail else ""                         # В5
    def player(part: str) -> str:
        found = tennis_pair.player_of(part, team_names.get, book[0], by_surname=soft)
        if not found and soft and index:                                # В7
            found = tennis_pair.side_player(part, team_names.get, index)
        return found

    shown = whole or tennis_pair.compose(raw, player, book[1])
    return shown + tail if shown else ""


def single_shown(team_names: dict[str, str], raw: str | None, index: tuple) -> str:
    """Книга 234 (слово владельца 27.12.2026: «делай правило чтения одной
    фамилии»): имя стороны ОДИНОЧНОГО теннисного матча для ВИТРИНЫ.

    Правила:
      О1. Спрашивают, только когда словарь не знает сторону целиком и сторона
          не пара (пары — `pair_shown`).
      О2. Сторона читается по игрокам словаря (`tennis_pair.side_player`,
          Ф2–Ф5): одна фамилия, инициал с фамилией, часть составной фамилии.
      О3. Хвост « W» снимается перед чтением и ВОЗВРАЩАЕТСЯ к имени (как В5).
      О4. Показывает витрина имя, только когда игроками прочитаны ОБЕ стороны
          матча (`schedule.single`): «Paris — Lyon» в теннисе — не игроки.
      О5. Меняется только показ: в базе остаётся текст сайта (В4), «названной»
          игра не считается — остаётся в «Names to fix».
    Не прочиталось — пустая строка."""
    from . import tennis_pair
    raw = (raw or "").strip()
    tail = ""
    if raw.endswith(_PAIR_WOMEN_TAIL):                                  # О3
        raw, tail = raw[:-len(_PAIR_WOMEN_TAIL)].strip(), _PAIR_WOMEN_TAIL
    shown = tennis_pair.side_player(raw, team_names.get, index)
    return shown + tail if shown else ""


def _team_ids(conn: sqlite3.Connection) -> dict[str, int]:
    # только бесспорные написания: «Dinamo» трёх клубов id не ставит (14.09)
    from . import dictionary
    return {alias: team_id for alias, (team_id, _)
            in dictionary.team_alias_map(conn).items()}


def _league_ids(conn: sqlite3.Connection) -> dict[str, int]:
    # и алиасы, и сами канонические имена: игра приходит уже с каноном
    from . import dictionary
    out = {r["canonical_name"]: r["id"] for r in conn.execute(
        "SELECT id, canonical_name FROM leagues")}
    out.update({alias: league_id for alias, (league_id, _)
                in dictionary.league_alias_map(conn).items()})
    return out


#: книга 181: начало фильтров «это повтор сыгранного матча» в «снято»
#: (`parse_live.СНЯТО_СЫГРАН`, `parse_live.СНЯТО_СТАРЫЙ_ПОВТОР`)
ПОВТОР = "повтор"


def withheld_rows(data: dict) -> set[tuple[str, str]]:
    """Строки сбора, которые разбор ВИДЕЛ, но в игры не пустил: снятые
    фильтрами («снято») и нерешённые («на_разбор»). (сайт, «ГГГГ-ММ-ДД
    ЧЧ:ММ» по Киеву) — по ним `save_games` не считает игру сиротой: сайт
    её показывает, это наш фильтр её удержал (замечание проверки 09.10).

    Книга 181: строка, снятая как ПОВТОР сыгранного матча (фильтр начинается
    с `ПОВТОР`), игру не бережёт. Сайт показывает запись, а не игру; прежняя
    игра базы, заведённая из этой же строки до того, как разбор научился
    узнавать повтор, должна погаснуть, а не стоять живой до своего времени
    (проверка вживую 27.11: #12066, #12087, #11797 — повторы, снятые по
    памяти сборов, оставались на витрине)."""
    out: set[tuple[str, str]] = set()
    # «без_эталона» — красные строки витрины владельца (книга 113): сайт
    # игру показывает, в игры её не пустил наш разбор
    for key in ("снято", "на_разбор", "без_эталона"):
        for r in (data.get(key) or []):
            if not isinstance(r, dict):
                continue
            if key == "снято" and (r.get("фильтр") or "").startswith(ПОВТОР):
                continue                                     # книга 181
            домен = _bare(r.get("домен") or "")
            когда = (r.get("start_kyiv") or "").replace("T", " ")[:16]
            if домен and когда:
                out.add((домен, когда))
    return out


#: книга 241: начало фильтров «снято», которые значат «это запись, эфира
#: нет»: турнир строки не идёт (`parse_live.СНЯТО_ТУРНИР_НЕ_ИДЁТ`) и
#: `СНЯТО_НЕ_МАТЧ` — эфир угадан, а пары в эталоне нет
СНЯТО_ЗАПИСЬ = "запись"


def replay_rows(data: dict) -> set[tuple[str, str]]:
    """Книга 241: строки сбора, снятые как ЗАПИСЬ (фильтр начинается с
    `СНЯТО_ЗАПИСЬ` или `СНЯТО_НЕ_МАТЧ`): (сайт, «ГГГГ-ММ-ДД ЧЧ:ММ» по Киеву).
    Игру БЕЗ метки эталона такая строка не бережёт от правила сирот
    (`save_games`): её завели из этой же строки, пока фильтр молчал (в
    межсезонье тенниса в эталоне мало), и она стояла живой до своего времени
    (#14637, #14662, #14708, #14715 — записи ATP Finals, Токио, Парижа и Next
    Gen у movistarplus.es, 27–29.12.2026). Правила:
      З1. Минута сайта, где кроме записи удержана ещё и другая строка (любой
          другой фильтр, «на_разбор», «без_эталона»), сюда не входит: которая
          из двух строк завела игру, не знаем.
      З2. Игру с меткой эталона (`fs:`) строка-запись бережёт, как раньше:
          эталон игру знал, время сверяем по нему (владелец 04.09)."""
    записи: set[tuple[str, str]] = set()
    прочие: set[tuple[str, str]] = set()
    for key in ("снято", "на_разбор", "без_эталона"):
        for r in (data.get(key) or []):
            if not isinstance(r, dict):
                continue
            фильтр = r.get("фильтр") or ""
            if key == "снято" and фильтр.startswith(ПОВТОР):
                continue
            домен = _bare(r.get("домен") or "")
            когда = (r.get("start_kyiv") or "").replace("T", " ")[:16]
            if not (домен and когда):
                continue
            if key == "снято" and фильтр.startswith((СНЯТО_ЗАПИСЬ, СНЯТО_НЕ_МАТЧ)):
                записи.add((домен, когда))
            else:
                прочие.add((домен, когда))                                  # З1
    return записи - прочие


#: начало фильтра мультикаста в «снято» (`parse_live.СНЯТО_МУЛЬТИКАСТ`)
МУЛЬТИКАСТ = "мультикаст"
#: окно «то же время» для отзыва (`parse_live.МУЛЬТИКАСТ_ОКНО`)
МУЛЬТИКАСТ_МИН = 15


def multicast_rows(data: dict) -> set[tuple[str, str, str]]:
    """Строки сбора, снятые как мультикаст (владелец 22.10.2026: «не может
    один канал показывать сразу 3 игры … мультикаст не интересен»):
    (сайт, канал сайта, «ГГГГ-ММ-ДД ЧЧ:ММ» по Киеву). Это слово самого сайта в
    этом же сборе, поэтому отметку этого канала этого сайта в это время
    `save_games` гасит сразу — без правил гашения по неполному сбору
    (`app/miss.py`, правило 6 держало отметки OneSoccer у CPL #7452/#7453/#7274)."""
    out: set[tuple[str, str, str]] = set()
    for r in (data.get("снято") or []):
        if not isinstance(r, dict) or not (r.get("фильтр") or "").startswith(МУЛЬТИКАСТ):
            continue
        домен = _bare(r.get("домен") or "")
        когда = (r.get("start_kyiv") or "").replace("T", " ")[:16]
        if домен and когда and r.get("канал"):
            out.add((домен, r["канал"], когда))
    return out


#: книга 213: на сколько минут игра может отстоять от строки-передачи, из
#: которой старый код завёл её отметку. Передача без имён команд садится к
#: игре только «того же часа» (#13609) либо встаёт своей игрой на своё
#: время. Шире нельзя: у сайта прямой показ и его запись с ТЕМ ЖЕ заголовком
#: (слово записи — в описании) стоят через 2–3 часа, и строка записи отозвала
#: бы отметку прямого показа, удержанного в этом сборе фильтром
НЕ_МАТЧ_МИН = 60


def not_match_rows(data: dict) -> set[tuple[str, str, str, str]]:
    """Книга 213: строки сбора, которые разбор счёл ПЕРЕДАЧЕЙ, а не матчем
    (ключ «не_матч» файла, `pipeline.not_a_match`): (сайт, канал сайта,
    заголовок строки до 200 знаков, «ГГГГ-ММ-ДД ЧЧ:ММ» по Киеву). Это слово
    сайта в этом же сборе: отметку, заведённую из ТОЙ ЖЕ строки (тот же сайт,
    канал и заголовок), `save_games` гасит сразу, без правил гашения по неполному
    сбору (`_retract_not_match`). Старые файлы ключа не несут — пусто."""
    out: set[tuple[str, str, str, str]] = set()
    for r in (data.get("не_матч") or []):
        if not isinstance(r, dict):
            continue
        домен = _bare(r.get("домен") or "")
        когда = (r.get("start_kyiv") or "").replace("T", " ")[:16]
        заголовок = (r.get("заголовок") or "")[:200]
        if домен and когда and заголовок and r.get("канал"):
            out.add((домен, r["канал"], заголовок, когда))
    return out


def _retract_not_match(conn: sqlite3.Connection,
                       rows: set[tuple[str, str, str, str]],
                       подтверждены: set[tuple[int, int, int]]) -> int:
    """Книга 213: погасить отметки, заведённые из строк, которые этот сбор
    счёл передачей, а не матчем. Правила:
      О1. Отметка — того же сайта, того же канала сайта (по его странице
          `source_channels` или по написанию канала, как у мультикаста) и с
          тем же исходным заголовком (`raw_title`, первые 200 знаков), что
          строка списка «не_матч».
      О2. Игра отметки стоит не дальше `НЕ_МАТЧ_МИН` минут от строки: тот же
          заголовок в другой день — другая строка, о ней скажет свой сбор.
      О3. Отметку, которую ЭТОТ ЖЕ сбор подтвердил (сайт дал игру на этом
          канале — `подтверждены`: игра, канал, сайт), не трогаем: значит,
          у сайта рядом есть и настоящая строка матча.
    Зачем: правка-отсев убрала единственную «игру» сайта за день — сайт дал
    на день 0 игр, и правило 6 `app/miss.py` не вправе считать пропуск;
    ложная отметка висела бы до времени игры (#13609, «BG Ring», 12.12.2026:
    передача-обзор двух еврокубков стояла каналом у матча Кубка Испании)."""
    gone = 0
    for домен, канал, заголовок, когда in rows:
        try:
            t = datetime.strptime(когда, "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        lo = (t - timedelta(minutes=НЕ_МАТЧ_МИН)).strftime("%Y-%m-%d %H:%M")
        hi = (t + timedelta(minutes=НЕ_МАТЧ_МИН)).strftime("%Y-%m-%d %H:%M")
        for r in conn.execute(
                "SELECT ec.id, ec.event_id, ec.channel_id, ec.source_id "
                "FROM event_channels ec "
                "JOIN events e ON e.id = ec.event_id "
                "JOIN sources s ON s.id = ec.source_id "
                "WHERE s.domain = ? AND ec.miss_count < ? "                 # О1
                "AND substr(ec.raw_title, 1, 200) = ? "
                "AND (ec.channel_id IN (SELECT channel_id FROM source_channels "
                "                       WHERE source_id = s.id AND raw_name = ?) "
                "  OR ec.channel_id IN (SELECT channel_id FROM channel_aliases "
                "                       WHERE alias = ?)) "
                "AND replace(substr(e.start_kyiv, 1, 16), 'T', ' ') "       # О2
                "    BETWEEN ? AND ?",
                (домен, MISS_LIMIT, заголовок, канал, канал, lo, hi)).fetchall():
            if (r["event_id"], r["channel_id"], r["source_id"]) in подтверждены:
                continue                                                    # О3
            conn.execute("UPDATE event_channels SET miss_count = ? WHERE id = ?",
                         (MISS_LIMIT, r["id"]))
            gone += 1
    return gone


#: книга 217: ближе стольких минут к началу игры у сайта на канале не должно
#: начинаться НИЧЕГО — иначе не судим (это может быть строка самого матча)
ЧУЖОЙ_ЭФИР_ДОПУСК = 20
#: книга 217: передача другого вида началась не раньше, чем за столько часов
#: до игры (дальше — дыра в сетке сайта, а не идущая передача)
ЧУЖОЙ_ЭФИР_ЧАСОВ = 3
#: книга 217: начало фильтра «снято», который значит «запись или заставка:
#: эфир угадан, а пары в эталоне нет» (`parse_live.СНЯТО_НЕТ_В_ЭТАЛОНЕ` и его
#: вариант для баскетбола и тенниса). Остальные фильтры «снято» снимают
#: второй показ НАСТОЯЩЕГО матча — промежуток они не открывают
СНЯТО_НЕ_МАТЧ = "угаданный эфир без эталона"


def other_sport_slots(data: dict) -> set[tuple[str, str, str, str, str]]:
    """Книга 217: промежутки, когда у сайта на канале идёт НЕ МАТЧ — передача
    другого вида спорта, запись, заставка: (сайт, канал сайта, «с», «по»,
    заголовок передачи) — время по Киеву `ГГГГ-ММ-ДД ЧЧ:ММ`. Правила:
      Ч1. Берутся ВСЕ строки сайта на канале, что несёт файл сбора: игры,
          «другие_виды», «не_матч», «снято», «на_разбор». По ним — сетка
          канала по времени.
      Ч2. Промежуток открывает строка «другие_виды» (другой вид спорта) или
          строка «снято» с фильтром `СНЯТО_НЕ_МАТЧ` (запись, заставка) и
          закрывает следующая по времени строка канала (любая). Следующей
          нет — промежутка нет: где кончилась передача, не знаем. В ту же
          минуту у канала стоит ещё и любая другая строка (игра, «не_матч»,
          «на_разбор», снятый второй показ матча) — минута промежуток не
          открывает. Замер 14.12 на 40 сборах: шире (любая строка «не_матч»
          и «снято») — под отзыв шли каналы, где в это время стоял другой
          НАСТОЯЩИЙ матч того же турнира.
      Ч3. С обоих краёв срезается `ЧУЖОЙ_ЭФИР_ДОПУСК` минут, длина — не больше
          `ЧУЖОЙ_ЭФИР_ЧАСОВ` часов от начала передачи. Что осталось — время,
          когда на канале точно идёт не матч и ничего не начинается.
    Старый файл без этих ключей — пусто."""
    сетка: dict[tuple[str, str], dict[str, dict]] = {}

    def строка(домен, канал, когда, заголовок="", не_матч=False):
        домен = _bare(домен or "")
        когда = (когда or "").replace("T", " ")[:16]
        if not (домен and канал and len(когда) == 16):
            return
        минута = сетка.setdefault((домен, канал), {}).setdefault(
            когда, {"не_матч": True, "заголовок": ""})
        минута["не_матч"] = минута["не_матч"] and не_матч
        if не_матч and not минута["заголовок"]:
            минута["заголовок"] = (заголовок or "")[:200]

    for r in data.get("другие_виды") or []:                                # Ч2
        if isinstance(r, dict):
            строка(r.get("домен"), r.get("канал"), r.get("start_kyiv"),
                   r.get("заголовок"), True)
    for r in data.get("снято") or []:
        if isinstance(r, dict):
            строка(r.get("домен"), r.get("канал"), r.get("start_kyiv"), r.get("заголовок"),
                   str(r.get("фильтр") or "").startswith(СНЯТО_НЕ_МАТЧ))
    if not сетка:
        return set()
    for ключ in ("не_матч", "на_разбор"):                                  # Ч1
        for r in data.get(ключ) or []:
            if isinstance(r, dict):
                строка(r.get("домен"), r.get("канал"), r.get("start_kyiv"))
    for game in data.get("games") or []:
        for e in game.get("entries") or []:
            строка(e.get("source"), e.get("channel"),
                   e.get("start_kyiv") or game.get("start_kyiv"))
    out: set[tuple[str, str, str, str, str]] = set()
    вид = "%Y-%m-%d %H:%M"
    for (домен, канал), минуты in сетка.items():
        времена = sorted(минуты)
        for i, когда in enumerate(времена[:-1]):                           # Ч2
            if not минуты[когда]["не_матч"]:
                continue
            try:
                с = datetime.strptime(когда, вид)
                по = datetime.strptime(времена[i + 1], вид)
            except ValueError:
                continue
            по = min(по, с + timedelta(hours=ЧУЖОЙ_ЭФИР_ЧАСОВ))            # Ч3
            с += timedelta(minutes=ЧУЖОЙ_ЭФИР_ДОПУСК)
            по -= timedelta(minutes=ЧУЖОЙ_ЭФИР_ДОПУСК)
            if с <= по:
                out.add((домен, канал, с.strftime(вид), по.strftime(вид),
                         минуты[когда]["заголовок"]))
    return out


def _retract_other_sport(conn: sqlite3.Connection,
                         slots: set[tuple[str, str, str, str, str]],
                         подтверждены: set[tuple[int, int, int]]) -> list[str]:
    """Книга 217: погасить отметки канала, у которого сайт в минуту игры
    показывает не матч (`other_sport_slots`). Правила:
      Ч4. Отметка — того же сайта и того же канала сайта (как О1 книги 213:
          по `source_channels` или по написанию канала).
      Ч5. Начало игры отметки лежит внутри промежутка (края включены).
      Ч6. Отметку, которую ЭТОТ ЖЕ сбор подтвердил (`подтверждены`), не
          трогаем.
      Ч7. Заголовок отметки тот же, что у передачи промежутка, — это та же
          строка сайта, её судит книга 213 (`_retract_not_match`), не мы.
    Зачем: сайт перенёс матч на канал, которого мы не обходим, а день у
    сайта остался без игр — правило 6 `app/miss.py` пропуск не считает, и
    канал висит до времени игры (#13545, 14.12.2026: Ferencvaros — Puskas
    Academy стоял на «M4 Sport», где в это время шёл женский гандбол; матч
    показывал «Duna World»).
    Отдаёт погашенные отметки строками для журнала заливки: «#номер игры
    «канал сайта» (сайт)» — чтобы потом было видно, что именно снято."""
    gone = []
    for домен, канал, с, по, заголовок in slots:
        for r in conn.execute(
                "SELECT ec.id, ec.event_id, ec.channel_id, ec.source_id "
                "FROM event_channels ec "
                "JOIN events e ON e.id = ec.event_id "
                "JOIN sources s ON s.id = ec.source_id "
                "WHERE s.domain = ? AND ec.miss_count < ? "                 # Ч4
                "AND substr(coalesce(ec.raw_title, ''), 1, 200) <> ? "       # Ч7
                "AND (ec.channel_id IN (SELECT channel_id FROM source_channels "
                "                       WHERE source_id = s.id AND raw_name = ?) "
                "  OR ec.channel_id IN (SELECT channel_id FROM channel_aliases "
                "                       WHERE alias = ?)) "
                "AND replace(substr(e.start_kyiv, 1, 16), 'T', ' ') "       # Ч5
                "    BETWEEN ? AND ?",
                (домен, MISS_LIMIT, заголовок, канал, канал, с, по)).fetchall():
            if (r["event_id"], r["channel_id"], r["source_id"]) in подтверждены:
                continue                                                    # Ч6
            conn.execute("UPDATE event_channels SET miss_count = ? WHERE id = ?",
                         (MISS_LIMIT, r["id"]))
            gone.append(f"#{r['event_id']} «{канал}» ({домен})")
    return gone


#: начало фильтра «матч уже сыгран» в «снято» (`parse_live.СНЯТО_СЫГРАН`)
ПОВТОР_СЫГРАН = "повтор по flashscore"


def moved_repeat_rows(data: dict) -> list[tuple[str, str, str, str]]:
    """Строки сбора, снятые как повтор уже сыгранного матча, с меткой
    flashscore этого матча: (сайт, канал сайта, «ГГГГ-ММ-ДД ЧЧ:ММ» по Киеву,
    fs_id). Из них `_keep_moved` оставляет те, что стоят на СТАРОМ времени
    перенесённой игры (#7999). Файлы до 29.10 fs_id не несут — пусто."""
    out = []
    for r in (data.get("снято") or []):
        if not isinstance(r, dict) or not (r.get("фильтр") or "").startswith(ПОВТОР_СЫГРАН):
            continue
        домен = _bare(r.get("домен") or "")
        когда = (r.get("start_kyiv") or "").replace("T", " ")[:16]
        fs = (r.get("fs_id") or "").strip()
        if домен and когда and fs and r.get("канал"):
            out.append((домен, r["канал"], когда, fs))
    return out


def _keep_moved(conn: sqlite3.Connection, rows: list[tuple[str, str, str, str]],
                now: datetime) -> int:
    """Строка со старым временем перенесённой игры — канал остаётся у игры
    с «время?», а не гаснет (слово владельца 29.10, #7999 Ницца — Ренн:
    flashscore перенёс игру с сб 31.10 18:15 на пт 30.10 20:00, пять сайтов
    ещё держали субботу, разбор снимал их строки как повтор уже сыгранного
    матча, и каналы на витрине стали «снят»). Это то же правило переноса,
    что `_moved_event` (слово 24.10), для строк, которые до игры не дошли.
    Правила — отметка канала оживает с «время?», только если всё сразу:
    1. Строку снял фильтр «матч уже сыгран», и у неё есть fs_id матча
       (`moved_repeat_rows`).
    2. Игра базы с этой меткой ровно одна, и эталон её переносил
       (`events.moved_from` — прежнее время, ставит триггер `app/db.py`).
    3. Время строки — в окне склейки от прежнего времени игры: сайт держит
       старую сетку. Повтор сыгранного матча стоит где угодно, не там.
    4. У игры уже есть отметка ЭТОГО сайта и ЭТОГО канала: сайт показывал
       её до переноса (как правило 2 у `_moved_event`). Канал, впервые
       появившийся на старом времени, не берём.
    Обновит сайт сетку — строка придёт обычной и пометка уйдёт сама; уберёт
    игру вовсе — отметка погаснет обычным счётчиком. Вернёт число отметок."""
    window = timedelta(minutes=merge.WINDOW_MINUTES)
    kept = 0
    for домен, канал, когда, fs in rows:
        games = conn.execute(
            "SELECT id, moved_from FROM events WHERE flags = ?",
            (f"fs:{fs}",)).fetchall()
        if len(games) != 1 or not games[0]["moved_from"]:
            continue                                         # правило 2
        try:
            gap = abs(_parse_dt(когда) - _parse_dt(games[0]["moved_from"]))
        except ValueError:
            continue
        if gap > window:
            continue                                         # правило 3
        kept += conn.execute(
            "UPDATE event_channels SET miss_count = 0, time_off = 1, last_seen = ? "
            "WHERE event_id = ? AND source_id IN (SELECT id FROM sources WHERE domain = ?) "
            "AND channel_id IN (SELECT a.channel_id FROM channel_aliases a "
            "                   JOIN sources s ON s.domain = ? "
            "                   WHERE a.alias = ? AND a.source_id = s.id)",
            (_iso(now), games[0]["id"], домен, домен, канал)).rowcount   # правило 4
    return kept


def _retract_multicast(conn: sqlite3.Connection, rows: set[tuple[str, str, str]]) -> int:
    """Погасить отметки канала сайта у игр в пределах `МУЛЬТИКАСТ_МИН` от
    строк мультикаста; канал сайта — по его странице (`source_channels`)."""
    gone = 0
    for домен, канал, когда in rows:
        try:
            t = datetime.strptime(когда, "%Y-%m-%d %H:%M")
        except ValueError:
            continue
        lo = (t - timedelta(minutes=МУЛЬТИКАСТ_МИН)).strftime("%Y-%m-%d %H:%M")
        hi = (t + timedelta(minutes=МУЛЬТИКАСТ_МИН)).strftime("%Y-%m-%d %H:%M")
        # канал сайта — по его странице у источника или по написанию канала
        ids = [r["id"] for r in conn.execute(
            "SELECT ec.id FROM event_channels ec "
            "JOIN events e ON e.id = ec.event_id "
            "JOIN sources s ON s.id = ec.source_id "
            "WHERE s.domain = ? AND ec.miss_count < ? AND e.start_kyiv BETWEEN ? AND ? "
            "AND (ec.channel_id IN (SELECT channel_id FROM source_channels "
            "                       WHERE source_id = s.id AND raw_name = ?) "
            "  OR ec.channel_id IN (SELECT channel_id FROM channel_aliases WHERE alias = ?))",
            (домен, MISS_LIMIT, lo, hi, канал, канал)).fetchall()]
        for i in ids:
            conn.execute("UPDATE event_channels SET miss_count = ? WHERE id = ?",
                         (MISS_LIMIT, i))
        gone += len(ids)
    return gone


def _title_rows(conn: sqlite3.Connection, start: datetime, skip: set[int]) -> list:
    """Книга 148: трансляции турнира без игроков рядом с моментом `start`
    (±CHANNELS_WINDOW_MINUTES): теннис, без метки эталона, `broadcast.is_title`.
    `skip` — игры, которые не предлагать."""
    lo = _iso(start - timedelta(minutes=CHANNELS_WINDOW_MINUTES))
    hi = _iso(start + timedelta(minutes=CHANNELS_WINDOW_MINUTES))
    return [r for r in conn.execute(
        "SELECT id, sport, team_home_auto, team_away_auto, start_kyiv, flags "
        "FROM events WHERE sport = 'T' AND (flags IS NULL OR flags NOT LIKE 'fs:%') "
        "AND replace(start_kyiv, 'T', ' ') BETWEEN ? AND ?", (lo, hi)).fetchall()
        if r["id"] not in skip and broadcast.is_title(
            "T", r["team_home_auto"] or "", r["team_away_auto"] or "")]


def _title_event(conn: sqlite3.Connection, game: dict,
                 srcs: dict[str, sqlite3.Row]) -> sqlite3.Row | None:
    """Книга 148: прежняя строка турнира для сведённой трансляции файла.

    Точечный обход одного сайта приносит сведённую трансляцию («ATP Finals
    Turin») с ОДНОЙ отметкой. По имени прежняя строка не находится (она ещё
    «ATP — Nitto ATP Finals»), по каналам — тоже (`_pick_by_marks` ждёт двух
    общих отметок), и заливка заводила вторую строку; следующий полный сбор
    по имени садился уже в неё, а большая прежняя оставалась двойником (сбор
    16.11 утром: #10874 рядом с #10473). Правила:
      1. игра файла — сведённая трансляция (вторая сторона `broadcast.SESSION`);
      2. кандидат — трансляция турнира без игроков в ту же минуту (`_title_rows`);
      3. ВСЕ отметки (сайт, канал) игры файла у кандидата уже есть: тот же
         сайт на том же канале в ту же минуту показывает один турнир;
      4. из нескольких — у кого отметок больше."""
    if game.get("away") != broadcast.SESSION:                                # 1
        return None
    pairs = _entry_pairs(conn, game, srcs)
    if not pairs:
        return None
    best, best_marks = None, 0
    for row in _title_rows(conn, _parse_dt(game["start_kyiv"]), set()):      # 2
        marks = {(r[0], r[1]) for r in conn.execute(
            "SELECT source_id, channel_id FROM event_channels WHERE event_id = ?",
            (row["id"],))}
        if pairs <= marks and len(marks) > best_marks:                       # 3, 4
            best, best_marks = row, len(marks)
    return best


def _fold_title_twins(conn: sqlite3.Connection, sessions: dict[int, str],
                      event_seen: dict[int, set[int]]) -> int:
    """Книга 148: двойники сведённой трансляции турнира вливаются в неё.

    `sessions` — {игра базы: начало} сведённых трансляций этого файла,
    `event_seen` — каналы, которые файл подтвердил у каждой игры. Правила:
      1. двойник — ДРУГАЯ трансляция турнира без игроков в ту же минуту
         (`_title_rows`), которой в этом файле нет;
      2. у двойника есть живые отметки, и каждый их канал файл подтвердил у
         сведённой трансляции: один канал в одну минуту показывает один
         турнир, значит, это та же трансляция под старым заголовком
         («ATP Finals — parovi», «ATP — Nitto ATP Finals»);
      3. отметки двойника переводятся в сведённую трансляцию (у неё такая
         уже есть — лишняя копия стирается), пустой двойник убирается —
         как тень перенесённой игры (`_fold_ghost`).
    Возвращает число влитых двойников."""
    folded = 0
    for main_id, start in sessions.items():
        seen = event_seen.get(main_id) or set()
        if not seen:
            continue
        for twin in _title_rows(conn, _parse_dt(start), set(event_seen)):   # 1
            live = {r[0] for r in conn.execute(
                "SELECT channel_id FROM event_channels WHERE event_id = ? "
                "AND miss_count < ?", (twin["id"], MISS_LIMIT))}
            if not live or not live <= seen:                                 # 2
                continue
            conn.execute("UPDATE OR IGNORE event_channels SET event_id = ? "
                         "WHERE event_id = ?", (main_id, twin["id"]))        # 3
            conn.execute("DELETE FROM event_channels WHERE event_id = ?", (twin["id"],))
            conn.execute("DELETE FROM events WHERE id = ?", (twin["id"],))
            folded += 1
    return folded


def _fold_tie_twins(conn: sqlite3.Connection, ties: dict[int, tuple[str, str]],
                    event_seen: dict[int, set[int]]) -> int:
    """Книга 181: прежняя строка турнира без пары вливается во встречу.

    `ties` — {игра базы: (название турнира, начало)} встреч командных турниров
    этого файла (метка `broadcast.TIE`), `event_seen` — каналы, которые файл
    подтвердил у каждой игры. Когда эталон назвал пару, строки сайтов уходят
    к матчу, а прежняя строка «Davis Cup» остаётся в базе; гаснет она не вся:
    отметку сайта, чью страницу этого дня сбор не доказал (`app/miss.py`,
    правила 5 и 6), гасить нельзя — и строка стояла бы на витрине с
    одним-двумя каналами до своего времени (проба на копии базы 27.11:
    #11568 — Digi Sport 2 от programetv.ro, #11670 — ещё и Sport Klub 2).
    Правила — как у `_fold_title_twins` (книга 148):
      1. двойник — строка ЭТОГО турнира без пары (имя — название турнира,
         вторая сторона `broadcast.SESSION`, метки эталона нет), которой в
         этом файле нет, и стоит она в часы встречи (`broadcast.tie_show`);
      2. у двойника есть живые отметки, и каждый их канал файл подтвердил у
         встречи: канал показывает эту встречу, двойник — её прежняя строка;
      3. отметки двойника переводятся ко встрече (у неё такая уже есть —
         лишняя копия стирается), пустой двойник убирается.
    Возвращает число влитых двойников."""
    folded = 0
    for main_id, (name, start) in ties.items():
        seen = event_seen.get(main_id) or set()
        if not seen:
            continue
        kickoff = _parse_dt(start)
        lo = _iso(kickoff - timedelta(minutes=broadcast.TIE_NEAR))
        hi = _iso(kickoff + timedelta(minutes=broadcast.TIE_LONG))
        for twin in conn.execute(
                "SELECT id, start_kyiv FROM events WHERE sport = 'T' "
                "AND (flags IS NULL OR flags NOT LIKE 'fs:%') "
                "AND team_home_auto = ? AND team_away_auto = ? "
                "AND replace(start_kyiv, 'T', ' ') BETWEEN ? AND ?",
                (name, broadcast.SESSION, lo, hi)).fetchall():               # 1
            if twin["id"] in event_seen \
                    or not broadcast.tie_show(kickoff, _parse_dt(twin["start_kyiv"])):
                continue
            live = {r[0] for r in conn.execute(
                "SELECT channel_id FROM event_channels WHERE event_id = ? "
                "AND miss_count < ?", (twin["id"], MISS_LIMIT))}
            if not live or not live <= seen:                                 # 2
                continue
            conn.execute("UPDATE OR IGNORE event_channels SET event_id = ? "
                         "WHERE event_id = ?", (main_id, twin["id"]))        # 3
            conn.execute("DELETE FROM event_channels WHERE event_id = ?", (twin["id"],))
            conn.execute("DELETE FROM events WHERE id = ?", (twin["id"],))
            folded += 1
    return folded


def tournament_renamed(game: dict, found) -> bool:
    """Книга 145: сведённое имя трансляции турнира вытесняет сырой заголовок.

    Игра попала в базу, когда трансляция турнира звалась заголовком сайта,
    разрезанным по тире («ATP» — «Nitto ATP Finals»). Теперь разбор сводит её
    по туру и городу («ATP Finals Turin» + служебная сторона
    `broadcast.SESSION`), заливка находит прежнюю игру по каналам — и имена
    должны стать сведёнными: иначе на витрине остаётся старая подпись, а
    стадию витрина ищет только у сведённой строки (ночь 16.11: после первого
    разбора новым кодом строки стояли как «ATP — Nitto ATP Finals»). Правила:
      1. пришедшая игра — сведённая трансляция (вторая сторона — SESSION);
      2. игра базы — тоже трансляция турнира без игроков (`broadcast.is_title`),
         но ещё не сведённая, и метки эталона у неё нет (матч с игроками
         трансляцией не становится);
      2б. (книга 149) либо игра базы — пара СТРАН без метки эталона
         (`names.country_of`): так в базе лежала следующая игра командной
         встречи («Thailand — Schweiz» 11:05), пока разбор не стал отдавать
         её строкой турнира («Billie Jean King Cup»);
      2в. (книга 176) либо игра базы — трансляция турнира под заголовком
         сайта («Polufinale 1» + SESSION), а пришедшая несёт сведённое
         название (метка файла `broadcast.MERGED`: «Davis Cup»). Без метки
         имя не трогаем: точечный обход одного сайта с неузнанным заголовком
         не должен переименовать сведённую строку обратно;
      3. тогда обе стороны игры базы берутся из пришедшей."""
    if game.get("away") != broadcast.SESSION or not game.get("home"):          # 1
        return False
    if str(found["flags"] or "").startswith("fs:"):                            # 2
        return False
    if (game.get("sport") or "") != "T":
        return False
    if (found["team_away_auto"] or "") == broadcast.SESSION:                   # 2в
        return bool(game.get(broadcast.MERGED)) \
            and (found["team_home_auto"] or "") != game["home"]
    home, away = found["team_home_auto"] or "", found["team_away_auto"] or ""
    return broadcast.is_title("T", home, away) \
        or bool(names.country_of(home) or names.country_of(away))             # 2б


def _show_titles(conn: sqlite3.Connection, event_id: int) -> list[str]:
    """Книга 181: как сайты зовут показ игры базы — её лига и заголовки её
    отметок (все, и погашенные)."""
    row = conn.execute("SELECT league_auto FROM events WHERE id = ?", (event_id,)).fetchone()
    titles = [row["league_auto"] or ""] if row else []
    titles += [r["raw_title"] or "" for r in conn.execute(
        "SELECT raw_title FROM event_channels WHERE event_id = ?", (event_id,))]
    return [t for t in titles if t.strip()]


def tie_named(game: dict, found, titles=()) -> bool:
    """Книга 181: строка командного турнира без пары становится матчем.

    Пока пары полуфинала нет, показ лежит в базе строкой турнира («Davis
    Cup» и служебная сторона, книга 176). Эталон назвал пару — разбор отдаёт
    те же строки сайтов матчем («Great Britain — Spain», правила К4 и К5
    `broadcast.team_tie`), заливка находит прежнюю строку по каналам
    (`_channels_event`) — и должна сделать её матчем. Иначе имя оставалось
    «Davis Cup», метка эталона не ставилась (`canon.stamp` ищет игру по
    именам), а следом остаток строки турнира находил её по имени и сдвигал
    время (проверка вживую 27.11: полуфинал 28.11 стоял «Davis Cup» 14:59
    вместо «Great Britain — Spain» 13:00, #11670). Правила:
      1. пришедшая игра — встреча командного турнира с парой: метка файла
         `broadcast.TIE` несёт название турнира (ставит разбор, когда узнал
         встречу по эталону);
      2. игра базы — трансляция турнира без пары (`broadcast.is_title`), без
         метки эталона, и это показ ЭТОГО турнира: её имя — его название
         («Davis Cup» и служебная сторона) либо турнир назван в её лиге или в
         заголовке её отметки (`titles`, `broadcast.team_show`). Второе — про
         строки под заголовком сайта: «Elődöntő — Bologna» (port.hu,
         «Tenisz Davis Kupa: Elődöntő - Bologna», #11747) — проба на копии
         базы 27.11: матч сел на такую строку, и имя осталось чужим;
      3. тогда обе стороны игры базы берутся из пришедшей.
    Одиночный теннис метку не несёт: там строка турнира — весь игровой день,
    а пара — один его матч. `titles` — лига и заголовки отметок игры базы
    (`_show_titles`)."""
    name = str(game.get(broadcast.TIE) or "")
    if not name or not game.get("home") or not game.get("away") \
            or game.get("away") == broadcast.SESSION \
            or (game.get("sport") or "") != "T":                               # 1
        return False
    home, away = found["team_home_auto"] or "", found["team_away_auto"] or ""
    flags = found["flags"] if "flags" in found.keys() else ""
    if str(flags or "").startswith("fs:") or not broadcast.is_title("T", home, away):   # 2
        return False
    if home == name and away == broadcast.SESSION:
        return True
    return any(broadcast.team_show(title)[0] == name for title in titles)


def save_games(conn: sqlite3.Connection, games: list[dict],
               now: datetime | None = None, punish: bool = True,
               coverage: miss.Покрытие | None = None,
               collected: str = "",
               withheld: set[tuple[str, str]] | None = None,
               add_only: bool = False,
               multicast: set[tuple[str, str, str]] | None = None,
               not_match: set[tuple[str, str, str, str]] | None = None,
               other_sport: set[tuple[str, str, str, str, str]] | None = None,
               moved_rows: list[tuple[str, str, str, str]] | None = None,
               replays: set[tuple[str, str]] | None = None) -> SaveStats:
    """Вливает игры из `games.json`. Формат: список словарей с полями
    sport / league / home / away / start_kyiv / start_utc / entries,
    где entries — строки по сайтам: source / channel / url / raw_title.

    Каналы игры, которых этот сбор не подтвердил, гасятся только по
    правилам `app/miss.py` (там они списком). `punish=False` — повторная
    заливка того же файла; `coverage` — что сбор реально скачал (из
    `report.json`, `miss.покрытие_из_отчёта`), без отчёта не гасится ничего;
    `collected` — момент сбора по Киеву `ГГГГ-ММ-ДД ЧЧ:ММ` (без него сироты
    не гасятся); `withheld` — строки, которые разбор видел, но удержал
    (`withheld_rows`): их игры сиротами не считаются. `add_only` — файл
    дозабора (схема сбоев, шаг 5, `app/redo.py` Д7): только ДОБАВИТЬ —
    новые игры и новые отметки; у существующей игры не меняется ничего
    (время, лига, last_seen), существующая отметка не обновляется и
    погашенная не оживает; не гасится ничего (`miss`, правило 0), сироты не
    ищутся, отметки агрегаторов не снимаются (строку агрегатора, которую не
    пускает правило «свой сайт важнее», дозабор просто не берёт).
    `moved_rows` — строки, снятые разбором как повтор (`moved_repeat_rows`):
    стоящие на старом времени перенесённой игры оставляют канал у неё с
    «время?» (`_keep_moved`); дозабор старого файла их не оживляет."""
    now = now or datetime.now()
    stats = SaveStats()
    # время с «T» в базе — к общему виду, иначе поиск игры его не видит
    stats.times_fixed = normalize_times(conn)
    graces = grace_map(conn)
    # до записи игр: правилу 6 нужны отметки, жившие до этой заливки
    гашение = miss.Гашение(conn, coverage, punish, collected, MISS_LIMIT,
                           дописать=add_only)
    # чей канал: у канала со своим сайтом строки агрегаторов не берём, пока
    # свой сайт этот день показывает (`app/channel_owner.py`, правила там)
    хозяева = _хозяева_канала(conn, games, now)
    # подтверждённые каналы копим ПО СОБЫТИЮ за весь файл, а штраф
    # раздаём после всех игр: один матч бывает в файле ДВУМЯ играми
    # (пока словарь не связал написания — «Wolverhampton» и «Wolves»),
    # обе находят одно событие, и раньше каждая гасила каналы другой —
    # SPORT TV + у Шеффилд - Вулвз докапал так до порога и пропал с
    # витрины (владелец 12.09: «затирает каналы, которые раньше были»)
    event_seen: dict[int, set[int]] = {}
    event_start: dict[int, str] = {}
    #: книга 148: сведённые трансляции турниров этого файла {игра базы: начало}
    сведённые: dict[int, str] = {}
    #: книга 181: встречи командных турниров этого файла
    #: {игра базы: (название турнира, начало)}
    встречи: dict[int, tuple[str, str]] = {}
    srcs = _sources_by_domain(conn)
    team_ids, league_ids = _team_ids(conn), _league_ids(conn)

    for game in games:
        # игра из файла, чьё время уже вышло, в базу не идёт — иначе старый
        # games.json воскрешает то, что срок жизни уже убрал
        if _parse_dt(game["start_kyiv"]) + timedelta(
                minutes=grace_for(game.get("sport", ""), None, graces)) < now:
            continue
        # сперва — по метке flashscore от сверки (`_fs_event`), потом — по
        # именам и окну времени, потом — по канону команд
        found = _fs_event(conn, game)
        # «время?» ставится КАЖДОЙ строке по её времени (`_time_off`); здесь
        # копим, с чем сверять: эталонное время игры и признак переноса
        ref_start = ""
        moved_off = False
        via_twin = False
        fs_start = ""
        if found is not None:
            # по метке: время игры — эталонное (`fs_start` из сверки), а
            # красная пометка — строкам, чьё время дальше окна склейки
            fs_start = db_time(game.get("fs_start") or "") or db_time(found["start_kyiv"])
            ref_start = fs_start
        else:
            found = _find_event(conn, game)
            if found is None:
                # имя игры сменилось (словарь, большинство строк — 094), а
                # отметки каналов те же — это она, не двойня
                found = _channels_event(conn, game, srcs)
            if found is None:
                # книга 148: сведённая трансляция турнира с одной отметкой
                # (точечный обход) — в прежнюю строку турнира, а не второй
                found = _title_event(conn, game, srcs)
            if found is None and add_only:
                # дозабор (`app/redo.py`, Д7): запись склеили со старыми через
                # «мост» — игру базы ищем и по их именам и времени («связи»)
                found = _linked_event(conn, game)
        if found is None:
            found = _fs_twin(conn, game, team_ids)
            if found is not None:
                # по канону команд нашлась игра эталона; красная пометка —
                # только если время сайта и правда вне окна склейки (иначе
                # не совпали лишь написания имён: «Dresden» / «Dynamo Drezno»)
                via_twin = True
                ref_start = found["start_kyiv"]
        # перенос (`_moved_event`, слово владельца 24.10): игра не нашлась или
        # нашлась без метки эталона, а у игры эталона в соседние дни уже есть
        # отметка этого сайта и канала — строка садится туда с «время?», а
        # найденная тень (её завела та же строка прошлым сбором) вливается
        ghost_id = None
        moved_pairs: set[tuple[int, int]] = set()
        if not add_only and not fs_start and not via_twin and (
                found is None or "fs:" not in (found["flags"] or "")):
            moved_pairs = _entry_pairs(conn, game, srcs)
            moved = _moved_event(conn, game, moved_pairs, team_ids)
            if moved is not None:
                ghost_id = found["id"] if found is not None else None
                found = moved
                via_twin = True
                moved_off = True    # за окном склейки по правилу 1 — всегда
                stats.moved += 1
        # (сведённая трансляция турнира — «ATP Beijing» — зовётся одинаково
        # во всех сессиях турнира: вторая сессия дня не повтор первой)
        if found is None and game.get("guess") \
                and game.get("away") != broadcast.SESSION \
                and _earlier_show(conn, game):
            stats.repeats += 1
            continue
        start_kyiv = _iso(_parse_dt(game["start_kyiv"]))
        # нет UTC в файле — из киевского по календарю (раньше клали киевское
        # как есть: UTC врал на 3 ч — нашёл тест самопочинки, 12.10)
        if game.get("start_utc"):
            start_utc = _iso(_parse_dt(game["start_utc"]))
        else:
            from zoneinfo import ZoneInfo
            start_utc = _iso(_parse_dt(start_kyiv).replace(
                tzinfo=ZoneInfo("Europe/Kyiv")).astimezone(timezone.utc))
        league = game.get("league") or ""
        # книга 169: тот же показ, что у своего сайта канала, — вторую игру
        # не заводим, а прежний двойник убираем (`_same_show`)
        показ = _same_show(conn, game, found, хозяева, srcs, start_kyiv,
                           bool(fs_start or via_twin), add_only, stats)
        if показ is not None:
            found = показ
        if found is None:
            cur = conn.execute(
                "INSERT INTO events (sport, league_id, team_home_id, "
                "team_away_id, league_auto, team_home_auto, team_away_auto, "
                "start_utc, start_kyiv, last_seen) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (game.get("sport") or "", league_ids.get(league),
                 _team_id(team_ids, game["home"]), _team_id(team_ids, game["away"]),
                 league, game["home"], game["away"],
                 start_utc, start_kyiv, _iso(now)))
            event_id = cur.lastrowid
            stats.new += 1
        elif add_only or показ is not None:
            # дозабор (`app/redo.py`, Д7): игра уже в базе — её не трогаем
            # вовсе (ни время, ни лигу, ни last_seen): более новый сбор мог
            # перенести матч, а дозабор старого сбора откатил бы это. Ниже —
            # только новые отметки каналов. Тот же показ (книга 169): игру
            # ведёт свой сайт канала — имя, время и лигу агрегатор не правит
            event_id = found["id"]
            start_kyiv = db_time(found["start_kyiv"])
        else:
            event_id = found["id"]
            # свежий прогон точнее базы: время могло сдвинуться, лига — уточниться
            sets = {"last_seen": _iso(now), "start_utc": start_utc,
                    "start_kyiv": start_kyiv}
            if fs_start:
                # нашли по метке flashscore: время — эталонное
                from zoneinfo import ZoneInfo
                sets["start_kyiv"] = start_kyiv = fs_start
                sets["start_utc"] = _iso(_parse_dt(fs_start).replace(
                    tzinfo=ZoneInfo("Europe/Kyiv")).astimezone(timezone.utc))
            elif via_twin:
                # прилипли по канону к игре эталона: время остаётся эталонным
                del sets["start_utc"], sets["start_kyiv"]
                start_kyiv = found["start_kyiv"]
            # Латиница вытесняет кириллицу: игра могла попасть в базу с
            # русского сайта (`Кремонезе`), а потом прийти с испанского
            # (`Cremonese`). Без этого в витрине оставалась обратная
            # перезапись латиницей — `Parma vs Kremoneze` (01.09).
            for field, value in (("team_home_auto", game["home"]),
                                 ("team_away_auto", game["away"])):
                if _is_latin(value) and not _is_latin(found[field] or ""):
                    sets[field] = value
            # книга 165: сбор дописал имени пометку пола или возраста из
            # эталона («Thailand» → «Thailand W») — игра та же, имя и команда
            # берутся с пометкой: W у женских команд не теряем
            for field, team_field, value in (
                    ("team_home_auto", "team_home_id", game["home"]),
                    ("team_away_auto", "team_away_id", game["away"])):
                if names.only_marks_added(found[field] or "", value):
                    sets[field] = value
                    sets[team_field] = _team_id(team_ids, value)
            if tournament_renamed(game, found):                    # книга 145
                sets["team_home_auto"] = game["home"]
                sets["team_away_auto"] = game["away"]
            if game.get(broadcast.TIE) and tie_named(              # книга 181
                    game, found, _show_titles(conn, found["id"])):
                # строка турнира без пары стала матчем: имена и команды —
                # из пришедшей игры (как у новой игры)
                sets["team_home_auto"] = game["home"]
                sets["team_away_auto"] = game["away"]
                sets["team_home_id"] = _team_id(team_ids, game["home"])
                sets["team_away_id"] = _team_id(team_ids, game["away"])
            if game.get("away") == broadcast.SESSION:
                # книга 148: подпись сведённой трансляции — та, что в файле
                # (название турнира у эталона либо пусто), а не лига сайта,
                # с которой строка когда-то попала в базу («tenis Tenis Ziua
                # 6» → чужой «ATP - SINGLES: Stockholm»)
                sets["league_auto"] = league
                sets["league_id"] = league_ids.get(league)
            elif league and not league.upper().endswith(": FOOTBALL"):
                sets["league_auto"] = league
                if league_ids.get(league):
                    sets["league_id"] = league_ids[league]
            conn.execute(
                "UPDATE events SET " + ", ".join(f"{k} = ?" for k in sets) +
                " WHERE id = ?", (*sets.values(), event_id))
            stats.updated += 1

        seen_channel_ids: set[int] = set()
        строки = []
        for entry in game.get("entries", []):
            source = srcs.get(entry.get("source") or "")
            if source is None:
                # домен из games.json неизвестен базе (свежий сервер, отставший
                # sources.csv) — отметку канала пропускаем, игру не роняем;
                # лечится scripts/export_sources.py на машине с полной базой
                continue
            channel_id = _channel_id(conn, entry.get("channel") or "?", source)
            if channel_id is None:
                continue
            строки.append((entry, source, channel_id))
        # правило «свой сайт важнее агрегатора» не оставляет игру ВОВСЕ без
        # каналов: если под него попали все строки игры и других живых
        # отметок у неё нет, берём строки как раньше — пустая запись на
        # витрине хуже, чем канал с агрегатора (слово владельца: «mojtv —
        # запасом»)
        отдаём = [с for с in строки
                  if хозяева.почему(с[1]["id"], с[2], start_kyiv[:10]) != 3]
        # живые отметки игры, кроме тех самых, что правило и собирается снять
        снимаем = {(с[2], с[1]["id"]) for с in строки if с not in отдаём}
        чужие_живые = [
            1 for r in conn.execute(
                "SELECT channel_id, source_id FROM event_channels "
                "WHERE event_id = ? AND miss_count = 0", (event_id,))
            if (r["channel_id"], r["source_id"]) not in снимаем]
        беречь = not отдаём and not чужие_живые
        for entry, source, channel_id in строки:
            if not беречь and хозяева.пропустить(
                    source["id"], channel_id, start_kyiv[:10],
                    source["domain"]):
                # у канала есть свой сайт, и он этот день показывает — строку
                # агрегатора не берём (слово владельца 07.10), а прежнюю его
                # отметку снимаем: гашение её не возьмёт (шапка
                # `app/channel_owner.py`), и она висела бы вечно. Дозабор
                # (`add_only`) только дописывает — строку не берёт, но и
                # прежнюю отметку не снимает: это сделал сам сбор
                if not add_only:
                    stats.not_own_dropped += conn.execute(
                        "DELETE FROM event_channels WHERE event_id = ? "
                        "AND channel_id = ? AND source_id = ?",
                        (event_id, channel_id, source["id"])).rowcount
                continue
            seen_channel_ids.add(channel_id)
            гашение.учесть(source["id"], start_kyiv[:10], event_id, channel_id,
                           адрес=entry.get("url") or "", start=start_kyiv)
            time_off = _time_off(entry, game, ref_start, moved_off)
            stats.time_off += time_off
            if add_only:
                # дозабор (Д7): только НОВАЯ отметка; живую не обновляем,
                # погашенную (miss_count) не оживляем — это решил более
                # новый сбор, а не старый
                stats.channels += conn.execute(
                    "INSERT INTO event_channels (event_id, channel_id, source_id, "
                    "source_url, raw_title, last_seen, miss_count, time_off) "
                    "VALUES (?, ?, ?, ?, ?, ?, 0, ?) "
                    "ON CONFLICT (event_id, channel_id, source_id) DO NOTHING",
                    (event_id, channel_id, source["id"] if source else None,
                     entry.get("url") or "", entry.get("raw_title") or "",
                     _iso(now), time_off)).rowcount
                continue
            conn.execute(
                "INSERT INTO event_channels (event_id, channel_id, source_id, "
                "source_url, raw_title, last_seen, miss_count, time_off) "
                "VALUES (?, ?, ?, ?, ?, ?, 0, ?) "
                "ON CONFLICT (event_id, channel_id, source_id) DO UPDATE SET "
                "last_seen = excluded.last_seen, miss_count = 0, "
                "source_url = excluded.source_url, time_off = excluded.time_off",
                (event_id, channel_id,
                 source["id"] if source else None,
                 entry.get("url") or "", entry.get("raw_title") or "",
                 _iso(now), time_off))
            stats.channels += 1
        # каналы игры, не подтверждённые этим прогоном, — кандидаты на
        # счётчик; сам штраф — после всех игр файла, когда набор
        # подтверждённых у события полон
        event_start[event_id] = start_kyiv
        event_seen.setdefault(event_id, set()).update(seen_channel_ids)
        if game.get("away") == broadcast.SESSION:
            сведённые[event_id] = start_kyiv
        elif game.get(broadcast.TIE):
            встречи[event_id] = (str(game[broadcast.TIE]), start_kyiv)
        if ghost_id and ghost_id != event_id:
            stats.ghosts += int(_fold_ghost(conn, ghost_id, event_id, moved_pairs))

    def погасить(marks: list[sqlite3.Row], start: str, в_сборе: bool) -> int:
        """Отметкам, которые разрешают правила `app/miss.py`, — +1 к
        счётчику; вернёт, сколько из них этим погасло."""
        gone = 0
        for mark in marks:
            if not гашение.почему_нельзя(
                    source_id=mark["source_id"], channel_id=mark["channel_id"],
                    адрес=mark["source_url"] or "", start=start,
                    в_сборе=в_сборе):
                gone += _add_miss(conn, mark["id"])
        return gone

    # хвосты агрегаторов по каналам со своим сайтом — строки, которых в этом
    # файле уже не было (`Хозяева.дочистить`, там же почему гашение их не берёт).
    # Дозабор (`add_only`) ничего не снимает — хвосты дочистил сам сбор
    if not add_only:
        stats.not_own_dropped += хозяева.дочистить(conn)

    # книга 148: двойники сведённых трансляций — в них, ДО гашения: их
    # отметки подтверждены этим же файлом. Дозабор только дописывает
    if not add_only:
        stats.titles_folded = _fold_title_twins(conn, сведённые, event_seen)
        # книга 181: прежняя строка турнира без пары — во встречу, тоже ДО
        # гашения (живые отметки двойника файл подтвердил у встречи)
        stats.ties_folded = _fold_tie_twins(conn, встречи, event_seen)

    # Канал, подтверждённый у игры хоть одним сайтом, не гаснет ни от
    # какого сайта; остальные отметки игры — по правилам `app/miss.py`
    for event_id, seen in event_seen.items():
        marks = ",".join("?" * len(seen))
        stats.gone += погасить(conn.execute(
            "SELECT id, channel_id, source_id, source_url FROM event_channels "
            f"WHERE event_id = ? AND channel_id NOT IN ({marks})",
            (event_id, *seen)).fetchall(), event_start[event_id], bool(seen))

    # Трансляция турнира без пары («ATP 500 Tokyo — 1/4 Finale»,
    # `app/broadcast.py`) живёт, пока сайт не назовёт игроков: тогда в
    # файле приходит матч с именами, а заголовка в нём уже нет — и штраф
    # выше его не касается (он раздаётся только событиям из файла).
    # Заголовок висел рядом с матчами до конца трансляции (mojtv.hr,
    # #4145). Гасим его отметки от сайтов, которые в этом прогоне отдали
    # расписание на его день и заголовка не показали (владелец 04.10:
    # «появятся имена — должно обновиться») — по тем же правилам
    заголовки: set[int] = set()
    for r in conn.execute(
            "SELECT id, sport, team_home_auto, team_away_auto, start_kyiv "
            "FROM events WHERE sport = 'T' "
            "AND (flags IS NULL OR flags NOT LIKE 'fs:%')").fetchall():
        if r["id"] in event_seen or not broadcast.is_title(
                r["sport"], r["team_home_auto"] or "",
                r["team_away_auto"] or ""):
            continue
        заголовки.add(r["id"])
        stats.titles_gone += погасить(conn.execute(
            "SELECT id, channel_id, source_id, source_url FROM event_channels "
            "WHERE event_id = ?", (r["id"],)).fetchall(), r["start_kyiv"], True)
    # Сироты: будущие игры, которых в файле нет ВОВСЕ — ни один сайт их
    # не держит. Сайт перенёс матч на другой день (#5104 Motherwell —
    # Celtic, 09.10: teleman с субботы переставил на воскресенье), и старая
    # запись висела с живым каналом: штраф выше идёт только по событиям
    # файла, а правило 2 `miss.py` её не трогало. Слово владельца 09.10:
    # «если игра не встретилась — проверить её на сайте и снять, хотя бы
    # канал перечеркнуть». Проверка та же, что у всех: правила 3–6 — сайт
    # ответил, страница того же вида за день игры цела, игр на день дал
    # достаточно (правило 6 не даст погасить по неполному сбору).
    # Две оговорки (проверка 09.10): без метки «собрано» сирот не трогаем —
    # «будущая» по часам сервера игра могла уже идти по Киеву, и сайт
    # «остатка дня» её честно не пишет; строку, которую разбор видел, но
    # удержал фильтром (`withheld`: «снято», «на разбор»), сайт показывает —
    # её отметка не сирота. Дозабор (`add_only`) сирот не ищет вовсе: в его
    # файле только то, что сбор уже влил, плюс докачанное (`miss`, правило 0)
    if punish and not add_only and coverage is not None and collected:
        удержано = withheld or set()
        записи = replays or set()                                  # книга 241
        for r in conn.execute(
                "SELECT DISTINCT e.id, e.start_kyiv, e.flags FROM events e "
                "JOIN event_channels ec ON ec.event_id = e.id "
                "WHERE e.start_kyiv > ? AND ec.miss_count < ?",
                (collected, MISS_LIMIT)).fetchall():
            if r["id"] in event_seen or r["id"] in заголовки:
                continue
            когда = (r["start_kyiv"] or "")[:16]
            marks = [m for m in conn.execute(
                "SELECT id, channel_id, source_id, source_url "
                "FROM event_channels WHERE event_id = ? AND miss_count < ?",
                (r["id"], MISS_LIMIT)).fetchall()
                if (_bare(гашение.домен_по_id.get(m["source_id"], "")), когда)
                not in (удержано if "fs:" in (r["flags"] or "")            # З2
                        else удержано - записи)]
            stats.orphans_gone += погасить(marks, r["start_kyiv"], True)
    # мультикаст — слово сайта в этом же сборе: отметки отзываются сразу
    # (`multicast_rows`); переналивка и дозабор старого файла — не отзывают
    if punish and not add_only and multicast:
        stats.multicast_gone = _retract_multicast(conn, multicast)
    # книга 213: строка-передача — тоже слово сайта в этом же сборе: отметка,
    # заведённая из неё старым кодом, отзывается сразу (`not_match_rows`)
    if punish and not add_only and not_match:
        stats.not_match_gone = _retract_not_match(
            conn, not_match,
            {(event_id, channel_id, source_id)
             for (source_id, _день), пары in гашение.дал.items()
             for event_id, channel_id in пары})
    # книга 217: на канале в минуту игры сайт показывает другой вид спорта —
    # тоже слово сайта в этом же сборе (`other_sport_slots`)
    if punish and not add_only and other_sport:
        stats.other_sport_rows = _retract_other_sport(
            conn, other_sport,
            {(event_id, channel_id, source_id)
             for (source_id, _день), пары in гашение.дал.items()
             for event_id, channel_id in пары})
        stats.other_sport_gone = len(stats.other_sport_rows)
    # строки старой сетки у перенесённой игры — ПОСЛЕ гашения и сирот: иначе
    # их отметки тут же погасли бы как не подтверждённые этим сбором
    if not add_only and moved_rows:
        stats.moved_kept = _keep_moved(conn, moved_rows, now)
    conn.commit()
    stats.not_own = sum(хозяева.пропущено.values())
    stats.not_own_note = хозяева.отчёт(stats.not_own_dropped)
    return stats


def _time_off(entry: dict, game: dict, ref_start: str, moved: bool) -> int:
    """Пометка «время?» отметке канала — по времени САМОЙ строки (#8223,
    28.10: строка teleman.pl на 15:55 через анонс Canal+ 18:04 слиплась с
    игрой в 18:30, время склейки стало 15:55 — и красными стали все 20
    каналов, а не один польский). Правила:
    1. Строка со старой датой у перенесённой эталоном игры
       (`_moved_event`) — всегда 1.
    2. Игра найдена по эталону (метка flashscore или канон команд) — 1,
       если время строки дальше окна склейки от эталонного `ref_start`.
       Время строки — `entry["start_kyiv"]`; в файлах до 29.10 его нет —
       тогда время игры (по самой ранней строке склейки, как было).
    3. Эталона нет — 0: сверять не с чем."""
    if moved:
        return 1
    if not ref_start:
        return 0
    own = entry.get("start_kyiv") or game["start_kyiv"]
    gap = abs(_parse_dt(own) - _parse_dt(ref_start))
    return int(gap > timedelta(minutes=merge.WINDOW_MINUTES))


def _add_miss(conn: sqlite3.Connection, mark_id: int) -> int:
    """+1 к счётчику пропусков отметки; вернёт 1, если отметка этим
    погасла (дошла до `MISS_LIMIT`)."""
    conn.execute("UPDATE event_channels SET miss_count = miss_count + 1 "
                 "WHERE id = ?", (mark_id,))
    return int(conn.execute("SELECT miss_count FROM event_channels WHERE id = ?",
                            (mark_id,)).fetchone()[0] == MISS_LIMIT)


# ── срок жизни ───────────────────────────────────────────────────────────────

def purge_expired(conn: sqlite3.Connection, now: datetime | None = None) -> int:
    """Игру убирает только время: начало + грейс (ТЗ разд. 10). Историю не
    храним, поэтому удаление настоящее, вместе с каналами (каскад)."""
    now = now or datetime.now()
    graces = grace_map(conn)
    dead = [r["id"] for r in conn.execute(
        "SELECT id, sport, start_kyiv, grace_minutes FROM events")
        if _parse_dt(r["start_kyiv"])
        + timedelta(minutes=grace_for(r["sport"], r["grace_minutes"], graces)) < now]
    if dead:
        marks = ",".join("?" * len(dead))
        conn.execute(f"DELETE FROM events WHERE id IN ({marks})", dead)
    # техжурналы не копим вечно, иначе к зиме база распухнет (РИСКИ.md):
    # сырые страницы старше месяца и прогоны старше трёх — вон
    conn.execute("DELETE FROM raw_rows WHERE fetched_at < ?",
                 (_iso(now - timedelta(days=30)),))
    conn.execute("DELETE FROM runs WHERE started_at < ?",
                 (_iso(now - timedelta(days=90)),))
    # вкладка «Other Sport»: прошедшие дни не нужны (владелец 03.10)
    conn.execute("DELETE FROM other_sport WHERE start_kyiv < ?",
                 ((now - timedelta(days=1)).strftime("%Y-%m-%dT%H:%M"),))
    conn.commit()
    return len(dead)


# ── выборка для сайта ────────────────────────────────────────────────────────

def _badge(name: str, note: str | None, country: str | None,
           custom: int) -> str | None:
    """Что показать перед именем канала. Пусто — ничего не показываем.

    Пометку владельца показываем всегда, кроме случая, когда он вписал ту же
    приставку и в само название («NL| ESPN 3» с пометкой «NL») — иначе на
    витрине выходило «NL| NL| ESPN 3» (10.09). У автоматических имён перед
    названием стоит страна, как было заведено 05.09.
    """
    имя = (name or "").strip()
    метка = (note or "").strip()
    if метка:
        голова = имя.split("|", 1)[0].strip().upper()
        return None if голова == метка.upper() else метка
    return None if custom else country


def schedule(conn: sqlite3.Connection, now: datetime | None = None) -> list[dict]:
    """Все живые игры по времени: прошедшие ещё в грейсе — с пометкой live.
    Фильтры и поиск накладывает страница — объём (сотни строк) это позволяет."""
    now = now or datetime.now()
    graces = grace_map(conn)
    # только бесспорные написания (пакет C, 14.09): «Dinamo» трёх клубов
    # витрина по словарю не называет — имя даёт канон игры
    from . import dictionary
    team_names = dictionary.team_overrides(conn)
    # переименование лиги действует сразу, не дожидаясь следующего импорта:
    # событие ещё держит league_auto, а показываем уже канон из алиаса
    league_names = dictionary.league_overrides(conn)
    # имена каналов, как их пишут сайты, — для ссылки ↗ (13.10)
    names_on_site = site_names(conn)
    # книга 103 (владелец 12.11): игры, где сайт канала назвал соперника,
    # которого у сборной в эту минуту по эталону нет, — розовая строка со
    # знаком вопроса. Список пишет сверка (`canon_backfill.py`): номер игры
    # → настоящий матч эталона
    try:
        row = conn.execute("SELECT value FROM settings "
                           "WHERE key = 'rival_doubts'").fetchone()
        doubts = json.loads(row["value"]) if row and row["value"] else {}
    except (ValueError, sqlite3.OperationalError):
        doubts = {}

    # Что уже лежит в очереди на подтверждение (страница «Имена»): по этим
    # играм ответ найден, но ждёт вашего слова. Раньше витрина о них молчала,
    # и владелец узнавал о находке, только если сам открывал очередь
    # (жалоба 10.09) — теперь строка красится и ведёт прямо на запись.
    waiting: dict[tuple[str, str], int] = {}
    for r in conn.execute(
            "SELECT id, kind, raw_value FROM moderation "
            "WHERE status = 'open' AND kind IN ('team', 'league')"):
        waiting.setdefault((r["kind"], (r["raw_value"] or "").strip()), r["id"])

    # подсветка нового (просьба владельца 12.09): свежепоявившаяся игра
    # красится зелёным, канал, добавившийся к уже известной игре, получает
    # бейдж «new». `first_seen` в базе — UTC (datetime('now')), поэтому и
    # пороги считаем в UTC, а не от серверного `now`
    utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
    game_edge = (utc_now - timedelta(hours=FRESH_GAME_HOURS)
                 ).strftime("%Y-%m-%d %H:%M:%S")
    channel_edge = (utc_now - timedelta(hours=FRESH_CHANNEL_HOURS)
                    ).strftime("%Y-%m-%d %H:%M:%S")

    def _dt(text: str):
        try:
            return datetime.fromisoformat(text)
        except (TypeError, ValueError):
            return None

    games: list[dict] = []
    #: книга 160: что известно о турнирах без эталона (словарь и выученные
    #: города) — для стадии показа; считается при первой сведённой строке
    known_titles = None
    #: книга 229: игроки словаря для показа пары — считаются при первой
    #: теннисной стороне-паре, которую словарь целиком не знает
    players: list[tuple] = []
    #: книга 234: указатель фамилий игроков для одиночного матча — считается
    #: при первой теннисной стороне, которую словарь целиком не знает
    singles: list[tuple] = []
    for row in conn.execute(
            "SELECT e.id, e.sport, e.league_auto, e.team_home_auto, "
            "e.team_away_auto, e.start_kyiv, e.grace_minutes, e.first_seen, "
            "e.seen, e.flags, e.league_id, e.moved_from, "
            "l.canonical_name AS league_canon, "
            "l.slug AS league_slug, "
            "th.canonical_name AS home_canon, ta.canonical_name AS away_canon "
            "FROM events e "
            "LEFT JOIN leagues l ON l.id = e.league_id "
            "LEFT JOIN teams th ON th.id = e.team_home_id "
            "LEFT JOIN teams ta ON ta.id = e.team_away_id "
            # время в общем виде: запись с «T» иначе уезжала в конец дня
            "ORDER BY replace(e.start_kyiv, 'T', ' ')"):
        start = _parse_dt(row["start_kyiv"])
        ends = start + timedelta(
            minutes=grace_for(row["sport"], row["grace_minutes"], graces))
        if ends < now:
            continue

        def pair(raw: str | None, soft: bool = False) -> str:
            """Книга 229: пара из двух игроков словаря (`pair_shown`);
            книга 231: `soft` — читать и одну фамилию (В6)."""
            from . import tennis_pair
            if row["sport"] != "T" or not tennis_pair.split_pair(raw or ""):
                return ""
            if not players:
                players.append(pair_book(team_names))
            if soft and not singles:                                    # книга 234, В7
                singles.append(dictionary.player_readings(conn))
            return pair_shown(team_names, raw, players[0], soft,
                              singles[0] if soft else None)

        def player(canon: str | None, raw: str | None) -> str:
            """Книга 234, О1–О3: сторона одиночного теннисного матча, прочитанная
            игроком словаря (с хвостом « W», если он был), или пустая строка."""
            from . import tennis_pair
            raw = (raw or "").strip()
            if row["sport"] != "T" or not raw or tennis_pair.split_pair(raw):
                return ""
            known = canon or team_names.get(raw) or ""
            if known:
                return known if tennis_pair.is_player(known) else ""
            if not singles:
                singles.append(dictionary.player_readings(conn))
            return single_shown(team_names, raw, singles[0])

        def single(canon: str | None, raw: str | None) -> str:
            """Книга 234, О4: имя показываем, только когда игроками прочитаны
            обе стороны матча."""
            if canon or row["sport"] != "T":
                return ""
            if not (player(row["home_canon"], row["team_home_auto"])
                    and player(row["away_canon"], row["team_away_auto"])):
                return ""
            return player(canon, raw)

        def show(canon: str | None, raw: str | None) -> str:
            raw = (raw or "").strip()
            return (canon or team_names.get(raw)
                    or pair(raw, soft=True)                # книги 229, 231
                    or single(canon, raw)                  # книга 234
                    or names.suggest_canonical(raw))

        def named(canon: str | None, raw: str | None) -> bool:
            """Есть ли у имени закреплённый канон (команда в базе или алиас).
            Нет — транслит-догадка: такие игры владелец смотрит фильтром
            «Names to fix» и правит кнопкой ✎."""
            return bool(canon or team_names.get((raw or "").strip())
                        or pair(raw))                                 # книга 229

        channels = []
        # канал, докапавший счётчик пропаж: не прячем, а показываем на
        # витрине перечёркнутым «снят» (владелец 22.09, случай #3354);
        # API этот список не отдаёт
        gone_channels = []
        seen_channels: set[int] = set()
        # заголовки живых отметок — по ним сведённая трансляция турнира
        # узнаёт стадию («ATP Beijing — Quarterfinals»)
        live_titles: list[str] = []
        # источник моложе трёх дней — канал помечается на витрине «на
        # обкатке» (просьба владельца 05.09: новое должно быть видно;
        # порог в неделю метил 274 канала — проект сам моложе)
        new_edge = (now - timedelta(days=3)).strftime("%Y-%m-%d")
        for r in conn.execute(
                "SELECT c.id, c.canonical_name AS name, c.country, "
                "       c.custom_name, c.note, ec.first_seen AS ch_first_seen, "
                "       ec.source_url, s.base_url, s.created_at, ec.time_off, "
                "       ec.miss_count, ec.seen AS ch_seen, ec.raw_title, "
                "       s.domain, s.timezone, ec.source_id "
                "FROM event_channels ec "
                "JOIN channels c ON c.id = ec.channel_id "
                "LEFT JOIN sources s ON s.id = ec.source_id "
                "WHERE ec.event_id = ? "
                # живые отметки первыми: канал, подтверждённый хоть одним
                # сайтом, выходит живым, а не «снятым». Дальше как раньше:
                # тот же канал от двух сайтов — первой отметка с верным
                # временем, красная пометка остаётся только без подтверждения
                "ORDER BY (ec.miss_count >= ?), ec.time_off, ec.id",
                (row["id"], MISS_LIMIT)):
            if r["id"] in seen_channels:
                continue
            seen_channels.add(r["id"])
            gone = r["miss_count"] >= MISS_LIMIT
            if not gone:
                live_titles.append(r["raw_title"] or "")
            # снятую отметку владелец убрал кликом (seen=2) — не показываем;
            # вернись канал в расписание, он выйдет живым как ни в чём не бывало
            if gone and r["ch_seen"] == 2:
                continue
            (gone_channels if gone else channels).append(
                            {"id": r["id"], "name": r["name"],
                             # перед именем — пометка владельца, а если её
                             # нет, приставка страны у автоматических имён
                             # (правила 09.09 и 10.09). Она вне копируемого
                             # куска: клик берёт только само название
                             # пометка перед именем; если владелец вписал ту
                             # же приставку в само название, второй раз её не
                             # рисуем — но копируется название целиком, как
                             # он его написал (правило владельца 10.09)
                             "country": _badge(r["name"], r["note"],
                                               r["country"], r["custom_name"]),
                             "note": r["note"] or "",
                             # имя правил владелец — тогда копируем ровно
                             # его, без приставки (уточнение 10.09 к
                             # правилу 05.09 «канал копируется со страной»)
                             "custom": bool(r["custom_name"] or r["note"]),
                             "url": human_url(r["source_url"], r["base_url"],
                                              domain=r["domain"],
                                              start_kyiv=row["start_kyiv"],
                                              tz=r["timezone"],
                                              channel=channel_names(
                                                  names_on_site, r["source_id"],
                                                  r["id"], r["name"])),
                             # сайт канала пишет другое время, чем flashscore
                             # (14.09) — красным, «перепроверить»
                             # у «снятого» канала служебные пометки гасим:
                             # осталась одна — «снят»
                             "time_off": bool(r["time_off"]) and not gone,
                             "new_source": bool(not gone and r["created_at"]
                                                and str(r["created_at"])
                                                >= new_edge),
                             # клик владельца по зелёному каналу — «прочитан»,
                             # бейдж «new» ему больше не рисуем (22.09)
                             "seen": bool(r["ch_seen"]),
                             # бейдж «new»: канал появился у игры недавно И
                             # заметно позже неё самой — то есть именно
                             # ДОБАВИЛСЯ, а не приехал вместе с игрой
                             # (правка владельца 12.09)
                             "new": bool(
                                 not gone
                                 and r["ch_first_seen"]
                                 and str(r["ch_first_seen"]) >= channel_edge
                                 and (ch_dt := _dt(str(r["ch_first_seen"])))
                                 and (ev_dt := _dt(str(row["first_seen"] or "")))
                                 and ch_dt - ev_dt >= FRESH_CHANNEL_GAP),
                             # то же самое, но БЕЗ срока: владельцу бейдж
                             # гаснет только его кликом (слово владельца
                             # 08.10: «чтоб метки не пропадали через время,
                             # а исчезали, если я клацнул на канал»).
                             # Гостю остаётся «new» по часам — он не кликает
                             "new_ever": bool(
                                 not gone
                                 and r["ch_first_seen"]
                                 and (ch_dt2 := _dt(str(r["ch_first_seen"])))
                                 and (ev_dt2 := _dt(str(row["first_seen"] or "")))
                                 and ch_dt2 - ev_dt2 >= FRESH_CHANNEL_GAP)})
        # Трансляция турнира без пары игроков («ATP 500 Tokyo — 1/4 Finale»,
        # `app/broadcast.py`): показываем одной строкой без «vs» и как сайт
        # написал — словарь тут только вредит («Tokyo» он знает как клуб).
        # Сайт назвал игроков — отметки заголовка гаснут (`save_games`), и
        # строка без живых каналов с витрины уходит (владелец 04.10)
        title = (not str(row["flags"] or "").startswith("fs:")
                 and broadcast.is_title(row["sport"], row["team_home_auto"] or "",
                                        row["team_away_auto"] or ""))
        if title and not channels:
            continue
        if title:
            # канал, чей сайт уже назвал игроков, переехал в строку матча —
            # в строке турнира его «снят» только путал бы (владелец 04.10:
            # «появятся имена — он перезапишет?»)
            gone_channels = []
        # запись очереди по этой игре: сперва команды, потом лига
        pending = None
        for kind, raw in (() if title else
                          (("team", row["team_home_auto"]),
                           ("team", row["team_away_auto"]),
                           ("league", row["league_auto"]))):
            pending = waiting.get((kind, (raw or "").strip()))
            if pending:
                break
        if title:
            # не латиница (иврит) — транслит, как у лиги ниже; латиницу не
            # трогаем: транслит ломал регистр («Atp 1000»)
            def plain(raw: str | None) -> str:
                raw = (raw or "").strip()
                return (names.suggest_canonical(raw)
                        if any(ord(c) > 0x2FF for c in raw) else raw)
            home_shown = plain(row["team_home_auto"])
            away_shown = plain(row["team_away_auto"])
            if row["team_away_auto"] == broadcast.SESSION:
                # сведённая трансляция: вместо служебной второй стороны —
                # стадия, если её назвал хоть один сайт (первая по отметкам)
                # книга 138: стадия, которую даёт само имя турнира («ATP
                # Finals» → «Final»), — не стадия показа: её не пишем.
                # Книга 160: в день финала сайт пишет слово дважды («ATP
                # FINALS 2026 - FINAL») — правила в `broadcast.show_stage`
                if known_titles is None:
                    known_titles = broadcast.tournaments(None)
                # книга 176: стадию называют все живые отметки вместе —
                # самая ранняя из названных (`broadcast.shows_stage`)
                away_shown = broadcast.shows_stage(home_shown, live_titles, known_titles)
        else:
            home_shown = show(row["home_canon"], row["team_home_auto"])
            away_shown = show(row["away_canon"], row["team_away_auto"])
        games.append({
            "id": row["id"],
            "pending": pending or 0,
            "title": title,
            "sport": row["sport"],
            "league": (row["league_canon"]
                       or league_names.get((row["league_auto"] or "").strip())
                       # лига не переведена — автоперевод спортивных слов
                       # (владелец 12.10: «Кубок» → Cup, «плей-офф» →
                       # Playoff), остальное не латиницей — транслит
                       # (владелец 15.09); латиница без совпадений как есть
                       or league_words.auto_english(row["league_auto"])),
            "league_id": row["league_id"],
            "league_slug": row["league_slug"] or "",
            "league_auto": row["league_auto"] or "",
            "home": home_shown,
            "away": away_shown,
            "home_auto": row["team_home_auto"] or "",
            "away_auto": row["team_away_auto"] or "",
            # заголовку турнира канон не нужен — в «Names to fix» не идёт
            "named": title or (named(row["home_canon"], row["team_home_auto"])
                               and named(row["away_canon"], row["team_away_auto"])),
            "start": start,
            "date": start.date(),
            "time": start.strftime("%H:%M"),
            "live": start <= now < ends,
            "first_seen": row["first_seen"] or "",
            "is_new": bool(row["first_seen"]
                           and str(row["first_seen"]) >= game_edge),
            # «непрочитанная»: висит новой, пока владелец не кликнет по строке
            # или не нажмёт «Прочитано всё» (21.09); гостям остаётся is_new
            "unread": not row["seen"],
            # «перенесён с 24.10 18:15» (владелец 24.10): прежнее время, если
            # матч сдвинули на 3 ч и больше (`db._add_triggers`)
            "moved_from": _moved_label(row["moved_from"]),
            # «England - Croatia»: с кем сборная играет в эту минуту по
            # эталону, если сайт назвал другого соперника (книга 103)
            "doubt": doubts.get(str(row["id"]), ""),
            "channels": channels,
            # перечёркнутые «снят» — только витрине; API их не отдаёт
            "gone_channels": gone_channels,
        })
    return games


def load_games_json(path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data.get("games", [])


#: Итоги обхода, которые считаем НЕИСПРАВНОСТЬЮ сайта. «Пусто» сюда не
#: входит: у сайта бывает пустой день, а счётчик меток времени вдобавок не
#: видит расписание в JSON (`programetv.ro`, `sport1.maariv.co.il` — 01.09
#: оба «пусты», хотя разбор дал строки). Ломается сайт тогда, когда страница
#: не открылась или вместо неё пришла заглушка защиты.
BROKEN_VERDICTS = ("не открылась", "заглушка защиты")
#: страница открылась, но матчей на ней не нашлось. Раньше такая строка шла
#: наравне с удачной, и сайт, переставший давать игры, годами числился
#: здоровым — «Молчат» на /broken пустовала (аудит 07.09, A6)
EMPTY_VERDICT = "пусто"
#: сайт публикует программу на меньший срок, чем наше окно обхода: дальние
#: дни он не отдаёт вовсе. Не успех и не поломка — такие строки в здоровье
#: источника не участвуют (владелец 23.09.2026, случай RTP Açores)
SHORT_DEPTH_VERDICT = "нет на этот день"


def _bare(domain: str) -> str:
    """`www.movistarplus.es` → `movistarplus.es`: в отчёте обхода домен идёт
    так, как он записан в адресе, а в базе — без `www.`. Без приведения
    здоровье источника не обновлялось вовсе (01.09)."""
    return (domain or "").strip().lower().removeprefix("www.")


def kyiv_from_utc(text: str) -> str:
    """Метка «собрано» из games.json (часы GitHub, UTC) → киевское время
    `ГГГГ-ММ-ДД ЧЧ:ММ`. Не разобрали — пусто."""
    from zoneinfo import ZoneInfo
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
        try:
            made = datetime.strptime((text or "").strip(), fmt)
        except ValueError:
            continue
        return _iso(made.replace(tzinfo=timezone.utc)
                    .astimezone(ZoneInfo("Europe/Kyiv")))
    return ""


def _audit_for(folder: Path, crawled: str) -> dict | None:
    """Самопроверка прогона (`scripts/audit_run.py --json`, лежит рядом с
    `games.json` как `audit.json`) — в строку «Прогоны». Берём, только если
    она про этот же обход: метка «собрано» совпадает с заливаемой; иначе
    (старый файл рядом с новым сбором) — молчим, чужих подозрений не клеим."""
    try:
        data = json.loads((folder / "audit.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    if crawled and data.get("собрано") and data["собрано"] != crawled:
        return None
    разделы = [{"название": str(r.get("название") or ""),
                "строки": [str(x) for x in (r.get("строки") or [])]}
               for r in (data.get("разделы") or []) if isinstance(r, dict)]
    return {"подозрений": int(data.get("подозрений") or 0), "разделы": разделы}


def log_run(conn: sqlite3.Connection, report_path, stats: SaveStats,
            crawled: str = "", who: str = "", add_only: bool = False) -> None:
    """Строка в `runs` и здоровье источников (ТЗ разд. 14): каждый импорт
    отмечает, кто из сайтов отработал, а кто нет. Отчёта нет — не беда,
    запишем только счётчики игр.

    `crawled` — метка «собрано» обхода (UTC). В отчёте обхода есть только
    дата, и на витрине три сбора за день выглядели одинаково: владелец
    просил видеть, какой сбор во сколько был (18.09). `who` — чей сбор,
    если не плановый GitHub: «сервер mojtv.hr». `add_only` — дозабор
    (схема сбоев, шаг 5): его отчёт — тот же сбор плюс докачанное, и сбой
    сайта сбор уже засчитал; второй раз счётчик сбоев не растёт (ожившему
    сайту дозабор, как и сбор, отметку «работает» ставит)."""
    ok_by: dict[str, int] = {}          # страниц с расписанием
    empty_by: dict[str, int] = {}       # открылись, но матчей нет
    fail_by: dict[str, int] = {}        # не открылись вовсе
    why_by: dict[str, str] = {}         # чем сайт ответил: «HTTP 520», защита
    rows_found = 0
    when = kyiv_from_utc(crawled)
    mode = ""
    days = None
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
        when = when or report.get("когда", "")
        # «полный обход, окно 6 суток» / «скан даты 2026-09-13»: владелец
        # просил видеть в отчёте глубину и дату скана (09.09)
        mode = report.get("режим", "") or ""
        got = re.search(r"окно (\d+)", mode)
        if got:
            days = int(got.group(1))
        # дозабор (`app/redo.py`, Д7): о сайтах судим только по строкам,
        # которые он перекачал, — остальные уже засчитал сам сбор
        for row in (redo.redone_rows(report) if add_only else report.get("строки", [])):
            rows_found += 1
            domain = _bare(row["domain"])
            verdict = row.get("итог")
            if verdict == SHORT_DEPTH_VERDICT:
                continue          # дня у сайта просто нет — судить не о чем
            target = (fail_by if verdict in BROKEN_VERDICTS else
                      empty_by if verdict == EMPTY_VERDICT else ok_by)
            target[domain] = target.get(domain, 0) + 1
            # причину держим одну на домен: владелец 20.09 — «в отчёте нет
            # упоминания, что сайт не отдаёт расписание именно GitHub»
            if verdict in BROKEN_VERDICTS and domain not in why_by:
                why_by[domain] = " ".join(
                    f"{verdict}: {row.get('почему') or ''}".split())[:160]
    except (OSError, ValueError):
        pass
    # сколько строк парсер вытащил по каждому домену: страница бывает «пустой»
    # на один день и полной на другой, а разбор считает по всему прогону
    parsed: dict[str, int] = {}
    try:
        raw = json.loads((report_path.parent / "games.json")
                         .read_text(encoding="utf-8")).get("разобрано") or {}
        parsed = {_bare(d): int(n) for d, n in raw.items()}
    except (OSError, ValueError, AttributeError):
        pass
    #: сайт «отработал», если дал расписание хоть на одной странице или его
    #: строки дошли до разбора; ответил, но пусто — это «Молчит», не успех
    answered = set(ok_by) | set(empty_by)
    worked = {d for d in answered if ok_by.get(d) or parsed.get(d, 0)}
    silent = answered - worked
    log = {"режим": mode, "кто": who, "новых": stats.new,
           "обновлено": stats.updated,
           "сбои": fail_by,
           "сбои_почему": why_by,
           "молчат": sorted(silent)}
    # самопроверка прогона списком — владелец 06.10 («чтобы не ходить
    # кругами»); шаблон runs.html показывает её раскрывающимся списком
    audit = _audit_for(Path(report_path).parent, crawled)
    if audit is not None:
        log["самопроверка"] = audit
    conn.execute(
        "INSERT INTO runs (finished_at, window_days, sources_ok, "
        "sources_failed, rows_found, events_upserted, log) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (when or _iso(datetime.now()), days,
         len(worked), len(set(fail_by) - answered), rows_found,
         stats.new + stats.updated,
         json.dumps(log, ensure_ascii=False)))
    now = _iso(datetime.now())
    for domain in worked:
        conn.execute("UPDATE sources SET last_run = ?, last_success = ?, "
                     "fail_count = 0, status = 'ok' WHERE domain = ?",
                     (now, now, domain))
    # ответил, но матчей не дал: `last_success` не двигаем — по нему «Молчат»
    # и считает дни. Статус не трогаем: сломанным он от пустой страницы не
    # становится, но и здоровым его объявляет только настоящее расписание
    for domain in silent:
        conn.execute("UPDATE sources SET last_run = ?, fail_count = 0 "
                     "WHERE domain = ?", (now, domain))
    for domain in set(fail_by) - answered:
        if add_only:
            continue          # дозабор: этот сбой сбор уже засчитал
        conn.execute("UPDATE sources SET last_run = ?, "
                     "fail_count = fail_count + 1 WHERE domain = ?", (now, domain))
    # три сбоя подряд — источник на страницу «Сломанные» (ТЗ разд. 11);
    # закрытые не трогаем: они не сломаны, по ним есть решение владельца
    conn.execute("UPDATE sources SET status = 'broken' WHERE fail_count >= 3 "
                 "AND status NOT IN ('closed', 'broken')")
    conn.commit()


def save_other_sport(conn: sqlite3.Connection, rows: list[dict]) -> int:
    """Строки другого вида спорта из games.json (ключ «другие_виды») — во
    вкладку «Other Sport» админки (владелец 03.10). Без склейки и канона:
    одна строка на (сайт, канал, заголовок, время), повтор обновляет
    `last_seen`. Возвращает, сколько строк пришло."""
    now = _iso(datetime.now())
    n = 0
    for r in rows:
        if not (r.get("start_utc") and r.get("start_kyiv") and r.get("заголовок")):
            continue
        conn.execute(
            "INSERT INTO other_sport (sport_group, word, domain, channel, title, "
            "league, start_kyiv, start_utc, first_seen, last_seen, source_url) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT (domain, channel, title, start_utc) DO UPDATE SET "
            "last_seen = excluded.last_seen, sport_group = excluded.sport_group, "
            "word = excluded.word, league = excluded.league, "
            "start_kyiv = excluded.start_kyiv, "
            # старый файл адреса не несёт — уже записанный не затираем
            "source_url = COALESCE(NULLIF(excluded.source_url, ''), source_url)",
            (r.get("вид") or "другое", (r.get("слово") or "")[:60],
             r.get("домен") or "", r.get("канал") or "", r["заголовок"][:200],
             (r.get("лига") or "")[:120], r["start_kyiv"], r["start_utc"],
             now, now, r.get("url") or ""))
        n += 1
    conn.commit()
    return n


def other_sport_schedule(conn: sqlite3.Connection,
                         now: datetime | None = None) -> list[dict]:
    """Публичная вкладка «Other Sport» витрины (владелец 03.10): строки
    другого вида спорта по времени. Та же программа на нескольких каналах
    (то же время, вид и заголовок) — одна строка с несколькими каналами.
    Начавшееся держим OTHER_SPORT_GRACE_MIN минут с пометкой live."""
    now = now or datetime.now()
    edge = (now - timedelta(minutes=OTHER_SPORT_GRACE_MIN)).strftime(
        "%Y-%m-%dT%H:%M")
    try:
        have = {r[1] for r in conn.execute("PRAGMA table_info(other_sport)")}
        rows = conn.execute(
            "SELECT sport_group, word, domain, channel, title, league, "
            "start_kyiv, "
            + ("source_url" if "source_url" in have else "'' AS source_url")
            + " FROM other_sport WHERE start_kyiv >= ? "
            "ORDER BY start_kyiv, sport_group, title, channel",
            (edge,)).fetchall()
    except sqlite3.OperationalError:
        return []          # таблицы ещё нет: база старше вкладки
    # Ссылка «открыть расписание канала» — тот же принцип, что у матчей
    # (`human_url`; владелец 04.10). Строки, залитые до правки, адреса
    # страницы не знают — им даём страницу расписания самого сайта
    base = {_bare(r["domain"]): (r["base_url"] or "", r["timezone"])
            for r in conn.execute("SELECT domain, base_url, timezone FROM sources")}

    def link(domain: str, source_url: str | None, start_kyiv: str,
             channel: str) -> str:
        home, tz = base.get(_bare(domain), ("", None))
        return human_url(source_url, home, domain=domain,
                         start_kyiv=start_kyiv, tz=tz, channel=channel)

    out: dict[tuple[str, str, str], dict] = {}
    for r in rows:
        key = (r["start_kyiv"], r["sport_group"], r["title"])
        item = out.get(key)
        if item is None:
            start = _parse_dt(r["start_kyiv"])
            item = out[key] = {
                "date": start.date(), "time": start.strftime("%H:%M"),
                "sport": r["sport_group"], "title": r["title"],
                "league": r["league"] or "", "live": start <= now,
                "channels": [], "words": [], "domains": [], "links": []}
        if r["channel"] and r["channel"] not in item["channels"]:
            item["links"].append({"name": r["channel"],
                                  "url": link(r["domain"], r["source_url"],
                                              r["start_kyiv"], r["channel"])})
        for field, value in (("channels", r["channel"]), ("words", r["word"]),
                             ("domains", r["domain"])):
            if value and value not in item[field]:
                item[field].append(value)
    return list(out.values())

