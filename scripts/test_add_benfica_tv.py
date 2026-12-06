# -*- coding: utf-8 -*-
r"""Заведение Benfica TV страницей канала livesoccertv
(`scripts/add_benfica_tv.py`, книга 201, слово владельца 06.12.2026).

Проверяет правила скрипта и весь путь: страница канала livesoccertv → имя
канала из заголовка («Benfica TV - BTV 1») → отметка в канал страны PT с
именем владельца «PT| Benfica TV» (а не новый канал со страной источника) →
страница в плане обхода → на витрине имя без второй приставки страны.

Запуск: python scripts/test_add_benfica_tv.py — в сеть не ходит, база временная.
"""

from __future__ import annotations

import importlib.util
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="add-benfica-tv-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test.db")
os.environ.pop("STREAMS_LOCAL", None)

from app import crawl, db, store  # noqa: E402
from app.parsers import livesoccertv_com  # noqa: E402

spec = importlib.util.spec_from_file_location("add_benfica_tv", ROOT / "scripts" / "add_benfica_tv.py")
skript = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skript)

URL = "https://www.livesoccertv.com/channels/benfica-tv/"
passed, failed = 0, []


def check(name: str, cond: bool, extra="") -> None:
    global passed
    if cond:
        passed += 1
        print("  ✔", name)
    else:
        failed.append(name)
        print("  ✖", name, extra)


def counts(conn) -> tuple[int, int, int]:
    return tuple(conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                 for t in ("channels", "channel_aliases", "source_channels"))


#: страница канала livesoccertv с одним будущим матчем — строка со страницы
#: пробы #617 (06.12): span.ts[dv] — миллисекунды UTC, ссылка /match/,
#: турнир /competitions/
PAGE = """<html><head><title>Benfica TV - BTV 1 TV Schedule, Broadcast Rights - Live Soccer TV</title></head>
<body><table>
<tr id="5835348" class="matchrow" data-timer="" data-ko="2026-12-14 15:15:00" data-has-tv="0">
<td class='timecol'><span class='livecell live' title='Live Broadcast'></span>
<span class="timecell"><span id='ko5835348' class='ts' dv='1797279300000' df='h:MMtt'> 3:15pm</span></span></td>
<td class="matchcol"><a href="/match/benfica-vs-sporting-braga/1cnzt#5835348">Benfica vs Sporting Braga</a></td>
<td class="compcell_right"><a href="/competitions/portugal/primeira-liga/">Primeira Liga</a></td>
</tr></table></body></html>"""


def base(name: str):
    """Чистая база с источником livesoccertv и одной его прежней страницей."""
    os.environ["STREAMS_DB"] = str(TMP / f"{name}.db")
    conn = db.connect()
    db.init_db(conn)
    # как у живого источника: в план идут только enabled + schedule + open + ok
    conn.execute("INSERT INTO sources (domain, name, base_url, country, timezone, enabled, "
                 "role, access, status) VALUES ('livesoccertv.com', 'Live Soccer TV', "
                 "'https://www.livesoccertv.com/', 'INT', 'UTC', 1, 'schedule', 'open', 'ok')")
    lstv = conn.execute("SELECT * FROM sources WHERE domain = 'livesoccertv.com'").fetchone()
    conn.execute("INSERT INTO source_channels (source_id, raw_name, page_url, include) "
                 "VALUES (?, 'STC TV', 'https://www.livesoccertv.com/channels/stc-tv/', 1)", (lstv["id"],))
    # тёзка в другой стране — брать нельзя (канал — пара имя + страна)
    conn.execute("INSERT INTO channels (canonical_name, slug, country) "
                 "VALUES ('Benfica TV', 'benfica-tv-ao', 'AO')")
    # соседний канал Португалии — не должен быть задет
    conn.execute("INSERT INTO channels (canonical_name, slug, country, custom_name) "
                 "VALUES ('PT| RTP 1', 'rtp-1-pt', 'PT', 1)")
    conn.commit()
    return conn, lstv


