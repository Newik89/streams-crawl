# -*- coding: utf-8 -*-
"""Админка Streams Schedule.

Вход по паролю, дальше — управление источниками. Аутентификация своя, на
stdlib (сессия Flask + CSRF + ограничение попыток входа) — тот же подход,
что в соседнем проекте Sports Stream Schedule, без Flask-Login.

Пароль берётся из переменной окружения `STREAMS_ADMIN_PASSWORD` — своя,
отдельная от соседнего проекта Sports Stream Schedule (у него `ADMIN_PASSWORD`,
и путать их нельзя: разные проекты — разные пароли). Для локальной обкатки
`run_local.py` выставляет `STREAMS_LOCAL=1`, и тогда — и только тогда —
разрешён пароль по умолчанию `admin`.

Запуск: python run_local.py
"""

from __future__ import annotations

import json
import os
import re
import secrets
import sqlite3
import time
from datetime import datetime, timedelta, timezone
from collections import defaultdict
from zoneinfo import ZoneInfo

from flask import (Flask, abort, flash, jsonify, redirect, render_template, request,
                   session, url_for)

from . import (crawl_hook, db, dictionary, emergency, health, names_page,
               sources, store, trigger, unconfirmed, visits, watch)

LOCAL_MODE = os.environ.get("STREAMS_LOCAL") == "1"
#: отказ другу, когда в очереди GitHub уже ждёт заказанный сбор
#: (`watch.queue_refusal`): витрина — по-английски
QUEUE_BUSY_EN = ("Another collection is already waiting in the GitHub queue — "
                 "please try again in a few minutes, after it starts.")
_ENV_PASSWORD = os.environ.get("STREAMS_ADMIN_PASSWORD")
ADMIN_PASSWORD = _ENV_PASSWORD or ("admin" if LOCAL_MODE else None)
#: пароль друзей владельца (05.10): вход без админки, только кнопки сбора на
#: витрине. Не задан — входа для друзей нет, кнопки видит один владелец
FRIEND_PASSWORD = os.environ.get("STREAMS_FRIEND_PASSWORD") or None

LOGIN_WINDOW = 300         # окно в секундах
LOGIN_MAX_ATTEMPTS = 5
#: Срок входа (владелец 13.11.2026, аудит: «сделай 24 часа»). Правила:
#:   1. вход (владельца и друга) живёт 24 часа с минуты ввода пароля;
#:   2. срок не продлевается заходами на сайт — через 24 часа пароль снова;
#:   3. вход без отметки времени (сделан до этой правки) считается истёкшим;
#:   4. истёкший вход стирается на любом адресе, и на витрине тоже.
SESSION_HOURS = 24
SESSION_SECONDS = SESSION_HOURS * 3600


def session_expired(entered_at, now: float) -> bool:
    """Правила 1–3: отметки нет, она не число, из будущего или старше срока."""
    try:
        age = now - float(entered_at)
    except (TypeError, ValueError):
        return True
    return age < 0 or age > SESSION_SECONDS
_LOGIN_ATTEMPTS: dict[str, list[float]] = defaultdict(list)

#: Отдавать ли расписание наружу по API (ТЗ разд. 13).
#: Решение владельца 01.09.2026: **пока закрыто для чужих сайтов**. Ключи в
#: базе не трогаем и не отзываем — просто рубильник выключен, и по нему все
#: адреса `/api/v1/…` отвечают `403`. Открыть: переменная окружения
#: `STREAMS_API=on` (и слово владельца).
API_OPEN = os.environ.get("STREAMS_API", "").strip().lower() in {
    "1", "on", "open", "yes", "true"}

KYIV = ZoneInfo("Europe/Kyiv")

#: Публичная вкладка «Other Sport»: английское имя и значок группы словаря
#: (`markers.json` → sport → «другие»). Группе, которой тут ещё нет, страница
#: покажет её собственное имя и общий значок — новая группа не теряется.
OTHER_SPORT_EN: dict[str, tuple[str, str]] = {
    "хоккей": ("Ice hockey", "🏒"),
    "волейбол": ("Volleyball", "🏐"),
    "гандбол": ("Handball", "🤾"),
    "плавание": ("Swimming", "🏊"),
    "велоспорт": ("Cycling", "🚴"),
    "лёгкая атлетика": ("Athletics", "🏃"),
    "единоборства": ("Combat sports", "🥊"),
    "бадминтон и ракетки": ("Badminton & racket sports", "🏸"),
    "ракетки": ("Racket sports", "🏓"),
    "гимнастика": ("Gymnastics", "🤸"),
    "конный спорт": ("Equestrian", "🏇"),
    "гребля": ("Rowing & canoe", "🚣"),
    "парус": ("Sailing", "⛵"),
    "зимние": ("Winter sports", "⛷"),
    "автоспорт": ("Motorsport", "🏎"),
    "киберспорт": ("Esports", "🎮"),
    "шахматы и настольные": ("Chess & table games", "♟"),
    "крикет и бейсбол": ("Cricket & baseball", "🏏"),
    "американский футбол": ("American football", "🏈"),
    "флорбол и прочее с клюшкой": ("Floorball & stick sports", "🏑"),
    "стрельба и тяжёлая атлетика": ("Shooting & weightlifting", "🏋"),
    "триатлон и прочее": ("Triathlon & multisport", "🏅"),
    "футзал и пляжный": ("Futsal & beach soccer", "🥅"),
    "гольф": ("Golf", "⛳"),
    "сёрфинг и вода": ("Surfing & water sports", "🏄"),
    "регби": ("Rugby", "🏉"),
    "австралийский футбол": ("Australian football", "🏉"),
    "дартс и снукер": ("Darts & snooker", "🎯"),
    "передачи и повторы": ("Shows & replays", "📺"),
    "другие категории сайтов": ("Other categories", "🏅"),
    "другое": ("Other", "🏅"),
}


def other_sport_label(group: str) -> tuple[str, str]:
    """(имя для гостя, значок) группы другого вида спорта."""
    return OTHER_SPORT_EN.get(group, (group, "🏅"))
PUBLIC_RUN_COOLDOWN = 3600   # публичная кнопка «2 days»: не чаще раза в час
#: друг — скан одной даты (владелец 05.10: «на дату конкретную… раз в 2
#: часа»): своя пауза, отдельная от часовой у 2/5 дней; даты — окно витрины
FRIEND_DATE_COOLDOWN = 2 * 3600
FRIEND_DATE_AHEAD = 6
SITE_DAYS = 6                # окно кнопки «Обойти сайт»: как у утреннего,
                             # чтобы сайт пересобрался целиком, а не на 2 дня


def _days_choice(raw: str | None) -> int:
    """Окно из формы кнопки: 2, 5 или 6 суток (6 — с аудита 07.09, A1: «сегодня
    + 6» целиком); всё прочее — 2. Список тот же, что в `crawl.yml` (days)."""
    return int(raw) if raw in ("5", "6") else 2


def _secret_key() -> str:
    """Ключ подписи сессии. На сервере — из переменной окружения. Локально —
    из файла рядом с базой: иначе после каждого перезапуска придётся входить
    заново. Файл в .gitignore, в репозиторий не попадает."""
    env = os.environ.get("SECRET_KEY")
    if env:
        return env
    if not LOCAL_MODE:
        return secrets.token_hex(32)
    keyfile = db.db_path().parent / ".secret_key"
    if not keyfile.exists():
        keyfile.parent.mkdir(parents=True, exist_ok=True)
        keyfile.write_text(secrets.token_hex(32), encoding="utf-8")
    return keyfile.read_text(encoding="utf-8").strip()


def _same_secret(typed: str, expected: str) -> bool:
    """Пароль или CSRF-токен совпал? Сравнение без утечки по времени, В БАЙТАХ:
    `compare_digest` со строками падает TypeError на не-ASCII — пароль
    кириллицей дал 500 на /login 15.10 (устойчивость-1, 02.11)."""
    return secrets.compare_digest(typed.encode("utf-8"), expected.encode("utf-8"))


#: страница ошибки без шаблонов (шаблон сам может быть причиной сбоя):
#: посетителю — короткие слова и автообновление через полминуты
_OSHIBKA_HTML = """<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta http-equiv="refresh" content="30"><title>Расписание — минутку</title>
<style>body{{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;
background:#0f172a;color:#e2e8f0;font:18px/1.5 system-ui,sans-serif}}main{{max-width:32rem;
padding:2rem;text-align:center}}h1{{font-size:1.4rem;margin:0 0 .5rem}}p{{margin:.3rem 0;color:#94a3b8}}
a{{color:#7dd3fc}}</style></head><body><main><h1>{title}</h1>
<p>{words} Страница обновится сама через полминуты, или <a href="/schedule">обновите её</a>.</p>
</main></body></html>"""


def _oshibka(title: str, words: str, code: int, retry_after: int = 0):
    """Ответ об ошибке: клиенту /api/ — JSON, остальным — страница «минутку».
    `retry_after` — заголовок Retry-After (секунд), когда есть смысл повторить."""
    headers = {"Retry-After": str(retry_after)} if retry_after else {}
    if request.path.startswith("/api/"):
        return jsonify(error=f"{title}. {words}"), code, headers
    return _OSHIBKA_HTML.format(title=title, words=words), code, headers


