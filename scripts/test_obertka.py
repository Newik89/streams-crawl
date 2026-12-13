# -*- coding: utf-8 -*-
r"""Книга 214 (13.12.2026): страница-текст, скачанная браузером, приходит в
обёртке просмотрщика — обёртка снимается до разбора, для всех сайтов.

Сторож «запасное чтение» 13.12: «raspored.hrt.hr: свой разборщик не прочитал
2 стр.». Причина — не сайт: две страницы (HTV 3, 15 и 17.12) во втором заходе
скачал браузер и отдал текст в своей странице-просмотрщике. Правила В1–В3 —
в шапке `app/viewer.py`.

Часть 1 — правила по одному. Часть 2 — общий читатель страниц и счёт.
Часть 3 — живые страницы из среза `kniga/slices/sbor-671-hrt-obertka`.
Часть 4 — оба общих места правки на месте.
В сеть не ходит. Запуск: python scripts/test_obertka.py
"""
from __future__ import annotations

import sys
import tempfile
import zipfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="obertka-"))

from app import mojibake, viewer  # noqa: E402
from app.parsers import hrt_hr, kolla_tv  # noqa: E402
import kniga  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


ТЕКСТ = ('<html><head><meta name="color-scheme" content="light dark"></head><body>'
         '<pre style="word-wrap: break-word; white-space: pre-wrap;">%s</pre></body></html>')
JSON = ('<html><head><meta name="color-scheme" content="light dark"><meta charset="utf-8"></head><body>'
        '<pre>%s</pre><div class="json-formatter-container"></div></body></html>')

print("1. Правила В1–В3 (`viewer.unwrap`)")
проверка("В1: текст в обёртке — отдаётся текст, знаки возвращены из кодов",
         viewer.unwrap(ТЕКСТ % "HRT - HTV 3,&nbsp;utorak\n05:32&nbsp;Tom &amp; Jerry &lt;R&gt;\n"),
         "HRT - HTV 3,\xa0utorak\n05:32\xa0Tom & Jerry <R>\n")
проверка("В1: JSON в обёртке (две служебные строки, блок браузера после) — отдаётся JSON",
         viewer.unwrap(JSON % '{"name":"Law &amp; order"}'), '{"name":"Law & order"}')
проверка("В1: пробелы и переводы строк вокруг обёртки не мешают",
         viewer.unwrap("\n " + ТЕКСТ % "a" + "\n"), "a")
СВОЯ = "<html><head></head><body><pre>12:00 <b>Dinamo - Hajduk</b></pre></body></html>"
проверка("В2: внутри <pre> настоящий тег — это страница сайта, не трогаем", viewer.unwrap(СВОЯ), СВОЯ)
for имя, страница in (
        ("обычная страница сайта", "<html><head><title>TV</title></head><body><pre>a</pre></body></html>"),
        ("рядом с <pre> есть другое содержимое", "<html><head></head><body><h1>TV</h1><pre>a</pre></body></html>"),
        ("простой текст без обёртки", "HRT - HTV 3,\xa0utorak,\xa015.12.2026.\n\n05:32\xa0Otkrivamo Hrvatsku\n"),
        ("JSON без обёртки", '{"a": "<pre>x</pre>"}'),
        ("пустая страница", "")):
    проверка(f"В3: {имя} — как есть", viewer.unwrap(страница), страница)

print("2. Общий читатель страниц (`mojibake.read_page`) и счёт")
viewer.STATS.clear()
(TMP / "a.html").write_text(ТЕКСТ % "10:00&nbsp;Nogomet: Dinamo - Hajduk", encoding="utf-8")
(TMP / "b.html").write_text("10:00\xa0Nogomet: Dinamo - Hajduk", encoding="utf-8")
проверка("страница в обёртке читается развёрнутой", mojibake.read_page(TMP / "a.html", "site.test"),
         "10:00\xa0Nogomet: Dinamo - Hajduk")
проверка("страница без обёртки читается как есть", mojibake.read_page(TMP / "b.html", "chisto.test"),
         "10:00\xa0Nogomet: Dinamo - Hajduk")
проверка("счёт: только сайт с обёрткой; строка для журнала",
         (viewer.STATS, "site.test — 1 стр." in viewer.stats_line()), ({"site.test": 1}, True))
