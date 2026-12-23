# -*- coding: utf-8 -*-
r"""Книга 226: вынуть игроков из старых записей теннисных пар словаря.

Слово владельца 23.12.2026: «тебе нужно просто заучить имена теннисистов, так
как пары могут миксоваться, а фамилии и имена остаются». В словаре лежат
тысячи записей пар целиком («Мухаммад Э./Пегула Дж.» → «Muhammad A./Pegula
J.»). Скрипт НИЧЕГО не удаляет: записи пар остаются, а игроки из них
дописываются по одному — дальше пару собирает `app/tennis_pair.py`.

Правила по порядку:
  Р1. Запись пары — команда словаря, чьё каноническое имя — два игрока через
      разделитель из списка (`tennis_pair.is_pair_of_players`). Имя с
      разделителем, но не из двух игроков («Bodo/Glimt», пара стран), — мимо,
      в счёт «не пара игроков».
  Р2. Из каждого написания записи и из самого канонического имени берутся
      куски «кусок → игрок» по правилам словаря И1–И3, И5
      (`dictionary.player_pairs`): написание с языком — запись flashscore,
      порядок игроков верен по месту; написание без языка — с сайта, кусок
      берётся только узнанный буквами или исключением.
  Р3. Один и тот же кусок в разных записях ведёт к РАЗНЫМ игрокам — не учим
      ни к одному (в отчёт «спорные»): словарь с двумя владельцами молчит.
  Р4. Кусок уже лежит написанием другой команды словаря — не трогаем (И4):
      иначе замолчало бы то, что сейчас работает. В отчёт «заняты».
  Р5. Написание записи пары БЕЗ разделителя (одно имя под парой) — только в
      отчёт «без разделителя»; без слова владельца не трогаем.
  Р6. Без `--apply` — только отчёт, база открыта для чтения. С `--apply` —
      запись обычным `dictionary.remember_team` (игрока нет — заводится).

Запуск (на сервере — на копии базы через STREAMS_DB):
    venv/bin/python scripts/tennis_igroki.py                 # отчёт
    venv/bin/python scripts/tennis_igroki.py --spisok f.txt  # отчёт + полный список в файл
    venv/bin/python scripts/tennis_igroki.py --apply         # запись
"""
from __future__ import annotations

import argparse
import sqlite3
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import db, dictionary, tennis_pair  # noqa: E402


def plan(conn: sqlite3.Connection) -> dict:
    """Р1–Р5: что будет выучено и что пропущено. Базу не меняет."""
    bad = dictionary.quarantined(conn)
    merged = dictionary.merged_map(conn)
    canon_of = {r[0]: r[1] for r in conn.execute("SELECT id, canonical_name FROM teams")}
    owners: dict[str, set[int]] = {}
    have: set[tuple[str, str | None, int]] = set()
    for r in conn.execute("SELECT alias, lang, team_id FROM team_aliases"):
        tid = merged.get(r[2], r[2])
        owners.setdefault(r[0], set()).add(tid)
        have.add((r[0], r[1], tid))
    id_of = {canon: merged.get(tid, tid) for tid, canon in canon_of.items()
             if tid not in merged}
    out = {"записей пар": 0, "не пара игроков": [], "без разделителя": [],
           "не доказано": [], "спорные": {}, "заняты": [], "учить": [],
           "уже знаем": 0, "новых игроков": set(), "игроков в парах": set()}
    wanted: dict[str, dict[str, set]] = {}        # кусок → игрок → {язык}
    seps = tennis_pair.separators()
    for tid, canon in sorted(canon_of.items()):
        if not any(s in canon for s in seps):
            continue
        if not tennis_pair.is_pair_of_players(canon):                      # Р1
            if tennis_pair.split_pair(canon):
                out["не пара игроков"].append(canon)
            continue
        out["записей пар"] += 1
        out["игроков в парах"].update(tennis_pair.split_pair(canon))
        rows = [(canon, None, True)] + [
            (r[0], r[1], r[1] is not None) for r in conn.execute(
                "SELECT alias, lang FROM team_aliases WHERE team_id = ? ORDER BY id", (tid,))
            if (r[0], r[1], tid) not in bad and r[0] != canon]
        for alias, lang, trusted in rows:
            if not tennis_pair.split_pair(alias):                          # Р5
                out["без разделителя"].append((alias, lang, canon))
                continue
            got = dictionary.player_pairs(alias, canon, trusted)           # Р2
            if len(got) < 2:
                out["не доказано"].append((alias, lang, canon, len(got)))
            for part, player in got:
                wanted.setdefault(part, {}).setdefault(player, set()).add(lang)
    for part, players in sorted(wanted.items()):
        if len(players) > 1:                                               # Р3
            out["спорные"][part] = sorted(players)
            continue
        (player, langs), = players.items()
        mine = id_of.get(player)
        if owners.get(part, set()) - {mine}:                               # Р4
            out["заняты"].append((part, player, sorted(
                canon_of[t] for t in owners[part] - {mine})))
            continue
        if mine is None:
            out["новых игроков"].add(player)
        for lang in sorted(langs, key=lambda x: x or ""):
            if mine is not None and (part, lang, mine) in have:
                out["уже знаем"] += 1
            else:
                out["учить"].append((part, lang, player))
    return out


