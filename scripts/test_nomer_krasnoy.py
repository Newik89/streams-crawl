# -*- coding: utf-8 -*-
"""Книга 222: постоянный номер у красной строки витрины.

Слово владельца 20.12.2026 (жалоба на красную строку «Сельта Фортуна —
Эльденсе»): «почему у игры нет id, чтоб была возможность просто написать id,
как у всех игр, для разбора проблемы»; «да, номер у красных строк делай».

Правила — в шапке `app/unconfirmed.py` (Н1–Н4). Здесь на каждое — проверка:

  * Н1: номер выдаётся при первом попадании в список, счётчик только растёт,
    на витрине стоит «#К<номер>» с классом копирования, как у игр;
  * Н2: следующий сбор номер не меняет; строка ушла и вернулась — номер
    тот же; удаление строки владельцем номеров других строк не трогает;
    память держится `NUMBER_KEEP_DAYS` суток и потом чистится, а номер
    вычищенной строки заново не выдаётся;
  * Н3: сайт сдвинул время в пределах дня — номер переехал; та же пара в
    другой день — другая строка, свой номер;
  * Н4: строка, записанная в список до появления номеров, получает номер
    при первом показе, и он сохраняется;
  * испорченная настройка номеров не роняет витрину.

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_nomer_krasnoy.py
"""

from __future__ import annotations

import json
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="nomer-krasnoy-"))
(TMP / "visits").mkdir()
os.environ.update(STREAMS_DB=str(TMP / "test.db"),
                  STREAMS_ADMIN_PASSWORD="adm-test-1",
                  STREAMS_FRIEND_PASSWORD="fr-test-1", SECRET_KEY="k" * 32,
                  STREAMS_VISITS_DIR=str(TMP / "visits"))
os.environ.pop("STREAMS_LOCAL", None)

from app import db, unconfirmed, visits, web  # noqa: E402

visits.write = lambda *a, **k: None
db.init_db()
app = web.create_app()

passed, failed = 0, []


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print("  ✔", name)
    else:
        failed.append(name)
        print("  ✖", name, extra)


# даты — от сегодняшнего дня, чтобы тест не протух
СЕЙЧАС = datetime.now().replace(second=0, microsecond=0)
ЗАВТРА = (СЕЙЧАС + timedelta(days=1)).replace(hour=19, minute=0)
ПОСЛЕЗАВТРА = ЗАВТРА + timedelta(days=1)
D1, D2 = ЗАВТРА.strftime("%Y-%m-%d"), ПОСЛЕЗАВТРА.strftime("%Y-%m-%d")


def T(когда: datetime) -> str:
    return когда.strftime("%Y-%m-%dT%H:%M")


def строка(дом, гости, когда, канал="МАТЧ! Футбол 1 (HD)", домен="ntvplus.tv",
           лига="Сегунда"):
    return {"домен": домен, "канал": канал, "home": дом, "away": гости,
            "league": лига, "start_kyiv": T(когда), "raw_title": "",
            "url": "", "виды": ["B", "F"]}


def сбор(красные, дни=(D1, D2), сайты=("ntvplus.tv",)):
    return {"без_эталона": красные,
            "games": [{"start_kyiv": f"{d}T12:00"} for d in дни],
            "разобрано": {s: 5 for s in сайты}}


def номера(conn, когда=None) -> dict[str, str]:
    """{хозяева: номер на витрине} — как отдаёт `unconfirmed.shown`."""
    return {r["home"]: r["number"] for r in unconfirmed.shown(conn, когда or СЕЙЧАС)}


conn = db.connect()
СЕЛЬТА = строка("Сельта Фортуна", "Эльденсе", ЗАВТРА)
РОМА = строка("Roma", "Lazio", ПОСЛЕЗАВТРА)
МИЛАН = строка("Milan", "Inter", ПОСЛЕЗАВТРА)

