# -*- coding: utf-8 -*-
r"""Книга 188 (28.11.2026): битые знаки на странице сайта чинятся до разбора.

Жалоба владельца 28.11: кубковый матч «Universitatea Craiova — Dinamo» 03.12
20:00 (Digi Sport 1, digisport.ro) не взят. Сайт отдал тире в этой строке
битым — байты знака «–» тремя отдельными знаками («â▯▯» в браузере); без
тире разбор не видел пары. Правила Б1–Б5 — в шапке `app/mojibake.py`.

Части 1–4 — правила по одному. Часть 5 — живая страница Digi Sport 1 из
среза `kniga/slices/sbor-572-kubok-rumynii` (сбор 28.11 16:15): чтение,
разборщик сайта, отсев. Часть 6 — самопроверка (проверка 15).
В сеть не ходит. Запуск: python scripts/test_bitye_znaki.py
"""
from __future__ import annotations

import os
import sys
import tempfile
import zipfile
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="bitye-znaki-"))
os.environ["STREAMS_DB"] = str(TMP / "t.db")

from app import live, mojibake, pipeline, sport  # noqa: E402
from app.parsers import Program, digisport_ro  # noqa: E402
from app.reference import Reference  # noqa: E402
import audit_run  # noqa: E402
import kniga  # noqa: E402
import parse_live  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def сломать(text: str, как: str = "latin-1") -> str:
    """Та же поломка, что у сайта: байты UTF-8 прочитаны однобайтной кодировкой."""
    return text.encode("utf-8").decode(как)


ТИРЕ = "â\u0080\u0093"            # «–», как его отдал digisport.ro 28.11
print("1. Б1–Б2: цепочка знаков, которая по байтам — один знак UTF-8")
проверка("живая строка digisport.ro: битое тире стало тире",
         mojibake.repair(f"Cupa Romaniei: Universitatea Craiova {ТИРЕ} Dinamo"),
         ("Cupa Romaniei: Universitatea Craiova – Dinamo", 1))
проверка("живая строка digisport.ro: «TÃ¢rgoviste» рядом с битым тире — «Târgoviste»",
         mojibake.repair(f"Liga a 2-a: Chindia TÃ¢rgoviste {ТИРЕ} SCM")[0], "Liga a 2-a: Chindia Târgoviste – SCM")
for слово in ("Τελικός – Ολυμπιακός", "Чемпионат — Россия", "גביע המדינה – מכבי", "كأس – الهلال", "Beşiktaş – Fenerbahçe",
              "Łódź – Kraków", "Škoda Plzeň – Baník", "São Paulo – Grêmio", "Malmö – Bodø", "Győr – Újpest"):
    проверка(f"двойная кодировка чинится на любом языке: «{слово}»", mojibake.repair(сломать(слово))[0], слово)
проверка("вторая запись поломки, через Windows-1252: «â€“», «â€™», «â€œ…â€\u009d»",
         mojibake.repair("Craiova â€“ Dinamo, Menâ€™s, â€œLiveâ€\u009d")[0], "Craiova – Dinamo, Men’s, “Live”")
проверка("Б2: цепочка, чьи байты не складываются в знак, остаётся как есть",
         mojibake.repair(f"A {ТИРЕ} B â\u0080 C")[0], "A – B â\u0080 C")

print("2. Б3–Б4: без верного признака поломки страница не трогается")
for чистое in ("Malmö – Bodø", "«BODØ» – «MALMÖ»", "Straße «Fuß»", "IRMÃ» e SÃO PAULO", "Café «É» Ñ°", "CAFÉ–BAR, BODØ–AIK",
               "Τελικός – Ολυμπιακός", "Чемпионат — Россия", "Â« Ligue 1 Â»", ""):
    проверка(f"обычный текст не трогаем: «{чистое}»", mojibake.repair(чистое), (чистое, 0))
