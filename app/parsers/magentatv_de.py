# -*- coding: utf-8 -*-
"""magentatv.de — телегид немецкого MagentaTV (Telekom), каналы MagentaSport 1–18,
Sky Sport и Eurosport (книга 211).

Слово владельца 27–28.11.2026 (книга 183): «почему нет информации с немецких
Magenta Sport 10, 11 – 18», имена каналов — «DE| Magenta Sport 1-18». На сайте
MagentaSport номеров каналов нет; они есть только в телегиде MagentaTV, где
каналы зовутся «Sport 1 - myTeamTV» … «Sport 18 - myTeamTV».

Данные — ручка телегида, один запрос на канал, окно задаётся в теле запроса:

    POST https://api.prod.sngtv.magentatv.de/EPG/JSON/PlayBillList?channel_id=550
    {"channelid": "550", "begintime": "20261128000000", "endtime": "20261205000000", …}

Пускает только в гостевой сессии — её открывает `app/fetch.py`
(`SESSION_HOSTS`). Ответ: `{"playbilllist": [{"name", "introduce", "channelid",
"starttime": "2026-11-27 17:15:00 UTC+00:00", "endtime", "genres"}]}`.

Правила разбора:
  Р1. Канал — по номеру записи (`channelid`), иначе по номеру в адресе
      (`channel_id=`); имя — как в телегиде (`CHANNELS`). Каким каналом базы
      оно станет («DE| Magenta Sport 1»), решает сервер по написанию.
  Р2. Время — UTC из ответа, переводится в пояс источника.
  Р3. Заглушки канала («myTeamTV: Momentan kein Programm», «MagentaSport
      Programmübersicht») — не передачи, пропускаются.
  Р4. Прямой показ сайт помечает сам приставкой «LIVE:» — это слово сайта
      (`site_says`); без приставки сайт об эфире молчит (повторы на «MS Sport»).
  Р5. Пара — после ПОСЛЕДНЕГО двоеточия названия, через « - »: «LIVE: Tipico
      Topspiel der Woche: Hansa Rostock - TSV Havelse». Нет « - » — пары нет.
  Р6. Турнир и вид спорта — из описания (`introduce`): «Lettland - Deutschland,
      Basketball, FIBA World Cup Qualifiers Spieltag 3» → вид спорта «Basketball»,
      турнир «FIBA World Cup Qualifiers» (сезон «2026/2027» и номер тура
      «Spieltag 3» турниром не считаются). Вид спорта ещё и из жанра (`genres`);
      общее слово «Sport» видом спорта не считается.

Каналы Sky Sport (книга 211, слово владельца 12.12.2026: «да, заводи все»;
проба #655 12.12). Название у них другого вида — «[Live ]<турнир>: <передача>»:
«Live BL: Borussia Dortmund - FC Augsburg, 13. Spieltag», «NHL: New York
Rangers @ Detroit Red Wings», «Live BL: Highlights XXL: M05 - SCF, 13. Spieltag».
  С1. Прямой показ Sky помечает сам словом «Live » в начале; без него это
      запись или повтор — тоже слово сайта (`site_says(False)`), не молчание.
  С2. Турнир — до первого «: »; короткие имена Sky раскрываются (`SKY_LEAGUES`:
      «BL» → «Bundesliga»). Двоеточия нет — пары и турнира нет.
  С3. Пара — сразу за турниром, до первой «, » (дальше тур и стадия): «Хозяева
      - Гости»; у американских лиг «Гости @ Хозяева» — стороны переставляются.
      Код страны игрока «(FRA)» в конце стороны убирается.
  С4. Пары нет: в передаче есть ещё одно двоеточие — это передача О матче
      («BVB - FCA: NEO.bet Countdown», «Highlights XXL: HSV - S04», «90in30:
      BRE - MCI», «Vorbericht: …»); делителей « - » больше одного («WRC: Rally
      Italia Sardegna - SS17 Sassari - Argentiera 2»); правая сторона начинается
      с «GP » — заезд гонки («F1: Rennen - GP Las Vegas»); «турнир» — слово
      жанра этой записи или имя самого канала («Fußball: Sammer & Basile - Der
      Hagedorn-Talk», «Sky Sport News: Guten Morgen Fans! - Der Vodcast»);
      у пары через « - » нет хвоста «, <тур или стадия>» — так Sky пишет
      ток-шоу («BL: Sky90 - Die Fußballdebatte», «PL: Box2Box - Dein Spieltag»),
      у матча хвост есть всегда («…, 13. Spieltag», «…, Viertelfinale»);
      правая сторона начинается с артикля или «Dein» — подзаголовок шоу
      («BL: Glanzparade - Die Show mit Buschmann, Fuss und Wagner»).
  С5. Заглушки Sky — не передачи: «Sendepause», «Es folgt: …», «<канал>,
      Momentan kein Programm».
Предел: ток-шоу с тире, с хвостом после запятой и без артикля справа под
именем турнира читалось бы парой; в пробе #655 таких нет.
Eurosport 1–2 идут общим ходом (Р1–Р7): пар в названиях нет (зимние виды,
снукер), приставки эфира нет — сайт молчит.
  Р7. Жанр записи «Dokumentation» — пары нет, даже если в названии
      есть « - » («Radsport: Tadej Pogacar - Anatomy of a GOAT», Eurosport 2).
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from . import Program, register, site_says

DOMAIN = "magentatv.de"
TZ = "Europe/Berlin"

#: номер канала в ручке (`contentId`) → имя в телегиде. Список — из ручки
#: `AllChannel` (проба 28.11.2026): «Sport N - myTeamTV» — это и есть каналы
#: MagentaSport N; «MS Sport» — круглосуточный канал MagentaSport (прямые
#: показы и повторы), «MagentaSport» — одна заглушка, «MS GOLF» — гольф
CHANNELS = {
    "550": "Sport 1 - myTeamTV", "548": "Sport 2 - myTeamTV", "549": "Sport 3 - myTeamTV",
    "648": "Sport 4 - myTeamTV", "645": "Sport 5 - myTeamTV", "647": "Sport 6 - myTeamTV",
    "646": "Sport 7 - myTeamTV", "623": "Sport 8 - myTeamTV", "626": "Sport 9 - myTeamTV",
    "624": "Sport 10 - myTeamTV", "625": "Sport 11 - myTeamTV", "627": "Sport 12 - myTeamTV",
    "629": "Sport 13 - myTeamTV", "628": "Sport 14 - myTeamTV", "367": "Sport 15 - myTeamTV",
    "366": "Sport 16 - myTeamTV", "369": "Sport 17 - myTeamTV", "3686": "Sport 18 - myTeamTV",
    "3757": "MS Sport", "5075": "MagentaSport", "6947": "MS GOLF 1", "6946": "MS GOLF 2",
    # книга 211: Sky Sport и Eurosport — номера из открытого списка iptv-org/epg
    # (`sites/web.magentatv.de`), сетка проверена пробой #655 12.12.2026
    "389": "Eurosport 1",
    "18": "Eurosport 2",
    "192": "Sky Sport 1",
    "212": "Sky Sport 2",
    "189": "Sky Sport 3",
    "111": "Sky Sport 4",
    "114": "Sky Sport 5",
    "113": "Sky Sport 6",
    "127": "Sky Sport 7",
    "261": "Sky Sport 8",
    "187": "Sky Sport 9",
    "5554": "Sky Sport 10",
    "42": "Sky Sport Bundesliga",
    "206": "Sky Sport Bundesliga 1",
    "211": "Sky Sport Bundesliga 2",
    "199": "Sky Sport Bundesliga 3",
    "232": "Sky Sport Bundesliga 4",
    "234": "Sky Sport Bundesliga 5",
    "231": "Sky Sport Bundesliga 6",
    "258": "Sky Sport Bundesliga 7",
    "219": "Sky Sport Bundesliga 8",
    "237": "Sky Sport Bundesliga 9",
    "5557": "Sky Sport Bundesliga 10",
    "4889": "Sky Sport F1",
    "5558": "Sky Sport Golf",
    "637": "Sky Sport Kompakt 1",
    "5556": "Sky Sport Mix",
    "190": "Sky Sport News",
    "5555": "Sky Sport Premier League",
    "198": "Sky Sport Tennis",
    "31": "Sky Sport Top Event",
}

#: С1–С5: каналы с названиями вида Sky
SKY = "Sky Sport"
#: С2: короткие имена турниров в сетке Sky → как их знает словарь лиг
SKY_LEAGUES = {"BL": "Bundesliga", "2. BL": "2. Bundesliga", "PL": "Premier League",
               "UEFA CL": "UEFA Champions League", "UEFA EL": "UEFA Europa League",
               "UEFA ECL": "UEFA Conference League"}
_SKY_LIVE = re.compile(r"^\s*live\s+", re.I)                    # С1
_SKY_CODE = re.compile(r"\s*\([A-Z]{3}\)\s*$")                  # С3: «(FRA)»
#: С5: заглушки Sky
#: С4: с артикля или «dein» начинается подзаголовок шоу, а не имя команды
_ARTICLES = {"der", "die", "das", "dein", "deine"}
#: Р7: жанры записи, при которых « - » в названии — не пара
NOT_MATCH_GENRES = {"dokumentation"}
_SKY_EMPTY = re.compile(r"^(sendepause|es folgt\s*:.*|.*,\s*momentan kein programm)$", re.I)

#: Р3: заглушки канала вместо программы (сравнение без регистра)
PLACEHOLDERS = ("myteamtv: momentan kein programm", "magentasport programmübersicht")

_LIVE = re.compile(r"^\s*live\s*:\s*", re.I)
#: Р6: что в описании не турнир — сезон и номер тура
_SEASON = re.compile(r"^\d{4}\s*/\s*\d{2,4}$")
_ROUND = re.compile(r"\s*\bSpieltag\s+\d+\s*$", re.I)


def _moment(text: str) -> datetime | None:
    """Р2: `2026-11-27 17:15:00 UTC+00:00` → момент в UTC."""
    try:
        return datetime.strptime(str(text)[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _pair(name: str) -> str:
    """Р5: пара команд из названия без приставки эфира; нет — пробел."""
    tail = name.rpartition(":")[2].strip()
    home, sep, away = tail.partition(" - ")
    if sep and home.strip() and away.strip():
        return f"{home.strip()} - {away.strip()}"
    return " "


def sky(name: str, genres: str = "", channel: str = "") -> tuple[str, str]:
    """С2–С4: (турнир, пара) из названия Sky без слова «Live». Пары нет — пробел."""
    head, sep, tail = name.partition(": ")
    head = head.strip()
    if not sep or not head:
        return "", " "                                                      # С2
    words = {g.strip().casefold() for g in str(genres or "").split(",") if g.strip()}
    if head.casefold() in words | {channel.casefold()}:
        return "", " "                                                      # С4: жанр или канал
    league = SKY_LEAGUES.get(head, head)
    if ":" in tail:
        return league, " "                                                  # С4: передача о матче
    body, stage, _rest = tail.partition(", ")                               # С3
    if " @ " in body:
        away, _, home = body.partition(" @ ")
    elif body.count(" - ") == 1 and stage:                                  # С4: без тура — ток-шоу
        home, _, away = body.partition(" - ")
    else:
        return league, " "                                                  # С4: делителей не один
    home, away = _SKY_CODE.sub("", home.strip()), _SKY_CODE.sub("", away.strip())
    if not home or not away or away.startswith("GP "):
        return league, " "                                                  # С4: заезд гонки
    if away.split(" ", 1)[0].casefold() in _ARTICLES:
        return league, " "                                                  # С4: подзаголовок шоу
    return league, f"{home} - {away}"


def _sport(genres: str) -> list[str]:
    """Р6: слова вида спорта из жанра; общее «Sport» — не вид спорта."""
    return [g.strip() for g in str(genres or "").split(",")
            if g.strip() and g.strip().casefold() != "sport"]


def _league(introduce: str, name: str, sports: list[str]) -> tuple[str, str]:
    """Р6: (турнир, вид спорта из описания). Описание — «<название>, [вид
    спорта,] <турнир> [Spieltag N]»; куски делит «, ».

    Первый кусок — само название, и сайт пишет его в описании по-своему:
    в заголовке «Fenerbahce Tarfin Istanbul - Roter Stern Meridianbet Belgrad»,
    в описании «Fenerbahce Istanbul - Roter Stern Belgrad» (сбор 28.11) —
    поэтому он отбрасывается не по совпадению букв, а по виду: то же название
    или пара через « - ». Описание другого вида (свободный текст о передаче)
    турнира не даёт вовсе."""
    parts = [p.strip() for p in " ".join(str(introduce or "").split()).split(",")]
    if parts[0].casefold() != name.casefold() and " - " not in parts[0]:
        return "", ""
    known = {s.casefold() for s in sports} | {"fußball", "fussball", "basketball", "eishockey",
                                              "handball", "golf", "tennis", "volleyball"}
    league, sport = "", ""
    for part in parts[1:]:
        if not part or _SEASON.match(part):
            continue
        if part.casefold() in known:
            sport = part
            continue
        # турнир — ПЕРВЫЙ подходящий кусок: за ним идёт стадия («PENNY DEL,
        # Hauptrunde Spieltag 20»), она турниром не считается
        league = league or _ROUND.sub("", part).strip()
    return league, sport


@register(DOMAIN)
def parse(html: str, *, day=None, tz: str | None = None,
          url: str = "", channels: set[str] | None = None) -> list[Program]:
    try:
        data = json.loads(html)
    except ValueError:
        return []
    shows = data.get("playbilllist") if isinstance(data, dict) else None
    if not isinstance(shows, list):
        return []
    zone = ZoneInfo(tz or TZ)
    asked = (parse_qs(urlsplit(url).query).get("channel_id") or [""])[0]

    out: list[Program] = []
    for show in shows:
        if not isinstance(show, dict):
            continue
        cid = str(show.get("channelid") or asked)
        channel = CHANNELS.get(cid) or CHANNELS.get(asked) or f"MagentaTV {cid}"      # Р1
        if channels and channel not in channels:
            continue
        title = " ".join(str(show.get("name") or "").split())
        moment = _moment(show.get("starttime"))
        if not title or moment is None or title.casefold() in PLACEHOLDERS:             # Р3
            continue
        start = moment.astimezone(zone)                                                 # Р2
        if channel.startswith(SKY):                                                     # С1–С5
            if _SKY_EMPTY.match(title):
                continue
            live = bool(_SKY_LIVE.match(title))
            league, pair = sky(_SKY_LIVE.sub("", title), show.get("genres"), channel)
            program = Program(
                channel_raw=channel, title=title, start=start,
                raw_time=start.strftime("%H:%M"),
                description=" ".join(str(show.get("introduce") or "").split())[:300],
                league_raw=league[:120], sport_raw=" ".join(_sport(show.get("genres")))[:80],
                match_raw=pair, source_url=url,
                extra={"day": start.date().isoformat(), "cid": cid},
            )
            out.append(site_says(program, live))
            continue
        live = bool(_LIVE.match(title))                                                 # Р4
        name = _LIVE.sub("", title)
        sports = _sport(show.get("genres"))
        documentary = any(s.casefold() in NOT_MATCH_GENRES for s in sports)             # Р7
        league, said = _league(show.get("introduce"), name.rpartition(":")[2].strip(), sports)
        program = Program(
            channel_raw=channel, title=title, start=start,
            raw_time=start.strftime("%H:%M"),
            description=" ".join(str(show.get("introduce") or "").split())[:300],
            league_raw=league[:120],
            sport_raw=" ".join(dict.fromkeys(sports + ([said] if said else [])))[:80],
            match_raw=" " if documentary else _pair(name), source_url=url,           # Р7
            extra={"day": start.date().isoformat(), "cid": cid},
        )
        out.append(site_says(program, True if live else None))
    return out
