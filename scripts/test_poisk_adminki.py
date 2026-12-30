# -*- coding: utf-8 -*-
r"""Поиск по мере ввода в админке: «Каналы», «Источники», «Названия»
(владелец 30.12.2026: «три страницы», по образцу Sport Streams).

Список сужает браузер (`app/templates/_poisk.html`), поэтому проверяется:

1. сервер отдаёт на страницу ВСЕ строки, даже когда в адресе есть `?q=` —
   иначе браузеру нечего сужать, а запрос из двух слов давал бы пустую
   страницу; запрос из адреса подставлен в поле;
2. на странице есть поле поиска и сам скрипт, кнопки «Искать» больше нет;
3. «Источники»: ссылки сайта и полное название лежат в строке (поиск по
   ссылке не пропал), списки-фильтры по-прежнему применяет сервер;
4. «Названия»: поле есть на вкладке; если вкладка показывает не всё,
   об этом сказано;
5. сами правила поиска П2 и П3 — функции из `_poisk.html` выполняются
   в Node (тот же код, что уходит в браузер).

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_poisk_adminki.py

Выход 0 — все проверки зелёные.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="poisk-adminki-test-"))
(TMP / "visits").mkdir()
os.environ.update(STREAMS_DB=str(TMP / "test.db"),
                  STREAMS_ADMIN_PASSWORD="adm-test-1", SECRET_KEY="k" * 32,
                  STREAMS_VISITS_DIR=str(TMP / "visits"))
os.environ.pop("STREAMS_LOCAL", None)

from app import db, visits, web  # noqa: E402

visits.write = lambda *a, **k: None          # журнал в тесте не пишем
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


def sql(query, args=()):
    conn = db.connect()
    try:
        cur = conn.execute(query, args)
        conn.commit()
        return cur.lastrowid
    finally:
        conn.close()


# ── данные ───────────────────────────────────────────────────────────────────
nova = sql("INSERT INTO sources (domain, name, base_url, country, role) VALUES "
           "('nova.bg', 'Nova — телепрограма', 'https://nova.bg/', 'BG', 'schedule')")
sql("INSERT INTO source_urls (source_id, url) VALUES (?, ?)",
    (nova, "https://nova.bg/schedule/novasport"))
tele = sql("INSERT INTO sources (domain, name, base_url, country, role) VALUES "
           "('teleman.pl', 'Teleman', 'https://teleman.pl/', 'PL', 'schedule')")
sql("INSERT INTO source_urls (source_id, url) VALUES (?, ?)",
    (tele, "https://www.teleman.pl/program-tv/stacje/Polsat-Sport-1"))
for name, slug, country in (("Nova Sport", "nova-sport-bg", "BG"),
                            ("Polsat Sport 1", "polsat-sport-1-pl", "PL"),
                            ("Arena Sport 1", "arena-sport-1-rs", "RS")):
    sql("INSERT INTO channels (canonical_name, slug, country) VALUES (?, ?, ?)",
        (name, slug, country))
for i in range(205):
    sql("INSERT INTO moderation (kind, raw_value, suggestion) VALUES "
        "('team', ?, '')", (f"Komanda {i:03d}",))
sql("INSERT INTO moderation (kind, raw_value, suggestion) VALUES "
    "('league', 'Ekstraklasa Łódź', '')")

a = app.test_client()
a.post("/login", data={"password": "adm-test-1"})


def rows_of(page, cls):
    return len(re.findall(r'<(?:tr|div) class="%s[" ]' % cls, page))


# ── 1. «Каналы» ──────────────────────────────────────────────────────────────
print("1. «Каналы»")
page = a.get("/channels").get_data(as_text=True)
check("без запроса — все три канала", rows_of(page, "kanal") == 3,
      rows_of(page, "kanal"))
check("поле поиска по мере ввода есть", 'data-poisk="tr.kanal"' in page)
check("скрипт поиска на странице", "window.poisk" in page)
check("кнопки «Искать» больше нет", "Искать" not in page)
check("счётчик и строка «ничего не нашлось» размечены",
      "data-poisk-count" in page and "data-poisk-empty" in page)
page = a.get("/channels?q=polsat+pl").get_data(as_text=True)
check("с ?q= сервер отдаёт все каналы — сужает браузер",
      rows_of(page, "kanal") == 3, rows_of(page, "kanal"))
check("запрос из адреса подставлен в поле", 'value="polsat pl"' in page)
check("имя канала лежит в поле ввода строки (правило П1 обязательно)",
      re.search(r'<input type="text" name="name" value="Polsat Sport 1"', page)
      is not None)

# ── 2. «Источники» ───────────────────────────────────────────────────────────
print("2. «Источники»")
page = a.get("/sources").get_data(as_text=True)
check("без запроса — оба источника", rows_of(page, "istochnik") == 2,
      rows_of(page, "istochnik"))
check("поле поиска по мере ввода есть", 'data-poisk="tr.istochnik"' in page)
check("скрипт поиска на странице", "window.poisk" in page)
check("ссылка сайта лежит в строке — поиск по ссылке не пропал",
      re.search(r'data-poisk-text="[^"]*https://nova\.bg/schedule/novasport',
                page) is not None)
page = a.get("/sources?q=novasport").get_data(as_text=True)
check("с ?q= сервер отдаёт все источники — сужает браузер",
      rows_of(page, "istochnik") == 2, rows_of(page, "istochnik"))
check("запрос из адреса подставлен в поле", 'value="novasport"' in page)
sql("UPDATE sources SET enabled = 0 WHERE id = ?", (tele,))
page = a.get("/sources?enabled=1").get_data(as_text=True)
check("списки-фильтры по-прежнему применяет сервер",
      rows_of(page, "istochnik") == 1 and "nova.bg" in page
      and "<b>teleman.pl</b>" not in page, rows_of(page, "istochnik"))

# ── 3. «Названия» ────────────────────────────────────────────────────────────
print("3. «Названия»")
page = a.get("/names?kind=league&q=lodz").get_data(as_text=True)
check("поле поиска есть, запрос подставлен",
      'data-poisk="div.q"' in page and 'value="lodz"' in page)
check("скрипт поиска на странице", "window.poisk" in page)
check("вкладка, где всё помещается, — просто счётчик",
      "вопросов: 1" in page and "показаны первые" not in page)
page = a.get("/names?kind=team").get_data(as_text=True)
check("вкладка показывает не всё — об этом сказано",
      rows_of(page, "q") == 200
      and "показаны первые 200 из 205 — поиск идёт только по ним" in page,
      rows_of(page, "q"))
page = a.get("/names?later=1").get_data(as_text=True)
check("на пустой вкладке поля поиска нет", "data-poisk=" not in page)

# ── 4. правила поиска — тот же код, что уходит в браузер ─────────────────────
print("4. правила П2 и П3 (Node)")
js = re.search(r"<script>(.*?)</script>",
               (ROOT / "app/templates/_poisk.html").read_text(encoding="utf-8"),
               re.S).group(1)
cases = [
    # (текст строки, запрос, ждём)
    ("Real Madrid W  ES", "real w", True),            # П2: каждое слово
    ("Real Madrid W  ES", "w real", True),            # порядок не важен
    ("Real Madrid W  ES", "real barca", False),       # одного слова нет
    ("Widzew Łódź", "lodz", True),                    # П3: ł и значок
    ("Widzew Lodz", "ŁÓDŹ", True),                    # в обе стороны, регистр
    ("Atlético Madrid", "atletico", True),
    ("Bodø/Glimt", "bodo", True),
    ("Fenerbahçe İstanbul", "fenerbahce istanbul", True),
    ("Начало Сезона: Ёлка и Йога", "елка иога", True),
    ("nova.bg https://nova.bg/schedule/novasport", "NOVASPORT", True),
    ("Polsat Sport 1", "", True),                     # пустой запрос — всё
    ("Polsat Sport 1", "   ", True),
    ("Polsat Sport 1", "sport 2", False),
]
runner = TMP / "poisk_run.js"
runner.write_text(
    "globalThis.window = {};\n" + js + "\nconst cases = "
    + json.dumps([[t, q] for t, q, _ in cases], ensure_ascii=False) + ";\n"
    "console.log(JSON.stringify(cases.map(c => "
    "window.poisk.matches(c[0], window.poisk.words(c[1])))));\n",
    encoding="utf-8")
node = shutil.which("node")
check("Node найден (нужен, чтобы выполнить скрипт страницы)", bool(node))
if node:
    out = subprocess.run([node, str(runner)], capture_output=True,
                         text=True, encoding="utf-8")
    got = json.loads(out.stdout) if out.returncode == 0 else []
    check("скрипт выполняется без ошибок", out.returncode == 0, out.stderr[-300:])
    for (t, q, want), have in zip(cases, got or [None] * len(cases)):
        check(f"«{q}» в «{t}» → {'находит' if want else 'не находит'}",
              have is want, have)

print(f"\nпроверок: {passed + len(failed)}, зелёных: {passed}, "
      f"красных: {len(failed)}")
shutil.rmtree(TMP, ignore_errors=True)
sys.exit(1 if failed else 0)
