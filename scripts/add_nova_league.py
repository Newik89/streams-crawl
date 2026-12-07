# -*- coding: utf-8 -*-
r"""Греция: два новых канала Nova — «Novasports 1 League» и «Novasports 2
League» (книга 205; имена «GR| Novasports 1 League» и «GR| Novasports 2
League» показаны владельцу 29.11.2026, возражений не было; пункт очереди
«Каналы Nova League» одобрен 29.11).

Откуда взялось: жалоба 29.11 на игру Atromitos — Panathinaikos (29.11 17:00)
— у неё не было греческого канала. Nova завела два канала под чемпионат
Греции, а в списках владельца (`source_channels.include` → `include` плана
обхода) их нет: разборщик берёт только каналы из списка, и строки трёх
сайтов отбрасывались при чтении страницы, без следа в журнале. Сбор 07.12
(#624): на этих каналах стоят Kalamata — Panetolikos и Levadiakos —
Asteras 12.12, Atromitos — Olympiacos и PAOK — Panathinaikos 13.12.

Правила по порядку:
1. Сайтов три, у каждого своё написание (`САЙТЫ`). Сайта в базе нет — он
   пропускается со строкой в отчёте, остальные заводятся.
2. Канал — один на оба греческих сайта и кипрский телегид: страна GR. Ищем
   его по имени или написанию в стране GR без учёта регистра и знаков (имя
   владельца, имя без приставки, написания сайтов); есть — берётся он, и
   его имя НЕ меняется. Нет — новый канал GR с именем владельца, меткой
   «имя дал владелец» (`custom_name = 1`) и пометкой `GR`: витрина покажет
   имя как есть, без второй приставки страны.
3. Написание сайта привязывается к каналу с источником (`channel_aliases`)
   — так заливка (`store._channel_id`) кладёт отметку в канал GR, а не
   заводит новый со страной источника (у кипрского сайта это был бы CY).
   Написание этого сайта уже привязано к какому-то каналу — остаётся там,
   ничего не переезжает.
4. Строка списка — `source_channels` (raw_name = написание сайта,
   include = 1); есть — включается и привязывается к каналу. Адрес страницы
   не пишется: у всех трёх сайтов одна общая страница на все каналы.
5. Чужие каналы не задеты: «Novasports Premier League», «Novasports1HD»,
   «Magenta Sport 1 League» и кипрские «Novasports 2HD» — другие каналы.
6. Идемпотентно; без `--apply` — только показ, база не меняется.

Вместе с каналами пришла передача перед матчем: novasports.gr за полчаса до
игры ставит «Λίγο Πριν τη Σέντρα» с парой в подписи. Её снимает отсев по слову
рубрики (`data/markers.json`, разделы `stop_genre` и `stop_title`), скрипт
тут ни при чём — проверка в том же тесте.

Гонять в ОБЕИХ базах (сначала без `--apply`):
    venv\Scripts\python.exe scripts/add_nova_league.py --apply
    ssh root@157.245.77.140 "cd streams-schedule && venv/bin/python scripts/add_nova_league.py --apply"
К сайтам не обращается. После — пересобрать план (`crawl_plan.py`), сверить
(`plan_diff.py`) и выложить (`push_plan.py`). Тест: `scripts/test_add_nova_league.py`.

Откат: выключить строки списка (`scripts/channel_include.py <сайт> --off
"<написание>"`) и пересобрать план. Каналы и написания остаются в базе.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, dictionary  # noqa: E402

COUNTRY = "GR"
LANGUAGE = "el"
#: правило 1: сайт → как он пишет канал номер N (сбор #624, 07.12.2026)
САЙТЫ = {
    "epg.cyta.com.cy": "Novasports{} League HD",
    "novasports.gr": "Novasports{} League",
    "cosmotetv.gr": "Novasports{} League HD",
}
#: имя на витрине — показано владельцу 29.11.2026
ИМЯ = "GR| Novasports {} League"
НОМЕРА = (1, 2)


def _key(text: str) -> str:
    return "".join(c for c in (text or "").casefold() if c.isalnum())


def знакомые(номер: int) -> tuple[str, ...]:
    """Правило 2: под какими именами канал мог быть заведён раньше."""
    return (ИМЯ.format(номер), f"Novasports {номер} League",
            *sorted({вид.format(номер) for вид in САЙТЫ.values()}))


def find_channel(conn, номер: int) -> int | None:
    """Правило 2: канал страны GR по имени или написанию."""
    want = {_key(n) for n in знакомые(номер)}
    for r in conn.execute("SELECT id, canonical_name FROM channels WHERE country = ? ORDER BY id",
                          (COUNTRY,)):
        if _key(r["canonical_name"]) in want:
            return r["id"]
    for r in conn.execute("SELECT a.channel_id, a.alias FROM channel_aliases a "
                          "JOIN channels c ON c.id = a.channel_id WHERE c.country = ? "
                          "ORDER BY a.channel_id", (COUNTRY,)):
        if _key(r["alias"]) in want:
            return r["channel_id"]
    return None


def _name(conn, channel_id: int) -> str:
    return conn.execute("SELECT canonical_name FROM channels WHERE id = ?",
                        (channel_id,)).fetchone()["canonical_name"]


def apply(conn, *, write: bool) -> list[str]:
    """Правила 1–6. Возвращает строки отчёта; write=False — только показ."""
    sources = {}
    said = []
    for domain in САЙТЫ:
        row = conn.execute("SELECT id FROM sources WHERE domain = ?", (domain,)).fetchone()
        if row:
            sources[domain] = row["id"]
        else:
            said.append(f"источника {domain} в базе нет — пропущен")        # правило 1
    if not sources:
        return said + ["ни одного из трёх сайтов в базе нет — ничего не сделано"]

    for номер in НОМЕРА:
        канал = find_channel(conn, номер)                                    # правило 2
        новый = канал is None
        имя = ИМЯ.format(номер) if новый else _name(conn, канал)
        said.append(f"{ИМЯ.format(номер)}: " + (
            f"канала нет — {'заведён' if write else 'заведу'} ({COUNTRY})" if новый
            else f"канал есть — «{имя}» (id {канал}), имя не меняется"))
        for domain, source_id in sources.items():
            raw = САЙТЫ[domain].format(номер)
            bound = conn.execute(
                "SELECT channel_id FROM channel_aliases WHERE alias = ? AND source_id = ?",
                (raw, source_id)).fetchone()
            have = conn.execute("SELECT id, include FROM source_channels WHERE source_id = ? "
                                "AND raw_name = ?", (source_id, raw)).fetchone()
            if not write:
                said.append(f"   {domain} «{raw}»: " + (
                    f"написание уже привязано к каналу «{_name(conn, bound['channel_id'])}»"
                    if bound else "написание будет привязано") + "; " + (
                    "строка списка есть" + ("" if have["include"] else " (выключена — включу)")
                    if have else "строка списка будет"))
                continue
            if bound:                                                        # правило 3
                cid, how = bound["channel_id"], "написание было привязано"
            else:
                cid = dictionary.remember_channel(conn, raw, имя, COUNTRY, source_id=source_id,
                                                  language=LANGUAGE)
                how = "написание привязано"
                if новый and канал is None:
                    # правило 2: имя дал владелец — витрина покажет его как есть
                    conn.execute("UPDATE channels SET custom_name = 1, note = ? WHERE id = ?",
                                 (COUNTRY, cid))
                    канал = cid
            if have:                                                         # правило 4
                conn.execute("UPDATE source_channels SET channel_id = ?, include = 1 WHERE id = ?",
                             (cid, have["id"]))
                row = "строка списка обновлена"
            else:
                conn.execute("INSERT INTO source_channels (source_id, raw_name, channel_id, include) "
                             "VALUES (?, ?, ?, 1)", (source_id, raw, cid))
                row = "строка списка заведена"
            said.append(f"   {domain} «{raw}»: {how} — канал {cid} «{_name(conn, cid)}»; {row}")
    if write:
        conn.commit()
    return said


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Каналы Novasports 1–2 League у трёх сайтов")
    ap.add_argument("--apply", action="store_true", help="записать (без него — показ)")
    args = ap.parse_args()
    conn = db.connect()
    try:
        print(f"база: {db.db_path()}" + ("" if args.apply else "  (только показ)"))
        for line in apply(conn, write=args.apply):
            print("  " + line)
        for domain in САЙТЫ:
            total = conn.execute(
                "SELECT COUNT(*) FROM source_channels sc JOIN sources s ON s.id = sc.source_id "
                "WHERE s.domain = ? AND sc.include = 1", (domain,)).fetchone()[0]
            print(f"каналов в списке {domain}: {total}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