print("Н1. Номер выдаётся при первом попадании в список")
unconfirmed.after_import(conn, сбор([СЕЛЬТА, РОМА]), СЕЙЧАС)
первые = номера(conn)
check("у обеих строк номера с буквой «К», разные",
      sorted(первые.values()) == ["К1", "К2"], первые)
check("якорь строки на странице — тоже по номеру",
      sorted(r["id"] for r in unconfirmed.shown(conn, СЕЙЧАС)) == ["u1", "u2"])

print("Н2. Номер не меняется от сбора к сбору")
unconfirmed.after_import(conn, сбор([РОМА, СЕЛЬТА]), СЕЙЧАС)
check("тот же сбор ещё раз (строки в другом порядке) — номера те же",
      номера(conn) == первые, номера(conn))
unconfirmed.after_import(conn, сбор([СЕЛЬТА, РОМА, МИЛАН]), СЕЙЧАС)
check("пришла третья строка — у прежних номера те же, у новой следующий",
      номера(conn) == dict(первые, Milan="К3"), номера(conn))
unconfirmed.after_import(conn, сбор([РОМА, МИЛАН]), СЕЙЧАС)
check("строка ушла из списка (сбор её красной не назвал)",
      "Сельта Фортуна" not in номера(conn))
unconfirmed.after_import(conn, сбор([СЕЛЬТА, РОМА, МИЛАН]), СЕЙЧАС)
check("…и вернулась следующим сбором — с прежним номером",
      номера(conn) == dict(первые, Milan="К3"), номера(conn))
unconfirmed.remove(conn, unconfirmed.key(РОМА))
check("владелец удалил строку — номера остальных не сдвинулись",
      номера(conn) == {"Сельта Фортуна": первые["Сельта Фортуна"], "Milan": "К3"},
      номера(conn))
unconfirmed.after_import(conn, сбор([СЕЛЬТА, РОМА, МИЛАН,
                                     строка("Ajax", "PSV", ПОСЛЕЗАВТРА)]), СЕЙЧАС)
check("новая строка после удаления берёт следующий номер, а не освободившийся",
      номера(conn).get("Ajax") == "К4", номера(conn))

print("Н3. Сайт сдвинул время в пределах дня — номер переезжает")
СДВИГ = строка("Сельта Фортуна", "Эльденсе", ЗАВТРА + timedelta(minutes=30))
unconfirmed.after_import(conn, сбор([СДВИГ, МИЛАН]), СЕЙЧАС)
check("та же пара, тот же день, другое время — номер прежний",
      номера(conn).get("Сельта Фортуна") == первые["Сельта Фортуна"], номера(conn))
check("прежний ключ из памяти ушёл — номер у одной строки",
      unconfirmed.key(СЕЛЬТА) not in unconfirmed._load_numbers(conn)["keys"])
ДРУГОЙ_ДЕНЬ = строка("Сельта Фортуна", "Эльденсе", ПОСЛЕЗАВТРА)
unconfirmed.after_import(conn, сбор([СДВИГ, ДРУГОЙ_ДЕНЬ, МИЛАН]), СЕЙЧАС)
оба = sorted(r["number"] for r in unconfirmed.shown(conn, СЕЙЧАС)
             if r["home"] == "Сельта Фортуна")
check("та же пара в другой день — другая строка, свой номер",
      оба == sorted([первые["Сельта Фортуна"], "К5"]), оба)

print("Н1 на витрине: номер виден и копируется, как у игр")
админ = app.test_client()
админ.post("/login", data={"password": "adm-test-1"})
страница = админ.get("/schedule").get_data(as_text=True)
красные = re.findall(r'<tr id="g(u\d+)" class="game unconfirmed".*?</tr>', страница, re.S)
check("красные строки на странице есть, якоря — по номерам",
      sorted(красные) == sorted(r["id"] for r in unconfirmed.shown(conn)), красные)
