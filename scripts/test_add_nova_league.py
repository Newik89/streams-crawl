# -*- coding: utf-8 -*-
r"""Заведение каналов «GR| Novasports 1 League» и «GR| Novasports 2 League»
(`scripts/add_nova_league.py`, книга 205; имена показаны владельцу 29.11.2026).

Проверяет правила скрипта и весь путь у каждого из трёх сайтов: страница
сайта (фрагменты сбора #624 от 07.12.2026) → разборщик со списком владельца
→ до заведения строка канала отбрасывается, после — матч взят → заливка
кладёт отметку в канал Греции с именем владельца (а не заводит новый со
страной источника) → написание стоит в плане обхода, адресов не прибавилось.
Вместе с каналами пришла передача перед матчем «Λίγο Πριν τη Σέντρα» с парой в
подписи (novasports.gr): она отсеивается словом рубрики, матчем остаётся
строка самого матча.

Запуск: python scripts/test_add_nova_league.py — в сеть не ходит, база временная.
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="add-nova-league-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test.db")
os.environ.pop("STREAMS_LOCAL", None)

from app import channel_page, channel_spelling, crawl, db, live, store  # noqa: E402
from app.parsers import cosmotetv_gr, cyta_com_cy, novasports_gr  # noqa: E402

spec = importlib.util.spec_from_file_location("add_nova_league", ROOT / "scripts" / "add_nova_league.py")
skript = importlib.util.module_from_spec(spec)
spec.loader.exec_module(skript)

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


#: сайт → (страна, пояс, адрес страницы для человека, адрес ручки, сосед:
#: написание, имя канала, страна канала)
SITES = {
    "epg.cyta.com.cy": ("CY", "Asia/Nicosia", "https://epg.cyta.com.cy/tv-guide/en",
                        "https://epg.cyta.com.cy/api/mediacatalog/fetchLiveSports?language=en&offset=0&count=200",
                        ("Novasports 2HD", "Nova sports 2", "CY")),
    "novasports.gr": ("GR", "Europe/Athens", "https://www.novasports.gr/tv-program/",
                      "https://www.novasports.gr/wp-admin/admin-ajax.php?action=nova_get_template"
                      "&template=tv-program/broadcast&dt={YYYY-MM-DD}",
                      ("Novasports1HD", "Nova sport 1", "GR")),
    "cosmotetv.gr": ("GR", "Europe/Athens", "https://www.cosmotetv.gr/portal/program",
                     "https://mwapi-prod.cosmotetvott.gr/api/v3.4/epg/listings/el?from={UNIXDAY}"
                     "&to={UNIXDAYEND}&endingIncludedInRange=false",
                     ("Magenta Sport 1 League", "Magenta Sport League 1", "GR")),
}

#: страницы сбора #624 (07.12.2026), урезанные до соседа и нового канала
CYTA = json.dumps({"liveSportsEpgs": [{"date": "2026-12-12T00:00:00", "liveSportEvents": [
    {"name": "Olympiacos - AEK (L)", "startTime": "2026-12-12T21:00:00+02:00",
     "endTime": "2026-12-12T23:00:00+02:00",
     "channels": [{"id": "1", "name": "Novasports 2HD", "channelNo": 272}]},
    {"name": "Levadiakos - Asteras AKTOR (L)", "startTime": "2026-12-12T18:30:00+02:00",
     "endTime": "2026-12-12T20:30:00+02:00",
     "channels": [{"id": "52027180", "name": "Novasports1 League HD", "channelNo": 275}]},
    {"name": "Kalamata - Panetolikos (L)", "startTime": "2026-12-12T17:00:00+02:00",
     "endTime": "2026-12-12T19:00:00+02:00",
     "channels": [{"id": "561194", "name": "Novasports2 League HD", "channelNo": 276}]},
]}], "total": 3}, ensure_ascii=False)

NOVA = """<div class="channel"><div class="channel-title dark-gray-text bold">Novasports1HD</div></div>
<div class="channel-program">
<div class="tv-broadcast  mb-1 mx-0 fw row start-start"><div class="time">
    21:00    </div><div class="column start-start ">
        <div class="title">Ολυμπιακός - ΑΕΚ (Ζ)</div>
        <div class="subtitle">Super League 2026/27</div>
        <strong class="accent-text round-box live-now row center-center"><small>LIVE</small></strong>
