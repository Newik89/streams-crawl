# -*- coding: utf-8 -*-
"""Сторож ночной полной копии (книга 194; слово владельца 06.12.2026: «сторож
ночной копии — тревога, если копии нет 3 суток»).

Ночную копию снимает сценарий сервера `/root/streams-offsite.sh` (cron, 23:00):
база, данные и код уходят в закрытый репозиторий GitHub. Свой провал сценарий
кричит сам. Но если он не запустился вовсе (сломан cron, файл стёрт, повис на
замке) — молчит и он: 16–18.10 копии не было три ночи, и заметили это по дате
копии на компьютере владельца. Этот сторож смотрит с другой стороны — когда
копия УШЛА в последний раз.

Правила:

  К1. сценарий копии после удачной отправки на GitHub ставит отметку
      (`done`, настройка `OK_KEY`);
  К2. отметки ещё нет (правило только выложено) — отсчёт идёт от первой
      проверки сторожа (`SINCE_KEY`): у сценария есть `SILENT_DAYS` суток;
  К3. от последней отметки (К1, а без неё К2) прошло `SILENT_DAYS` суток
      или больше — ТРЕВОГА (строка в «Прогоны», оттуда письмо владельцу —
      `app/alarm_mail.py`);
  К4. тревога — не чаще раза в `REPEAT_HOURS` часов (`ALARM_KEY`), пока
      копия не уйдёт; ушла — память тревоги стирается (`done`).

Проверку (`check`) зовёт `scripts/crawl_watch.py` каждые 15 минут. В сеть она
не ходит: читает и пишет только настройки базы.
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timedelta

from . import db, watch

#: К3: копии нет столько суток — тревога (слово владельца 06.12.2026)
SILENT_DAYS = 3
#: К4: повтор тревоги — не чаще, часов
REPEAT_HOURS = 24
#: К1: когда копия в последний раз ушла на GitHub (`watch.when`, UTC)
OK_KEY = "offsite_copy_ok"
#: К2: с какого мгновения сторож ждёт первую отметку
SINCE_KEY = "offsite_copy_since"
#: К4: когда о молчании копии кричали в последний раз
ALARM_KEY = "offsite_copy_alarm"
#: подпись строки в «Прогонах» — та же, что у тревог самого сценария копии
WHO = "копия"


def done(conn: sqlite3.Connection, now: datetime | None = None) -> None:
    """К1: копия ушла — отметка успеха; память тревоги стирается (К4).
    Зовёт сценарий копии сервера после удачной отправки на GitHub."""
    now = now or datetime.now(watch.KYIV)
    db.set_setting(conn, OK_KEY, watch.when(now))
    if db.get_setting(conn, ALARM_KEY):
        db.set_setting(conn, ALARM_KEY, "")


def check(conn: sqlite3.Connection, now: datetime) -> str:
    """Одна проверка: текст ТРЕВОГИ или пустая строка. Сама в «Прогоны» не
    пишет — строку кладёт тот, кто зовёт (`watch.note`)."""
    last = watch.moment(db.get_setting(conn, OK_KEY))
    known = last is not None
    if last is None:                                                  # К2
        last = watch.moment(db.get_setting(conn, SINCE_KEY))
        if last is None:
            db.set_setting(conn, SINCE_KEY, watch.when(now))
            return ""
    silent = watch.utc(now) - last
    if silent < timedelta(days=SILENT_DAYS):                          # К3
        return ""
    cried = watch.moment(db.get_setting(conn, ALARM_KEY))
    if cried is not None and watch.utc(now) - cried < timedelta(hours=REPEAT_HOURS):
        return ""                                                     # К4
    db.set_setting(conn, ALARM_KEY, watch.when(now))
    суток = silent.days
    if known:
        return (f"ТРЕВОГА — ночной полной копии нет {суток} суток: последняя ушла на "
                f"GitHub {watch.dhm(last)} (журнал /var/log/streams-offsite.log)")
    return (f"ТРЕВОГА — ночной полной копии нет {суток} суток: с {watch.dhm(last)} "
            f"сценарий копии не поставил ни одной отметки об удаче "
            f"(журнал /var/log/streams-offsite.log)")
