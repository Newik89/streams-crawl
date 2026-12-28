# -*- coding: utf-8 -*-
r"""Снятие ОДНОГО ярлыка лиги не трогает чужие игры (`scripts/league_alias.py`,
книга 236, 28.12.2026).

Что было: `league_alias.py --drop "<ярлык>" --apply` снял одну запись словаря
лиг — и обнулил лигу у 66 игр (NBA, Евролига, United Cup): цикл «отвязать
игры» брал ярлыки кучек «мусор» и «конфликт» всегда, а не только при
`--clean`. Показ без `--apply` про игры молчал.

Правила (Л1–Л4 в `league_alias.к_снятию`, `игр_у_ярлыков`):
  Л1. `--clean` — как раньше: мусор, конфликты, дубли; игры отвязываются у
      ярлыков мусора и конфликта.
  Л2. `--drop` — игры отвязываются только у названного ярлыка.
  Л3. `--drop` вместе с `--clean` — снимается только названный ярлык.
  Л4. показ без `--apply` называет, сколько игр потеряет лигу, и базу не меняет.

Запуск: python scripts/test_league_alias_drop.py — в сеть не ходит, база
временная; скрипт запускается настоящим путём (отдельным процессом).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="league-alias-drop-test-"))
os.environ.pop("STREAMS_LOCAL", None)

from app import db  # noqa: E402

JUNK = "LIGA PORTUGAL BETCLIC - ANTEVISÃO - O AQUECIMENTO"
TOUR = "Тур 7 Прямая трансляция"
passed, failed = 0, []


def check(name: str, cond: bool, extra="") -> None:
    global passed
    if cond:
        passed += 1
        print("  ✔", name)
    else:
        failed.append(name)
        print("  ✘", name, extra)


def base(name: str) -> Path:
    """Три лиги, пять привязок (одна мусорная по виду, одна спорная), четыре игры."""
    path = TMP / name
    os.environ["STREAMS_DB"] = str(path)
    db.init_db()
    conn = db.connect()
    conn.executemany("INSERT INTO leagues (id, slug, canonical_name, sport) VALUES (?, ?, ?, ?)", [
        (1, "portugal-liga-portugal", "PORTUGAL: Liga Portugal", "F"),
        (2, "usa-nba", "USA: NBA", "B"),
        (3, "other-nba", "PHILIPPINES: PBA", "B")])
    conn.executemany("INSERT INTO league_aliases (id, league_id, alias, lang) VALUES (?, ?, ?, ?)", [
        (10, 1, JUNK, None),          # снимаемая привязка
        (11, 2, "NBA", None),         # спорный ярлык: главная лига
        (12, 2, "NBA", "ru"),         # та же пара «ярлык → лига» второй раз: «дубль»
        (13, 3, "NBA", "tr"),         # спорный ярлык: «конфликт»
        (14, 2, TOUR, None)])         # «мусор» по виду
    conn.executemany(
        "INSERT INTO events (id, sport, league_id, league_auto, start_utc, start_kyiv) "
        "VALUES (?, ?, ?, ?, '2027-01-02 20:30', '2027-01-02 22:30')", [
            (101, "B", 2, "NBA"),
            (102, "B", 2, TOUR),
            (103, "F", 1, JUNK),
            (104, "F", 1, "Liga Portugal")])
    conn.commit()
    conn.close()
    return path


def run(path: Path, *args: str) -> str:
    env = dict(os.environ, STREAMS_DB=str(path), PYTHONIOENCODING="utf-8")
    done = subprocess.run([sys.executable, str(ROOT / "scripts" / "league_alias.py"), *args],
                          capture_output=True, text=True, encoding="utf-8", env=env, timeout=120)
    return done.stdout + done.stderr


def state(path: Path) -> tuple[dict, set]:
    os.environ["STREAMS_DB"] = str(path)
    conn = db.connect()
    leagues = {r[0]: r[1] for r in conn.execute("SELECT id, league_id FROM events")}
    aliases = {r[0] for r in conn.execute("SELECT id FROM league_aliases")}
    conn.close()
    return leagues, aliases


def main() -> int:
    print("Л4. показ без --apply")
    path = base("pokaz.db")
    before = state(path)
    out = run(path, "--drop", JUNK)
    check("показ называет одну запись и одну игру",
          "будет снято записей: 1; игр будет отвязано: 1" in out, out)
    check("показ базу не меняет", state(path) == before)

    print("Л2. --drop --apply: одна привязка, одна игра")
    path = base("drop.db")
    out = run(path, "--drop", JUNK, "--apply")
    leagues, aliases = state(path)
    check("скрипт говорит «снято записей: 1; игр отвязано: 1»",
          "снято записей: 1; игр отвязано: 1" in out, out)
    check("названная привязка снята", 10 not in aliases)
    check("прочие привязки (и мусорная, и спорная) на месте", aliases == {11, 12, 13, 14}, aliases)
    check("игра снятого ярлыка отвязана", leagues[103] is None)
    check("игра спорного ярлыка «NBA» лигу НЕ потеряла", leagues[101] == 2, leagues)
    check("игра мусорного по виду ярлыка лигу НЕ потеряла", leagues[102] == 2, leagues)
    check("игра той же лиги с другим ярлыком лигу НЕ потеряла", leagues[104] == 1, leagues)

    print("Л1. --clean --apply: прежнее поведение")
    path = base("clean.db")
    out = run(path, "--clean", "--apply")
    leagues, aliases = state(path)
    check("мусор, конфликт и дубль пары сняты, остальное на месте", aliases == {10, 11}, aliases)
    check("игры мусорного и спорного ярлыков отвязаны",
          leagues[101] is None and leagues[102] is None, leagues)
    check("чужие игры не тронуты", leagues[103] == 1 and leagues[104] == 1, leagues)

    print("Л3. --drop вместе с --clean: только названный ярлык")
    path = base("oba.db")
    run(path, "--drop", JUNK, "--clean", "--apply")
    leagues, aliases = state(path)
    check("снята только названная привязка", aliases == {11, 12, 13, 14}, aliases)
    check("отвязана только её игра",
          leagues == {101: 2, 102: 2, 103: None, 104: 1}, leagues)

    print("снимать нечего")
    path = base("net.db")
    before = state(path)
    out = run(path, "--drop", "такого ярлыка нет", "--apply")
    check("незнакомый ярлык: «снимать нечего», база не меняется",
          "снимать нечего" in out and state(path) == before, out)

    print(f"\nПроверок: {passed + len(failed)}, провалов: {len(failed)}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