def main() -> int:
    conn, lstv = base("novyj")
    foreign = conn.execute("SELECT id FROM channels WHERE slug = 'benfica-tv-ao'").fetchone()[0]
    rtp = conn.execute("SELECT id FROM channels WHERE slug = 'rtp-1-pt'").fetchone()[0]

    print("1. показ без --apply")
    before = counts(conn)
    lines = skript.apply(conn, write=False)
    check("показ ничего не пишет", counts(conn) == before, (before, counts(conn)))
    check("показ называет имя владельца и страницу",
          len(lines) == 1 and "PT| Benfica TV" in lines[0] and URL in lines[0], lines)

    print("2. --apply: канала не было")
    skript.apply(conn, write=True)
    row = conn.execute("SELECT * FROM source_channels WHERE source_id = ? AND raw_name = ?",
                       (lstv["id"], "Benfica TV - BTV 1")).fetchone()
    check("страница: адрес и include", row is not None and row["page_url"] == URL and row["include"] == 1,
          dict(row) if row else None)
    ch = conn.execute("SELECT * FROM channels WHERE id = ?", (row["channel_id"] if row else -1,)).fetchone()
    check("канал — страны PT, имя владельца «PT| Benfica TV»",
          ch is not None and (ch["canonical_name"], ch["country"]) == ("PT| Benfica TV", "PT"),
          dict(ch) if ch else None)
    check("метка «имя дал владелец» стоит", ch is not None and ch["custom_name"] == 1)
    check("на витрине перед именем нет второй приставки страны",
          ch is not None and store._badge(ch["canonical_name"], ch["note"], ch["country"], ch["custom_name"]) is None)
    check("не тёзка из другой страны и не сосед", ch is not None and ch["id"] not in (foreign, rtp))
    check("сосед «PT| RTP 1» цел",
          conn.execute("SELECT canonical_name FROM channels WHERE id = ?", (rtp,)).fetchone()[0] == "PT| RTP 1")
    check("прежняя страница источника цела, всего страниц — 2",
          conn.execute("SELECT COUNT(*) FROM source_channels WHERE source_id = ?", (lstv["id"],)).fetchone()[0] == 2)

    print("3. повторный --apply ничего не дублирует")
    after = counts(conn)
    skript.apply(conn, write=True)
    check("строк столько же", counts(conn) == after, (after, counts(conn)))

    print("4. путь: страница → имя → канал PT")
    progs = livesoccertv_com.parse(PAGE, tz="Europe/Kyiv", url=URL)
    check("разбор взял матч", len(progs) == 1, len(progs))
    raw = progs[0].channel_raw if progs else ""
    check("имя канала со страницы — «Benfica TV - BTV 1»", raw == skript.RAW, raw)
    check("матч, турнир, время по Киеву",
          bool(progs) and progs[0].match_raw == "Benfica - Sporting Braga"
          and progs[0].league_raw == "Primeira Liga"
          and progs[0].start.strftime("%Y-%m-%d %H:%M") == "2026-12-14 22:15",
          (progs[0].match_raw, progs[0].league_raw, str(progs[0].start)) if progs else None)
    before = counts(conn)
    got = store._channel_id(conn, raw, lstv)
    check("заливка кладёт отметку в канал «PT| Benfica TV»", ch is not None and got == ch["id"], (got, ch["id"] if ch else None))
    check("нового канала заливка не завела", counts(conn)[0] == before[0])

    print("5. план обхода")
    plan = {s["domain"]: s for s in crawl.templates(conn, ["livesoccertv.com"])}
    src = plan.get("livesoccertv.com") or {}
    patterns = {c["pattern"] for c in src.get("channels", [])}
    check("в плане страница Benfica TV", URL in patterns, patterns)
    check("в плане 2 страницы — по одной на канал", len(src.get("channels", [])) == 2, len(src.get("channels", [])))

    print("6. источника нет — ничего не делается")
    conn.execute("UPDATE sources SET domain = 'x.invalid' WHERE id = ?", (lstv["id"],))
    before = counts(conn)
    out = skript.apply(conn, write=True)
    check("отчёт «источника нет», база не тронута", "нет" in out[0] and counts(conn) == before, out)
    conn.close()

    print("7. канал уже был в Португалии под другим именем — берётся он, имя не меняется")
    conn, lstv = base("byl")
    old = conn.execute("INSERT INTO channels (canonical_name, slug, country) "
                       "VALUES ('Benfica  TV', 'benfica-tv-pt', 'PT')").lastrowid
    conn.commit()
    lines = skript.apply(conn, write=False)
    check("показ говорит, что канал есть", "канал есть" in lines[0] and "не меняется" in lines[0], lines)
    n = conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0]
    skript.apply(conn, write=True)
    row = conn.execute("SELECT channel_id FROM source_channels WHERE raw_name = ?", (skript.RAW,)).fetchone()
    ch = conn.execute("SELECT canonical_name, custom_name FROM channels WHERE id = ?", (old,)).fetchone()
    check("страница привязана к прежнему каналу", row is not None and row["channel_id"] == old)
    check("имя и метка прежнего канала не тронуты", tuple(ch) == ("Benfica  TV", 0), tuple(ch))
    check("нового канала не заведено", conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0] == n)
    check("заливка кладёт отметку в прежний канал", store._channel_id(conn, skript.RAW, lstv) == old)
    conn.close()

    print(f"\nПроверок: {passed + len(failed)}, провалов: {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
