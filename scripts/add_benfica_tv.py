# -*- coding: utf-8 -*-
r"""Португалия: Benfica TV — страницей канала livesoccertv (книга 201; слово
владельца 06.12.2026 на имя «PT| Benfica TV»: «Да, добавляй»).

Откуда взялось: жалоба 30.11 на игру #11968 SL Benfica — FC Famalicão — у
неё не было ни одного канала. Домашние матчи «Бенфики» в чемпионате
показывает клубный канал Benfica TV (BTV), а его у нас не было вовсе.
Разведка 06.12 (проба GitHub #617): у livesoccertv есть страница канала
«Benfica TV - BTV 1» с объявленными матчами наперёд (первая команда, дубль);
у официального slbenfica.pt программа без соперников («JOGO SEGUNDA LIGA»)
— не годится. Одна страница, один запрос за обход.

Правила по порядку:
1. Источник — уже заведённый `livesoccertv.com`; нет его — ничего не делать.
2. Канал — по имени или написанию в стране PT без учёта регистра и знаков
   (и «Benfica TV», и «PT| Benfica TV», и имя со страницы); есть — берётся
   он, и его имя НЕ меняется. Нет — новый канал PT с именем владельца
   «PT| Benfica TV» и меткой «имя дал владелец» (`custom_name = 1`): витрина
   показывает его как есть, без второй приставки страны.
3. Написание = имя канала со страницы livesoccertv (заголовок «Benfica TV -
   BTV 1 TV Schedule…» → «Benfica TV - BTV 1»), привязано к источнику — так
   заливка (`store._channel_id`) кладёт отметку в канал PT, а не заводит
   новый со страной источника.
4. Страница канала — строка `source_channels` (raw_name = то же имя,
   page_url, include = 1); есть — обновляется адрес и include.
5. Идемпотентно; без `--apply` — только показ, база не меняется.

Гонять в ОБЕИХ базах (сначала без `--apply`):
    venv\Scripts\python.exe scripts/add_benfica_tv.py --apply
    ssh root@157.245.77.140 "cd streams-schedule && venv/bin/python scripts/add_benfica_tv.py --apply"
К сайтам не обращается. После — пересобрать план (`crawl_plan.py`), сверить
(`plan_diff.py`) и выложить (`push_plan.py`). Тест: `scripts/test_add_benfica_tv.py`.

Откат: выключить страницу (`UPDATE source_channels SET include = 0` у строки
«Benfica TV - BTV 1») и пересобрать план. Канал и написание остаются в базе.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, dictionary  # noqa: E402

DOMAIN = "livesoccertv.com"
COUNTRY = "PT"
#: имя канала со страницы livesoccertv — проверено пробой #617, 06.12
RAW = "Benfica TV - BTV 1"
PAGE = "https://www.livesoccertv.com/channels/benfica-tv/"
#: имя на витрине — слово владельца 06.12.2026
NAME = "PT| Benfica TV"
#: под какими именами канал мог быть заведён раньше (правило 2)
ЗНАКОМЫЕ = (NAME, "Benfica TV", RAW)


def _key(text: str) -> str:
    return "".join(c for c in (text or "").casefold() if c.isalnum())


def find_channel(conn) -> int | None:
    """Правило 2: канал страны PT по имени или написанию."""
    want = {_key(n) for n in ЗНАКОМЫЕ}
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


def apply(conn, *, write: bool) -> list[str]:
    """Правила 1–5. Возвращает строки отчёта; write=False — только показ."""
    src = conn.execute("SELECT id FROM sources WHERE domain = ?", (DOMAIN,)).fetchone()
    if not src:
        return [f"источника {DOMAIN} в базе нет — ничего не сделано"]
    source_id = src["id"]
    channel_id = find_channel(conn)
    have = conn.execute("SELECT id FROM source_channels WHERE source_id = ? AND raw_name = ?",
                        (source_id, RAW)).fetchone()
    if not write:
        if channel_id:
            name = conn.execute("SELECT canonical_name FROM channels WHERE id = ?",
                                (channel_id,)).fetchone()["canonical_name"]
            was = f"канал есть — «{name}» (id {channel_id}), имя не меняется"
        else:
            was = f"канала нет — заведу «{NAME}» ({COUNTRY})"
        return [f"{RAW}: {was}; " + ("страница уже есть" if have else f"страница будет: {PAGE}")]

    new = channel_id is None
    canonical = NAME if new else conn.execute(
        "SELECT canonical_name FROM channels WHERE id = ?", (channel_id,)).fetchone()["canonical_name"]
    # правило 3: написание с источником; канал — найденный или новый
    channel_id = dictionary.remember_channel(conn, RAW, canonical, COUNTRY, source_id=source_id)
    if new:
        # правило 2: имя дал владелец — витрина покажет его как есть
        conn.execute("UPDATE channels SET custom_name = 1 WHERE id = ?", (channel_id,))
    if have:
        conn.execute("UPDATE source_channels SET channel_id = ?, page_url = ?, include = 1 "
                     "WHERE id = ?", (channel_id, PAGE, have["id"]))
        how = "страница обновлена"
    else:
        conn.execute("INSERT INTO source_channels (source_id, raw_name, channel_id, page_url, include) "
                     "VALUES (?, ?, ?, ?, 1)", (source_id, RAW, channel_id, PAGE))
        how = "страница заведена"
    conn.commit()
    return [f"{RAW}: канал {'новый' if new else 'есть'} — «{canonical}», id {channel_id} "
            f"({COUNTRY}); {how}: {PAGE}"]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description="Benfica TV страницей канала livesoccertv")
    ap.add_argument("--apply", action="store_true", help="записать (без него — показ)")
    args = ap.parse_args()
    conn = db.connect()
    try:
        print(f"база: {db.db_path()}" + ("" if args.apply else "  (только показ)"))
        for line in apply(conn, write=args.apply):
            print("  " + line)
        total = conn.execute(
            "SELECT COUNT(*) FROM source_channels sc JOIN sources s ON s.id = sc.source_id "
            "WHERE s.domain = ? AND sc.include = 1", (DOMAIN,)).fetchone()[0]
        print(f"страниц каналов {DOMAIN}: {total}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