viewer.STATS.clear()
проверка("обёрток нет — строки в журнале нет", viewer.stats_line(), "")

print("3. Живые страницы raspored.hrt.hr (сбор #671, 13.12.2026): HTV 3 на 15 и 17.12")
СРЕЗ = "sbor-671-hrt-obertka"
ИМЯ = "raspored.hrt.hr__format_text.xml_mreza=%s_datum=2026-12-%s.html"
with zipfile.ZipFile(kniga.SLICES / f"{СРЕЗ}.zip") as z:
    for сеть, день in (("4", "15"), ("4", "17"), ("3", "15")):
        z.extract(ИМЯ % (сеть, день), TMP)


def строки(сеть: str, день: str, читать) -> list:
    return hrt_hr.parse(читать(TMP / (ИМЯ % (сеть, день))), day=date(2026, 12, int(день)),
                        tz="Europe/Zagreb", url="https://raspored.hrt.hr/")


def сырая(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def общая(path: Path) -> str:
    return mojibake.read_page(path, "raspored.hrt.hr")


проверка("в срезе страницы HTV 3 на 15 и 17.12 — в обёртке, HTV 2 на 15.12 — простым текстом",
         [сырая(TMP / (ИМЯ % пара)).startswith("<html><head><meta") for пара in (("4", "15"), ("4", "17"), ("3", "15"))],
         [True, True, False])
проверка("без правки разборщик сайта не читает с таких страниц ничего",
         [len(строки("4", "15", сырая)), len(строки("4", "17", сырая))], [0, 0])
viewer.STATS.clear()
стало = {день: строки("4", день, общая) for день in ("15", "17")}
проверка("с правкой: расписание дня прочитано", [len(стало["15"]), len(стало["17"])], [69, 74])
проверка("канал и первая строка — как на сайте",
         [(p[0].channel_raw, p[0].start.strftime("%d.%m %H:%M"), p[0].title) for p in (стало["15"], стало["17"])],
         [("HTV 3", "15.12 05:32", "Otkrivamo Hrvatsku: Bakar"),
          ("HTV 3", "17.12 05:34", "Otkrivamo Hrvatsku: Brodski Stupnik")])
проверка("кодов знаков в названиях не осталось",
         [p.title for день in стало for p in стало[день] if "&nbsp;" in p.title or "&amp;" in p.title], [])
проверка("в счёт пошли две страницы", viewer.STATS, {"raspored.hrt.hr": 2})
проверка("страница без обёртки читается так же, как раньше",
         [(p.start, p.title) for p in строки("3", "15", общая)], [(p.start, p.title) for p in строки("3", "15", сырая)])
viewer.STATS.clear()
ШВЕЦИЯ = '{"status":true,"content":{"channels":[{"name":"Kanal 11","programs":[{"name":"Law &amp; order","startTime":%d}]}]}}'
до = kolla_tv.parse(JSON % (ШВЕЦИЯ % 1797171600), tz="Europe/Stockholm")
после = kolla_tv.parse(viewer.unwrap(JSON % (ШВЕЦИЯ % 1797171600)), tz="Europe/Stockholm")
проверка("kolla.tv (всегда качается браузером): строка та же, а код знака в названии ушёл",
         ([p.title for p in до], [p.title for p in после], [p.start for p in до] == [p.start for p in после]),
         (["Law &amp; order"], ["Law & order"], True))

print("4. Обёртка снимается в общих местах, не в разборщике сайта")
проверка("браузерное скачивание отдаёт страницу без обёртки (`app/fetch.py`)",
         "viewer.unwrap(page.content())" in (ROOT / "app" / "fetch.py").read_text(encoding="utf-8"))
проверка("общий читатель сохранённых страниц снимает обёртку (`app/mojibake.py`)",
         "viewer.unwrap(" in (ROOT / "app" / "mojibake.py").read_text(encoding="utf-8"))
проверка("разборщик hrt.hr про обёртку не знает",
         "viewer" in (ROOT / "app" / "parsers" / "hrt_hr.py").read_text(encoding="utf-8"), False)

print(f"\nИТОГ: зелёных {зелёных}, красных {красных}")
sys.exit(1 if красных else 0)
