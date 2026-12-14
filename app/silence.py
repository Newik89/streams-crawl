"""Сторож «канал замолчал» (книга 123, этап 1 плана «сайт не перестаёт
разбираться», слова владельца 14.11).

Случай: ipko.tv 13.11 сменил запись матчей на каналах SuperSport. Страницы
открывались, строки читались, а игр с этих каналов не стало — и никто об этом
не узнал, пока владелец сам не увидел на витрине. Сторож замечает это сам.

ЧТО СЧИТАЕМ. В каждом полном сборе — сколько игр дал каждый канал каждого
сайта (`channel_counts`). Счёт сохраняется в games.json (ключ `COUNTS_KEY`),
следующий сбор сравнивает себя с ним.

ПРАВИЛА (что случилось → что делаем):
  М1. Канал «замолчал»: в прошлом сборе он дал не меньше `SILENT_BASE` игр,
      а в этом — ни одной, хотя сайт прочитан (у сайта есть разобранные
      строки). Сайт не прочитан — это не тишина, а сбой сбора: им занята
      цепочка сбоев (`app/site_move.py`), сторож молчит.
  М2. Тишина считается сборами подряд (`подряд`): канал, замолчавший в
      прошлом сборе и молчащий в этом, — подряд + 1; «было» — число ДО
      тишины. Канал дал хоть одну игру — запись снимается.
  М3. Уведомление — ОДНО, когда `подряд` дошло до `SILENT_RUNS`: строка в
      «Прогоны» по сайту со списком каналов. Дальше молчим: повторять одно и
      то же каждый сбор незачем.
  М4. У сайта замолчали ВСЕ каналы, что давали игры, — в словах так и
      сказано: «игр с сайта нет совсем».
  М5. Сравниваются только полные сборы: дозабор и скан одной даты счёт не
      трогают (решает `parse_live`).

  М6. (книга 128) Тот же сторож сообщает и про «сайт просел на дату»
      (`app/etalon_guard.site_drops`, ключ games.json «просадки»: сайт дал
      на день вдвое меньше игр, чем в прошлом сборе). Раньше это только
      копилось. Строка — одна, когда просадка держится `DROP_RUNS` сбора
      подряд; по одному сбору не судим — сайты часто дозаполняют день позже.

  М7. (книга 215) «Было» у замолчавшего канала — только игры прошлого
      сбора, которые к этому сбору ЕЩЁ ВПЕРЕДИ (`ahead_counts`): время игры
      позже метки «собрано» этого сбора. Игры канала просто сыграны, а новых
      сайт пока не объявил (канал вещает по выходным — port.hu «M4 Sport+»
      13.12.2026: три матча субботы прошли, сетка на будни пуста) — это не
      тишина: записи нет, уведомления нет. Игры были впереди и пропали —
      тишина, как раньше (М1). Времени у игры нет — считаем, что она
      впереди: не знаем — тревогу не глушим. Метка сбора не передана или в
      прошлом сборе нет списка игр — счёт берётся по-старому, из `COUNTS_KEY`.

  М8. (книга 216) «Ещё впереди» — только в пределах окна ЭТОГО сбора. Сбор
      бывает короткий (дневной — на 2 дня) после длинного (на 6 дней): игры
      канала на третий–шестой день он увидеть не может, и это не тишина.
      Граница — `window_until`: полдень последнего дня окна по UTC (полсуток
      запаса на сайты, чей день кончается раньше нашего). Окно не передано
      (0) — границы нет, как в М7.
  М9. (книга 216) Уведомление привязано к сбору, который тишину СУДИЛ
      (`JUDGED_KEY`), а не к файлу, который её привёз. Неполный сбор
      (точечный обход сайта, скан даты) переносит записи как есть (М5) — и
      вместе с ними метку судившего сбора; сервер по ней видит, что об этом
      уже сказано, и второй строки не пишет (14.12.2026: точечный обход
      sportklub.hr повторил вчерашнюю строку про port.hu «M4 Sport+»).

Сторож ничего не чинит и ничего не снимает с витрины — только сообщает.
Пороги — в константах ниже; менять их — слово владельца.
"""
from __future__ import annotations

