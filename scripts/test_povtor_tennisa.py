# -*- coding: utf-8 -*-
r"""Запись теннисного матча — не игра, когда турнир строки не идёт (книга 241).

Повод (29.12.2026, слово владельца «Да, разбери» и «Да, делай замер»): на
витрине играми стояли записи прошедших турниров. Sky Sport Tennis
(magentatv.de) крутил записи итогового турнира WTA и на четырёх оставил слово
«Live» (#14479, #14482, #14499, #14527); movistarplus.es эфир не помечает, а
фильтр «угаданный эфир без эталона» в межсезонье молчал (тенниса в эталоне
меньше 40) — прошли записи ATP Finals, Токио, Парижа и Next Gen (#14637,
#14708, #14715, #14662). Когда фильтр их снял, игры в базе остались живыми:
снятая строка берегла их от правила сирот.

ПРАВИЛА (что сторожится):
  П1–П4. `broadcast.pair_show_off`: турнир узнан по заголовку без имён сторон
      и по лиге; эталон дни показа покрывает, а матчей этого турнира в нём
      нет — запись. Слову сайта «Live» перечим, только когда эталон богат
      теннисом; угаданному эфиру хватает и бедного.
  З1–З2. `store.replay_rows` и правило сирот `store.save_games`: строка,
      снятая как запись, игру БЕЗ метки эталона от гашения не бережёт; игру с
      меткой эталона и минуту, где удержана ещё и другая строка, — бережёт.

В сеть не ходит:
    python scripts/test_povtor_tennisa.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="povtor-tennisa-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import broadcast, db, miss, store  # noqa: E402
import parse_live  # noqa: E402

зелёных, красные = 0, []


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных
    if вышло == ждём:
        зелёных += 1
        print("  ✔", имя)
    else:
        красные.append(имя)
        print("  ✖", имя, "— вышло", repr(вышло), "ждали", repr(ждём))


# ── эталон: идёт только United Cup, сетка есть по 05.01 ──────────────────────

def матч(лига: str, когда: str, дом="A", гости="B") -> dict:
    return {"sport": "T", "home": дом, "away": гости, "league": лига,
            "start_kyiv": когда, "fs_id": ""}


UNITED = "ATP - SINGLES: United Cup (Australia), hard"
БЕДНЫЙ = [матч(UNITED, f"2027-01-0{d}T{h:02d}:00") for d in (1, 2, 3, 4, 5) for h in (3, 5, 8)]
БОГАТЫЙ = БЕДНЫЙ + [матч(UNITED, f"2026-12-29T{h:02d}:{m:02d}")
                    for h in range(1, 10) for m in (0, 15, 30)]
# города прошедших турниров — как их помнит словарь (выученные города)
ВЫУЧЕНО = {"Finals - Turin": {"words": ["Finals - Turin"], "tours": ["ATP"]},
           "Finals - Indian Wells": {"words": ["Finals - Indian Wells"], "tours": ["WTA"]},
           "Tokyo": {"words": ["Tokyo", "Tokio"], "tours": ["ATP"]},
           "Sofia": {"words": ["Sofia"], "tours": ["ATP"]}}
бедный = broadcast.tournaments(БЕДНЫЙ, ВЫУЧЕНО)
богатый = broadcast.tournaments(БОГАТЫЙ, ВЫУЧЕНО)
проверка("заготовка: в бедном эталоне тенниса меньше RICH, в богатом — не меньше",
         (бедный["matches"] < broadcast.RICH, богатый["matches"] >= broadcast.RICH), (True, True))

SKY = ("Live WTA Finals: M. Kostyuk (UKR) - J. Pegula (USA), FAGE WTA Finals in "
       "Indian Wells (USA), 3. Tag, Einzel 1")
ДЕНЬ = datetime(2026, 12, 29, 16, 15)
print("П1–П4. Турнир строки не идёт — запись")
проверка("П3–П4: сайт написал «Live», эталон богат, турнира в нём нет — запись",
         broadcast.pair_show_off(SKY, "WTA Finals", "M. Kostyuk - J. Pegula", ДЕНЬ, богатый,
                                 firm=True), "Finals - Indian Wells")
проверка("П4: сайт написал «Live», эталон беден — слову сайта не перечим",
         broadcast.pair_show_off(SKY, "WTA Finals", "M. Kostyuk - J. Pegula",
                                 datetime(2027, 1, 2, 16, 15), бедный, firm=True), "")
MOVI = "Nitto ATP Finals 2026 (T2026): Zverev - Alcaraz"
проверка("П4: эфир угадан — запись и при бедном эталоне (movistarplus.es, 27–28.12)",
         broadcast.pair_show_off(MOVI, "Nitto ATP Finals 2026", "Zverev - Alcaraz",
                                 datetime(2026, 12, 31, 4, 15), бедный), "Finals - Turin")
проверка("П2: город в лиге на языке сайта («Torneo de Tokio») — запись",
         broadcast.pair_show_off("Torneo de Tokio (T2026): Alcaraz - Lehecka", "Torneo de Tokio",
                                 "Alcaraz - Lehecka", datetime(2027, 1, 1, 15, 15), бедный),
         "Tokyo")
проверка("П3: турнир идёт (есть в эталоне) — не судим",
         broadcast.pair_show_off("Tenis: United Cup: Belgia - Argentyna", "United Cup",
                                 "Belgia - Argentyna", datetime(2027, 1, 3, 3, 30), богатый), "")
проверка("П3: показ позже последнего дня теннисной сетки эталона — не судим",
         broadcast.pair_show_off(MOVI, "Nitto ATP Finals 2026", "Zverev - Alcaraz",
                                 datetime(2027, 1, 9, 4, 15), богатый), "")
проверка("П2: турнир не узнан — не судим",
         broadcast.pair_show_off("Tenis: Gauff - Pegula", "Tenis", "Gauff - Pegula",
                                 ДЕНЬ, богатый, firm=True), "")
проверка("П1: имя игрока — не город («Sofia Kenin» — не турнир в Софии)",
         broadcast.pair_show_off("Tenis: Sofia Kenin - Coco Gauff", "Tenis",
                                 "Sofia Kenin - Coco Gauff", ДЕНЬ, богатый, firm=True), "")
проверка("П1: тот же город в лиге строки — турнир узнан",
         broadcast.pair_show_off("Sofia Kenin - Coco Gauff", "ATP Sofia",
                                 "Sofia Kenin - Coco Gauff", ДЕНЬ, богатый, firm=True), "Sofia")
проверка("имя фильтра начинается со слова, по которому заливка узнаёт запись",
         parse_live.СНЯТО_ТУРНИР_НЕ_ИДЁТ.startswith(store.СНЯТО_ЗАПИСЬ))
проверка("фильтр «угаданный эфир без эталона» — тоже запись для заливки",
         parse_live.СНЯТО_НЕТ_В_ЭТАЛОНЕ_БТ.startswith(store.СНЯТО_НЕ_МАТЧ)
         and parse_live.СНЯТО_НЕТ_В_ЭТАЛОНЕ.startswith(store.СНЯТО_НЕ_МАТЧ))

# ── З1–З2: строка-запись не бережёт игру без метки эталона ───────────────────
print("З1–З2. Заливка: строка-запись и правило сирот")
SITE, OTHER = "movi.test", "other.test"
DAY = "2026-12-31"
NOW = datetime(2026, 12, 29, 10, 0)
COLLECTED = "2026-12-29 10:00"
URL = {SITE: f"https://movi.test/tv/{DAY}", OTHER: f"https://other.test/tv?date={DAY}"}


def база():
    база.n = getattr(база, "n", 0) + 1
    os.environ["STREAMS_DB"] = str(TMP / f"test{база.n}.db")
    conn = db.connect()
    db.init_db(conn)
    for domain in (SITE, OTHER):
        conn.execute("INSERT INTO sources (domain, name, base_url, country) "
                     "VALUES (?, ?, ?, 'XX')", (domain, domain, f"https://{domain}/"))
    conn.commit()
    return conn


def игра(дом, гости, hhmm, *отметки, sport="T"):
    return {"sport": sport, "league": "", "home": дом, "away": гости,
            "start_kyiv": f"{DAY}T{hhmm}", "start_utc": "",
            "entries": [{"source": d, "channel": c, "url": URL[d], "raw_title": t}
                        for d, c, t in отметки]}


def отчёт():
    return miss.покрытие_из_отчёта(
        [{"domain": d, "channel": "", "day": DAY, "итог": "расписание есть", "url": URL[d]}
         for d in (SITE, OTHER)])


ЗАПИСЬ = игра("Zverev A.", "Alcaraz C.", "04:15", (SITE, "Vamos", MOVI))
ЖИВАЯ = игра("Fils A.", "Fery A.", "09:00", (SITE, "Vamos", "United Cup: Fils - Fery"),
             (OTHER, "Other 1", "Fils - Fery"))


def снято(фильтр: str, hhmm="04:15") -> dict:
    return {"фильтр": фильтр, "домен": "www." + SITE, "канал": "Vamos", "заголовок": MOVI,
            "start_kyiv": f"{DAY}T{hhmm}", "почему": ""}


def залить(итог: dict, метка: str = ""):
    """Первая заливка заводит обе игры; вторая — сбор, где запись снята."""
    conn = база()
    store.save_games(conn, [ЗАПИСЬ, ЖИВАЯ], now=NOW)
    if метка:
        conn.execute("UPDATE events SET flags = ? WHERE team_home_auto = 'Zverev A.'", (метка,))
        conn.commit()
    store.save_games(conn, [ЖИВАЯ], now=NOW, coverage=отчёт(), collected=COLLECTED,
                     withheld=store.withheld_rows(итог), replays=store.replay_rows(итог))
    return conn.execute(
        "SELECT ec.miss_count FROM event_channels ec JOIN events e ON e.id = ec.event_id "
        "WHERE e.team_home_auto = 'Zverev A.'").fetchone()[0]


БЕЗ_ЭТАЛОНА = снято(parse_live.СНЯТО_НЕТ_В_ЭТАЛОНЕ_БТ)
НЕ_ИДЁТ = снято(parse_live.СНЯТО_ТУРНИР_НЕ_ИДЁТ)
ДРУГОЙ = снято(parse_live.СНЯТО_ПОЗДНИЙ_ПОКАЗ)

проверка("replay_rows: оба фильтра-записи читаются, сайт без «www.»",
         store.replay_rows({"снято": [БЕЗ_ЭТАЛОНА, снято(parse_live.СНЯТО_ТУРНИР_НЕ_ИДЁТ, "06:00")]}),
         {(SITE, f"{DAY} 04:15"), (SITE, f"{DAY} 06:00")})
проверка("replay_rows: другой фильтр — не запись",
         store.replay_rows({"снято": [ДРУГОЙ]}), set())
проверка("З1: в ту же минуту у сайта удержана и другая строка — минута не входит",
         store.replay_rows({"снято": [БЕЗ_ЭТАЛОНА], "на_разбор": [
             {"домен": SITE, "start_kyiv": f"{DAY}T04:15"}]}), set())
проверка("строка снята как запись «без эталона» — канал игры без метки гаснет",
         залить({"снято": [БЕЗ_ЭТАЛОНА]}), store.MISS_LIMIT)
проверка("строка снята как «турнир не идёт» — канал игры без метки гаснет",
         залить({"снято": [НЕ_ИДЁТ]}), store.MISS_LIMIT)
проверка("З2: у игры метка эталона — строка-запись её бережёт, как раньше",
         залить({"снято": [БЕЗ_ЭТАЛОНА]}, метка="fs:AbCd1234"), 0)
проверка("строка снята другим фильтром — игра не сирота, как раньше",
         залить({"снято": [ДРУГОЙ]}), 0)
проверка("З1: рядом удержана другая строка — канал живёт",
         залить({"снято": [БЕЗ_ЭТАЛОНА, ДРУГОЙ]}), 0)

print(f"\nИтог: зелёных {зелёных}, красных {len(красные)}")
sys.exit(1 if красные else 0)
