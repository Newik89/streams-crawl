# -*- coding: utf-8 -*-
r"""Книга 227: старые записи словаря с пометкой итога матча в имени.

Находка 23.12.2026 (слово владельца «Да, чини»): в словаре команд 776 записей
вида «Alcaraz C. (Esp) WO», «Darderi V. A. (Ita) RETIRED», «Cash R./Nakashima
B. WO» — зеркало flashscore приписало к имени пометку итога, а словарь завёл
отдельную команду. За такими записями лежат написания сайтов («Alcaraz»), и
витрина показывала игру с хвостом в имени. Новые такие записи больше не
заводятся (`app/etalon_status.py`), этот скрипт разбирает старые. НИЧЕГО не
удаляет: запись с хвостом сливается в чистую, как любой двойник словаря.

Правила по порядку:
  Р1. Запись с хвостом — неслитая команда словаря, чьё имя кончается пометкой
      итога из списка (`etalon_status.split`). Чистое имя — то же без пометки
      и без кода страны в скобках (как его режет разборщик эталона).
  Р2. Чистая запись — неслитая команда с таким именем. Её нет — запись с
      хвостом не трогаем, в отчёт «нет чистой записи».
  Р3. Написания записи с хвостом, которые сами кончаются пометкой («Алькарас
      К. (Исп) WO», ru), учим чистой записи без пометки («Алькарас К. (Исп)»,
      ru) — обычным `dictionary.remember_team`. Такое написание уже лежит в
      словаре (у чистой записи или у другой команды) — не трогаем.
  Р4. Запись с хвостом сливается в чистую правилом К2 классификатора
      (`slovar_klassifikator._merge`): написания и игры переезжают, у записи
      ставится `merged_into`, в книгу знаний — строка «слито», каждая
      перемена — в журнал переноса (`--perenos`), по нему слияние откатывается.
  Р5. Без `--apply` — только отчёт: живая база открыта для чтения, счёт идёт
      на её копии в памяти (`copy_in_memory`) — словарь при учёбе сам
      закрепляет запись, откатом её не вернуть. Повторный запуск после
      записи ничего не находит.
  Р6. Пометок может быть две подряд («… (Ita) RETIRED WO») — снимаются все.

Запуск (на сервере; сначала копия базы):
    venv/bin/python scripts/status_hvost.py                         # отчёт
    venv/bin/python scripts/status_hvost.py --perenos p.json --apply  # запись
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app import db, dictionary, etalon_status  # noqa: E402
from app.parsers.flashscore_mobi import _COUNTRY_TAG  # noqa: E402
import slovar_klassifikator  # noqa: E402


def clean_name(name: str) -> tuple[str, str]:
    """Р1: (чистое имя, пометка итога или «»)."""
    bare, first = etalon_status.split(name)
    status = first
    while status:                                                       # Р6
        bare = _COUNTRY_TAG.sub("", bare).strip()
        bare, status = etalon_status.split(bare)
    return bare, first


def copy_in_memory(path: str) -> sqlite3.Connection:
    """Р5: копия базы в памяти — отчёт считается на ней, файл не меняется."""
    src = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn = sqlite3.connect(":memory:")
    try:
        src.backup(conn)
    finally:
        src.close()
    conn.row_factory = sqlite3.Row
    return conn


def run(conn: sqlite3.Connection, perenos: list | None = None) -> Counter:
    """Р1–Р4 по базе `conn` (без commit — решает вызывающий)."""
    got = Counter()
    rows = conn.execute("SELECT id, canonical_name FROM teams "
                        "WHERE merged_into IS NULL ORDER BY id").fetchall()
    by_name: dict[str, int] = {}
    for r in rows:
        by_name.setdefault(r["canonical_name"], r["id"])
    for r in rows:
        base, status = clean_name(r["canonical_name"])
        if not status:
            continue
        got["записей с пометкой итога"] += 1
        got[f"  пометка «{status}»"] += 1
        win = by_name.get(base)
        if not win or win == r["id"]:                                   # Р2
            got["нет чистой записи — не тронуто"] += 1
            print(f"    нет чистой записи: «{r['canonical_name']}» → «{base}»")
            continue
        for a in conn.execute("SELECT alias, lang FROM team_aliases WHERE team_id = ?",
                              (r["id"],)).fetchall():                  # Р3
            bare, tail = etalon_status.split(a["alias"])
            if not tail:
                continue
            if conn.execute("SELECT 1 FROM team_aliases WHERE alias = ? AND lang IS ?",
                            (bare, a["lang"])).fetchone():
                got["написание без пометки уже в словаре"] += 1
                continue
            if dictionary.remember_team(conn, bare, base, lang=a["lang"]) == win:
                got["написаний без пометки выучено"] += 1
            else:
                got["написание без пометки словарь не принял"] += 1
        why = f"книга 227: пометка итога «{status}» — не часть имени"
        got.update(slovar_klassifikator._merge(conn, win, r["id"], why, perenos))  # Р4
    return got


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="записать в словарь")
    ap.add_argument("--perenos", type=Path, help="файл журнала переноса (для отката)")
    args = ap.parse_args()
    if args.apply:
        conn = db.connect()
        conn.row_factory = sqlite3.Row
    else:
        conn = copy_in_memory(str(db.db_path()))                        # Р5
    try:
        perenos: list = []
        got = run(conn, perenos)
        for key, n in got.items():
            print(f"{key}: {n}")
        if not got:
            print("записей с пометкой итога: 0")
        if not args.apply:
            print("ТОЛЬКО ОТЧЁТ — база не менялась (запись: --apply)")
            return 0
        if args.perenos:
            args.perenos.write_text(json.dumps(perenos, ensure_ascii=False, indent=1),
                                    encoding="utf-8")
            print(f"журнал переноса: {args.perenos} ({len(perenos)} строк)")
        conn.commit()
        print(f"ЗАПИСАНО: слияний {got['слияний']}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