</div></div></div>
<div class="channel"><div class="channel-title dark-gray-text bold">Novasports1 League</div></div>
<div class="channel-program">
<div class="tv-broadcast  mb-1 mx-0 fw row start-start"><div class="time">
    12:00    </div><div class="column start-start ">
        <div class="title">Novasports1 League</div>
        <div class="subtitle">Ξανά κοντά σας στις 18:00</div>
</div></div>
<div class="tv-broadcast  mb-1 mx-0 fw row start-start"><div class="time">
    18:00    </div><div class="column start-start ">
        <div class="title">Λίγο Πριν τη Σέντρα (Ζ)</div>
        <div class="subtitle">Λεβαδειακός - Asteras AKTOR</div>
        <strong class="accent-text round-box live-now row center-center"><small>LIVE</small></strong>
</div></div>
<div class="tv-broadcast  mb-1 mx-0 fw row start-start"><div class="time">
    18:30    </div><div class="column start-start ">
        <div class="title">Λεβαδειακός - Asteras AKTOR (Ζ)</div>
        <div class="subtitle">Super League 2026/27</div>
        <strong class="accent-text round-box live-now row center-center"><small>LIVE</small></strong>
</div></div></div>
<div class="channel"><div class="channel-title dark-gray-text bold">Novasports2 League</div></div>
<div class="channel-program">
<div class="tv-broadcast  mb-1 mx-0 fw row start-start"><div class="time">
    17:00    </div><div class="column start-start ">
        <div class="title">Καλαμάτα - Παναιτωλικός (Ζ)</div>
        <div class="subtitle">Super League 2026/27</div>
        <strong class="accent-text round-box live-now row center-center"><small>LIVE</small></strong>