проверка("цепочка из одних печатных знаков без верного признака на странице — не чинится («TÃ¢rgoviste» остаётся)",
         mojibake.repair("Chindia TÃ¢rgoviste"), ("Chindia TÃ¢rgoviste", 0))
смесь = f"«BODØ» {ТИРЕ} «Fuß» TÃ¢rgoviste"
проверка("на странице с верным признаком печатная цепочка чинится, только если выходит латиница, греческий или "
         "кириллица: «Ø»» и «ß»» целы", mojibake.repair(смесь), ("«BODØ» – «Fuß» Târgoviste", 2))
проверка("None и пустой текст — как есть", [mojibake.repair(""), mojibake.repair(None)], [("", 0), (None, 0)])

print("3. Б5: что осталось битым (`leftovers`)")
проверка("знак-заглушка, управляющий знак и начало «â€» названы", mojibake.leftovers("A � B \u009d C â€ D"),
         ["�", "\u009d", "â€"])
проверка("в обычном тексте и после починки — чисто",
         [mojibake.leftovers("Malmö – Bodø «É»"), mojibake.leftovers(mojibake.repair(f"A {ТИРЕ} B")[0]), mojibake.leftovers("")],
         [[], [], []])

print("4. Чтение страницы и счёт починок (`read_page`, `stats_line`)")
mojibake.STATS.clear()
(TMP / "a.html").write_text(f"<td>Craiova {ТИРЕ} Dinamo</td><td>TÃ¢rgoviste</td>", encoding="utf-8")
(TMP / "b.html").write_text("<td>Malmö – Bodø</td>", encoding="utf-8")
проверка("страница с поломкой читается починенной", mojibake.read_page(TMP / "a.html", "site.test"),
         "<td>Craiova – Dinamo</td><td>Târgoviste</td>")
проверка("чистая страница читается как есть и в счёт не идёт", mojibake.read_page(TMP / "b.html", "chisto.test"), "<td>Malmö – Bodø</td>")
проверка("счёт: сайт, сколько мест и страниц", (mojibake.STATS, "site.test — 2 на 1 стр." in mojibake.stats_line()),
         ({"site.test": [1, 2]}, True))
mojibake.STATS.clear()
проверка("починок нет — строки в журнале нет", mojibake.stats_line(), "")
проверка("разбор и самопроверка читают страницу через починку",
         ["mojibake.read_page(folder / name" in (ROOT / "scripts" / f).read_text(encoding="utf-8")
          for f in ("parse_live.py", "audit_run.py")], [True, True])

print("5. Живая страница Digi Sport 1 (сбор 28.11 16:15): кубковый матч 03.12 20:00")
СРЕЗ = "sbor-572-kubok-rumynii"
ФАЙЛ = "www.digisport.ro__program-tv_digisport-1.html"
with zipfile.ZipFile(kniga.SLICES / f"{СРЕЗ}.zip") as z:
    z.extract(ФАЙЛ, TMP)
сырая = (TMP / ФАЙЛ).read_text(encoding="utf-8", errors="replace")
проверка("на странице сайта тире у этой строки битое (поломка — на стороне сайта)",
         f"Universitatea Craiova {ТИРЕ} Dinamo" in сырая)
АДРЕС = "https://www.digisport.ro/program-tv/digisport-1"
ДЕНЬ = date(2026, 11, 28)


def кубок(страница: str) -> list:
    return [p for p in digisport_ro.parse(страница, day=ДЕНЬ, tz="Europe/Bucharest", url=АДРЕС)
            if "Cupa Romaniei: Universitatea Craiova" in p.title and p.start.astimezone(ZoneInfo("Europe/Kyiv")).date() >= date(2026, 12, 3)]


было = кубок(сырая)
проверка("без починки: строка читается, но пары в ней нет", [(p.start.strftime("%d.%m %H:%M"), p.match_raw.strip()) for p in было],
         [("03.12 20:00", ""), ("03.12 21:00", ""), ("04.12 03:45", "")])