def create_app() -> Flask:
    app = Flask(__name__)
    # За nginx (05.10, аудит: голый gunicorn на 80 порту кладётся потоком
    # запросов) все соединения приходят с 127.0.0.1, а настоящий адрес
    # посетителя — в X-Forwarded-For. Верим заголовку, только когда сайт и
    # правда стоит за прокси (STREAMS_BEHIND_PROXY=1 в env службы): без
    # прокси любой гость подделал бы адрес в журнале посещений и в лимите
    # входа. nginx заголовок не дописывает, а ставит заново ($remote_addr).
    if os.environ.get("STREAMS_BEHIND_PROXY") == "1":
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    @app.template_filter("from_json")
    def _from_json(text):
        """Строка лога прогона → словарь: шаблону нужно достать «режим»."""
        import json as _json
        try:
            return _json.loads(text or "{}")
        except (ValueError, TypeError):
            return {}

    # схема могла подрасти между выкладками (новые колонки): досыпаем их до
    # первого запроса, иначе витрина упала бы на «no such column»
    try:
        db.init_db()
    except Exception as e:                                   # noqa: BLE001
        print(f"схема базы не обновлена ({type(e).__name__}: {e})")
    app.secret_key = _secret_key()
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    # кука входа живёт в браузере не дольше срока входа (правило 1)
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=SESSION_HOURS)

    @app.after_request
    def security_headers(resp):
        # витрина — свой HTML и один inline-скрипт, чужого кода нет
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline'; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
            "frame-ancestors 'none'")
        return resp

    @app.after_request
    def log_visit(resp):
        # журнал посещений (владелец 03.10): кто (IP), когда, что открыл или
        # нажал. В файл, не в базу — см. app/visits.py. Статику не пишем; и
        # то, как сам владелец смотрит «Посещения», — иначе он засоряет ленту
        # собой (а вот гостя, сунувшегося на эту страницу, записываем).
        # 05.10: метка посетителя, откуда пришёл, язык; маячок витрины пишет
        # свой файл и в общий журнал не идёт
        own_look = request.endpoint == "visits_list" and session.get("admin")
        # «/alive» — проверка GitHub-а раз в час, не посетитель
        if request.endpoint not in ("static", "beacon", "alive") and not own_look:
            visits.log_request(request, resp, session)
        return resp

    # ── страницы ошибок (устойчивость-1, 02.11) ──────────────────────────────
    @app.errorhandler(sqlite3.OperationalError)
    def db_busy(e):
        # заливка сбора держит базу одной длинной транзакцией; запись с сайта
        # ждёт её db.BUSY_TIMEOUT_WEB с, дальше — «повторите», а не 500
        if "locked" in str(e) or "busy" in str(e):
            return _oshibka("База занята", "Идёт заливка расписания — повторите через минуту.",
                            503, retry_after=60)
        raise e                     # прочее — обычная внутренняя ошибка (500 ниже)

    @app.errorhandler(500)
    def internal_error(e):
        # исход уже в журнале службы (journalctl -u streams-web); посетителю —
        # без следов кода
        return _oshibka("Сайт не смог показать страницу",
                        "Ошибка записана, сайт продолжает работать.", 500)

    # ── защита ───────────────────────────────────────────────────────────────

    def csrf_token() -> str:
        if "csrf_token" not in session:
            session["csrf_token"] = secrets.token_hex(16)
        return session["csrf_token"]

    def verify_csrf() -> None:
        # пустое с пустым не сравниваем: запрос без куки и без токена раньше
        # проходил проверку (аудит 05.10) — форму отправляли, не открыв страницу
        expected = session.get("csrf_token", "")
        if not expected or not _same_secret(
                request.form.get("csrf_token", ""), expected):
            abort(400)

    def safe_next(target: str | None) -> str:
        """Куда вести после входа: только путь этого сайта. Чужой адрес в
        `?next=` уводил вошедшего на постороннюю страницу (аудит 05.10)."""
        target = target or ""
        if target.startswith("/") and not target.startswith(("//", "/\\")):
            return target
        return ""

    app.jinja_env.globals["csrf_token"] = csrf_token
    app.jinja_env.globals["ROLES"] = sources.ROLES
    app.jinja_env.globals["ACCESS"] = sources.ACCESS
    app.jinja_env.globals["STATUSES"] = sources.STATUSES

    def день_время(stamp: str) -> str:
        """Отметка «ГГГГ-ММ-ДД ЧЧ:ММ[:СС]» → «ДД.ММ ЧЧ:ММ»: в плашках дата
        рядом со временем, иначе «заказан в 14:28» вчерашний от сегодняшнего
        не отличить (владелец 08.10). Непонятное — как есть."""
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
            try:
                return datetime.strptime((stamp or "").strip(),
                                         fmt).strftime("%d.%m %H:%M")
            except ValueError:
                continue
        return stamp or "?"

    def _pull_words(since: str) -> str:
        """Хвост строки статуса, пока сервер забирает результат (правило З2,
        `crawl_hook.pulling`; книга 101): обход уже прошёл, это не сбой."""
        return (f"закончен в {since}, сервер забирает результат — "
                "на витрине через несколько минут…")

    def site_crawl_status() -> dict | None:
        """Строка под шапкой админки про кнопку «Обойти сайт»: заказан →
        идёт → ✅ ВЫПОЛНЕН (владелец 20.09: флеш пропадает при обновлении,
        а итога рядом не видно). Живёт сутки, дальше прячется."""
        conn = db.connect()
        try:
            req_raw = db.get_setting(conn, "site_crawl_request")
            res_raw = db.get_setting(conn, "site_crawl_result")
            run = crawl_hook.running(conn)
            pull = crawl_hook.pull_mark(conn)
        finally:
            conn.close()
        req = (req_raw.split("|") + ["", ""])[:2] if req_raw else None
        res = (res_raw.split("|") + ["", "", ""])[:3] if res_raw else None
        now = datetime.now()

        def минуло(stamp: str, минут: int) -> bool:
            try:
                return now - datetime.strptime(stamp, "%Y-%m-%d %H:%M") \
                    > timedelta(minutes=минут)
            except ValueError:
                return True
        # заявка свежее итога — показываем ход дела
        if req and (not res or res[1] < req[1]):
            if минуло(req[1], 24 * 60):
                return None
            if run and (run["what"] == f"сайт {req[0]}"
                        or run["what"] == f"site-{req[0]}"):
                return {"cls": "ok",
                        "text": f"Обход сайта {req[0]}: идёт с "
                                f"{run.get('since_day') or run['since']}…"}
            since = crawl_hook.pulling(pull, f"site-{req[0]}", req[1])
            if since:
                return {"cls": "ok",
                        "text": f"Обход сайта {req[0]}: {_pull_words(since)}"}
            if минуло(req[1], 30):
                return {"cls": "error",
                        "text": f"Обход сайта {req[0]}: заказан в "
                                f"{день_время(req[1])}, итог так и не доехал "
                                "— смотрите «Прогоны»"}
            return {"cls": "ok",
                    "text": f"Обход сайта {req[0]}: заказан в "
                            f"{день_время(req[1])}, ждём прогона…"}
        if res and not минуло(res[1], 24 * 60):
            return {"cls": "ok",
                    "text": f"Обход сайта {res[0]}: ✅ ВЫПОЛНЕН в "
                            f"{день_время(res[1])}, отметок каналов: {res[2]}"}
        return None
    app.jinja_env.globals["site_crawl_status"] = site_crawl_status

    def _run_words(what: str) -> str:
        """`days-6` → «Обход 6 сут.», `date-2026-09-23` → «Скан даты 23.09»,
        `сайт X`/`site-X` → «Обход сайта X», прочее — «Обход»."""
        if what.startswith("days-"):
            return f"Обход {what[5:]} сут."
        if what.startswith("date-"):
            day = what[5:]
            try:
                day = datetime.strptime(day, "%Y-%m-%d").strftime("%d.%m")
            except ValueError:
                pass
            return f"Скан даты {day}"
        if what.startswith("site-"):
            return f"Обход сайта {what[5:]}"
        if what.startswith("сайт "):
            return f"Обход сайта {what[5:]}"
        if what.startswith("redo-"):
            # схема сбоев, шаг 5: сторож докачивает упавшие адреса сбора
            return "Дозабор упавших адресов"
        return "Обход"

    def crawl_status_lines() -> list[dict]:
        """Строки статуса над витриной и в админке (владелец 22.09, вторая
        просьба того же дня): пока сбор ИДЁТ — только «идёт…», без старых
        зелёных «✅ ВЫПОЛНЕН», чтобы не путали. Свободно — свежие итоги:
        точечный «Обойти сайт», скан даты, полный обход. Каждый живёт сутки."""
        now = datetime.now()
        conn = db.connect()
        try:
            run = crawl_hook.running(conn)
            if run:
                state = ("идёт" if run["state"] == "идёт"
                         else "заказан, ждём запуска")
                return [{"cls": "ok",
                         "text": f"{_run_words(run['what'])}: {state} "
                                 f"с {run.get('since_day') or run['since']}…"}]
            line = health.request_line(conn)
            pull = crawl_hook.pull_mark(conn)
            date_raw = db.get_setting(conn, "date_scan_request")
            date_done = None
            if date_raw and "|" in date_raw:
                day, stamp = date_raw.split("|", 1)
                row = conn.execute(
                    "SELECT finished_at FROM runs WHERE finished_at >= ? "
                    "AND log LIKE ? ORDER BY id DESC LIMIT 1",
                    (stamp, f"%скан даты {day}%")).fetchone()
                date_done = row["finished_at"] if row else ""
        finally:
            conn.close()
        lines = []
        site = site_crawl_status()
        if site:
            lines.append(site)

        def минуло(stamp: str, минут: int) -> bool:
            try:
                return now - datetime.strptime(stamp, "%Y-%m-%d %H:%M") \
                    > timedelta(minutes=минут)
            except ValueError:
                return True

        # скан даты: заказ пишет пульт (владелец 22.09 — раньше итог скана
        # не показывался вовсе, а старые строки висели зелёными)
        if date_raw and "|" in date_raw and not минуло(stamp, 24 * 60):
            words = _run_words(f"date-{day}")
            if date_done:
                lines.append({"cls": "ok",
                              "text": f"{words}: ✅ ВЫПОЛНЕН, влито в "
                                      f"{день_время(date_done)}"})
            elif (since := crawl_hook.pulling(pull, f"date-{day}", stamp)):
                lines.append({"cls": "ok",
                              "text": f"{words}: {_pull_words(since)}"})
            elif минуло(stamp, 30):
                lines.append({"cls": "error",
                              "text": f"{words}: заказан в {день_время(stamp)}, "
                                      "итог так и не доехал — смотрите "
                                      "«Прогоны»"})
            else:
                lines.append({"cls": "ok",
                              "text": f"{words}: заказан в {день_время(stamp)}, "
                                      "ждём прогона…"})
        # полный обход «на N дней»
        if line and not минуло(line["asked"], 24 * 60):
            name = line["what"].capitalize()
            if line["done"]:
                tail = f", влито {line['import']}" if line["import"] else ""
                lines.append({"cls": "ok",
                              "text": f"{name}: ✅ ВЫПОЛНЕН — собрано "
                                      f"{line['crawl']}{tail}"})
            elif (since := crawl_hook.pulling(pull, "full", line["asked"])):
                lines.append({"cls": "ok",
                              "text": f"{name}: {_pull_words(since)}"})
            elif минуло(line["asked"], 30):
                lines.append({"cls": "error",
                              "text": f"{name}: заказан в "
                                      f"{день_время(line['asked'])}, итог так "
                                      "и не доехал — смотрите «Прогоны»"})
            else:
                lines.append({"cls": "ok",
                              "text": f"{name}: заказан в "
                                      f"{день_время(line['asked'])}, "
                                      "ждём прогона…"})
        return lines
    app.jinja_env.globals["crawl_status_lines"] = crawl_status_lines
    # срок «свежего» во вкладках «Названия» — для подсказок в шаблоне
    app.jinja_env.globals["fresh_days"] = dictionary.FRESH_DAYS

    def too_many_attempts(ip: str) -> bool:
        now = time.time()
        _LOGIN_ATTEMPTS[ip] = [t for t in _LOGIN_ATTEMPTS[ip] if now - t < LOGIN_WINDOW]
        return len(_LOGIN_ATTEMPTS[ip]) >= LOGIN_MAX_ATTEMPTS

    # публичное: страница расписания (ТЗ разд. 12), её кнопки сбора и
    # API по ключу (разд. 13). Всё остальное — только после входа.
    # `logout` — тоже: друг (не админ) иначе не мог выйти, его уводило на вход
    PUBLIC = {"login", "logout", "static", "schedule", "schedule_other",
              "schedule_run", "schedule_date", "beacon",
              "crawl_hook_in",
              "api_events", "api_leagues", "api_channels", "api_status",
              "alive"}

    @app.before_request
    def require_login():
        # срок входа (правила 1–4 у `SESSION_HOURS`): проверяется раньше
        # всего остального и на открытых адресах тоже
        if (session.get("admin") or session.get("friend")) and \
                session_expired(session.get("at"), time.time()):
            session.clear()
        if request.endpoint in PUBLIC:
            return None
        if not session.get("admin"):
            return redirect(url_for("login", next=request.path))
        return None

    @app.context_processor
    def _other_sport_badge():
        """Счётчик для вкладки «Other Sport» в шапке (владелец 03.10) —
        только для вошедшего, публичным страницам не нужен."""
        if not session.get("admin"):
            return {"other_sport_count": 0}
        try:
            conn = db.connect()
            try:
                n = conn.execute(
                    "SELECT COUNT(*) FROM other_sport WHERE start_kyiv >= ?",
                    (datetime.now().strftime("%Y-%m-%dT%H:%M"),)).fetchone()[0]
            finally:
                conn.close()
        except Exception:
            n = 0
        return {"other_sport_count": n}

    # ── вход ─────────────────────────────────────────────────────────────────

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if session.get("admin"):
            return redirect(url_for("dashboard"))

        if request.method == "POST":
            ip = request.remote_addr or "?"
            if too_many_attempts(ip):
                flash("Слишком много попыток. Подождите 5 минут.", "error")
                return render_template("login.html")
            if not ADMIN_PASSWORD:
                flash("Пароль не задан: нужна переменная STREAMS_ADMIN_PASSWORD.",
                      "error")
                return render_template("login.html")
            typed = request.form.get("password", "")
            if _same_secret(typed, ADMIN_PASSWORD):
                session.clear()
                session["admin"] = True
                session["at"] = int(time.time())
                session.permanent = True
                return redirect(safe_next(request.args.get("next"))
                                or url_for("dashboard"))
            if FRIEND_PASSWORD and _same_secret(typed, FRIEND_PASSWORD):
                # друзья владельца (05.10): админки не видят, но кнопки сбора
                # на витрине им открыты — вместо PIN, который подбирался
                session.clear()
                session["friend"] = True
                session["at"] = int(time.time())
                session.permanent = True
                return redirect(url_for("schedule"))
            _LOGIN_ATTEMPTS[ip].append(time.time())
            flash("Неверный пароль.", "error")

        return render_template("login.html",
                               local_mode=LOCAL_MODE and not _ENV_PASSWORD)

    @app.route("/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"))

    # ── дашборд ──────────────────────────────────────────────────────────────

    @app.route("/")
    def dashboard():
        conn = db.connect()
        try:
            scan = {"request": db.get_setting(conn, "day_scan_request"),
                    "result": db.get_setting(conn, "day_scan_result"),
                    "imported": db.get_setting(conn, "last_import")}
            # книга 118: сайты «собирает сервер» и те, что на очереди к нему
            from . import site_move
            moves = site_move.overview(conn)
            return render_template("dashboard.html", c=sources.counts(conn),
                                   db_path=db.db_path(), scan=scan,
                                   h=health.summary(conn),
                                   req=health.request_line(conn),
                                   on_server=[m for m in moves if m["server"]],
                                   server_soon=[m for m in moves if not m["server"]])
        finally:
            conn.close()

    @app.route("/admin")
    @app.route("/schedule/admin")
    def admin_alias():
        """Интуитивные адреса админки: владелец набирал /schedule/admin и
        получал Not Found (04.09) — ведём на дашборд."""
        return redirect(url_for("dashboard"))

    # ── источники ────────────────────────────────────────────────────────────

    @app.route("/sources")
    def sources_list():
        conn = db.connect()
        try:
            f = {k: request.args.get(k, "") for k in
                 ("q", "role", "status", "access", "level", "enabled", "protection")}
            # Слова поиска (`q`) сервер больше не применяет: список сужает
            # браузер по мере ввода (`_poisk.html`, владелец 30.12.2026).
            # Чтобы поиск по ссылке не пропал, ссылки сайта едут в строку.
            rows = sources.list_sources(conn, **dict(f, q=""))
            urls: dict[int, str] = {}
            for u in conn.execute("SELECT source_id, url FROM source_urls"):
                urls[u["source_id"]] = (urls.get(u["source_id"], "")
                                        + " " + u["url"])
            return render_template("sources.html", rows=rows, f=f, urls=urls,
                                   c=sources.counts(conn))
        finally:
            conn.close()

    @app.route("/sources/<int:source_id>", methods=["GET", "POST"])
    def source_edit(source_id: int):
        conn = db.connect()
        try:
            if request.method == "POST":
                verify_csrf()
                action = request.form.get("action", "save")
                if action == "save":
                    sources.update_source(conn, source_id, request.form.to_dict())
                    flash("Сохранено.", "ok")
                elif action == "add_url":
                    ok = sources.add_url(conn, source_id, request.form.get("url", ""))
                    flash("Ссылка добавлена." if ok else "Такая ссылка уже есть.",
                          "ok" if ok else "error")
                elif action == "delete_url":
                    sources.delete_url(conn, int(request.form["url_id"]))
                    flash("Ссылка удалена.", "ok")
                return redirect(url_for("source_edit", source_id=source_id))

            row = sources.get_source(conn, source_id)
            if not row:
                abort(404)
            return render_template("source.html", s=row,
                                   urls=sources.get_urls(conn, source_id))
        finally:
            conn.close()

    @app.route("/sources/<int:source_id>/toggle", methods=["POST"])
    def source_toggle(source_id: int):
        verify_csrf()
        conn = db.connect()
        try:
            from . import plan_push
            new = sources.toggle_enabled(conn, source_id)
            # книга 135 (владелец 15.11): кнопка доходит до плана обхода —
            # выключенный сайт уходит из плана, и GitHub к нему не ходит
            # (`plan_push.set_enabled`, правила К1–К4)
            row = sources.get_source(conn, source_id)
            said = plan_push.set_enabled(conn, row["domain"], bool(new)) if row else ""
            flash(("Источник включён" if new else "Источник выключен")
                  + (f": {said}." if said else "."), "ok")
        finally:
            conn.close()
        return redirect(request.form.get("back") or url_for("sources_list"))

    @app.route("/sources/<int:source_id>/fix", methods=["POST"])
    def source_fix(source_id: int):
        """Со страницы «Сломанные»: поправить адрес и вернуть сайт в обход.

        Владелец 09.09: «тут должна быть возможность отредактировать ссылку
        и вернуть назад в обход». Сайт чаще всего не сломан — у него сменился
        адрес; правим строку и снимаем клеймо, чтобы следующий обход зашёл.
        """
        verify_csrf()
        back = request.form.get("back") or url_for("broken")
        url = (request.form.get("base_url") or "").strip()
        action = request.form.get("action") or "save"
        if action in ("probe", "probe_github"):
            # проверка адреса из ЭТОГО поля, ничего не сохраняя (20.09)
            return _probe_source(source_id, url,
                                 "github" if action == "probe_github"
                                 else "server", back)
        revive = action == "revive"
        conn = db.connect()
        try:
            row = conn.execute("SELECT domain, base_url, status FROM sources "
                               "WHERE id = ?", (source_id,)).fetchone()
            if row is None:
                flash("Источника нет.", "error")
                return redirect(back)
            said = []
            if url and url != (row["base_url"] or ""):
                conn.execute("UPDATE sources SET base_url = ? WHERE id = ?",
                             (url, source_id))
                said.append("адрес сохранён")
            if revive:
                # счётчик сбоев обнуляем: три новых сбоя снова пометят сайт
                # сломанным, а до тех пор он ходит в обход как обычно
                conn.execute("UPDATE sources SET status = 'ok', fail_count = 0, "
                             "enabled = 1 WHERE id = ?", (source_id,))
                # владелец 08.10 жал «В обход» и не видел перемен: строка
                # сбоя в прогоне — история, она и должна остаться
                said.append("вернул в обход — следующий сбор зайдёт на сайт; "
                            "строка в этом прогоне останется, это история")
            conn.commit()
            flash(f"{row['domain']}: " + (", ".join(said) or "менять нечего"),
                  "ok" if said else "error")
        finally:
            conn.close()
        return redirect(back)

    def _probe_source(source_id: int, typed: str, через: str, back: str):
        """«Проверить сервером / GitHub-ом» (владелец 20.09).

        Проверяется адрес ИЗ ПОЛЯ — вписанный туда новый пробуется, ничего
        не сохраняя: «вставить ссылку и прогнать, прежде чем менять». Поле
        не трогали — берётся адрес, каким ходит обход (из плана). С сервера
        ответ мгновенный; с GitHub уходит заявка-тег, и итог появляется на
        этой же странице через пару минут (стук обхода).
        """
        conn = db.connect()
        try:
            row = conn.execute("SELECT domain, base_url FROM sources "
                               "WHERE id = ?", (source_id,)).fetchone()
            if row is None:
                flash("Источника нет.", "error")
                return redirect(back)
            domain, saved = row["domain"], row["base_url"] or ""
        finally:
            conn.close()
        from . import plan_push
        # нетронутое поле держит сохранённый адрес-витрину — тогда пробуем
        # рабочий адрес обхода; вписали новое — пробуем ровно его
        target = typed if typed and typed != saved             else (plan_push.probe_url(domain) or saved)
        if not target:
            flash(f"{domain}: нет адреса для пробы.", "error")
            return redirect(back)
        # аудит 05.10.2026: адрес из поля админки уходил в заявку GitHub-у
        # (и в запрос с сервера) как есть — проверяем формат ДО отправки
        bad = trigger.check_probe_url(target)
        if bad:
            flash(f"{domain}: проба не отправлена — {bad}.", "error")
            return redirect(back)
        if через == "github":
            refusal = _queue_refusal()
            if refusal:
                flash(f"{domain}: проба не отправлена — {refusal}.", "error")
                return redirect(back)
            # запятая в заявке делит список адресов — внутри одного адреса
            # она едет закодированной
            ok, words = trigger.push_request_tag(
                "probeurl", trigger.encode_probe_url(target.replace(",", "%2C")))
            if ok:
                words = ("проба с GitHub заказана — итог появится на этой "
                         "странице через 2–3 минуты")
            flash(f"{domain}: {words} ({target[:100]})", "ok" if ok else "error")
            return redirect(back)
        try:
            import requests as _rq
            answer = _rq.get(target, timeout=25, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                              "AppleWebKit/537.36 (KHTML, like Gecko) "
                              "Chrome/128.0 Safari/537.36"})
            size = len(answer.content or b"")
            if answer.status_code == 200 and size > 2000:
                flash(f"{domain}: серверу отвечает (HTTP 200, {size // 1024} КБ) "
                      f"по адресу {target[:100]} — сайт жив; если GitHub он не "
                      "пускает, можно перевести на серверный сбор.", "ok")
            else:
                flash(f"{domain}: сервер получил HTTP {answer.status_code}, "
                      f"{size} байт ({target[:100]}) — похоже, сайт лежит или "
                      "закрыт и для нас.", "error")
        except Exception as exc:                        # noqa: BLE001
            flash(f"{domain}: с сервера не отвечает ({type(exc).__name__}, "
                  f"{target[:100]}) — лежит весь сайт либо адрес неверный.",
                  "error")
        return redirect(back)

    @app.route("/sources/<int:source_id>/mode", methods=["POST"])
    def source_mode(source_id: int):
        """Кнопки «Качать сервером» / «Вернуть на GitHub» (владелец 20.09).

        Меняет пометку в базе и те же поля в плане обхода, план уезжает на
        GitHub сам (`app/plan_push.py`) — руками больше ничего делать не надо.
        """
        verify_csrf()
        back = request.form.get("back") or url_for("broken")
        by_server = request.form.get("mode") == "server"
        conn = db.connect()
        try:
            row = conn.execute("SELECT domain FROM sources WHERE id = ?",
                               (source_id,)).fetchone()
            if row is None:
                flash("Источника нет.", "error")
                return redirect(back)
            from . import plan_push
            said = plan_push.set_mode(conn, row["domain"], by_server)
            if by_server:
                # серверный сбор ходит только к живым: клеймо «сломан» снимаем
                conn.execute("UPDATE sources SET status = 'ok', fail_count = 0 "
                             "WHERE id = ?", (source_id,))
                conn.commit()
            flash(said, "ok")
        finally:
            conn.close()
        return redirect(back)

    @app.route("/sources/<int:source_id>/delete", methods=["POST"])
    def source_delete(source_id: int):
        verify_csrf()
        conn = db.connect()
        try:
            sources.delete_source(conn, source_id)
            flash("Источник удалён совсем.", "ok")
        finally:
            conn.close()
        return redirect(request.form.get("back") or url_for("sources_list"))

    # ── добавление пачкой ────────────────────────────────────────────────────

    @app.route("/sources/bulk", methods=["GET", "POST"])
    def sources_bulk():
        report = None
        if request.method == "POST":
            verify_csrf()
            conn = db.connect()
            try:
                report = sources.bulk_add(conn, request.form.get("urls", ""))
            finally:
                conn.close()
        return render_template("bulk.html", report=report)

    # ── отдельные вкладки: закрытые и сломанные ──────────────────────────────

    @app.route("/closed")
    def closed():
        """Здесь только то, с чего расписание НЕ читается: сайт не пускает
        совсем либо доступ не подтверждён.

        Сайты, у которых защита стоит, но расписание браузером читается,
        тут не показываются: они рабочие и живут в общем списке источников
        с пометкой защиты (решение владельца 29.08.2026). Раньше их выносили
        сюда отдельным списком, и шесть рабочих источников выглядели
        проблемными."""
        conn = db.connect()
        try:
            blocked = conn.execute(
                "SELECT * FROM sources WHERE status = 'closed' "
                "OR access IN ('registration','paid') ORDER BY access, domain").fetchall()
            unchecked = conn.execute(
                "SELECT * FROM sources WHERE access = 'unknown' AND status <> 'closed' "
                "AND protection IS NULL ORDER BY domain").fetchall()
            return render_template("closed.html", blocked=blocked,
                                   unchecked=unchecked)
        finally:
            conn.close()

    #: сколько суток без матчей считаем молчанием источника. 3 → 2 по слову
    #: владельца 10.09: обходов два в день, три дня ждать беду слишком долго
    SILENT_DAYS = 2

    @app.route("/broken")
    def broken():
        """Здоровье источников (ТЗ разд. 18): кто не открывается и кто молчит.

        «Сломан» ставится сам после трёх сбоев подряд — но только когда
        страница не открылась или пришла заглушка защиты. Сайт, который
        отвечает, но перестал давать матчи (обычно поменял разметку), в эту
        колонку не попадёт: для него вторая таблица, «Молчат».
        """
        conn = db.connect()
        try:
            rows = conn.execute(
                "SELECT * FROM sources WHERE status = 'broken' ORDER BY domain"
            ).fetchall()
            edge = (datetime.now() - timedelta(days=SILENT_DAYS)).strftime("%Y-%m-%d")
            silent = conn.execute(
                "SELECT * FROM sources WHERE enabled = 1 AND role = 'schedule' "
                "AND status NOT IN ('broken', 'closed', 'parked') "
                "AND last_run IS NOT NULL "
                "AND (last_success IS NULL OR substr(last_success, 1, 10) < ?) "
                "ORDER BY last_success IS NOT NULL, last_success, domain",
                (edge,)).fetchall()
            # схема сбоев, шаг 11 (П5): кого качает сервер и кто срывается
            # на GitHub сборы подряд (`app/site_move.py`)
            from . import site_move
            return render_template("health.html", rows=rows, silent=silent,
                                   silent_days=SILENT_DAYS,
                                   moves=site_move.overview(conn))
        finally:
            conn.close()

    # ── публичное расписание (этап 4) ────────────────────────────────────────

    @app.route("/schedule")
    def schedule():
        conn = db.connect()
        try:
            games = store.schedule(conn)
            # книга 113: красные строки — прямой эфир, вид спорта которого
            # эталон не подтвердил. Только вошедшему владельцу; гостям и API
            # не отдаются (`app/unconfirmed.py`, К2)
            if session.get("admin"):
                red = unconfirmed.shown(conn)
                if red:
                    games = sorted(games + red, key=lambda g: g["start"])
            # когда сбор был в последний раз — внизу витрины (владелец 09.09)
            info = health.summary(conn)
            # счётчик на вкладке «Other Sport» в шапке витрины (владелец 03.10)
            other_total = len(store.other_sport_schedule(conn))
        finally:
            conn.close()
        # значения для выпадашек фильтров — из самих игр, пустых не предлагаем
        leagues_ = sorted({g["league"] for g in games if g["league"]})
        channels_ = sorted({c["name"] for g in games for c in g["channels"]})
        sports_ = sorted({g["sport"] for g in games if g["sport"]})
        by_date: dict = {}
        for g in games:
            by_date.setdefault(g["date"], []).append(g)
        return render_template("schedule.html", by_date=by_date,
                               leagues=leagues_, channels=channels_,
                               sports=sports_, total=len(games),
                               other_total=other_total,
                               admin=bool(session.get("admin")), h=info)

    @app.route("/schedule/other")
    def schedule_other():
        """Публичная вкладка «Other Sport» витрины (владелец 03.10): всё, что
        сайты дают в прямом эфире, но это не футбол, баскетбол или теннис.
        Открывается сразу всё; конкретный вид спорта выбирается фильтром
        страницы. С матчами не смешивается: у этих строк нет ни склейки, ни
        канона — только программа, время и канал."""
        conn = db.connect()
        try:
            items = store.other_sport_schedule(conn)
            info = health.summary(conn)
        finally:
            conn.close()
        by_date: dict = {}
        counts: dict[str, int] = {}
        for g in items:
            g["sport_name"], g["icon"] = other_sport_label(g["sport"])
            by_date.setdefault(g["date"], []).append(g)
            counts[g["sport"]] = counts.get(g["sport"], 0) + 1
        # в списке видов — от самого частого, как и в админке
        sports_ = [{"key": k, "n": n, "name": other_sport_label(k)[0],
                    "icon": other_sport_label(k)[1]}
                   for k, n in sorted(counts.items(),
                                      key=lambda kv: (-kv[1], kv[0]))]
        channels_ = sorted({c for g in items for c in g["channels"]},
                           key=str.lower)
        return render_template("schedule_other.html", by_date=by_date,
                               sports=sports_, channels=channels_,
                               total=len(items),
                               today=datetime.now(KYIV).strftime("%Y-%m-%d"),
                               admin=bool(session.get("admin")), h=info)

    @app.route("/rename", methods=["POST"])
    def rename():
        """Кнопка ✎ на витрине: закрепить правильное имя команды или лиги.
        Алиас вяжется к СЫРОМУ имени с сайта — тогда следующий обход снова
        попадёт в тот же канон. Маршрут не в PUBLIC: только после входа."""
        verify_csrf()
        kind = request.form.get("kind", "")
        raw = (request.form.get("raw") or "").strip()
        canonical = (request.form.get("canonical") or "").strip()
        if kind not in ("team", "league") or not raw or not canonical:
            abort(400)
        conn = db.connect()
        try:
            # слово владельца: написание остаётся только за этим каноном,
            # иначе спорное имя словарь не отдаёт и правка бы не держалась
            if kind == "team":
                dictionary.remember_team(conn, raw, canonical, sole=True)
            else:
                dictionary.remember_league(conn, raw, canonical, sole=True)
            # то же имя могло прийти и в показанном виде (транслит) — свяжем
            # и его, чтобы правка держалась при любом написании
            shown = (request.form.get("shown") or "").strip()
            if shown and shown != raw:
                if kind == "team":
                    dictionary.remember_team(conn, shown, canonical, sole=True)
                else:
                    dictionary.remember_league(conn, shown, canonical,
                                               sole=True)
        finally:
            conn.close()
        return jsonify({"ok": True, "canonical": canonical})

    # ── запуск обхода кнопкой (ТЗ разд. 12 и 14) ─────────────────────────────

    def _dispatch(days: int, date: str = "", queue_checked: bool = False) -> bool:
        # сбор уже заказан или идёт — второй не запускаем (владелец 14.09)
        conn = db.connect()
        try:
            busy = crawl_hook.running(conn)
        finally:
            conn.close()
        if busy:
            flash(f"Сбор уже {busy['state']} с {busy['since']} ({busy['what']}) — "
                  "второй не запускаю, дождитесь окончания.", "error")
            return False
        refusal = "" if queue_checked else _queue_refusal()
        if refusal:
            flash(f"Не запускаю: {refusal}.", "error")
            return False
        # сперва прямой запуск (мгновенно, если есть ключ GitHub); без
        # ключа — заявка-тег: её ловит workflow и стартует обход сам
        ok, words = trigger.dispatch_crawl(days, date=date)
        if not ok:
            ok, words = trigger.push_request_tag(
                "date" if date else "days", date or str(days))
        # None — git не ответил вовремя, заявка могла дойти: это не провал —
        # заказ пишем, дошёл ли он, рассудит сторож (как у заявки, З6)
        if ok is not False:
            conn = db.connect(db.BUSY_TIMEOUT_ORDER)    # тег ушёл — записать надо
            try:
                crawl_hook.mark(conn, "заявка",
                                f"date-{date}" if date else f"days-{days}")
                if not date:
                    # заказ запоминаем: дальше панель «Здоровье» сама скажет,
                    # дошёл ли он до конца — раньше надпись просто исчезала
                    # (владелец 09.09)
                    stamp = datetime.now().strftime('%Y-%m-%d %H:%M')
                    db.set_setting(conn, "crawl_request", f"обход {days} сут.|{stamp}")
                    # в книгу заказов: сторож доведёт до итога; кнопка —
                    # всегда ручной заказ, даже рядом со слотом (С4)
                    watch.add_order(conn, f"full-{days}", stamp, who="кнопка",
                                    at=datetime.now(timezone.utc))
                else:
                    # заказ скана даты — своя строка статуса на витрине:
                    # раньше его итог не показывался вовсе (владелец 22.09)
                    stamp = datetime.now().strftime('%Y-%m-%d %H:%M')
                    db.set_setting(conn, "date_scan_request", f"{date}|{stamp}")
                    watch.add_order(conn, f"date-{date}", stamp, who="кнопка",
                                    at=datetime.now(timezone.utc))
            finally:
                conn.close()
        tail = (f" — скан {date}" if date else
                f" — окно {days} дн., результат появится после прогона")
        if ok is None:
            tail += "; сторож проверит, дошла ли заявка"
        flash(words + (tail if ok is not False else ""),
              "ok" if ok is not False else "error")
        return ok is not False

    def _queue_refusal() -> str:
        """У GitHub одно место ожидания: заявка с кнопки вытеснила бы ЖДУЩИЙ
        полный обход — тогда не шлём (`watch.queue_refusal`). Пусто — можно."""
        return watch.queue_refusal(
            watch.github_runs(trigger._repo_slug(), watch.RUNS_LIMIT_QUICK,
                              workflow=watch.CRAWL_WORKFLOW))

    @app.route("/hook/crawl", methods=["POST"])
    def crawl_hook_in():
        """Стук GitHub: «начал» запирает кнопки, «закончил» отпирает, а при
        удаче сервер ещё и забирает результат (`app/crawl_hook.py`)."""
        event = request.headers.get("X-Event", "")
        what = request.headers.get("X-What", "")[:60]
        # причина провала (схема сбоев, шаг 3) — входит в подпись
        reason = request.headers.get("X-Reason", "").strip()[:24]
        conn = db.connect()
        try:
            ok, why = crawl_hook.verify(conn, request.headers.get("X-Stamp", ""),
                                        event, what,
                                        request.headers.get("X-Sign", ""), reason)
            if not ok:
                print(f"стук отклонён: {why} ({request.remote_addr})")
                return jsonify({"ok": False}), 403
            if event == "start":
                crawl_hook.mark(conn, "идёт", what or "обход")
                return jsonify({"ok": True})
            crawl_hook.clear(conn)
            if event == "done-fail" and reason:
                crawl_hook.remember_failure(conn, what, reason)
            if what.startswith("probeurl-"):
                # итог проверки адреса кнопкой (владелец 20.09): показать на
                # странице сбоев; результата в репо нет — забор не нужен
                stamp = datetime.now().strftime("%d.%m %H:%M")
                db.set_setting(conn, "url_probe_result",
                               f"{stamp}|{what[len('probeurl-'):]}")
                return jsonify({"ok": True, "pull": "это проба адреса"})
        finally:
            conn.close()
        said = crawl_hook.start_pull() if event == "done-ok" else "забор не нужен"
        if said == crawl_hook.PULL_STARTED:
            # правило З1 (книга 101): забор пошёл — строка статуса пишет
            # «сервер забирает результат», а не краснеет «итог не доехал»
            conn = db.connect()
            try:
                crawl_hook.mark_pull(conn, what or "обход")
            finally:
                conn.close()
        return jsonify({"ok": True, "pull": said})

    @app.route("/games/<int:event_id>/seen", methods=["POST"])
    def game_seen(event_id: int):
        """Клик по строке игры гасит её «новизну» (владелец 21.09: новая
        висит, пока не прочитал)."""
        verify_csrf()
        if not session.get("admin"):
            abort(403)
        conn = db.connect()
        try:
            conn.execute("UPDATE events SET seen = 1 WHERE id = ?", (event_id,))
            conn.commit()
        finally:
            conn.close()
        return jsonify({"ok": True})

    @app.route("/unconfirmed/remove", methods=["POST"])
    def unconfirmed_remove():
        """Кнопка «удалить» у красной строки витрины (книга 113, К5):
        только вошедший владелец. Удалённую строку следующий сбор не вернёт."""
        verify_csrf()
        if not session.get("admin"):
            abort(403)
        conn = db.connect()
        try:
            known = unconfirmed.remove(conn, request.form.get("key", ""))
        finally:
            conn.close()
        return jsonify({"ok": True, "known": known})

    @app.route("/games/<int:event_id>/unseen", methods=["POST"])
    def game_unseen(event_id: int):
        """Красная точка под значком спорта — обратное к клику по строке
        (владелец 24.10: «метку игры не прочитанной вернуть назад»): игра
        снова «новая», пока её не кликнут. Только сама игра — «new» у
        каналов не трогается, их владелец гасит каждый своим кликом.
        Игры нет — 404, чтобы витрина сняла подсветку обратно."""
        verify_csrf()
        if not session.get("admin"):
            abort(403)
        conn = db.connect()
        try:
            n = conn.execute("UPDATE events SET seen = 0 WHERE id = ?",
                             (event_id,)).rowcount
            conn.commit()
        finally:
            conn.close()
        if not n:
            return jsonify({"ok": False, "why": "игры нет"}), 404
        return jsonify({"ok": True})

    @app.route("/games/<int:event_id>/channels/<int:channel_id>/seen",
               methods=["POST"])
    def channel_seen(event_id: int, channel_id: int):
        """Клик по каналу на витрине (владелец 22.09, с любого устройства):
        живой зелёный — гасит его «new» (seen=1); снятый перечёркнутый —
        прячет отметку из списка игры насовсем (seen=2). Что именно кликнули,
        решает база: витрина показывает живую отметку, пока есть хоть одна."""
        verify_csrf()
        if not session.get("admin"):
            abort(403)
        conn = db.connect()
        try:
            alive = conn.execute(
                "SELECT 1 FROM event_channels WHERE event_id = ? "
                "AND channel_id = ? AND miss_count < ? LIMIT 1",
                (event_id, channel_id, store.MISS_LIMIT)).fetchone()
            conn.execute("UPDATE event_channels SET seen = ? "
                         "WHERE event_id = ? AND channel_id = ?",
                         (1 if alive else 2, event_id, channel_id))
            conn.commit()
        finally:
            conn.close()
        return jsonify({"ok": True})

    @app.route("/games/seen-all", methods=["POST"])
    def games_seen_all():
        """Кнопка «Прочитано всё»: снять новизну разом (владелец 21.09).
        С 22.09 гасит и зелёные каналы — они той же природы «непрочитанного».
        С 04.10 — только за дату, выбранную фильтром витрины (поле `day`,
        его кладёт скрипт страницы): владелец читает расписание по дням, а
        кнопка гасила новизну и у дней, которые он ещё не смотрел. Дата не
        выбрана — как раньше, все игры."""
        verify_csrf()
        if not session.get("admin"):
            abort(403)
        day = (request.form.get("day") or "").strip()
        if day and not re.fullmatch(r"\d{4}-\d\d-\d\d", day):
            abort(400)
        # день игры — киевский, тот же, по которому витрина режет на блоки
        only = " AND substr(start_kyiv, 1, 10) = ?" if day else ""
        conn = db.connect()
        try:
            n = conn.execute("UPDATE events SET seen = 1 "
                             "WHERE seen = 0" + only,
                             (day,) if day else ()).rowcount
            # только живые отметки: снятые «Прочитано всё» не прячет —
            # их владелец убирает кликом поштучно
            conn.execute("UPDATE event_channels SET seen = 1 "
                         "WHERE seen = 0 AND miss_count < ?"
                         + (" AND event_id IN (SELECT id FROM events WHERE 1=1"
                            + only + ")" if day else ""),
                         (store.MISS_LIMIT, day) if day else (store.MISS_LIMIT,))
            conn.commit()
        finally:
            conn.close()
        за = f" за {day[8:10]}.{day[5:7]}" if day else ""
        flash(f"Прочитано: пометка «новая» снята с {n} игр{за}.", "ok")
        return redirect(url_for("schedule"))

    @app.route("/channel-name", methods=["POST"])
    def channel_name():
        """Правка канала прямо на витрине (просьба владельца 10.09).

        Два поля: `name` — само название, его и копирует клик; `note` —
        пометка перед ним («AL», «New-AL»), она видна, но в буфер не идёт.
        Раньше владелец вписывал приставку в имя, и она копировалась вместе
        с названием.
        """
        verify_csrf()
        if not session.get("admin"):
            abort(403)
        try:
            channel_id = int(request.form.get("id") or 0)
        except ValueError:
            channel_id = 0
        name = " ".join((request.form.get("name") or "").split())
        note = " ".join((request.form.get("note") or "").split())[:16]
        if not channel_id or not name:
            return jsonify({"ok": False, "why": "пустое имя"}), 400
        conn = db.connect()
        try:
            row = conn.execute("SELECT canonical_name, country FROM channels "
                               "WHERE id = ?", (channel_id,)).fetchone()
            if row is None:
                return jsonify({"ok": False, "why": "канала нет"}), 404
            # канал опознаётся парой (имя, страна): тёзку из своей страны
            # заводить нельзя, иначе отметки разъедутся по двум записям
            twin = conn.execute(
                "SELECT id FROM channels WHERE canonical_name = ? AND "
                "IFNULL(country,'') = IFNULL(?,'') AND id <> ?",
                (name, row["country"], channel_id)).fetchone()
            if twin:
                return jsonify({"ok": False,
                                "why": f"такое имя уже у канала #{twin['id']}"}), 409
            conn.execute("UPDATE channels SET canonical_name = ?, note = ?, "
                         "custom_name = 1 WHERE id = ?",
                         (name, note or None, channel_id))
            if row["canonical_name"] != name:
                # прежнее имя остаётся алиасом: связки обхода не теряются
                уже = conn.execute(
                    "SELECT 1 FROM channel_aliases WHERE channel_id = ? AND "
                    "alias = ?", (channel_id, row["canonical_name"])).fetchone()
                if not уже:
                    conn.execute("INSERT INTO channel_aliases (channel_id, alias) "
                                 "VALUES (?, ?)", (channel_id, row["canonical_name"]))
            conn.commit()
        finally:
            conn.close()
        return jsonify({"ok": True, "name": name, "note": note})

    @app.route("/crawl/run", methods=["POST"])          # админка: без лимитов
    def crawl_run():
        verify_csrf()
        _dispatch(_days_choice(request.form.get("days")))
        return redirect(request.referrer or url_for("dashboard"))

    @app.route("/crawl/day", methods=["POST"])          # календарь владельца
    def crawl_day():
        """Скан одной даты: выбранный в календаре день пересобирается
        отдельным прогоном (05.09). Дальше недели сетки обычно пусты —
        соберётся то, что сайты уже опубликовали."""
        verify_csrf()
        raw = (request.form.get("date") or "").strip()
        try:
            chosen = datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError:
            flash("Дата не разобрана.", "error")
            return redirect(request.referrer or url_for("dashboard"))
        today = datetime.now().date()
        if not (today <= chosen <= today + timedelta(days=13)):
            flash("Дата должна быть от сегодня до +13 дней.", "error")
            return redirect(request.referrer or url_for("dashboard"))
        if _dispatch(2, date=chosen.isoformat()):
            conn = db.connect()
            try:
                db.set_setting(conn, "day_scan_request",
                               f"{chosen.isoformat()}|"
                               f"{datetime.now().strftime('%Y-%m-%d %H:%M')}")
            finally:
                conn.close()
        return redirect(request.referrer or url_for("dashboard"))

    @app.route("/crawl/site", methods=["POST"])         # кнопка «Обойти сайт»
    def crawl_site():
        """Точечный прогон ОДНОГО сайта (владелец 20.09): «чтоб не гонять
        весь план, когда нужен только один сайт». Обычный сайт качает GitHub:
        итог едет отдельной папкой results/site/ и вливается вдобавок к
        полному, чужие каналы не гасятся (A7 — заливка знает по report.json,
        какие домены отработали). Сайт с пометкой «качает сервер» качает сам
        сервер — не чаще раза в сутки (слово владельца 10.09)."""
        verify_csrf()
        back = (request.form.get("back") or request.referrer
                or url_for("sources_list"))
        domain = (request.form.get("domain") or "").strip().lower()
        import json as _json
        conn = db.connect(db.BUSY_TIMEOUT_ORDER)     # заказ сайта пишется после тега
        try:
            row = conn.execute(
                "SELECT id, domain, enabled, status, selector_config "
                "FROM sources WHERE domain = ?", (domain,)).fetchone()
            if row is None:
                flash("Такого сайта в источниках нет.", "error")
                return redirect(back)
            config = _json.loads(row["selector_config"] or "{}") or {}
            if config.get("by_server"):
                return _crawl_site_by_server(domain, back)
            # закрытые/отложенные в план обхода не попадают (app/crawl.py):
            # прогон для них скачал бы пустоту — лучше сказать честно
            if not row["enabled"] or row["status"] in (
                    "new", "deferred", "closed", "parked"):
                беда = ("выключен" if not row["enabled"] else "состояние «"
                        + sources.STATUSES.get(row["status"], row["status"]) + "»")
                flash(f"{domain} сейчас не в плане обхода ({беда}) — "
                      "сначала включите его и верните в обход.", "error")
                return redirect(back)
            busy = crawl_hook.running(conn)
            if busy:
                flash(f"Сбор уже {busy['state']} с {busy['since']} "
                      f"({busy['what']}) — дождитесь окончания.", "error")
                return redirect(back)
            refusal = _queue_refusal()
            if refusal:
                flash(f"{domain}: обход не заказан — {refusal}.", "error")
                return redirect(back)
            ok, words = trigger.dispatch_crawl(SITE_DAYS, only=domain)
            if not ok:
                ok, words = trigger.push_request_tag(
                    "site", trigger.encode_probe_url(domain))
            # None — git не ответил вовремя, заявка могла дойти: заказ пишем,
            # дошёл ли он, рассудит сторож
            if ok is not False:
                crawl_hook.mark(conn, "заявка", f"сайт {domain}")
                # для строки статуса «заказан → идёт → ВЫПОЛНЕН» (владелец
                # 20.09: флеш пропадает, а итога рядом не видно)
                stamp = f"{datetime.now():%Y-%m-%d %H:%M}"
                db.set_setting(conn, "site_crawl_request", f"{domain}|{stamp}")
                watch.add_order(conn, f"site-{domain}", stamp, who="кнопка",
                                at=datetime.now(timezone.utc))  # сторож доведёт
                flash(f"Обход только {domain} заказан — итог вольётся на "
                      "витрину через несколько минут после прогона.", "ok")
            else:
                flash(f"{domain}: {words}", "error")
        finally:
            conn.close()
        return redirect(back)

    def _crawl_site_by_server(domain: str, back: str):
        """Серверные сайты (mojtv.hr, rtrs.tv): качает сам сервер, «даже
        кнопкой не больше раза в сутки» (владелец 10.09). Память заходов —
        results/server_crawl.json, порог общий — crawl_hook.SITE_GAP_HOURS."""
        import json as _json
        помню = {}
        try:
            помню = _json.loads((db.ROOT / "results" / "server_crawl.json")
                                .read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        было = (помню.get(domain) or {}).get("когда") or ""
        try:
            прошлый = datetime.strptime(было, "%Y-%m-%d %H:%M")
            рано = (datetime.now() - прошлый
                    < timedelta(hours=crawl_hook.SITE_GAP_HOURS))
        except ValueError:
            рано = False
        if рано:
            flash(f"{domain} качает сам сервер, и он уже ходил туда {было}. "
                  "Чаще раза в сутки к сайту не ходим — попробуйте позже.",
                  "error")
            return redirect(back)
        ok, said = crawl_hook.start_site_crawl(domain)
        if ok:
            conn = db.connect(db.BUSY_TIMEOUT_ORDER)
            try:
                stamp = f"{datetime.now():%Y-%m-%d %H:%M}"
                db.set_setting(conn, "site_crawl_request", f"{domain}|{stamp}")
                watch.add_order(conn, f"server-{domain}", stamp, who="кнопка",
                                at=datetime.now(timezone.utc))  # сторож доведёт
            finally:
                conn.close()
        flash(f"{domain}: {said}", "ok" if ok else "error")
        return redirect(back)

    def _showcase_back() -> str:
        # нижний блок с кнопками сбора стоит на обеих вкладках витрины
        # (владелец 04.10) — возвращаем туда, где нажали
        откуда = (request.referrer or "").split("#")[0].split("?")[0]
        return url_for("schedule_other" if откуда.endswith("/schedule/other")
                       else "schedule")

    def _fresh_en(x: dict, day=None) -> str:
        """Отказ другу «недавно уже собирали» (владелец 05.10: «чтоб сайт
        писал об этом и не запускал») — по-английски, как вся витрина."""
        # x["at"] — с поясом: разница считается настоящими часами
        ago = max(0, int((datetime.now(timezone.utc) - x["at"]).total_seconds() // 60))
        head = f"{day:%d.%m} is already covered: " if day else ""
        if x["done"]:
            return (f"{head}Data was collected {ago} min ago ({x['days']}-day "
                    "run) — no need to run again.")
        return (f"{head}A {x['days']}-day collection was started {ago} min "
                "ago — no need to run again.")

    def _restore_pause(key: str, previous: str) -> None:
        """Заявка друга не ушла — его пауза возвращается как была."""
        conn = db.connect()
        try:
            db.set_setting(conn, key, previous)
        finally:
            conn.close()

    @app.route("/schedule/run", methods=["POST"])       # публичная: с уздой
    def schedule_run():
        verify_csrf()
        days = _days_choice(request.form.get("days"))
        back = _showcase_back()
        friend_pause = None
        conn = db.connect()
        try:
            busy = crawl_hook.running(conn)
            if busy:                         # до узды: занятость — не попытка
                flash(f"Collection is already {busy['state_en']} (since "
                      f"{busy['since']}) — please wait until it finishes.", "error")
                return redirect(back)
            if session.get("admin"):
                pass    # вошедший владелец: без часовой паузы (20.09)
            elif not session.get("friend"):
                # гостю с улицы сбор закрыт (владелец 05.10): кнопки видят
                # только вошедшие по паролю друзей; PIN убран — он подбирался
                flash("Sign in to run a collection.", "error")
                return redirect(back)
            else:                            # друг: 2 или 5 дней, раз в час
                days = min(days, 5)          # 6 дней — только владельцу
                # за час уже был полный сбор не меньшей глубины — любой:
                # плановый, владельца, друга (05.10, то же правило «1 час»,
                # что у плановых заявок). Отказ паузу друга не тратит
                fresh = crawl_hook.recent_full(conn, days)
                if fresh:
                    flash(_fresh_en(fresh), "error")
                    return redirect(back)
                last = db.get_setting(conn, "public_run_at")
                if last and time.time() - float(last) < PUBLIC_RUN_COOLDOWN:
                    wait = int((PUBLIC_RUN_COOLDOWN - (time.time() - float(last))) // 60) + 1
                    flash(f"Please wait ~{wait} min between runs.", "error")
                    return redirect(back)
                # очередь GitHub — ДО паузы: отказ очереди паузу друга не тратит
                if _queue_refusal():
                    flash(QUEUE_BUSY_EN, "error")
                    return redirect(back)
                db.set_setting(conn, "public_run_at", str(time.time()))
                friend_pause = ("public_run_at", last or "")
        finally:
            conn.close()
        if not _dispatch(days, queue_checked=bool(friend_pause)) and friend_pause:
            _restore_pause(*friend_pause)        # заявка не ушла — пауза не тратится
        return redirect(back)

    @app.route("/schedule/date", methods=["POST"])      # друг: скан даты
    def schedule_date():
        """Друг пересобирает один день (владелец 05.10): дата — от сегодня до
        +6 (окно витрины), не чаще раза в 2 часа, и не тогда, когда этот день
        уже покрыл полный сбор за последний час. Гостю — отказ; владелец
        ходит без пауз (у него свой «Скан даты» до +13, его не трогаем)."""
        verify_csrf()
        back = _showcase_back()
        admin = session.get("admin")
        if not admin and not session.get("friend"):
            flash("Sign in to run a collection.", "error")
            return redirect(back)
        raw = request.form.get("date") or ""
        today = datetime.now(KYIV).date()
        try:                           # строго ГГГГ-ММ-ДД — до любого запуска
            if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw):
                raise ValueError
            chosen = datetime.strptime(raw, "%Y-%m-%d").date()
        except ValueError:
            flash("Date not recognised — pick a day in the calendar.", "error")
            return redirect(back)
        if not today <= chosen <= today + timedelta(days=FRIEND_DATE_AHEAD):
            flash(f"Pick a date from today to +{FRIEND_DATE_AHEAD} days.", "error")
            return redirect(back)
        friend_pause = None
        conn = db.connect()
        try:
            busy = crawl_hook.running(conn)
            if busy:
                flash(f"Collection is already {busy['state_en']} (since "
                      f"{busy['since']}) — please wait until it finishes.", "error")
                return redirect(back)
            if not admin:
                fresh = crawl_hook.covering(conn, chosen)
                if fresh:
                    flash(_fresh_en(fresh, chosen), "error")
                    return redirect(back)
                last = db.get_setting(conn, "public_date_run_at")
                gap = time.time() - float(last or 0)
                if gap < FRIEND_DATE_COOLDOWN:
                    wait = int((FRIEND_DATE_COOLDOWN - gap) // 60) + 1
                    flash(f"One date per 2 hours — please wait ~{wait} min.", "error")
                    return redirect(back)
                # очередь GitHub — ДО паузы: отказ очереди паузу друга не тратит
                if _queue_refusal():
                    flash(QUEUE_BUSY_EN, "error")
                    return redirect(back)
                db.set_setting(conn, "public_date_run_at", str(time.time()))
                friend_pause = ("public_date_run_at", last or "")
        finally:
            conn.close()
        sent = _dispatch(2, date=chosen.isoformat(), queue_checked=bool(friend_pause))
        if not sent and friend_pause:
            _restore_pause(*friend_pause)        # заявка не ушла — пауза не тратится
        if sent:
            conn = db.connect()        # для пульта, как у «Скан даты» владельца
            try:
                db.set_setting(conn, "day_scan_request",
                               f"{chosen.isoformat()}|"
                               f"{datetime.now().strftime('%Y-%m-%d %H:%M')}")
            finally:
                conn.close()
        return redirect(back)

    # ── API (ТЗ разд. 13): read-only JSON по ключу ───────────────────────────

    def api_key_ok() -> bool:
        key = request.headers.get("X-API-Key", "")
        if not key:
            return False
        conn = db.connect()
        try:
            return conn.execute("SELECT 1 FROM api_keys WHERE key = ? "
                                "AND revoked = 0", (key,)).fetchone() is not None
        finally:
            conn.close()

    def api_guard():
        if not API_OPEN:
            return jsonify({"error": "API closed",
                            "detail": "расписание пока не отдаётся наружу"}), 403
        if not api_key_ok():
            return jsonify({"error": "valid X-API-Key header required"}), 401
        return None

    def _api_game(g: dict) -> dict:
        start = g["start"].replace(tzinfo=KYIV)
        return {
            "id": g["id"], "sport": g["sport"],
            "date_kyiv": g["start"].strftime("%d.%m %H:%M"),
            "date_kyiv_iso": start.isoformat(),
            "league": g["league"], "league_id": g["league_id"],
            "league_slug": g["league_slug"],
            "team_home": g["home"], "team_away": g["away"],
            "league_auto": g["league_auto"],
            "team_home_auto": g["home_auto"], "team_away_auto": g["away_auto"],
            "channels": g["channels"],
            "is_live": g["live"], "first_seen": g["first_seen"],
        }

    @app.route("/api/v1/events")
    def api_events():
        denied = api_guard()
        if denied:
            return denied
        conn = db.connect()
        try:
            games = store.schedule(conn)
        finally:
            conn.close()
        a = request.args
        if a.get("date_from"):
            games = [g for g in games if str(g["date"]) >= a["date_from"]]
        if a.get("date_to"):
            games = [g for g in games if str(g["date"]) <= a["date_to"]]
        if a.get("sport"):
            games = [g for g in games if g["sport"] == a["sport"]]
        if a.get("league_id", "").isdigit():
            games = [g for g in games if g["league_id"] == int(a["league_id"])]
        if a.get("channel_id", "").isdigit():
            games = [g for g in games
                     if any(c["id"] == int(a["channel_id"]) for c in g["channels"])]
        if a.get("has_channels") == "1":
            games = [g for g in games if g["channels"]]
        if a.get("q"):
            q = a["q"].lower()
            games = [g for g in games if q in " ".join(
                [g["home"], g["away"], g["league"]]
                + [c["name"] for c in g["channels"]]).lower()]
        total = len(games)
        offset = int(a.get("offset") or 0)
        limit = min(int(a.get("limit") or 200), 500)
        return jsonify({"total": total, "offset": offset, "limit": limit,
                        "events": [_api_game(g) for g in games[offset:offset + limit]]})

    @app.route("/api/v1/leagues")
    def api_leagues():
        denied = api_guard()
        if denied:
            return denied
        conn = db.connect()
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, slug, canonical_name AS name, sport, ignored "
                "FROM leagues ORDER BY canonical_name")]
        finally:
            conn.close()
        return jsonify({"leagues": rows})

    @app.route("/api/v1/channels")
    def api_channels():
        denied = api_guard()
        if denied:
            return denied
        conn = db.connect()
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, slug, canonical_name AS name, country "
                "FROM channels WHERE enabled = 1 ORDER BY canonical_name")]
        finally:
            conn.close()
        return jsonify({"channels": rows})

    @app.route("/alive")
    def alive():
        """Жив ли сервер (схема сбоев шаг 9, `app/alive.py`): открывает GitHub
        (`scripts/server_alive.py`). Публичная, без ключа: отдаёт только,
        кто из сторожей сервера давно молчит."""
        from . import alive as alive_rules
        conn = db.connect()
        try:
            return jsonify(alive_rules.report(conn, datetime.now(timezone.utc)))
        finally:
            conn.close()

    @app.route("/api/v1/status")
    def api_status():
        denied = api_guard()
        if denied:
            return denied
        conn = db.connect()
        try:
            events = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0]
            channels = conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0]
            leagues_n = conn.execute("SELECT COUNT(*) FROM leagues").fetchone()[0]
            imported = db.get_setting(conn, "last_import")
        finally:
            conn.close()
        return jsonify({"events": events, "channels": channels,
                        "leagues": leagues_n, "last_import": imported})

    # ── посещения ────────────────────────────────────────────────────────────

    @app.route("/v", methods=["POST"])
    def beacon():
        """Маячок витрины (05.10): сколько секунд вкладку смотрели и сколько
        было действий. Публичный; умеет только дописать строку в файл
        маячков — проверки и пределы в `visits.take_beacon`."""
        return "", visits.take_beacon(request)

    @app.route("/visits")
    def visits_list():
        """Посещения (владелец 03.10): кто (IP), когда и что сделал на сайте.
        Только вошедшему: маршрут не в PUBLIC. 05.10 — сверху суммы по группам
        (люди, роботы, сканеры…) за день/неделю/месяц/год и визиты людей с
        глубиной и временем; прежняя лента — ниже, как была."""
        from . import visit_stats as vs
        filters = [("people", "Все заходы"), ("guests", "Только гости"),
                   ("buttons", "Нажатия кнопок"), ("logins", "Входы в админку"),
                   ("junk", "Сканеры и мусор")]
        only = request.args.get("only", "people")
        if only not in {k for k, _ in filters}:
            only = "people"
        ip = (request.args.get("ip") or "").strip()
        group = request.args.get("g", "human")
        if group not in vs.GROUP_NAMES and group != "all":
            group = "human"
        # журнал → визиты; закрытые дни — в суммы, раз в сутки — уборка
        data = vs.refresh()
        today_mark = data["today"]
        edge = datetime.now(KYIV) - timedelta(days=visits.KEEP_DAYS)
        edge = edge.strftime("%Y-%m-%d %H:%M:%S")
        rows = [r for r in reversed(data["rows"]) if r["when"] >= edge]
        who_is = {id(r): v for v in data["visits"] for r in v["rows"]}
        per = vs.periods(data["daily"], today_mark)
        summary = []
        for grp, name in vs.GROUPS:
            subs = sorted((k[1] for k in per if k[0] == grp and k[1] != vs.TOTAL),
                          key=lambda s: -per[(grp, s)]["year"]["visits"])
            summary.append({"grp": grp, "name": name,
                            "total": per.get((grp, vs.TOTAL)),
                            "subs": [(s, per[(grp, s)]) for s in subs if s]})
        recent = [v for v in reversed(data["visits"]) if v["start"] >= edge
                  and (group == "all" or v["group"] == group)]
        for v in recent[:300]:
            v["at"] = visits.show_time(v["start"])
            v["took"] = vs.duration(v["seconds"])
            v["gname"] = vs.GROUP_SHORT[v["group"]]
        for r in rows:
            r["kind"] = visits.kind(r)
            v = who_is.get(id(r))
            r["group"] = vs.GROUP_SHORT[v["group"]] if v else ""
            r["gkey"], r["sub"] = (v["group"], v["sub"]) if v else ("", "")
        # стук GitHub — служебный, к посетителям не относится
        rows = [r for r in rows if r["kind"] != "hook"]
        сегодня = [r for r in rows if r["when"].startswith(today_mark)]
        люди_сегодня = [r for r in сегодня if r["kind"] != "junk"]
        today = {"visits": len(люди_сегодня),
                 "ips": len({r["ip"] for r in люди_сегодня}),
                 "buttons": sum(1 for r in сегодня if r["kind"] == "button"),
                 "junk": sum(1 for r in сегодня if r["kind"] == "junk")}

        def fits(r: dict) -> bool:
            if ip and r["ip"] != ip:
                return False
            if only == "junk":
                return r["kind"] == "junk"
            if r["kind"] == "junk":
                return False
            return {"guests": r["who"] == "guest",
                    "buttons": r["kind"] == "button",
                    "logins": r["kind"] == "login"}.get(only, True)

        shown = [r for r in rows if fits(r)]
        rank = {k: i for i, (k, _) in enumerate(vs.GROUPS)}
        by_ip: dict[str, dict] = {}
        for r in shown:                       # свежие сверху
            a = by_ip.setdefault(r["ip"], {
                "ip": r["ip"], "n": 0, "buttons": 0, "admin": False,
                "last": r["when"], "first": r["when"],
                "device": visits.device(r["agent"])})
            a["n"] += 1
            a["buttons"] += r["kind"] == "button"
            a["admin"] = a["admin"] or r["who"] == "admin"
            a["friend"] = a.get("friend") or r["who"] == "friend"
            a["group"] = a.get("group") or r["group"]
            a["first"] = r["when"]
            # группа адреса для блоков «По адресам»: самая «человечная» из
            # его визитов (порядок vs.GROUPS) — человек за общим IP со
            # сканером не пропадёт среди мусора
            if r["gkey"] and rank.get(r["gkey"], 99) < rank.get(a.get("gkey"), 99):
                a["gkey"], a["sub"] = r["gkey"], r["sub"]
        limit = 300
        feed = shown[:limit]
        for r in feed:
            r["what"] = visits.what(r)
            r["device"] = visits.device(r["agent"])
            r["at"] = visits.show_time(r["when"], seconds=True)
        for a in by_ip.values():
            a["first_at"] = visits.show_time(a["first"])
            a["last_at"] = visits.show_time(a["last"])
        ips = sorted(by_ip.values(), key=lambda a: a["last"], reverse=True)
        # «По адресам» — блоками по группам (владелец 05.10: «не нужно такой
        # список большой, чтоб не приходилось листать, нужно сгруппировать»):
        # люди и друзья раскрыты, прочее свёрнуто; сканеры — ещё и по виду
        addr_groups = []
        for key, name in vs.GROUPS + (("", "Без группы"),):
            items = [a for a in ips if a.get("gkey", "") == key]
            if not items:
                continue
            subs = defaultdict(list)
            for a in items if key == "scanner" else ():
                subs[a.get("sub") or "прочие"].append(a)
            addr_groups.append({
                "name": name.split(" (")[0], "open": key in ("human", "friend"),
                "addrs": items, "hits": sum(a["n"] for a in items),
                "last_at": items[0]["last_at"],
                "subs": sorted(subs.items(), key=lambda s: -len(s[1]))})
        return render_template(
            "visits.html", rows=feed, limit=limit, filters=filters, only=only,
            ip=ip, today=today, by_ip=ips, addr_groups=addr_groups,
            # ссылка «только этот адрес» — одна на страницу: url_for на
            # каждую из тысяч строк заметно тормозил страницу
            ip_href=url_for("visits_list", only=only, g=group) + "&ip=",
            feed_n=len(shown), feed_last=feed[0]["at"] if feed else "",
            tiles=per.get(("human", vs.TOTAL)), periods=vs.PERIODS,
            summary=summary, recent=recent[:limit], recent_n=len(recent),
            group=group, groups=vs.GROUPS, months=vs.by_month(data["daily"]),
            keep_days=visits.KEEP_DAYS, duration=vs.duration)

    # ── прогоны ──────────────────────────────────────────────────────────────

    def _runs_page(**extra):
        """«Прогоны»; `extra` — итог экстренной кнопки для блока сверху
        (`gh` — список GitHub, `refused` — почему заказ не ушёл)."""
        conn = db.connect()
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT id, finished_at, window_days, sources_ok, "
                "sources_failed, rows_found, events_upserted, log FROM runs "
                "ORDER BY id DESC LIMIT 60")]
        finally:
            conn.close()
        # самопроверка прогона — отдельным раскрывающимся списком, а не
        # внутри сырого лога (он показывается кодом и стал бы простынёй)
        for r in rows:
            try:
                log = json.loads(r["log"] or "{}") or {}
            except (ValueError, TypeError):
                log = {}
            r["audit"] = log.pop("самопроверка", None) if isinstance(log, dict) else None
            if r["audit"] is not None:
                r["log"] = json.dumps(log, ensure_ascii=False)
        return render_template("runs.html", rows=rows, **extra)

    @app.route("/runs")
    def runs_list():
        return _runs_page()

    # ── сбор расписания — экстренно (владелец 06.10, app/emergency.py) ───────
    # своей логики у кнопок нет: они зовут то же, что заявка и сторож

    def emergency_status() -> dict:
        conn = db.connect()
        try:
            return emergency.status(conn)
        finally:
            conn.close()
    app.jinja_env.globals["emergency_status"] = emergency_status

    def _emergency(action, *args):
        conn = db.connect()
        try:
            return action(conn, *args)
        finally:
            conn.close()

    @app.route("/crawl/emergency/order", methods=["POST"])
    def emergency_order():
        verify_csrf()
        try:
            days = int(request.form.get("days", ""))
        except ValueError:
            abort(400)
        if days not in emergency.ORDER_DAYS:
            abort(400)
        res = _emergency(emergency.order, days, request.form.get("force") == "1")
        if res["refused"]:
            # почему не ушёл — и кнопка «Всё равно заказать» рядом
            return _runs_page(refused={"days": days, "words": res["words"]})
        flash(res["words"], "ok" if res["ok"] else "error")
        return redirect(url_for("runs_list"))

    @app.route("/crawl/emergency/unmark", methods=["POST"])
    def emergency_unmark():
        verify_csrf()
        ok, words = _emergency(emergency.unmark)
        flash(words, "ok" if ok else "error")
        return redirect(url_for("runs_list"))

    @app.route("/crawl/emergency/cancel", methods=["POST"])
    def emergency_cancel():
        verify_csrf()
        run_id = (request.form.get("run_id") or "").strip()
        if run_id and not re.fullmatch(r"\d{1,20}", run_id):
            abort(400)
        ok, words = _emergency(emergency.cancel, run_id)
        flash(words, "ok" if ok else "error")
        return redirect(url_for("runs_list"))

    @app.route("/crawl/emergency/github", methods=["POST"])
    def emergency_github():
        verify_csrf()
        return _runs_page(gh=_emergency(emergency.github))

    @app.route("/crawl/emergency/reset", methods=["POST"])
    def emergency_reset():
        verify_csrf()
        ok, words = _emergency(emergency.reset)
        flash(words, "ok" if ok else "error")
        return redirect(url_for("runs_list"))

    @app.route("/other")
    def other_list():
        """Вкладка «Other Sport» (владелец 03.10): всё, что сайты дают в
        прямом эфире, но это не футбол/баскетбол/теннис — отдельным
        списком по дням, с фильтром по виду спорта. На витрину не идёт."""
        group = (request.args.get("sport") or "").strip()
        now = datetime.now().strftime("%Y-%m-%dT%H:%M")
        conn = db.connect()
        try:
            db.init_db(conn)
            groups = conn.execute(
                "SELECT sport_group, COUNT(*) AS n FROM other_sport "
                "WHERE start_kyiv >= ? GROUP BY sport_group "
                "ORDER BY n DESC, sport_group", (now,)).fetchall()
            sql = ("SELECT sport_group, word, domain, channel, title, league, "
                   "start_kyiv FROM other_sport WHERE start_kyiv >= ?")
            params: list = [now]
            if group:
                sql += " AND sport_group = ?"
                params.append(group)
            rows = conn.execute(sql + " ORDER BY start_kyiv, sport_group, channel "
                                "LIMIT 2000", params).fetchall()
        finally:
            conn.close()
        days: dict[str, list] = {}
        for r in rows:
            days.setdefault(r["start_kyiv"][:10], []).append(r)
        return render_template("other.html", groups=groups, days=days,
                               group=group, total=sum(g["n"] for g in groups))

    # ── настройки и ключи API ────────────────────────────────────────────────

    @app.route("/runs/<int:run_id>/failed")
    def run_failed(run_id: int):
        """Кто не пропустил обход в этом прогоне — с правкой адреса на месте.

        Владелец 09.09: «failed на витрине должно быть кликабельно и вести
        на страницу, где видно, какие сайты не пропустили обход, и там их
        можно отредактировать».
        """
        conn = db.connect()
        try:
            run = conn.execute(
                "SELECT id, finished_at, window_days, sources_ok, "
                "sources_failed, rows_found, events_upserted, log "
                "FROM runs WHERE id = ?", (run_id,)).fetchone()
            if run is None:
                flash("Такого прогона нет.", "error")
                return redirect(url_for("runs_list"))
            run = dict(run)
            run["what"] = health._what(run)
            import json as _json
            try:
                log = _json.loads(run["log"] or "{}") or {}
            except (ValueError, TypeError):
                log = {}
            fails = log.get("сбои") or {}
            why = log.get("сбои_почему") or {}
            # кто ходил на сайты: обычные прогоны — сеть GitHub Actions,
            # серверный сбор подписан «сервер …» (владелец 20.09: отчёт
            # должен прямо называть, кому сайт не отдал расписание)
            run["collector"] = log.get("кто") or "сеть GitHub"
            rows = []
            for domain, count in sorted(fails.items(), key=lambda kv: -kv[1]):
                # домен в логе записан без «www», в базе бывает по-разному
                src = conn.execute(
                    "SELECT id, domain, country, base_url, status, notes, "
                    "protection, last_success, selector_config FROM sources "
                    "WHERE domain = ? OR domain = ?",
                    (domain, "www." + domain)).fetchone()
                row = dict(src) if src else {"id": None, "domain": domain,
                                             "country": "", "base_url": "",
                                             "status": "", "notes": "",
                                             "protection": "",
                                             "last_success": ""}
                config = _json.loads(row.pop("selector_config", None)
                                     or "{}") or {}
                row["by_server"] = bool(config.get("by_server"))
                # «переведён на сервер автоматически 13.10» / «не дался
                # GitHub 2 сбора подряд» (схема сбоев, шаг 11, П5)
                from . import site_move
                row["moved"] = site_move.mark(config)
                row["why"] = why.get(domain, "")
                row["fails"] = count
                rows.append(row)
            probe = (db.get_setting(conn, "url_probe_result") or "").split("|")
            probe = {"when": probe[0], "what": probe[1]} if len(probe) == 2 else None
            return render_template("run_failed.html", run=run, rows=rows,
                                   probe=probe)
        finally:
            conn.close()

    @app.route("/settings", methods=["GET", "POST"])
    def settings_page():
        conn = db.connect()
        try:
            if request.method == "POST":
                verify_csrf()
                for sport in store.GRACE_MINUTES:
                    value = request.form.get(f"grace_{sport}", "").strip()
                    if value.isdigit() and 0 < int(value) <= 24 * 60:
                        db.set_setting(conn, f"grace_{sport}", value)
                flash("Сохранено.", "ok")
                return redirect(url_for("settings_page"))
            graces = store.grace_map(conn)
            keys = conn.execute("SELECT id, key, note, revoked, created_at "
                                "FROM api_keys ORDER BY id DESC").fetchall()
        finally:
            conn.close()
        return render_template("settings.html", graces=graces, keys=keys,
                               api_open=API_OPEN)

    # адреса «/settings/github-token» больше нет (аудит 13.11.2026): ключ
    # GitHub в базу не кладётся и сайтом не принимается (`trigger._token`)

    @app.route("/settings/apikey", methods=["POST"])
    def apikey_action():
        verify_csrf()
        conn = db.connect()
        try:
            if request.form.get("action") == "revoke":
                conn.execute("UPDATE api_keys SET revoked = 1 WHERE id = ?",
                             (request.form.get("id", 0),))
                conn.commit()
                flash("Ключ отозван.", "ok")
            else:
                new_key = secrets.token_urlsafe(24)
                conn.execute("INSERT INTO api_keys (key, note) VALUES (?, ?)",
                             (new_key, request.form.get("note", "").strip()))
                conn.commit()
                flash("Ключ выдан — скопируйте его из таблицы.", "ok")
        finally:
            conn.close()
        return redirect(url_for("settings_page"))

    # ── очередь названий ─────────────────────────────────────────────────────

    @app.route("/channels")
    def channels_list():
        """Каналы словаря: имя+страна, их сайты и алиасы (этап 6)."""
        # `q` только подставляется в поле: список сужает браузер по мере
        # ввода (`_poisk.html`, владелец 30.12.2026), сервер отдаёт все каналы
        q = (request.args.get("q") or "").strip()
        conn = db.connect()
        try:
            rows = [dict(r) for r in conn.execute(
                "SELECT c.id, c.canonical_name AS name, c.country, "
                " (SELECT GROUP_CONCAT(DISTINCT s.domain) FROM channel_aliases a"
                "   JOIN sources s ON s.id = a.source_id"
                "   WHERE a.channel_id = c.id) AS sources, "
                " (SELECT GROUP_CONCAT(DISTINCT a.alias) FROM channel_aliases a"
                "   WHERE a.channel_id = c.id AND a.alias != c.canonical_name)"
                "   AS aliases, "
                # канал «в обходе», если он в списке поканального источника
                # ЛИБО его даёт живой сеточный сайт (tvarenasport и родня
                # отдают все каналы одной страницей, у них списка нет —
                # столбец врал «нет» на живых каналах, поймано 06.09)
                " (EXISTS(SELECT 1 FROM source_channels sc"
                "   WHERE sc.channel_id = c.id AND sc.include = 1)"
                "  OR EXISTS(SELECT 1 FROM channel_aliases a"
                "   JOIN sources s ON s.id = a.source_id"
                "   WHERE a.channel_id = c.id AND s.enabled = 1"
                "   AND s.role = 'schedule')) AS included "
                "FROM channels c ORDER BY c.canonical_name COLLATE NOCASE")]
        finally:
            conn.close()
        return render_template("channels.html", rows=rows, q=q)

    @app.route("/channels/<int:channel_id>/rename", methods=["POST"])
    def channel_rename(channel_id: int):
        """Переименовать канал прямо в списке (просьба владельца 09.09:
        «каналы редактировать я не могу»). Правится то, что видно на витрине:
        имя и приставка страны (пустая приставка — бейдж без «BG|»). Имена
        сайтов (алиасы) не трогаем — по ним обход узнаёт канал."""
        verify_csrf()
        name = (request.form.get("name") or "").strip()
        country = (request.form.get("country") or "").strip().upper()[:6]
        back = request.referrer or url_for("channels_list")
        if not name:
            flash("Пустое имя — не сохранил.", "error")
            return redirect(back)
        conn = db.connect()
        try:
            row = conn.execute("SELECT canonical_name, country FROM channels "
                               "WHERE id = ?", (channel_id,)).fetchone()
            if row is None:
                flash("Канала нет.", "error")
                return redirect(back)
            if row["canonical_name"] == name and (row["country"] or "") == country:
                return redirect(back)
            # канал опознаётся парой (имя, страна) — тёзку из своей же страны
            # заводить нельзя, иначе отметки разъедутся по двум записям
            twin = conn.execute(
                "SELECT id FROM channels WHERE canonical_name = ? AND "
                "IFNULL(country,'') = ? AND id <> ?",
                (name, country, channel_id)).fetchone()
            if twin:
                flash(f"«{name}» ({row['country'] or '—'}) уже есть — "
                      f"канал #{twin['id']}. Имя должно быть своё.", "error")
                return redirect(back)
            # `custom_name` — метка «имя правил владелец»: витрина покажет
            # его как есть, без приставки страны (правило владельца 09.09)
            conn.execute("UPDATE channels SET canonical_name = ?, country = ?, "
                         "custom_name = 1 WHERE id = ?",
                         (name, country or None, channel_id))
            # прежнее имя остаётся алиасом: старые связки не теряются.
            # `INSERT OR IGNORE` тут не спасает от дубля — уникальность в
            # таблице по паре (алиас, сайт), а у ручного алиаса сайта нет
            already = conn.execute(
                "SELECT 1 FROM channel_aliases WHERE channel_id = ? AND "
                "alias = ?", (channel_id, row["canonical_name"])).fetchone()
            if not already:
                conn.execute("INSERT INTO channel_aliases (channel_id, alias) "
                             "VALUES (?, ?)", (channel_id, row["canonical_name"]))
            conn.commit()
            flash(f"«{row['canonical_name']}» → «{name}»"
                  f"{' (' + country + ')' if country else ' (без приставки страны)'}.",
                  "ok")
        finally:
            conn.close()
        return redirect(back)

    @app.route("/names")
    def moderation_list():
        """Страница «Названия»: вопросы программы владельцу. Что показать у
        каждого вопроса и какими словами — `app/names_page.py`."""
        conn = db.connect()
        try:
            kind = request.args.get("kind", "")
            if kind not in dictionary.KINDS:
                kind = ""
            # ?focus=<номер> — пришли с витрины по оранжевой строке игры:
            # эта запись идёт первой и подсвечивается (просьба владельца 10.09)
            focus = request.args.get("focus", type=int) or 0
            отложенные = request.args.get("later") == "1"
            # вкладка «Отсеянные»: закрытое без ответа — рукой или чисткой;
            # всё видно и возвращается кнопкой (условие владельца 15.09)
            отсеянные = request.args.get("rejected") == "1"
            # что программа ответила сама за неделю (06.10)
            сама = request.args.get("auto") == "1"
            if отсеянные:
                rows = dictionary.skipped_items(conn, kind)
                note = names_page.REJECTED_NOTE
            elif сама:
                rows = dictionary.auto_answered(conn, kind)
                note = names_page.AUTO_NOTE
            else:
                rows = dictionary.open_items(conn, kind, first=focus,
                                             later=отложенные)
                note = (names_page.LATER_NOTE if отложенные
                        else names_page.tab_note(kind))
            # Поиск по мере ввода (`_poisk.html`) видит только то, что на
            # странице; вкладка показывает не всё (лимит выборки) — говорим
            # об этом прямо: `cut` = сколько вопросов на самом деле.
            счёт = dictionary.counts(conn)
            if отсеянные:
                всего = dictionary.skipped_count(conn, kind)
            elif сама:
                всего = 0
            elif отложенные:
                всего = dictionary.later_count(conn)
            else:
                всего = счёт.get(kind, 0) if kind else sum(счёт.values())
            return render_template("moderation.html",
                                   rows=names_page.describe(conn, rows),
                                   q=(request.args.get("q") or "").strip(),
                                   cut=всего if всего > len(rows) else 0,
                                   later=отложенные, rejected=отсеянные,
                                   auto=сама, note=note,
                                   tabs=names_page.TABS,
                                   later_count=dictionary.later_count(conn),
                                   rejected_count=dictionary.skipped_count(
                                       conn, kind),
                                   auto_count=len(dictionary.auto_answered(
                                       conn, kind)),
                                   counts=dictionary.counts(conn), kind=kind,
                                   focus=focus,
                                   # куда вернуться: якорь строки витрины,
                                   # чтобы не листать расписание заново
                                   back=re.sub(r"[^a-zA-Z0-9]", "",
                                               request.args.get("back", ""))[:16])
        finally:
            conn.close()

    @app.route("/names/clear", methods=["POST"])
    def moderation_clear():
        """Кнопка «Очистить список»: стереть открытые строки «Вид спорта».

        Именно стереть, а не заблокировать (владелец 15.09): игры не
        запоминаются, и если матч ещё в сетке и всё ещё непонятен —
        следующий обход принесёт строку заново."""
        verify_csrf()
        conn = db.connect()
        try:
            стёрто = dictionary.clear_open(conn, "sport")
            flash(f"Список очищен: убрано строк — {стёрто}. Ничего не "
                  "заблокировано: непонятные матчи вернутся со следующим "
                  "обходом.", "ok")
        finally:
            conn.close()
        return redirect(url_for("moderation_list", kind="sport"))

    @app.route("/names/<int:item_id>", methods=["POST"])
    def moderation_resolve(item_id: int):
        verify_csrf()
        conn = db.connect()
        try:
            # запись ДО ответа: строка «Запомнено: …» называет её как была
            item = conn.execute("SELECT * FROM moderation WHERE id = ?",
                                (item_id,)).fetchone()
            action = request.form.get("action", "")
            answer = request.form.get("canonical", "").strip()
            if item is None:
                flash(f"Вопроса №{item_id} уже нет.", "error")
            elif action == "skip":
                dictionary.skip(conn, item_id)
                flash(names_page.result_message(item, action), "ok")
            elif action == "later":
                dictionary.later(conn, item_id)
                flash(names_page.result_message(item, action), "ok")
            elif action == "reopen":
                dictionary.back_to_open(conn, item_id)
                flash(names_page.result_message(item, action), "ok")
            else:
                try:
                    dictionary.resolve(conn, item_id, answer,
                                       request.form.get("country", "").strip())
                    flash(names_page.result_message(item, "answer", answer),
                          "ok")
                except (ValueError, LookupError) as e:
                    flash(str(e) if str(e) != "пустое название" else
                          "Впишите название в поле — пустое не сохраняется.",
                          "error")
        finally:
            conn.close()
        return redirect(request.referrer or url_for("moderation_list"))

    return app
