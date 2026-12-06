# -*- coding: utf-8 -*-
"""Книга 194: сторож ночной полной копии — тревога, если копии нет 3 суток.

Слово владельца 06.12.2026. Правила К1–К4 — в шапке `app/copy_guard.py`.
Здесь на каждое — проверка:

К1. сценарий копии ставит отметку удачи (`done`), от неё идёт отсчёт;
К2. отметки ещё нет — отсчёт от первой проверки сторожа;
К3. 3 суток без копии — ТРЕВОГА, раньше — тихо;
К4. тревога не чаще раза в сутки; копия ушла — память тревоги стирается.
И подключение: `crawl_watch.copy_silence` кладёт строку в «Прогоны», почта
тревог её узнаёт, сбой проверки сторожа не роняет.

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_kopiya_storozh.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

TMP = Path(tempfile.mkdtemp(prefix="kopiya-storozh-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import alarm_mail, copy_guard, db, watch  # noqa: E402
import crawl_watch  # noqa: E402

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


#: первая проверка сторожа после выкладки правила
СТАРТ = datetime(2026, 12, 6, 12, 0, tzinfo=watch.KYIV)
ЧАС, СУТКИ = timedelta(hours=1), timedelta(days=1)


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")

    print("К2: отметки удачи ещё нет — отсчёт от первой проверки")
    conn = свежая_база()
    проверка("первая проверка — тихо", copy_guard.check(conn, СТАРТ), "")
    проверка("запомнено, с какого часа ждём", bool(db.get_setting(conn, copy_guard.SINCE_KEY)),
             True)
    проверка("через 2 суток 23 часа — тихо",
             copy_guard.check(conn, СТАРТ + 3 * СУТКИ - ЧАС), "")
    проверка("начало отсчёта вторая проверка не сдвинула",
             watch.moment(db.get_setting(conn, copy_guard.SINCE_KEY)), watch.utc(СТАРТ))

    print("К3: трое суток без копии — ТРЕВОГА")
    words = copy_guard.check(conn, СТАРТ + 3 * СУТКИ)
    проверка("ровно через 3 суток — тревога", words.startswith("ТРЕВОГА — ночной полной "
                                                            "копии нет 3 суток"), True)
    проверка("сказано, что отметок не было вовсе и с какого часа",
             ("ни одной отметки" in words, "06.12 12:00" in words), (True, True))

    print("К4: тревога не чаще раза в сутки")
    проверка("через час — молчит", copy_guard.check(conn, СТАРТ + 3 * СУТКИ + ЧАС), "")
    проверка("через 23 часа — молчит",
             copy_guard.check(conn, СТАРТ + 4 * СУТКИ - ЧАС), "")
    words = copy_guard.check(conn, СТАРТ + 4 * СУТКИ)
    проверка("через сутки — снова, уже «4 суток»", "копии нет 4 суток" in words, True)

    print("К1: сценарий копии поставил отметку удачи")
    ушла = СТАРТ + 4 * СУТКИ + 11 * ЧАС          # 10.12 23:00
    copy_guard.done(conn, ушла)
    проверка("отметка записана", watch.moment(db.get_setting(conn, copy_guard.OK_KEY)),
             watch.utc(ушла))
    проверка("память тревоги стёрта", db.get_setting(conn, copy_guard.ALARM_KEY), "")
    проверка("сразу после копии — тихо", copy_guard.check(conn, ушла + ЧАС), "")
    проверка("копии каждую ночь — тихо и через неделю",
             [copy_guard.done(conn, ушла + n * СУТКИ)
              or copy_guard.check(conn, ушла + n * СУТКИ + 12 * ЧАС) for n in range(1, 8)],
             [""] * 7)
    последняя = ушла + 7 * СУТКИ                  # 17.12 23:00
    проверка("2 суток 23 часа после последней — тихо",
             copy_guard.check(conn, последняя + 3 * СУТКИ - ЧАС), "")
    words = copy_guard.check(conn, последняя + 3 * СУТКИ)
    проверка("3 суток после последней — тревога с её временем",
             (words.startswith("ТРЕВОГА — ночной полной копии нет 3 суток"),
              "последняя ушла на GitHub 17.12 23:00" in words), (True, True))
    words = copy_guard.check(conn, последняя + 5 * СУТКИ + ЧАС)
    проверка("копии всё нет — через двое суток «5 суток»", "копии нет 5 суток" in words, True)
    copy_guard.done(conn, последняя + 6 * СУТКИ)
    проверка("копия ушла — тревоги кончились",
             copy_guard.check(conn, последняя + 6 * СУТКИ + ЧАС), "")
    conn.close()

    print("Подключение к сторожу (каждые 15 минут)")
    conn = свежая_база()
    db.set_setting(conn, copy_guard.OK_KEY, watch.when(datetime.now(watch.KYIV) - 4 * СУТКИ))
    crawl_watch.copy_silence(conn)
    rows = [json.loads(r[0]) for r in conn.execute("SELECT log FROM runs")]
    проверка("строка в «Прогонах» одна, от имени «копия»",
             [r.get("кто") for r in rows], ["копия"])
    проверка("в ней ТРЕВОГА — почта тревог её узнаёт",
             alarm_mail.WORD in (rows[0].get("режим") if rows else ""), True)
    crawl_watch.copy_silence(conn)
    проверка("вторая проверка подряд строку не повторяет",
             conn.execute("SELECT COUNT(*) FROM runs").fetchone()[0], 1)
    conn.close()
    conn = свежая_база()
    conn.close()
    try:
        crawl_watch.copy_silence(conn)        # база закрыта — проверка упадёт внутри
        упал = False
    except Exception:                         # noqa: BLE001
        упал = True
    проверка("сбой проверки копии сторожа заказов не роняет", упал, False)

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    raise SystemExit(main())
