# -*- coding: utf-8 -*-
r"""Книга 186 (28.11.2026): начало идущего матча — из эталона прошлого сбора.

Находка 28.11 (проверка сбора 16:15): у 26 футбольных матчей на витрине
начало «16:49» вместо настоящего — у идущего матча страница эталона вместо
часов показывает минуту игры, разборщик ставил «сейчас», сервер переносил
это время в базу. Заодно: матч в перерыве («Half Time», «2nd Quarter») в
эталон не попадал вовсе — шаблон брал подпись до 7 знаков.
Правила Ж1–Ж5 — в шапке `app/etalon_live.py`.

Части 1–5 — правила по одному. Часть 6 — сквозной разбор живого среза
`kniga/slices/sbor-572-idushchie-i-final` (сбор 28.11 16:15) тем же
`parse_live` и сведение с эталоном в пробной базе (`canon_backfill.py`).
В сеть не ходит. Запуск: python scripts/test_etalon_live.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="etalon-live-"))
(TMP / "visits").mkdir()
os.environ.update(STREAMS_DB=str(TMP / "test.db"), STREAMS_ADMIN_PASSWORD="adm-test-1",
                  STREAMS_FRIEND_PASSWORD="fr-test-1", SECRET_KEY="k" * 32,
                  STREAMS_VISITS_DIR=str(TMP / "visits"))
os.environ.pop("STREAMS_LOCAL", None)

import time_machine  # noqa: E402

from app import canon, db, etalon_live  # noqa: E402
from app.parsers import Program, flashscore_mobi  # noqa: E402
import kniga  # noqa: E402
import parse_live  # noqa: E402

зелёных = красных = 0
KYIV = etalon_live.KYIV


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def киев(prg) -> str:
    return prg.start.astimezone(KYIV).strftime("%Y-%m-%d %H:%M")


# сбор 28.11 16:15: страницы эталона разбирались в 14:49 UTC = 16:49 Киева
СЕЙЧАС = datetime(2026, 11, 28, 14, 49, tzinfo=timezone.utc)
СТРАНИЦА = """<html lang="en"><body>
<h4>GERMANY: 3. Liga</h4>
<span>12:30</span>Hamburger SV U19 - Magdeburg U19 <a href="/match/EEEEfin/?s=1" class="fin">3-1</a><br />
<span class="live">62'</span>Saarbrucken - Alemannia Aachen <a href="/match/BBBBlive/?s=1" class="live">1-0</a><br />
<span class="live">Half Time</span>Kickstart W - Gokulam Kerala W <a href="/match/CCCChalf/?s=1" class="live">0-0</a><br />
<span class="live">45+2'</span>Wurzburger Kickers - Dusseldorf <a href="/match/DDDDplus/?s=1" class="live">2-2</a><br />
<span>15:30</span>Ingolstadt - Regensburg <a href="/match/AAAAsched/?s=1" class="sched">-</a><br />
<h4>EUROPE: Euroleague</h4>
<span class="live">2nd Quarter</span>Velez Sarsfield W - Quilmes W <a href="/match/FFFFquar/?s=1" class="live">30-28</a><br />
<span class="live">Forlænget spilletid</span>Bahla - Majees SC <a href="/match/GGGGlong/?s=1" class="live">1-1</a><br />
</body></html>"""


def разобрать() -> list:
    with time_machine.travel(СЕЙЧАС, tick=False):
        return flashscore_mobi.parse(СТРАНИЦА, day=date(2026, 11, 28),
                                     url="https://www.flashscore.mobi/?d=0")


print("1. Ж1: строка идущего матча берётся с любой подписью, часов у неё нет")
строки = разобрать()
по_метке = {p.extra["fs_id"]: p for p in строки}
проверка("все семь строк страницы взяты — и «Half Time», «2nd Quarter», «Forlænget spilletid»",
         sorted(по_метке), ["AAAAsched", "BBBBlive", "CCCChalf", "DDDDplus", "EEEEfin", "FFFFquar", "GGGGlong"])
проверка("у идущих матчей часов нет (`clock` — False), у прочих есть",
         {k: p.extra["clock"] for k, p in по_метке.items()},
         {"AAAAsched": True, "BBBBlive": False, "CCCChalf": False, "DDDDplus": False,
          "EEEEfin": True, "FFFFquar": False, "GGGGlong": False})
проверка("идущему матчу разборщик ставит «сейчас» (16:49 по Киеву), матчу с часами — часы страницы",
         (киев(по_метке["BBBBlive"]), киев(по_метке["CCCChalf"]), киев(по_метке["AAAAsched"]), киев(по_метке["EEEEfin"])),
         ("2026-11-28 16:49", "2026-11-28 16:49", "2026-11-28 16:30", "2026-11-28 13:30"))
проверка("статус идущего матча — live", {по_метке[k].extra["status"] for k in ("BBBBlive", "CCCChalf", "FFFFquar")}, {"live"})


def строка(fs_id: str, когда: str, clock: bool = True, page_day: str = "2026-11-28") -> Program:
    start = datetime.strptime(когда, "%Y-%m-%d %H:%M").replace(tzinfo=KYIV)
    return Program(channel_raw="flashscore", title="A - B", start=start, raw_time=start.strftime("%H:%M"),
                   match_raw="A - B", sport_raw="Soccer",
                   extra={"day": когда[:10], "page_day": page_day, "clock": clock, "fs_id": fs_id,
                          "status": "sched" if clock else "live", "lang": "en"})


print("   `flashscore_mobi.settle`: есть ли у матча часы хоть на одной странице")
сведено = {p.extra["fs_id"]: p for p in flashscore_mobi.settle([
    строка("X", "2026-11-28 16:49", clock=False), строка("X", "2026-11-28 15:00", page_day="2026-11-27"),
    строка("Y", "2026-11-28 16:49", clock=False), строка("Y", "2026-11-28 16:49", clock=False),
    строка("Z", "2026-11-28 20:00")])}
проверка("идущий матч стоит с часами на другой странице — время оттуда, часы есть",
         (киев(сведено["X"]), сведено["X"].extra["clock"]), ("2026-11-28 15:00", True))
проверка("все строки идущего матча с минутой игры — время «сейчас», часов нет",
         (киев(сведено["Y"]), сведено["Y"].extra["clock"]), ("2026-11-28 16:49", False))
проверка("обычный матч — часы есть", сведено["Z"].extra["clock"])

print("2. Ж2: матчу без часов начало возвращает эталон прошлого сбора — по fs_id")
ПРОШЛЫЙ = [
    {"sport": "F", "home": "Saarbrucken", "away": "Alemannia Aachen", "fs_id": "BBBBlive", "start_kyiv": "2026-11-28T15:00"},
    {"sport": "F", "home": "Kickstart W", "away": "Gokulam Kerala W", "fs_id": "CCCChalf", "start_kyiv": "2026-11-28T16:00"},
    {"sport": "F", "home": "Ingolstadt", "away": "Regensburg", "fs_id": "AAAAsched", "start_kyiv": "2026-11-28T18:00"},
]
строки = flashscore_mobi.settle(разобрать())
вернули, без_часов = etalon_live.restore(строки, ПРОШЛЫЙ)
по_метке = {p.extra["fs_id"]: p for p in строки}
проверка("двум идущим матчам начало возвращено, трём взять неоткуда", (вернули, без_часов), (2, 3))
проверка("начало — как в эталоне прошлого сбора: 15:00 и 16:00, а не «сейчас» 16:49",
         (киев(по_метке["BBBBlive"]), киев(по_метке["CCCChalf"])), ("2026-11-28 15:00", "2026-11-28 16:00"))
проверка("у возвращённой записи часы есть, пометки «без часов» нет",
         (по_метке["BBBBlive"].extra["clock"], etalon_live.NO_CLOCK in по_метке["BBBBlive"].extra), (True, False))
проверка("время строки (`raw_time`) и день записи — по её часам (сайт пишет по Парижу: 14:00)",
         (по_метке["BBBBlive"].raw_time, по_метке["BBBBlive"].extra["day"]), ("14:00", "2026-11-28"))
проверка("матч с часами прошлый сбор не трогает: 16:30 со страницы, а не 18:00 из прошлого",
         киев(по_метке["AAAAsched"]), "2026-11-28 16:30")

print("3. Ж3: прошлая запись годится не всякая")
СЕЙЧАС_К = СЕЙЧАС.astimezone(KYIV)
проверка("началась за час до «сейчас» — годится", etalon_live.fits(СЕЙЧАС_К - timedelta(hours=1), СЕЙЧАС_К))
проверка("начало на 15 минут позже «сейчас» (расхождение часов) — годится",
         etalon_live.fits(СЕЙЧАС_К + etalon_live.EARLY, СЕЙЧАС_К))
проверка("начало на час позже «сейчас» — матч уже идёт, прежнему времени не верим",
         etalon_live.fits(СЕЙЧАС_К + timedelta(hours=1), СЕЙЧАС_К), False)
проверка("начало ровно за самый долгий матч со сбором до «сейчас» — годится",
         etalon_live.fits(СЕЙЧАС_К - etalon_live.LIVE_LONGEST, СЕЙЧАС_К))
проверка("начало вчера — матч перенесли, прежнему времени не верим",
         etalon_live.fits(СЕЙЧАС_К - timedelta(hours=24), СЕЙЧАС_К), False)
строки = flashscore_mobi.settle(разобрать())
etalon_live.restore(строки, [
    {"fs_id": "BBBBlive", "start_kyiv": "2026-11-28T16:20", etalon_live.NO_CLOCK: True},   # сама без часов
    {"fs_id": "CCCChalf", "start_kyiv": "2026-11-27T16:00"},                                # вчера
    {"fs_id": "DDDDplus", "start_kyiv": "2026-11-28T19:00"},                                # в будущем
    {"fs_id": "FFFFquar", "start_kyiv": "мусор"}, {"fs_id": "", "start_kyiv": "2026-11-28T15:00"}, "не запись"])
по_метке = {p.extra["fs_id"]: p for p in строки}
проверка("прошлая запись сама «без часов», вчерашняя, будущая, битая — начало не берём, запись помечается",
         {k: (киев(по_метке[k]), по_метке[k].extra.get(etalon_live.NO_CLOCK)) for k in ("BBBBlive", "CCCChalf", "DDDDplus", "FFFFquar")},
         {k: ("2026-11-28 16:49", True) for k in ("BBBBlive", "CCCChalf", "DDDDplus", "FFFFquar")})
проверка("`previous_starts`: запись без метки матча, с пометкой и битая — не источник",
         etalon_live.previous_starts([{"fs_id": "A", "start_kyiv": "2026-11-28T15:00"},
                                      {"fs_id": "B", "start_kyiv": "2026-11-28T15:00", etalon_live.NO_CLOCK: True},
                                      {"fs_id": "", "start_kyiv": "2026-11-28T15:00"}, {"fs_id": "C"}, None]),
         {"A": datetime(2026, 11, 28, 15, 0, tzinfo=KYIV)})
проверка("прошлого сбора нет вовсе — не падаем, все идущие остаются без часов",
         etalon_live.restore(flashscore_mobi.settle(разобрать()), None), (0, 5))

print("4. Ж4: не нашлось — время «сейчас» и пометка в итоге сбора")
строки = flashscore_mobi.settle(разобрать())
etalon_live.restore(строки, ПРОШЛЫЙ)
reference, reference_full = [], []
parse_live.add_reference(строки, reference, reference_full)
записи = {r["fs_id"]: r for r in reference_full}
проверка("запись без часов едет в итог с пометкой и временем «сейчас»",
         (записи["DDDDplus"]["start_kyiv"], записи["DDDDplus"].get(etalon_live.NO_CLOCK)), ("2026-11-28T16:49", True))
проверка("запись с возвращённым началом и запись с часами пометки не несут",
         [etalon_live.NO_CLOCK in записи[k] for k in ("BBBBlive", "CCCChalf", "AAAAsched", "EEEEfin")], [False] * 4)
проверка("возвращённое начало едет в итог: 15:00", записи["BBBBlive"]["start_kyiv"], "2026-11-28T15:00")
проверка("сверка угаданного эфира получает то же время (кортеж футбольного эталона)",
         [t.strftime("%H:%M") for h, a, t in reference if h == "Saarbrucken"], ["15:00"])

print("5. Ж5: запись «без часов» время игре не диктует")
С_ЧАСАМИ = {"sport": "F", "home": "Saarbrucken", "away": "Alemannia Aachen", "fs_id": "BBBBlive",
            "league": "GERMANY: 3. Liga", "start_kyiv": "2026-11-28T16:49"}
БЕЗ_ЧАСОВ = {**С_ЧАСАМИ, etalon_live.NO_CLOCK: True}
проверка("`knows_start`: запись с пометкой начала не знает, без пометки — знает; не запись — знает (не мешаем)",
         [etalon_live.knows_start(БЕЗ_ЧАСОВ), etalon_live.knows_start(С_ЧАСАМИ), etalon_live.knows_start(None)],
         [False, True, True])


def игра() -> dict:
    return {"sport": "F", "home": "Saarbrucken", "away": "Alemannia Aachen", "league": "3. Liga",
            "start_kyiv": "2026-11-28T14:45", "start_utc": "2026-11-28T12:45",
            "entries": [{"source": "magentatv.de", "channel": "Sport 3", "raw_title": "Saarbrücken - Aachen"}]}


g = игра()
проверка("`canon.retime`: запись «без часов» время игры не двигает",
         (canon.retime({"sure": [(g, БЕЗ_ЧАСОВ, 100)], "ask": [], "missed": []}), g["start_kyiv"]),
         (0, "2026-11-28T14:45"))
g = игра()
проверка("`canon.retime`: запись с часами двигает, как раньше (игра одного сайта, разница больше 40 минут)",
         (canon.retime({"sure": [(g, С_ЧАСАМИ, 100)], "ask": [], "missed": []}), g["start_kyiv"]),
         (1, "2026-11-28T16:49"))
проверка("заливка: игре, найденной по метке, время эталона «без часов» не передаётся",
         "if etalon_live.knows_start(ref) else \"\"" in (ROOT / "scripts" / "games_import.py").read_text(encoding="utf-8"))


def свести(эталон: list, имя: str) -> tuple[str, str]:
    """Пробная база с одним событием (метка fs:BBBBlive, начало 15:00) →
    `canon_backfill.py` с этим эталоном → (начало события, конец журнала)."""
    путь = TMP / f"{имя}.db"
    os.environ["STREAMS_DB"] = str(путь)
    conn = db.connect()
    db.init_db(conn)
    conn.execute("INSERT INTO events (sport, start_utc, start_kyiv, team_home_auto, team_away_auto, flags) "
                 "VALUES ('F', '2099-11-28 13:00', '2099-11-28 15:00', 'Saarbrucken', 'Alemannia Aachen', 'fs:BBBBlive')")
    conn.commit()
    conn.close()
    файл = TMP / f"{имя}.json"
    файл.write_text(json.dumps({"games": [], "эталон": эталон}, ensure_ascii=False), encoding="utf-8")
    ход = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "canon_backfill.py"), "--file", str(файл)],
                         capture_output=True, text=True, encoding="utf-8", errors="replace", env=dict(os.environ))
    conn = db.connect()
    начало = conn.execute("SELECT start_kyiv FROM events WHERE flags = 'fs:BBBBlive'").fetchone()
    conn.close()
    return (начало[0] if начало else ""), (ход.stdout + ход.stderr)[-400:] if ход.returncode else ""


def в_2099(запись: dict) -> dict:
    # событие — в будущем, чтобы срок жизни базы его не убрал
    return {**запись, "start_kyiv": запись["start_kyiv"].replace("2026", "2099")}


проверка("`canon_backfill`: запись «без часов» — у события остаётся прежнее начало 15:00",
         свести([в_2099(БЕЗ_ЧАСОВ)], "bez"), ("2099-11-28 15:00", ""))
проверка("`canon_backfill`: запись с часами — событие встаёт на время эталона, как раньше («время по flashscore»)",
         свести([в_2099(С_ЧАСАМИ)], "s"), ("2099-11-28 16:49", ""))

print("6. Сквозной разбор живого среза: сбор 28.11 16:15")
СРЕЗ = "sbor-572-idushchie-i-final"
мета = kniga.slice_meta(СРЕЗ)
with tempfile.TemporaryDirectory(prefix="etalon-live-") as tmp:
    tmp = Path(tmp)
    pages, out = tmp / "pages", tmp / "out"
    pages.mkdir()
    out.mkdir()
    with zipfile.ZipFile(kniga.SLICES / f"{СРЕЗ}.zip") as z:
        z.extractall(pages)
    env = dict(os.environ, PYTHONIOENCODING="utf-8", STREAMS_DB=str(out / "none.db"), **kniga.PARSE_CLOCK)
    ход = subprocess.run(
        [sys.executable, "-X", "utf8", str(ROOT / "scripts" / "kniga.py"), "--_parse", str(pages),
         "--clock", мета["часы_utc"], "--window", str(мета["окно"]), "--out", str(out)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, cwd=str(ROOT), timeout=540)
    файл = out / "games.json"
    итог = json.loads(файл.read_text(encoding="utf-8")) if файл.exists() else {}
    проверка("разбор среза прошёл", (ход.returncode in (0, 2), bool(итог)), (True, True))
    if not итог:
        print((ход.stdout + ход.stderr)[-800:])
    эталон = {r.get("fs_id"): r for r in итог.get("эталон") or []}
    прошлый = {r.get("fs_id"): r for r in json.loads((pages / kniga.ПРОШЛЫЙ).read_text(encoding="utf-8"))["эталон"]}
    часы_сбора = datetime.strptime(мета["часы_utc"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone.utc) \
        .astimezone(KYIV).strftime("%Y-%m-%dT%H:%M")

    def матч(дом: str, гости: str) -> dict:
        return next((r for r in итог.get("эталон") or [] if r.get("home") == дом and r.get("away") == гости), {})

    проверка("Saarbrucken — Alemannia Aachen шёл во время сбора: начало 15:00, как знал утренний сбор",
             матч("Saarbrucken", "Alemannia Aachen").get("start_kyiv"), "2026-11-28T15:00")
    проверка("Al Wakrah — Al Sadd: начало 15:00", матч("Al Wakrah", "Al Sadd").get("start_kyiv"), "2026-11-28T15:00")
    проверка("Hamburger SV — Bayern Munich: начало 16:30", матч("Hamburger SV", "Bayern Munich").get("start_kyiv"),
             "2026-11-28T16:30")
    со_временем_сбора = [r for r in итог.get("эталон") or [] if r.get("start_kyiv") == часы_сбора]
    проверка("времени разбора вместо начала нет ни у одной записи эталона (было у 124)", len(со_временем_сбора), 0)
    проверка("записей «без часов» в итоге нет: всем идущим матчам начало вернул утренний сбор",
             sum(1 for r in итог.get("эталон") or [] if not etalon_live.knows_start(r)), 0)
    проверка("матч в перерыве («Half Time») в эталоне есть, начало — как в утреннем сборе",
             (эталон.get("jVssiE0U", {}).get("start_kyiv"), эталон.get("jVssiE0U", {}).get("home")),
             (прошлый.get("jVssiE0U", {}).get("start_kyiv"), "Kickstart W"))
    проверка("баскетбольный матч во второй четверти («2nd Quarter») в эталоне есть",
             (эталон.get("0fxlKD7s", {}).get("sport"), эталон.get("0fxlKD7s", {}).get("start_kyiv")),
             ("B", прошлый.get("0fxlKD7s", {}).get("start_kyiv")))
    проверка("журнал разбора называет идущие матчи: начало взято у эталона прошлого сбора",
             "идущие матчи без часов начала" in ход.stdout and "осталось без часов (время игре не диктуют): 0" in ход.stdout)

    # сведение на сервере: событие базы с меткой идущего матча не съезжает на время сбора
    saar = матч("Saarbrucken", "Alemannia Aachen")
    путь = tmp / "live.db"
    os.environ["STREAMS_DB"] = str(путь)
    conn = db.connect()
    db.init_db(conn)
    conn.execute("INSERT INTO events (sport, start_utc, start_kyiv, team_home_auto, team_away_auto, flags) "
                 "VALUES ('F', '2026-11-28 13:00', '2026-11-28 15:00', 'Saarbrucken', 'Alemannia Aachen', ?)",
                 (f"fs:{saar.get('fs_id')}",))
    conn.commit()
    conn.close()
    ход2 = subprocess.run([sys.executable, "-X", "utf8", str(ROOT / "scripts" / "canon_backfill.py"), "--file", str(файл)],
                          capture_output=True, text=True, encoding="utf-8", errors="replace", env=dict(os.environ))
    conn = db.connect()
    начало = conn.execute("SELECT start_kyiv FROM events WHERE flags = ?", (f"fs:{saar.get('fs_id')}",)).fetchone()
    conn.close()
    проверка("сведение с эталоном среза: событие Saarbrucken — Alemannia Aachen осталось на 15:00",
             (ход2.returncode, начало[0] if начало else ""), (0, "2026-11-28 15:00"))
    if ход2.returncode:
        print((ход2.stdout + ход2.stderr)[-800:])

print(f"\nпроверок: {зелёных + красных}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