#: ключ games.json: {сайт: {канал: игр}} — счёт этого сбора
COUNTS_KEY = "каналы"
#: ключ games.json: записи о молчащих каналах (`check`)
SILENT_KEY = "молчат"
#: М1: канал считается «дававшим игры», если в прошлом сборе их было не меньше
SILENT_BASE = 3
#: М3: уведомление — на таком сборе тишины подряд (три сбора ≈ сутки)
SILENT_RUNS = 3
#: М6: ключ games.json с записями `etalon_guard.site_drops` и на каком сборе
#: просадки подряд сообщаем
DROPS_KEY = "просадки"
DROP_RUNS = 2
#: М9: ключ games.json — метка «собрано» полного сбора, который судил тишину
JUDGED_KEY = "молчат_судил"
#: М8: запас до конца окна сбора, часов (день сайта кончается раньше UTC)
WINDOW_MARGIN_HOURS = 12


def bare(domain: str) -> str:
    """Сайт без `www.` — как в «разобрано» у `parse_live`."""
    domain = (domain or "").strip().lower()
    return domain[4:] if domain.startswith("www.") else domain


def channel_counts(games: list) -> dict[str, dict[str, int]]:
    """{сайт: {канал: сколько игр}} по играм сбора. Игра засчитывается каналу
    один раз, сколько бы его строк в ней ни было (эфир и студия)."""
    out: dict[str, dict[str, int]] = {}
    for game in games or []:
        seen = set()
        for entry in game.get("entries") or []:
            key = (bare(entry.get("source") or ""), (entry.get("channel") or "").strip())
            if not key[0] or not key[1] or key in seen:
                continue
            seen.add(key)
            site = out.setdefault(key[0], {})
            site[key[1]] = site.get(key[1], 0) + 1
    return out


def _stamp(value) -> str:
    """Время одной записью `ГГГГ-ММ-ДД ЧЧ:ММ` — чтобы сравнивать строками."""
    return str(value or "").replace("T", " ")[:16]


def window_until(now_utc: str, window_days: int) -> str:
    """М8: до какого времени (UTC) сбор с окном `window_days` суток, собранный
    в `now_utc`, видит игры: последний день окна, минус запас
    `WINDOW_MARGIN_HOURS`. Окна нет (0) или метка не читается — пусто
    (границы нет)."""
    from datetime import datetime, timedelta
    try:
        day = datetime.strptime(_stamp(now_utc)[:10], "%Y-%m-%d")
        days = int(window_days or 0)
    except ValueError:
        return ""
    if days <= 0:
        return ""
    return (day + timedelta(days=days, hours=-WINDOW_MARGIN_HOURS)).strftime("%Y-%m-%d %H:%M")


def ahead_counts(games: list, now_utc: str, window_days: int = 0) -> dict[str, dict[str, int]]:
    """М7: счёт игр по каналам, как `channel_counts`, но только по играм,
    которые в момент `now_utc` (метка «собрано», UTC) ещё впереди. Игра без
    времени считается впереди. М8: задано окно сбора `window_days` — игра
    позже границы окна (`window_until`) в счёт не идёт."""
    now = _stamp(now_utc)
    until = window_until(now_utc, window_days)

    def впереди(game: dict) -> bool:
        start = _stamp(game.get("start_utc"))
        if not start:
            return True
        return start > now and (not until or start <= until)

    return channel_counts([g for g in games or [] if впереди(g)])


