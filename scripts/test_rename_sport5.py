# -*- coding: utf-8 -*-
r"""Каналы sport5.co.il на витрине: «IL| Sport 5» и «IL| Sport 5 Mobile»
(`scripts/rename_sport5.py`, книга 206; жалоба 08.12.2026, слово владельца
10.12.2026: «Только переименовать»).

Проверяет правила сценария по номерам и сторожит решение владельца:
общее правило «имя владельца без пометки показывать со страной» НЕ введено —
«BNT 1», «МАТЧ Футбол 3» и прочие каналы без приставки остаются как были.

Запуск: python scripts/test_rename_sport5.py — в сеть не ходит, база временная.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="rename-sport5-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test.db")
os.environ.pop("STREAMS_LOCAL", None)

from app import db, store  # noqa: E402

spec = importlib.util.spec_from_file_location("rename_sport5", ROOT / "scripts" / "rename_sport5.py")
skript = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skript)

passed, failed = 0, []
NOW = datetime(2026, 12, 10, 12, 0)


def check(name: str, cond: bool, extra="") -> None:
    global passed
    if cond:
        passed += 1
        print("  ✔", name)
    else:
        failed.append(name)
        print("  ✖", name, extra)


#: каналы как на сервере до правки 10.12: имя, страна, имя владельца, пометка,
#: написание сайта
KANALY = [
    ("Sport Channel", "IL", 1, None, "ערוץ הספורט"),
    ("Sport Mobile", "IL", 1, None, "ספורט מובייל"),
    ("Sport 5 Gold", "IL", 1, "IL", "ספורט 5 גולד"),          # сосед с пометкой — не трогаем
    ("Sport Channel", "CY", 1, None, None),                    # тёзка другой страны — не трогаем
    ("BNT 1", "BG", 1, None, None),                            # без приставки по решению владельца
    ("МАТЧ Футбол 3", "RU", 1, None, None),                    # то же
    ("Eurosport 1", "PL", 0, None, None),                      # автоматическое имя — со страной
]


def base(name: str, extra=()):
    """Чистая база: сайт sport5.co.il, его каналы и одна игра с отметками двух каналов."""
    os.environ["STREAMS_DB"] = str(TMP / f"{name}.db")
    conn = db.connect()
    db.init_db(conn)
    sid = conn.execute(
        "INSERT INTO sources (domain, name, base_url, country, timezone, enabled, role, access, status) "
        "VALUES ('sport5.co.il', 'sport5.co.il', 'https://www.sport5.co.il/', 'IL', 'Asia/Jerusalem', 1, "
        "'schedule', 'open', 'ok')").lastrowid
    ids = {}
    for n, (canonical, country, custom, note, alias) in enumerate(list(KANALY) + list(extra)):
        cid = conn.execute("INSERT INTO channels (canonical_name, slug, country, custom_name, note) "
                           "VALUES (?, ?, ?, ?, ?)", (canonical, f"kanal-{n}", country, custom, note)).lastrowid
        ids[(canonical, country)] = cid
        if alias:
            conn.execute("INSERT INTO channel_aliases (channel_id, alias, source_id) VALUES (?, ?, ?)",
                         (cid, alias, sid))
            conn.execute("INSERT INTO source_channels (source_id, raw_name, channel_id, include) "
                         "VALUES (?, ?, ?, 1)", (sid, alias, cid))
    start = NOW + timedelta(hours=5)
    eid = conn.execute(
        "INSERT INTO events (sport, team_home_auto, team_away_auto, start_utc, start_kyiv, last_seen) "
        "VALUES ('B', 'Maccabi Tel Aviv', 'Hapoel Jerusalem', ?, ?, ?)",
        ((start - timedelta(hours=2)).strftime("%Y-%m-%dT%H:%M"), start.strftime("%Y-%m-%dT%H:%M"),
         NOW.strftime("%Y-%m-%d %H:%M:%S"))).lastrowid
    for key in (("Sport Channel", "IL"), ("Sport Mobile", "IL"), ("Sport 5 Gold", "IL")):
        conn.execute("INSERT INTO event_channels (event_id, channel_id, source_id, raw_title, last_seen) "
                     "VALUES (?, ?, ?, 'מכבי ת\"א - הפועל ירושלים', ?)",
                     (eid, ids[key], sid, NOW.strftime("%Y-%m-%d %H:%M:%S")))
    conn.commit()
    return conn, ids, eid


def vitrina(conn, eid: int) -> list[str]:
    """Каналы игры, как их рисует витрина: «приставка| имя» или одно имя."""
    for row in store.schedule(conn, NOW):
        if row["id"] == eid:
            return sorted((c["country"] + "| " if c["country"] else "") + c["name"] for c in row["channels"])
    return []


def snimok(conn) -> list[tuple]:
    return [tuple(r) for r in conn.execute(
        "SELECT id, canonical_name, slug, country, custom_name, note FROM channels ORDER BY id")] + \
           [tuple(r) for r in conn.execute("SELECT channel_id, alias, source_id FROM channel_aliases ORDER BY id")] + \
           [tuple(r) for r in conn.execute("SELECT event_id, channel_id, source_id FROM event_channels ORDER BY id")]


def main() -> int:
    print("0. жалоба воспроизводится: до правки два канала сайта стоят без приставки страны")
    conn, ids, eid = base("do")
    check("витрина до правки: «Sport Channel» и «Sport Mobile» без «IL|», сосед — «IL| Sport 5 Gold»",
          vitrina(conn, eid) == ["IL| Sport 5 Gold", "Sport Channel", "Sport Mobile"], vitrina(conn, eid))

    print("показ ничего не пишет")
    before = snimok(conn)
    out = skript.apply(conn, write=False)
    check("в отчёте две строки «будет»", len(out) == 2 and all("будет" in s for s in out), out)
    check("база не изменилась", snimok(conn) == before)

    print("1–2. имя меняется, пометка IL — витрина показывает имя как есть")
    out = skript.apply(conn, write=True)
    check("в отчёте две строки «записано»", len(out) == 2 and all("записано" in s for s in out), out)
    for old, new in skript.ИМЕНА.items():
        r = conn.execute("SELECT canonical_name, country, custom_name, note FROM channels WHERE id = ?",
                         (ids[(old, "IL")],)).fetchone()
        check(f"канал «{old}» стал «{new}», страна IL, имя владельца, пометка IL",
              tuple(r) == (new, "IL", 1, "IL"), tuple(r))
        check(f"«{new}» на витрине — ровно так, без второй приставки", skript.shown(conn, new) == new,
              skript.shown(conn, new))
    check("витрина игры: «IL| Sport 5», «IL| Sport 5 Mobile», сосед на месте",
          vitrina(conn, eid) == ["IL| Sport 5", "IL| Sport 5 Gold", "IL| Sport 5 Mobile"], vitrina(conn, eid))

    print("3. канал тот же: номер, написания сайта, список и отметки игр целы")
    for old, new in skript.ИМЕНА.items():
        cid = ids[(old, "IL")]
        aliases = [r[0] for r in conn.execute("SELECT alias FROM channel_aliases WHERE channel_id = ?", (cid,))]
        check(f"«{new}»: прежнее имя «{old}» осталось написанием, написание сайта на месте",
              old in aliases and len(aliases) == 2, aliases)
        check(f"«{new}»: отметка игры не потеряна",
              conn.execute("SELECT COUNT(*) FROM event_channels WHERE channel_id = ?", (cid,)).fetchone()[0] == 1)
    src = conn.execute("SELECT * FROM sources WHERE domain = 'sport5.co.il'").fetchone()
    check("сайт по своему написанию находит тот же канал",
          store._channel_id(conn, "ערוץ הספורט", src) == ids[("Sport Channel", "IL")]
          and store._channel_id(conn, "ספורט מובייל", src) == ids[("Sport Mobile", "IL")])
    check("каналов, написаний сайта в списке и отметок не прибавилось",
          conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0] == len(KANALY)
          and conn.execute("SELECT COUNT(*) FROM source_channels").fetchone()[0] == 3
          and conn.execute("SELECT COUNT(*) FROM event_channels").fetchone()[0] == 3)

    print("4. повтор ничего не меняет")
    before = snimok(conn)
    out = skript.apply(conn, write=True)
    check("в отчёте две строки «уже так — пропуск»", len(out) == 2 and all("пропуск" in s for s in out), out)
    check("база не изменилась", snimok(conn) == before)

    print("решение владельца «только переименовать»: остальные каналы не тронуты, общего правила нет")
    for canonical, country, custom, note in (("Sport Channel", "CY", 1, None), ("BNT 1", "BG", 1, None),
                                             ("МАТЧ Футбол 3", "RU", 1, None), ("Sport 5 Gold", "IL", 1, "IL")):
        r = conn.execute("SELECT canonical_name, country, custom_name, note FROM channels WHERE id = ?",
                         (ids[(canonical, country)],)).fetchone()
        check(f"«{canonical}» ({country}) — как был", tuple(r) == (canonical, country, custom, note), tuple(r))
    check("имя владельца без пометки витрина показывает без приставки («BNT 1», «МАТЧ Футбол 3»)",
          store._badge("BNT 1", None, "BG", 1) is None and store._badge("МАТЧ Футбол 3", "", "RU", 1) is None)
    check("автоматическое имя — со страной («PL| Eurosport 1»)", store._badge("Eurosport 1", None, "PL", 0) == "PL")
    check("пометка, повторяющая приставку имени, второй раз не рисуется",
          store._badge("IL| Sport 5", "IL", "IL", 1) is None
          and store._badge("IL| Sport 5 Mobile", "IL", "IL", 1) is None)
    conn.close()

    print("5. канала с прежним именем нет — пропуск; тёзка с новым именем в IL — стоп, ничего не пишем")
    os.environ["STREAMS_DB"] = str(TMP / "pusto.db")
    conn = db.connect()
    db.init_db(conn)
    out = skript.apply(conn, write=True)
    check("пустая база: две строки «в базе нет — пропуск»", len(out) == 2 and all("нет" in s for s in out), out)
    conn.close()
    conn, ids, eid = base("tezka", extra=[("IL| Sport 5 Mobile", "IL", 1, "IL", None)])
    before = snimok(conn)
    try:
        skript.apply(conn, write=True)
        stop = ""
    except skript.Стоп as err:
        stop = str(err)
    check("тёзка: сценарий остановился и назвал оба канала", "IL| Sport 5 Mobile" in stop and "Sport Mobile" in stop,
          stop)
    check("тёзка: в базу не записано ничего — даже первый канал", snimok(conn) == before)
    conn.close()

    print(f"\nПроверок: {passed + len(failed)}, провалов: {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