</div></div></div>"""


def _item(start: str, title: str) -> dict:
    return {"startTime": start, "isLiveEvent": True, "type": "program", "title": title,
            "qoe": {"genre": "Football"}}


COSMOTE = json.dumps({"startTime": "2026-12-12T00:00:00+00:00", "endTime": "2026-12-12T23:59:59+00:00", "channels": [
    {"title": "Magenta Sport 1 League", "type": "channel",
     "items": [_item("2026-12-12T19:00:00Z", "Ποδόσφαιρο: Παναθηναϊκός - Άρης (Ζ)")]},
    {"title": "Novasports1 League HD", "type": "channel", "callSign": "novaleague1",
     "items": [_item("2026-12-12T10:00:00Z", "Novasports 1 League"),
               _item("2026-12-12T16:00:00Z", "Λίγο Πριν από τη Σέντρα (Ζ)"),
               _item("2026-12-12T16:30:00Z", "Ποδόσφαιρο: Λεβαδειακός - Αστέρας Aktor (Ζ)")]},
    {"title": "Novasports2 League HD", "type": "channel", "callSign": "novaleague2",
     "items": [_item("2026-12-12T15:00:00Z", "Ποδόσφαιρο: Καλαμάτα - Παναιτωλικός (Ζ)")]},
]}, ensure_ascii=False)

#: сайт → (страница, разбор, пара на канале 1, пара на канале 2, начало матчей по часам страницы:
#: у ручки cosmotetv.gr время в UTC)
PAGES = {
    "epg.cyta.com.cy": (CYTA, lambda html, ch: cyta_com_cy.parse(html, url=SITES["epg.cyta.com.cy"][3], channels=ch),
                        "Levadiakos - Asteras AKTOR", "Kalamata - Panetolikos", ("18:30", "17:00")),
    "novasports.gr": (NOVA, lambda html, ch: novasports_gr.parse(html, day=date(2026, 12, 12), tz="Europe/Athens",
                                                                url=SITES["novasports.gr"][3], channels=ch),
                      "Λεβαδειακός - Asteras AKTOR", "Καλαμάτα - Παναιτωλικός", ("18:30", "17:00")),
    "cosmotetv.gr": (COSMOTE, lambda html, ch: cosmotetv_gr.parse(html, url=SITES["cosmotetv.gr"][3], channels=ch),
                     "Λεβαδειακός - Αστέρας Aktor", "Καλαμάτα - Παναιτωλικός", ("16:30", "15:00")),
}


def base(name: str, skip: str = ""):
    """Чистая база: три сайта (кроме `skip`), у каждого сосед из списка владельца."""
    os.environ["STREAMS_DB"] = str(TMP / f"{name}.db")
    conn = db.connect()
    db.init_db(conn)
    for domain, (country, zone, page, pattern, (raw, canonical, ch_country)) in SITES.items():
        if domain == skip:
            continue
        # как у живого источника: в план идут только enabled + schedule + open + ok
        sid = conn.execute(
            "INSERT INTO sources (domain, name, base_url, url_pattern, country, timezone, enabled, "
            "role, access, status) VALUES (?, ?, ?, ?, ?, ?, 1, 'schedule', 'open', 'ok')",
            (domain, domain, page, pattern, country, zone)).lastrowid
        cid = conn.execute("INSERT INTO channels (canonical_name, slug, country, custom_name, note) "
                           "VALUES (?, ?, ?, 1, ?)",
                           (canonical, f"sosed-{sid}", ch_country, ch_country)).lastrowid
        conn.execute("INSERT INTO channel_aliases (channel_id, alias, source_id) VALUES (?, ?, ?)",
                     (cid, raw, sid))
        conn.execute("INSERT INTO source_channels (source_id, raw_name, channel_id, include) "
                     "VALUES (?, ?, ?, 1)", (sid, raw, cid))
    # тёзка в другой стране — брать нельзя (канал — пара имя + страна)
    conn.execute("INSERT INTO channels (canonical_name, slug, country) "
                 "VALUES ('Novasports 1 League', 'novasports-1-league-cy', 'CY')")
    # соседний канал Греции со словом League — не должен быть задет (правило 5)
    conn.execute("INSERT INTO channels (canonical_name, slug, country, custom_name, note) "
                 "VALUES ('Nova sport Premier League', 'nova-pl-gr', 'GR', 1, 'GR')")
    conn.commit()
    return conn


def sources(conn) -> dict:
    return {r["domain"]: r for r in conn.execute("SELECT * FROM sources")}


def listed(conn, domain: str):
    """Список владельца, каким его получает разборщик: `include` плана обхода."""
    plan = {s["domain"]: s for s in crawl.templates(conn, [domain])}
    return channel_spelling.Listed(plan[domain]["include"]), plan[domain]


MARKERS = live.load()


def rows(conn, domain: str) -> list:
    """Страница сайта через разборщик со списком владельца → строки с парой."""
    html, parse = PAGES[domain][:2]
    return [p for p in parse(html, listed(conn, domain)[0])
            if p.match_raw.strip()]      # пробел — знак «пары нет»


def pairs(conn, domain: str) -> dict[str, list[str]]:
    """Строки с парой, которые отсев (`live.check`) берёт игрой → {канал: [«ЧЧ:ММ пара»]}."""
    out: dict[str, list[str]] = {}
    for p in rows(conn, domain):
        if live.check(p, MARKERS).ok:
            out.setdefault(p.channel_raw, []).append(f"{p.raw_time} {p.match_raw}")
    return out


def main() -> int:
    conn = base("novyj")
    src = sources(conn)
    foreign = conn.execute("SELECT id FROM channels WHERE slug = 'novasports-1-league-cy'").fetchone()[0]
    premier = conn.execute("SELECT id FROM channels WHERE slug = 'nova-pl-gr'").fetchone()[0]
    sosedi = {r["id"]: tuple(r) for r in conn.execute("SELECT * FROM channels")}

    print("1. до заведения: строки новых каналов отбрасываются, соседи читаются")
    for domain in PAGES:
        got = pairs(conn, domain)
        raw1 = skript.САЙТЫ[domain].format(1)
        check(f"{domain}: канала «{raw1}» в разборе нет, сосед есть",
              raw1 not in got and skript.САЙТЫ[domain].format(2) not in got and len(got) == 1, got)

    print("2. показ без --apply")
    before = counts(conn)
    lines = skript.apply(conn, write=False)
    check("показ ничего не пишет", counts(conn) == before, (before, counts(conn)))
    check("показ называет оба имени владельца",
          any("GR| Novasports 1 League" in s for s in lines) and any("GR| Novasports 2 League" in s for s in lines),
          lines)
    check("показ называет шесть написаний", sum("будет привязано" in s for s in lines) == 6, lines)

    print("3. --apply: каналов не было")
    skript.apply(conn, write=True)
    check("прибавилось: 2 канала, 6 написаний, 6 строк списка",
          tuple(b - a for a, b in zip(before, counts(conn))) == (2, 6, 6), (before, counts(conn)))
    ids = {}
    for номер in skript.НОМЕРА:
        ch = conn.execute("SELECT * FROM channels WHERE canonical_name = ? AND country = 'GR'",
                          (f"GR| Novasports {номер} League",)).fetchone()
        check(f"канал {номер}: страна GR, имя владельца", ch is not None, номер)
        if ch is None:
            continue
        ids[номер] = ch["id"]
        check(f"канал {номер}: метка «имя дал владелец» и пометка GR",
              ch["custom_name"] == 1 and ch["note"] == "GR", dict(ch))
        check(f"канал {номер}: на витрине перед именем нет второй приставки страны",
              store._badge(ch["canonical_name"], ch["note"], ch["country"], ch["custom_name"]) is None)
        for domain, s in src.items():
            raw = skript.САЙТЫ[domain].format(номер)
            row = conn.execute("SELECT * FROM source_channels WHERE source_id = ? AND raw_name = ?",
                               (s["id"], raw)).fetchone()
            check(f"канал {номер}, {domain}: строка списка «{raw}» включена и привязана",
                  row is not None and row["include"] == 1 and row["channel_id"] == ch["id"],
                  dict(row) if row else None)
    check("каналы 1 и 2 — разные, не тёзка из другой страны и не «Premier League»",
          len(set(ids.values())) == 2 and not set(ids.values()) & {foreign, premier}, ids)
    check("прежние каналы целы (имя, страна, метки)",
          all(tuple(conn.execute("SELECT * FROM channels WHERE id = ?", (i,)).fetchone()) == was
              for i, was in sosedi.items()))

    print("4. повторный --apply ничего не дублирует")
    after = counts(conn)
    skript.apply(conn, write=True)
    check("строк столько же", counts(conn) == after, (after, counts(conn)))

    print("5. путь: страница → разборщик со списком → канал Греции")
    for domain, (_, _, pair1, pair2, (hm1, hm2)) in PAGES.items():
        got = pairs(conn, domain)
        raw1, raw2 = (skript.САЙТЫ[domain].format(n) for n in skript.НОМЕРА)
        check(f"{domain}: матч на «{raw1}» взят один раз, начало {hm1}", got.get(raw1) == [f"{hm1} {pair1}"], got)
        check(f"{domain}: матч на «{raw2}» взят один раз, начало {hm2}", got.get(raw2) == [f"{hm2} {pair2}"], got)
        check(f"{domain}: сосед читается, как раньше", len(got) == 3, got)
        n = counts(conn)[0]
        check(f"{domain}: заливка кладёт отметки в «GR| Novasports 1–2 League»",
              (store._channel_id(conn, raw1, src[domain]), store._channel_id(conn, raw2, src[domain]))
              == (ids.get(1), ids.get(2)))
        check(f"{domain}: нового канала заливка не завела", counts(conn)[0] == n)

    print("5а. передача перед матчем «Λίγο Πριν τη Σέντρα» — не матч")
    show = [p for p in rows(conn, "novasports.gr") if p.raw_time == "18:00"]
    check("novasports.gr: передача прочитана строкой с парой в 18:00, название ушло в рубрику",
          len(show) == 1 and show[0].match_raw == "Λεβαδειακός - Asteras AKTOR"
          and show[0].league_raw == "Λίγο Πριν τη Σέντρα",
          [(p.raw_time, p.match_raw, p.league_raw) for p in show])
    verdict = live.check(show[0], MARKERS) if show else None
    check("отсев снимает её словом рубрики", verdict is not None and not verdict.ok
          and "стоп-жанр" in verdict.reason and "σεντρα" in verdict.reason.casefold(), verdict)
    for section in ("stop_genre", "stop_title"):
        book = json.loads((ROOT / "data" / "markers.json").read_text(encoding="utf-8"))[section]
        words = [w for group in book.values() if isinstance(group, list) for w in group]
        check(f"слова передачи стоят в разделе {section} словаря",
              "λίγο πριν τη σέντρα" in words and "λίγο πριν από τη σέντρα" in words)
    check("cosmotetv.gr: «Λίγο Πριν από τη Σέντρα (Ζ)» — стоп-слово заголовка",
          "σεντρα" in MARKERS.found(MARKERS.stop_title, "Λίγο Πριν από τη Σέντρα (Ζ)").casefold())
    check("название лиги и пара со словом «Πριν» рядом не задеты",
          not MARKERS.found(MARKERS.stop_genre, "Super League 2026/27")
          and not MARKERS.found(MARKERS.stop_title, "Λεβαδειακός - Asteras AKTOR (Ζ)"))

    print("6. план обхода и ссылка ↗")
    for domain in SITES:
        names, plan = listed(conn, domain)
        raw1, raw2 = (skript.САЙТЫ[domain].format(n) for n in skript.НОМЕРА)
        check(f"{domain}: оба написания в списке плана", raw1 in plan["include"] and raw2 in plan["include"],
              plan["include"])
        check(f"{domain}: адрес у сайта один, как был", len(plan["channels"]) == 1, plan["channels"])
        url = channel_page.link(SITES[domain][3], domain=domain, base_url=SITES[domain][2],
                                start_kyiv="2026-12-12T18:30", tz=SITES[domain][1], channel=raw1)
        check(f"{domain}: ссылка ↗ — страница для человека, не ручка",
              bool(url) and not any(part in url for part in ("/api/", "admin-ajax", "mwapi")), url)
    conn.close()

    print("7. одного сайта в базе нет — он пропущен, остальные заведены")
    conn = base("bez-sayta", skip="cosmotetv.gr")
    before = counts(conn)
    out = skript.apply(conn, write=True)
    check("в отчёте — «источника cosmotetv.gr в базе нет»",
          any("cosmotetv.gr" in s and "нет" in s for s in out), out)
    check("прибавилось: 2 канала, 4 написания, 4 строки списка",
          tuple(b - a for a, b in zip(before, counts(conn))) == (2, 4, 4), (before, counts(conn)))
    conn.close()

    print("8. канал уже был в Греции под другим именем — берётся он, имя не меняется")
    conn = base("byl")
    old = conn.execute("INSERT INTO channels (canonical_name, slug, country) "
                       "VALUES ('Novasports 1  League', 'novasports-1-league-gr', 'GR')").lastrowid
    conn.commit()
    lines = skript.apply(conn, write=False)
    check("показ говорит, что канал есть", any("канал есть" in s and "не меняется" in s for s in lines), lines)
    n = conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0]
    skript.apply(conn, write=True)
    ch = conn.execute("SELECT canonical_name, custom_name FROM channels WHERE id = ?", (old,)).fetchone()
    check("имя и метка прежнего канала не тронуты", tuple(ch) == ("Novasports 1  League", 0), tuple(ch))
    check("заведён только канал 2", conn.execute("SELECT COUNT(*) FROM channels").fetchone()[0] == n + 1)
    src = sources(conn)
    check("заливка трёх сайтов кладёт отметку канала 1 в прежний канал",
          all(store._channel_id(conn, skript.САЙТЫ[d].format(1), src[d]) == old for d in SITES))
    conn.close()

    print("9. написание сайта уже привязано к другому каналу — остаётся там")
    conn = base("privyazano")
    src = sources(conn)
    svoy = conn.execute("INSERT INTO channels (canonical_name, slug, country, custom_name) "
                        "VALUES ('CY| Nova League 1', 'cy-nova-league-1', 'CY', 1)").lastrowid
    conn.execute("INSERT INTO channel_aliases (channel_id, alias, source_id) VALUES (?, ?, ?)",
                 (svoy, "Novasports1 League HD", src["epg.cyta.com.cy"]["id"]))
    conn.commit()
    skript.apply(conn, write=True)
    check("кипрское написание осталось у своего канала",
          store._channel_id(conn, "Novasports1 League HD", src["epg.cyta.com.cy"]) == svoy)
    row = conn.execute("SELECT channel_id, include FROM source_channels WHERE source_id = ? AND raw_name = ?",
                       (src["epg.cyta.com.cy"]["id"], "Novasports1 League HD")).fetchone()
    check("строка списка включена и ведёт на тот же канал", row is not None and tuple(row) == (svoy, 1),
          tuple(row) if row else None)
    gr = conn.execute("SELECT id FROM channels WHERE canonical_name = 'GR| Novasports 1 League'").fetchone()
    check("греческие сайты привязаны к каналу владельца",
          gr is not None and store._channel_id(conn, "Novasports1 League", src["novasports.gr"]) == gr["id"]
          and store._channel_id(conn, "Novasports1 League HD", src["cosmotetv.gr"]) == gr["id"])
    conn.close()

    print(f"\nПроверок: {passed + len(failed)}, провалов: {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
