# -*- coding: utf-8 -*-
r"""Каналы sport5.co.il на витрине без приставки страны (книга 206, жалоба 08.12.2026).

У игр #13435 и #13311 отметки sport5.co.il показывались именами «Sport Channel»
и «Sport Mobile» — без «IL|», в отличие от остальных каналов сайта («IL| Sport 5
Gold», «IL-e4k| Sport 5 Live»). Причина — правило `store._badge`: у имени
владельца (`custom_name = 1`) без пометки приставка не показывается вовсе.
Слово владельца 10.12.2026: «Только переименовать» — общее правило «имя
владельца без пометки показывать со страной» НЕ вводить, прочие каналы без
приставки («BNT 1», «МАТЧ Футбол 3» …) не трогать.

Правила сценария (как штатное переименование админки, `web.channel_rename`):
  1. канал ищется по прежнему имени в стране IL: «Sport Channel» → «IL| Sport 5»,
     «Sport Mobile» → «IL| Sport 5 Mobile»;
  2. имя меняется, метка `custom_name = 1`, пометка «IL» — витрина показывает
     имя как есть, без второй приставки («IL| IL| …» не выходит);
  3. прежнее имя остаётся написанием канала; написания сайтов, списки и
     отметки игр не трогаются — канал тот же, его номер не меняется;
  4. канал уже с новым именем — пропуск (повтор ничего не меняет);
  5. канала с прежним именем нет — пропуск; в стране IL уже есть ДРУГОЙ канал
     с новым именем — стоп, ничего не пишем (тёзки в одной стране нельзя).

    python scripts/rename_sport5.py            — показ
    python scripts/rename_sport5.py --apply    — записать
База — `app.db.db_path()` (STREAMS_DB). На сервере записано 10.12.2026 23:40.
"""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import db, store  # noqa: E402

СТРАНА = "IL"
#: прежнее имя → имя владельца
ИМЕНА = {"Sport Channel": "IL| Sport 5", "Sport Mobile": "IL| Sport 5 Mobile"}


class Стоп(Exception):
    """Писать нельзя: в стране уже есть другой канал с новым именем."""


def _kanal(conn, name: str):
    return conn.execute("SELECT id, canonical_name, country, custom_name, note FROM channels "
                        "WHERE canonical_name = ? AND IFNULL(country, '') = ?", (name, СТРАНА)).fetchone()


def apply(conn, write: bool) -> list[str]:
    """Переименовать по правилам 1–5; строки отчёта. `write=False` — показ."""
    out: list[str] = []
    plan: list[tuple[int, str, str]] = []
    for old, new in ИМЕНА.items():
        was, now = _kanal(conn, old), _kanal(conn, new)
        if was is not None and now is not None:                              # правило 5
            raise Стоп(f"«{new}» ({СТРАНА}) уже есть — канал {now['id']}, а «{old}» — канал {was['id']}")
        if was is None:                                                      # правила 4 и 5
            out.append(f"«{new}»: уже так — пропуск" if now is not None
                       else f"канала «{old}» ({СТРАНА}) в базе нет — пропуск")
            continue
        plan.append((was["id"], old, new))
    for cid, old, new in plan:
        if write:
            conn.execute("UPDATE channels SET canonical_name = ?, custom_name = 1, note = ? WHERE id = ?",
                         (new, СТРАНА, cid))                                 # правило 2
            if not conn.execute("SELECT 1 FROM channel_aliases WHERE channel_id = ? AND alias = ?",
                                (cid, old)).fetchone():                      # правило 3
                conn.execute("INSERT INTO channel_aliases (channel_id, alias) VALUES (?, ?)", (cid, old))
        out.append(f"канал {cid}: «{old}» → «{new}» — " + ("записано" if write else "будет"))
    if write:
        conn.commit()
    return out


def shown(conn, name: str) -> str:
    """Как канал с этим именем (страна IL) виден на витрине: приставка и имя."""
    r = _kanal(conn, name)
    if r is None:
        return ""
    badge = store._badge(r["canonical_name"], r["note"], r["country"], r["custom_name"])
    return (badge + "| " if badge else "") + r["canonical_name"]


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    write = "--apply" in sys.argv
    conn = db.connect()
    print("база:", db.db_path(), "" if write else "(только показ)")
    try:
        for line in apply(conn, write):
            print(" ", line)
    except Стоп as stop:
        print("СТОП:", stop)
        return 3
    for new in ИМЕНА.values():
        print("  на витрине:", shown(conn, new) or f"«{new}» — канала нет")
    conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