mojibake.STATS.clear()
стало = кубок(mojibake.read_page(TMP / ФАЙЛ, "digisport.ro"))
проверка("с починкой: заголовок с тире, пара взята",
         [(p.start.strftime("%d.%m %H:%M"), p.title, " - " in p.match_raw) for p in стало],
         [("03.12 20:00", "Cupa Romaniei: Universitatea Craiova – Dinamo", True),
          ("03.12 21:00", "Cupa Romaniei: Universitatea Craiova – Dinamo", True),
          ("04.12 03:45", "Cupa Romaniei: Universitatea Craiova – Dinamo", True)])
проверка("на странице починено 8 мест", mojibake.STATS.get("digisport.ro"), [1, 8])
ЭТАЛОН = Reference([{"sport": "F", "home": "Univ. Craiova", "away": "Dinamo Bucuresti", "league": "ROMANIA: Romanian Cup",
                     "fs_id": "SxrMzsFi", "start_kyiv": "2026-12-03T20:00"}])
markers, sports = live.load(), sport.load()
строки = pipeline.run(digisport_ro.parse(mojibake.read_page(TMP / ФАЙЛ), day=ДЕНЬ, tz="Europe/Bucharest", url=АДРЕС),
                      markers, sports, reference=ЭТАЛОН, domain="digisport.ro")
мои = [r for r in строки if "Cupa Romaniei: Universitatea Craiova" in r.program.title
       and r.start_kyiv and r.start_kyiv.date() >= date(2026, 12, 3)]
проверка("отсев: показ 03.12 20:00 — футбол с парой, прошёл; 21:00 и ночной 03:45 — не эфир",
         [(r.start_kyiv.strftime("%d.%m %H:%M"), r.ok, r.home, r.away, r.sport) for r in мои],
         [("03.12 20:00", True, "Universitatea Craiova", "Dinamo", "F"), ("03.12 21:00", False, "", "", ""),
          ("04.12 03:45", False, "", "", "")])
строки_было = pipeline.run(digisport_ro.parse(сырая, day=ДЕНЬ, tz="Europe/Bucharest", url=АДРЕС),
                           markers, sports, reference=ЭТАЛОН, domain="digisport.ro")
проверка("без починки тот же показ отсев не проходил (так матч и пропал)",
         [r.ok for r in строки_было if "Cupa Romaniei: Universitatea Craiova" in r.program.title
          and r.start_kyiv and r.start_kyiv.strftime("%d.%m %H:%M") == "03.12 20:00"], [False])

print("6. Самопроверка, проверка 15: битые знаки, которые починка не взяла")


def передача(заголовок: str, лига: str = "") -> Program:
    return Program(channel_raw="X", title=заголовок, league_raw=лига,
                   start=datetime(2026, 12, 3, 20, 0, tzinfo=ZoneInfo("Europe/Kyiv")))


сайт = audit_run.Site("site.test")
сайт.shows = [передача("Cupa: Craiova � Dinamo"), передача("Liga: A - B", "Etapa \u009d 3"), передача("Liga: A – B"),
              передача("Malmö – Bodø «É»")]
чистый = audit_run.Site("chisto.test")
чистый.shows = [передача("Cupa Romaniei: Universitatea Craiova – Dinamo")]
подозрения = audit_run.check_broken_signs({"site.test": сайт, "chisto.test": чистый})
проверка("сайт с битыми знаками назван один раз: сколько передач и пример",
         (len(подозрения), подозрения[0].startswith("site.test: 2 передач"), "Craiova" in подозрения[0]), (1, True, True))
проверка("сайт с чистыми подписями подозрений не даёт", audit_run.check_broken_signs({"chisto.test": чистый}), [])
проверка("проверка 15 стоит в списке разделов самопроверки",
         "check_broken_signs(sites)" in (ROOT / "scripts" / "audit_run.py").read_text(encoding="utf-8"))
проверка("разбор печатает счёт починок в журнал", "print(mojibake.stats_line())" in
         (ROOT / "scripts" / "parse_live.py").read_text(encoding="utf-8"))

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