ряд = re.search(r'<tr id="gu1" class="game unconfirmed".*?</tr>', страница, re.S)
check("в строке стоит номер «#К1» с классом копирования (`gid copy`)",
      bool(ряд) and re.search(r'<span class="gid copy"[^>]*>#К1</span>', ряд.group(0)),
      ряд.group(0)[:300] if ряд else "строки нет")
check("кнопка «удалить» у красной строки на месте",
      bool(ряд) and 'class="unc-del"' in ряд.group(0))
гость = app.test_client().get("/schedule").get_data(as_text=True)
check("гость не видит ни красной строки, ни её номера",
      "#К1<" not in гость and "unconfirmed\"" not in гость)

print("Н2. Память номеров: срок и чистка")
память = unconfirmed._load_numbers(conn)
ПОТОМ = ПОСЛЕЗАВТРА + timedelta(days=5)
unconfirmed.after_import(conn, сбор([]), ПОТОМ)
check("через пять дней строк в списке нет, а номера ещё в памяти",
      unconfirmed.shown(conn, ПОТОМ) == []
      and unconfirmed._load_numbers(conn)["keys"] == память["keys"])
ДАВНО = ПОСЛЕЗАВТРА + timedelta(days=unconfirmed.NUMBER_KEEP_DAYS + 1)
unconfirmed.after_import(conn, сбор([]), ДАВНО)
после = unconfirmed._load_numbers(conn)
check(f"через {unconfirmed.NUMBER_KEEP_DAYS} суток после игры память вычищена",
      после["keys"] == {}, после)
check("счётчик после чистки не откатился — старые номера заново не выдаются",
      после["next"] == память["next"], после)
НОВАЯ = строка("Porto", "Braga", ДАВНО + timedelta(days=1))
unconfirmed.after_import(conn, сбор([НОВАЯ], дни=(T(ДАВНО + timedelta(days=1))[:10],)), ДАВНО)
check("следующая красная строка берёт следующий номер",
      номера(conn, ДАВНО) == {"Porto": f"К{память['next']}"}, номера(conn, ДАВНО))

print("Н4. Строка без номера (список записан до появления номеров)")
conn.execute("DELETE FROM settings WHERE key = ?", (unconfirmed.NUMBERS_KEY,))
conn.commit()
до = номера(conn, ДАВНО)
check("при первом показе строка получила номер", до == {"Porto": "К1"}, до)
check("…и второй показ даёт тот же номер (номер сохранён)",
      номера(conn, ДАВНО) == до
      and unconfirmed._load_numbers(conn)["keys"] == {unconfirmed.key(НОВАЯ): 1})

print("Испорченная настройка номеров витрину не роняет")
for мусор in ("не json", "[1, 2]", '{"next": "x", "keys": [1]}',
              '{"next": 1, "keys": {"' + unconfirmed.key(НОВАЯ) + '": 7}}'):
    conn.execute("UPDATE settings SET value = ? WHERE key = ?",
                 (мусор, unconfirmed.NUMBERS_KEY))
    conn.commit()
    try:
        вышло = номера(conn, ДАВНО)
    except Exception as e:                                   # noqa: BLE001
        вышло = repr(e)
    ждём = {"Porto": "К7"} if '": 7}' in мусор else {"Porto": "К1"}
    check(f"настройка «{мусор[:24]}» — строка с номером", вышло == ждём, вышло)
check("счётчик не меньше самого большого выданного номера",
      unconfirmed._load_numbers(conn)["next"] >= 2)
память = json.loads(conn.execute(
    "SELECT value FROM settings WHERE key = ?",
    (unconfirmed.NUMBERS_KEY,)).fetchone()["value"])
check("настройка — словарь с полями next и keys",
      isinstance(память, dict) and set(память) == {"next", "keys"}, память)
conn.close()

print(f"\nпройдено: {passed}, провалено: {len(failed)}")
for name in failed:
    print("  ✖", name)
sys.exit(1 if failed else 0)