def check(counts: dict, previous: dict | None, parsed: dict | None,
          now_utc: str = "", window_days: int = 0) -> list[dict]:
    """М1–М2, М7–М8: записи о молчащих каналах этого сбора (`window_days` —
    окно этого сбора в сутках, М8).
    `counts` — `channel_counts` этого сбора; `previous` — прошлый games.json
    (его `COUNTS_KEY`, `SILENT_KEY` и список игр `games`); `parsed` —
    «разобрано» этого сбора ({сайт: строк}); `now_utc` — метка «собрано»
    этого сбора. Запись: {сайт, канал, было, подряд}."""
    previous = previous or {}
    parsed = {bare(k): v for k, v in (parsed or {}).items()}
    if now_utc and isinstance(previous.get("games"), list):
        before = ahead_counts(previous["games"], now_utc, window_days)   # М7, М8
    else:
        before = previous.get(COUNTS_KEY) or {}
    silent_before = {(r.get("сайт"), r.get("канал")): r
                     for r in previous.get(SILENT_KEY) or [] if isinstance(r, dict)}
    out = []
    candidates = {(site, channel): n for site, chans in before.items()
                  if isinstance(chans, dict) for channel, n in chans.items()}
    for key in set(candidates) | set(silent_before):
        site, channel = key
        if (counts.get(site) or {}).get(channel):
            continue                                   # М2: канал дал игру
        if not parsed.get(site):
            # М1: сайт не прочитан — не тишина; прежнюю запись держим как есть
            if key in silent_before:
                out.append(dict(silent_before[key]))
            continue
        if key in silent_before:                       # М2: молчит дальше
            old = silent_before[key]
            out.append({"сайт": site, "канал": channel, "было": int(old.get("было") or 0),
                        "подряд": int(old.get("подряд") or 0) + 1})
        elif int(candidates.get(key) or 0) >= SILENT_BASE:   # М1: замолчал
            out.append({"сайт": site, "канал": channel, "было": int(candidates[key]),
                        "подряд": 1})
    out.sort(key=lambda r: (r["сайт"], r["канал"]))
    return out


def words(silent: list, counts: dict) -> list[str]:
    """М3–М4: строки уведомления — по одной на сайт, только для каналов, у
    которых `подряд` РОВНО `SILENT_RUNS` (уведомление одно на тишину)."""
    by_site: dict[str, list] = {}
    for r in silent or []:
        if isinstance(r, dict) and int(r.get("подряд") or 0) == SILENT_RUNS:
            by_site.setdefault(r["сайт"], []).append(r)
    out = []
    for site in sorted(by_site):
        rows = by_site[site]
        names = ", ".join(f"{r['канал']} (было игр: {r['было']})" for r in rows)
        alive = sum(1 for n in (counts.get(site) or {}).values() if n)
        if alive:
            tail = f"с остальных каналов сайта игры идут ({alive})"
        else:
            tail = "игр с сайта нет совсем"                       # М4
        out.append(f"{site}: каналы замолчали — {names}. Страницы открываются, а игр нет "
                   f"{SILENT_RUNS} сбора подряд; {tail}. Возможно, сайт сменил запись "
                   f"расписания — нужна проверка разборщика")
    return out


def drop_words(drops: list) -> list[str]:
    """М6: строки про «сайт просел на дату» — по одной на сайт, только для
    записей, у которых `подряд` РОВНО `DROP_RUNS`."""
    by_site: dict[str, list] = {}
    for r in drops or []:
        if isinstance(r, dict) and int(r.get("подряд") or 0) == DROP_RUNS and r.get("сайт"):
            by_site.setdefault(r["сайт"], []).append(r)
    out = []
    for site in sorted(by_site):
        days = "; ".join(f"на {r.get('дата')} было игр {r.get('было')}, стало {r.get('стало')}"
                         for r in sorted(by_site[site], key=lambda r: str(r.get("дата"))))
        out.append(f"{site}: сайт дал заметно меньше игр, чем раньше, — {days}; так уже "
                   f"{DROP_RUNS} сбора подряд. Возможно, сайт сменил запись расписания или "
                   f"убрал трансляции — стоит посмотреть")
    return out


#: настройка базы: метка сбора («собрано»), о котором уже сообщили, — чтобы
#: повторная заливка того же файла не писала вторую строку
NOTED_KEY = "silence_noted"
WHO = "сторож каналов"


def after_import(conn, data: dict) -> list[str]:
    """М3 на сервере (зовёт `games_import.py` после заливки полного сбора):
    строки `words` — в «Прогоны», по одной на сайт. Тот же файл второй раз
    (перезаливка) — молчим. Возвращает написанные строки."""
    from . import db, watch
    lines = words(data.get(SILENT_KEY) or [], data.get(COUNTS_KEY) or {})
    lines += drop_words(data.get(DROPS_KEY) or [])                     # М6
    # М9: метка сбора, который тишину судил; файл старого кода — «собрано»
    stamp = str(data.get(JUDGED_KEY) or data.get("собрано") or "")
    if not lines or not stamp or db.get_setting(conn, NOTED_KEY) == stamp:
        return []
    for line in lines:
        watch.note(conn, line, who=WHO)
    db.set_setting(conn, NOTED_KEY, stamp)
    return lines
