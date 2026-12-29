# -*- coding: utf-8 -*-
"""Влить игры обхода в базу сайта.

Обход (GitHub Actions) кладёт `results/games.json` в репозиторий; после
`git pull` этот скрипт переносит игры в базу и убирает те, чьё время вышло.
К сайтам не обращается — только файл и база, запускать можно сколько угодно.

Запуск:
    python scripts/games_import.py               # results/games.json
    python scripts/games_import.py --file recon/raw_live/games.json
    python scripts/games_import.py --purge-only  # только срок жизни

Файл дозабора (схема сбоев, шаг 5: в games.json «режим»: «дозабор»,
`app/redo.py` Д7) вливается «только добавить» и только докачанное
(записи с пометкой «дозабор» — с перекачанных и открывшихся страниц,
`redo.only_redone`): добавляются НОВЫЕ игры и НОВЫЕ отметки; существующие
игры и отметки не трогаются (погашенная не оживает), НИЧЕГО не гасится и
не снимается, о сайтах — только по перекачанным строкам, метка
последнего сбора (`last_crawl`) не двигается, «кто» — «дозабор». Режим
берётся из самого файла: строка `streams-update.sh` для results/partial/
одна на переразбор и дозабор.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import (canon, db, dictionary, health, miss, names,  # noqa: E402
                 redo, silence, site_move, sport_question, store, unconfirmed,
                 watch)
from app import etalon_live                                   # noqa: E402
from app import fallback_read                                 # noqa: E402
from app import moved                                         # noqa: E402
from app import plan_push                                     # noqa: E402

DEFAULT = ROOT / "results" / "games.json"


def crawl_facts(report_path: Path) -> miss.Покрытие | None:
    """Из отчёта обхода: что сбор реально скачал — какие сайты ответили,
    какие сетки и страницы каналов на какие дни дали расписание. По этому
    заливка решает, вправе ли сбор гасить каналы (`app/miss.py`, правила
    4–5). Отчёта нет — `None`, и заливка не гасит ничего."""
    import json as _json
    try:
        report = _json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    rows = report.get("строки") or []
    return miss.покрытие_из_отчёта(rows) if rows else None


def _json_stamp(path) -> str:
    """Метка прогона из games.json («собрано») — по ней отличаем свежий
    файл от повторной заливки того же."""
    import json as _json
    try:
        return str(_json.loads(path.read_text(encoding="utf-8"))
                   .get("собрано") or "")
    except (OSError, ValueError):
        return ""


def queue_unsolved(conn, unsolved: list[dict],
                   reference: list[dict]) -> tuple[int, int]:
    """Нерешённые строки обхода (`на_разбор`) → вопросы «вид спорта».

    Владельцу остаётся только то, на что программа не ответила сама
    (`app/sport_question.py`): у заливки улик больше, чем у обхода — словари
    базы и эталон целиком. Ответ пишется тем же путём, что кнопки «Футбол»
    и «Не матч», с пометкой «ответила программа». Отложенные владельцем
    («Не знаю») не трогаем. Возвращает (новых вопросов, ответила программа)."""
    queued, touched = 0, set()
    for row in unsolved:
        # без времени: одна пара спрашивается один раз, а не на каждый
        # повтор в сетке (время и сырой заголовок — в подсказке)
        label = " | ".join(x for x in (
            f"{row.get('home', '')} - {row.get('away', '')}",
            row.get("league") or "",
            f"{row.get('канал', '')} ({row.get('домен', '')})") if x)
        # третьим куском — адрес страницы сайта (канал и дата), чтобы
        # владелец открывал её из вопроса одним кликом (просьба 08.10)
        hint = " | ".join(x for x in (
            (row.get("start_kyiv") or "").replace("T", " "),
            row.get("raw_title") or "",
            row.get("url") or "") if x)
        if dictionary.enqueue(conn, "sport", label, suggestion=hint):
            queued += 1
        touched.add(dictionary.norm_pair(label))
    if not touched:
        return queued, 0
    judge = sport_question.Judge(conn, reference)
    items = [(r, sport_question.Question.parse(r["raw_value"], r["suggestion"]))
             for r in conn.execute(
                 "SELECT id, raw_value, suggestion FROM moderation "
                 "WHERE kind = 'sport' AND status = 'open' ORDER BY id")
             if dictionary.norm_pair(r["raw_value"]) in touched]
    answered = sum(1 for _, a in sport_question.settle(conn, judge, items,
                                                       apply=True)
                   if a.letter)
    return queued, answered


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=str(DEFAULT))
    ap.add_argument("--reimport", action="store_true",
                    help="перелить УЖЕ влитый файл ещё раз — после починки "
                         "разбора или склейки, не дожидаясь нового обхода. "
                         "Каналы при этом не гасятся (файл старый), но "
                         "записи, снятые руками после той заливки, могут "
                         "вернуться — запускать осознанно")
    ap.add_argument("--purge-only", action="store_true",
                    help="не вливать, только убрать отжившие игры")
    ap.add_argument("--who", default="",
                    help="чей сбор — подпись на витрине («сервер mojtv.hr»)")
    args = ap.parse_args()

    conn = db.connect(db.BUSY_TIMEOUT_SCRIPT)
    try:
        db.init_db(conn)
        gone = store.purge_expired(conn)
        print(f"отжило и убрано: {gone}")
        # время игр к общему виду — на каждом заборе, даже когда файл не
        # менялся и заливка дальше пропускается (#5904 стояла в конце дня)
        fixed = store.normalize_times(conn)
        if fixed:
            print(f"время игр приведено к общему виду: {fixed} "
                  "(кто-то записал его в обход store.db_time — найти и поправить)")
        if args.purge_only:
            return 0

        path = Path(args.file)
        if not path.exists():
            print(f"нет {path} — сначала обход или git pull")
            return 1
        # подтверждённые владельцем имена — сильнее словаря слов
        names.set_overrides(dictionary.team_overrides(conn))
        games = store.load_games_json(path)

        # канон имён по эталону flashscore (задание владельца 02.09):
        # уверенные совпадения — в библиотеку, сомнительные — в очередь.
        # Свежие алиасы тут же применяются к этой же заливке.
        import json as _json
        data = _json.loads(path.read_text(encoding="utf-8"))
        # дозабор (схема сбоев, шаг 5; app/redo.py, Д7): пометка в самом
        # файле → «только добавить», ничего не гасить; «кто» — «дозабор»
        add_only = redo.is_add_only(data)
        who = redo.WHO if add_only else args.who
        if add_only:
            # только записи с перекачанных и открывшихся страниц (пометка
            # разбора): старое и дописанное в файл после разбора — мимо
            всего = len(games)
            data = redo.only_redone(data)
            games = data["games"]
            print(f"файл дозабора («режим»: «дозабор») — только добавляю докачанное: "
                  f"игр с докачанных страниц {len(games)} из {всего}; ничего не гашу и "
                  f"не снимаю, существующие игры и отметки не трогаю, сбои сайтов и "
                  f"метку сбора не двигаю")
        reference = data.get("эталон", [])
        aligned = {"sure": [], "ask": [], "missed": []}
        if reference:
            # A2 (6е): местные написания эталона → английские по fs_id;
            # свежие алиасы тут же видит сверка ниже
            learned_teams, learned_leagues = canon.learn_by_id(conn, reference)
            if learned_teams or learned_leagues:
                names.set_overrides(dictionary.team_overrides(conn))
            print(f"по fs_id локалей выучено: команд {learned_teams}, "
                  f"лиг {learned_leagues}")
            aligned = canon.align(games, reference,
                                  dictionary.league_overrides(conn),
                                  dictionary.league_label_countries(conn))
            fixed, queued = canon.apply(conn, aligned)
            names.set_overrides(dictionary.team_overrides(conn))
            retimed = canon.retime(aligned)
            # метка матча — игре файла: заливка ищет игру базы сначала по ней
            # (`store._fs_event`), и имена на другом языке не плодят дубль
            # и время матча по эталону: игра, найденная по метке, встаёт на
            # него (а не замирает на прежнем времени базы — независимая
            # проверка 12.10)
            for game, ref, _ in aligned["sure"]:
                if ref.get("fs_id"):
                    game["fs_id"] = ref["fs_id"]
                    # книга 186 (`app/etalon_live.py`, Ж5): идущий матч,
                    # начало которого эталон не знает (в записи — время
                    # разбора), время не диктует — остаётся прежнее время базы
                    game["fs_start"] = (ref.get("start_kyiv") or "") \
                        if etalon_live.knows_start(ref) else ""
                # подпись лиги у сайта — ошибка сайта (книга 095): в базу
                # едет лига эталона, а не «Чемпионат Дании» у St. Gallen
                game["league"] = canon.reference_league(game, ref)
            print(f"канон по flashscore: имён закреплено {fixed}, "
                  f"в очередь на подтверждение {queued}, "
                  f"время подтянуто к эталону у {retimed}, "
                  f"не найдено в эталоне {len(aligned['missed'])}")

        # тот же файл, что и в прошлый раз, — заливку пропускаем целиком:
        # повторная заливка воскрешала снятые руками записи (#1207, 05.09).
        # Метка своя на каждый путь: полный прогон и скан даты — разные файлы
        stamp = _json_stamp(path)
        stamp_key = f"last_import_stamp:{path.parent.name}"
        if stamp and stamp == db.get_setting(conn, stamp_key):
            if not args.reimport:
                print(f"файл не менялся с прошлой заливки ({stamp}) — пропуск")
                return 0
            print(f"переналивка того же файла ({stamp}) — без гашения каналов")
        coverage = crawl_facts(path.parent / "report.json")
        if coverage is None:
            print("отчёта обхода нет — каналы этим файлом не гасятся")
        else:
            print(f"ответили сайтов: {len(coverage.ответили)}; гасить каналы "
                  "вправе только по правилам app/miss.py")
        stats = store.save_games(conn, games, punish=not args.reimport,
                                 coverage=coverage,
                                 collected=store.kyiv_from_utc(stamp),
                                 # строки, удержанные разбором, — не сироты
                                 withheld=store.withheld_rows(data),
                                 # книга 241: строка-запись игру без метки
                                 # эталона не бережёт
                                 replays=store.replay_rows(data),
                                 add_only=add_only,
                                 # мультикаст сайт назвал сам — отметки отзываются
                                 multicast=store.multicast_rows(data),
                                 # книга 213: строки-передачи — отметки той же
                                 # строки отзываются
                                 not_match=store.not_match_rows(data),
                                 # книга 217: на канале в минуту игры — другой
                                 # вид спорта: отметка отзывается
                                 other_sport=store.other_sport_slots(data),
                                 # строки старой сетки у перенесённых игр (#7999)
                                 moved_rows=store.moved_repeat_rows(data))
        # другой вид спорта — отдельной таблицей для вкладки «Other Sport»
        # (владелец 03.10); старые файлы ключа не имеют — тогда 0
        # (дозабор — только строки с докачанных страниц, `data` уже отобран)
        other = store.save_other_sport(
            conn, (data if add_only else _json.loads(path.read_text(encoding="utf-8")))
            .get("другие_виды") or [])
        if other:
            print(f"другой вид спорта — во вкладку «Other Sport»: {other}")
        # в список недавних заливок папки: по нему сторож узнаёт заливку
        # ИМЕННО своего прогона, даже если за ней уже влили следующий. ДО
        # записи stamp_key: прежняя метка (заливка до выкладки) ложится в
        # список первой
        watch.remember_import(conn, path.parent.name, stamp)
        db.set_setting(conn, stamp_key, stamp)
        # отчёт для карточки на дашборде: владелец видит, что скан доехал.
        # Время — СЕРВЕРНЫМИ часами (метка «собрано» на GitHub идёт в UTC
        # и сравнение с заказом врало на 3 часа), плюс дата скана
        if path.parent.name == "day":
            from datetime import datetime as _dt
            days = sorted({(g.get("start_kyiv") or "")[:10]
                           for g in games if g.get("start_kyiv")})
            db.set_setting(conn, "day_scan_result",
                           f"{days[0] if days else ''}|"
                           f"{_dt.now().strftime('%Y-%m-%d %H:%M')}|"
                           f"{len(games)}")
        if path.parent.name == "site":
            # кнопка «Обойти сайт» (20.09): строка «✅ ВЫПОЛНЕН» под шапкой
            # админки. Домен — из отчёта; сайт не открылся — ответивших
            # нет, берём первую строку отчёта
            дом = min(coverage.ответили) if coverage and coverage.ответили else ""
            if not дом:
                try:
                    строки = _json.loads((path.parent / "report.json")
                                         .read_text(encoding="utf-8")) \
                        .get("строки") or []
                    дом = строки[0].get("domain", "") if строки else ""
                except (OSError, ValueError):
                    дом = ""
            from datetime import datetime as _dt
            db.set_setting(conn, "site_crawl_result",
                           f"{дом}|{_dt.now().strftime('%Y-%m-%d %H:%M')}|"
                           f"{stats.channels}")
        # дозабор существующих событий не трогает — метку fs: им поставит
        # canon_backfill.py (streams-update.sh, сразу после заливки)
        if aligned["sure"] and not add_only:
            canon.stamp(conn, aligned)

        # Нерешённые строки обхода — человеку в очередь «Вид спорта»
        # (правило владельца 04.09: непонятное не убивать, а на разбор)
        import json as _json
        unsolved = (data if add_only else _json.loads(path.read_text(encoding="utf-8"))) \
            .get("на_разбор", [])
        queued_review, answered = queue_unsolved(conn, unsolved, reference)
        if unsolved:
            print(f"нерешённых строк: {len(unsolved)}, "
                  f"в модерацию добавлено: {queued_review}, "
                  f"программа ответила сама: {answered}")
        # книга 113: красные строки витрины владельца (прямой эфир, вид
        # спорта которого эталон не подтвердил). Дозабор список не трогает
        if not add_only:
            # книга 123: каналы, замолчавшие три сбора подряд, — строкой в
            # «Прогоны» (один раз на тишину)
            for строка_сторожа in silence.after_import(
                    conn, _json.loads(path.read_text(encoding="utf-8"))):
                print(f"сторож каналов: {строка_сторожа}")
            # книга 125: страницы, которые свой разборщик не прочитал, — одна
            # строка на сайт в сутки
            from datetime import datetime as _сейчас
            for строка_чтения in fallback_read.after_import(
                    conn, _json.loads(path.read_text(encoding="utf-8")),
                    _сейчас.now(site_move.KYIV).strftime("%Y-%m-%d")):
                print(f"запасное чтение: {строка_чтения}")
            # книга 126: сайт перенёс расписание — одна строка на сайт в сутки
            try:
                отчёт_сбора = _json.loads(
                    (path.parent / "report.json").read_text(encoding="utf-8"))
            except (OSError, ValueError):
                отчёт_сбора = {}
            for строка_переезда in moved.after_import(
                    conn, отчёт_сбора if isinstance(отчёт_сбора, dict) else {},
                    _сейчас.now(site_move.KYIV).strftime("%Y-%m-%d")):
                print(f"сайт переехал: {строка_переезда}")
            красных = unconfirmed.after_import(
                conn, _json.loads(path.read_text(encoding="utf-8")))
            if красных:
                print(f"красных строк на витрине владельца: {красных}")
        from datetime import datetime
        db.set_setting(conn, "last_import", datetime.now().strftime("%Y-%m-%d %H:%M"))
        # заливка дошла до конца — прежняя жалоба на дашборде снимается (A5)
        health.mark("import", True)
        # метка самого обхода («собрано», часы GitHub — UTC): по ней панель
        # «Здоровье» показывает, когда сбор реально прошёл, и понимает,
        # доехал ли заказанный кнопкой обход (просьба владельца 09.09)
        # назад метку не двигаем: серверный сбор одного сайта (mojtv.hr в
        # 06:40) и повторная заливка старого файла иначе затирают метку
        # последнего полного обхода, и страница «Сбор расписания» краснеет
        # «итог так и не доехал», хотя обход прошёл (07.10).
        # Дозабор метку не двигает: это не новый сбор, а докачка упавших
        # адресов прежнего — «расписание могло устареть» считается от него
        if stamp and stamp > (db.get_setting(conn, "last_crawl") or "") \
                and not add_only:
            db.set_setting(conn, "last_crawl", stamp)
        store.log_run(conn, path.parent / "report.json", stats,
                      crawled=stamp, who=who, add_only=add_only)
        # схема сбоев, шаг 11 (`app/site_move.py`, П1 и П4): счёт сборов
        # GitHub, где сайт не дался, и итог недельной пробы вернуть сайт на
        # GitHub. Ошибка здесь заливку не роняет — игры уже в базе
        try:
            for line in site_move.after_import(conn, path.parent / "report.json",
                                               who=who):
                print(f"перевод сайтов: {line}")
        except Exception as beda:             # noqa: BLE001 — см. выше
            print(f"перевод сайтов: ошибка {type(beda).__name__}: {beda} — "
                  "счёт срывов сайтов в эту заливку не обновлён")
        # книга 136: лишние слова, срезанные у пар и подтверждённые эталоном,
        # — в книгу знаний; оттуда их возит на GitHub выгрузка словаря, и
        # следующий разбор режет известное сам. Ошибка заливку не роняет
        try:
            новых = dictionary.note_trims(conn, _json.loads(
                path.read_text(encoding="utf-8")).get("обрезка"))
            if новых:
                print(f"книга знаний: новых записей о лишних словах у пар — {новых}")
            # книга 139: сколько записей уже правило, сколько ждут вторую команду
            правил, ждут = dictionary.trims_state(conn)
            print(f"книга знаний: лишние слова — правилом стали {правил}, "
                  f"ждут вторую команду {ждут}")
        except Exception as beda:             # noqa: BLE001 — см. выше
            print(f"книга знаний: ошибка {type(beda).__name__}: {beda} — "
                  "срезы этого сбора в книгу не записаны")
        # книга 142: города теннисных турниров из эталона сбора — в словарь
        # насовсем; на GitHub их возит выгрузка словаря. Ошибка заливку не роняет
        try:
            from app import broadcast
            новых, всего = dictionary.remember_cities(conn, broadcast.cities_of(
                _json.loads(path.read_text(encoding="utf-8")).get("эталон")))
            if новых:
                print(f"города теннисных турниров: новых {новых}, всего в словаре {всего}")
        except Exception as beda:             # noqa: BLE001 — см. выше
            print(f"города теннисных турниров: ошибка {type(beda).__name__}: {beda}")
        # книга 135 (К5): сайт стоит в плане обхода, а в базе выключен —
        # сторож убирает его из плана и пишет владельцу. Ошибка заливку не
        # роняет — игры уже в базе
        try:
            for line in plan_push.heal_plan(conn):
                print(f"план обхода: {line}")
        except Exception as beda:             # noqa: BLE001 — см. выше
            print(f"план обхода: ошибка {type(beda).__name__}: {beda} — "
                  "сверка плана с выключенными сайтами не прошла")
        if stats.times_fixed:
            print(f"время игр с «T» в базе приведено к общему виду: {stats.times_fixed} "
                  "(кто-то записал его в обход store.db_time — найти и поправить)")
        print(f"в файле игр: {len(games)}; новых: {stats.new}, "
              f"обновлено: {stats.updated}, отметок каналов: {stats.channels}, "
              f"повторов не пущено: {stats.repeats}, "
              f"прилипло к flashscore вопреки времени сайта: {stats.time_off}, "
              f"каналов погашено (сайт их больше не показывает): {stats.gone}"
              + (f", заголовков турниров сайты больше не показывают "
                 f"(отметок погашено): {stats.titles_gone}"
                 if stats.titles_gone else "")
              + (f", двойников строки турнира влито в неё: {stats.titles_folded}"
                 if stats.titles_folded else "")
              + (f", прежних строк турнира влито во встречу: {stats.ties_folded}"
                 if stats.ties_folded else "")
              + (f", игр-сирот (сайт перенёс на другой день) — отметок "
                 f"погашено: {stats.orphans_gone}"
                 if stats.orphans_gone else "")
              + (f", строк со старой датой у перенесённых эталоном игр "
                 f"(«время?»): {stats.moved}, теней влито: {stats.ghosts}"
                 if stats.moved else "")
              + (f", мультикаст (канал сайта показывает несколько игр разом) — "
                 f"отметок погашено: {stats.multicast_gone}"
                 if stats.multicast_gone else "")
              + (f", строк-передач (разбор отсеял как «не матч», книга 213) — "
                 f"прежних отметок погашено: {stats.not_match_gone}"
                 if stats.not_match_gone else "")
              + (f", на канале в минуту игры сайт показывает другой вид спорта "
                 f"(книга 217) — отметок погашено: {stats.other_sport_gone}"
                 f" [{'; '.join(stats.other_sport_rows)}]"
                 if stats.other_sport_gone else "")
              + (f", каналов со старой сеткой у перенесённых игр оставлено "
                 f"(«время?»): {stats.moved_kept}"
                 if stats.moved_kept else ""))
        if stats.not_own_note:
            print(f"   {stats.not_own_note}")
        if stats.same_show:
            # книга 169: `store._same_show`
            print(f"   тот же показ, что у своего сайта канала (тот же канал, та же "
                  f"минута), — второй игрой не заведено: {stats.same_show}"
                  + (f", прежних двойников убрано: {stats.same_show_folded}"
                     if stats.same_show_folded else ""))
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
        print(f"игр в базе теперь: {total}")
        return 0
    finally:
        conn.close()


def guarded() -> int:
    """Падение заливки — не только строчка в логе, но и жалоба на дашборде.

    До аудита (A5) упавший `games_import` виден был лишь в
    `/var/log/streams-update.log`: сайт как ни в чём не бывало показывал
    вчерашние игры. Теперь причина ложится в `last_import_error`, а карточка
    «Здоровье сбора» краснеет.
    """
    try:
        return main()
    except Exception as beda:                  # noqa: BLE001 — см. докстринг
        try:
            health.mark("import", False, f"{type(beda).__name__}: {beda}")
        except Exception:                      # noqa: BLE001
            pass                               # база недоступна — только лог
        raise


if __name__ == "__main__":
    raise SystemExit(guarded())