def report(p: dict, spisok: Path | None) -> None:
    print(f"записей пар из двух игроков: {p['записей пар']}; "
          f"разных игроков в них: {len(p['игроков в парах'])}")
    print(f"новых игроков заведём: {len(p['новых игроков'])}")
    print(f"написаний игроков допишем: {len(p['учить'])} "
          f"(уже лежат в словаре: {p['уже знаем']})")
    langs = Counter(lang or "сайт" for _, lang, _ in p["учить"])
    print("  по языкам:", ", ".join(f"{k} {v}" for k, v in langs.most_common()))
    print(f"пропущено — кусок ведёт к разным игрокам (Р3): {len(p['спорные'])}")
    print(f"пропущено — кусок занят другой командой (Р4): {len(p['заняты'])}")
    print(f"написаний сайтов, где взяты не оба куска (одна фамилия — И6, "
          f"или игрок не доказан — И3): {len(p['не доказано'])}")
    print(f"написаний без разделителя под записью пары (Р5, не трогаем): "
          f"{len(p['без разделителя'])}")
    for alias, lang, canon in p["без разделителя"]:
        print(f"    «{alias}» ({lang or 'сайт'}) под «{canon}»")
    print(f"имён с разделителем, но не из двух игроков (Р1): {len(p['не пара игроков'])}")
    if not spisok:
        return
    lines = ["# учить: кусок | язык | игрок"]
    lines += [f"{a} | {lang or 'сайт'} | {player}" for a, lang, player in p["учить"]]
    lines += ["", "# спорные (Р3): кусок | игроки"]
    lines += [f"{a} | {' ; '.join(v)}" for a, v in p["спорные"].items()]
    lines += ["", "# заняты (Р4): кусок | игрок | чьё написание сейчас"]
    lines += [f"{a} | {player} | {' ; '.join(own)}" for a, player, own in p["заняты"]]
    lines += ["", "# взяты не оба куска (И3, И6): написание | язык | пара | кусков взято"]
    lines += [f"{a} | {lang or 'сайт'} | {c} | {n}" for a, lang, c, n in p["не доказано"]]
    lines += ["", "# не пара игроков (Р1)"] + p["не пара игроков"]
    spisok.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"полный список: {spisok}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="записать в словарь")
    ap.add_argument("--spisok", type=Path, help="файл для полного списка")
    args = ap.parse_args()
    if args.apply:
        conn = db.connect()
    else:                                                                  # Р6
        conn = sqlite3.connect(f"file:{db.db_path()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        p = plan(conn)
        report(p, args.spisok)
        if not args.apply:
            print("ТОЛЬКО ОТЧЁТ — база не менялась (запись: --apply)")
            return 0
        before = conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0]
        teams_before = conn.execute("SELECT count(*) FROM teams").fetchone()[0]
        for part, lang, player in p["учить"]:
            dictionary.remember_team(conn, part, player, lang=lang)
        conn.commit()
        after = conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0]
        teams_after = conn.execute("SELECT count(*) FROM teams").fetchone()[0]
        print(f"ЗАПИСАНО: написаний +{after - before}, команд-игроков +{teams_after - teams_before}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())
