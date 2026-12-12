"""Книга 212 (12.12.2026): сторона пары ЦЕЛИКОМ — название лиги: это передача о турнире, не матч.

Находка сверки 12.12: на витрине канал «BG Ring» (tv.dir.bg) висел на чужой игре Кубка Испании
«CE Europa — Malaga» 15.12 20:00 — его строка «УЕФА Лига Европа / УЕФА Лига на конференциите -
обзори» (передача-обзор) читалась парой и сверка свела её с единственным матчем этого часа.
Второй живой случай — oneplay.cz «Fotbal - Serie A, 14. kolo» (игра «Fotbal — Serie A»).

Правила `pipeline.league_side` (заголовки в тесте — настоящие, из сборов 09–12.12.2026):
  Ц1. Сторона сравнивается целиком, без регистра и без метки « W», со словарём лиг и лигой строки.
  Ц2. Только от двух слов: лига-город из одного слова («Salzburg») — ещё и имя клуба.
  Ц3. Сторона-страна — не лига.
  Ц4. Сторону, которую эталон знает командой, не трогаем.
Трансляция турнира одним куском (книга 138) под правило не попадает.

Запуск: python scripts/test_storona_liga.py
"""
from __future__ import annotations

import os
import sys
import tempfile
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")
TMP = Path(tempfile.mkdtemp(prefix="storona-liga-"))
os.environ["STREAMS_DB"] = str(TMP / "test.db")

from app import leagues, live, pipeline, site_lang, sport  # noqa: E402
from app.parsers import Program, site_says  # noqa: E402

total = green = 0


def check(name: str, ok: bool, got=None) -> None:
    global total, green
    total += 1
    green += bool(ok)
    print(("  ✓ " if ok else "  ✗ ") + name + ("" if ok else f"   ← {got!r}"))


MARKERS = live.load()
SPORTS = sport.load(teams=())
ЛИГИ = leagues.sports_map()
сторона = pipeline.league_side


class Знает:
    """Эталон-заглушка: знает командами только названные имена."""

    def __init__(self, *имена: str) -> None:
        self.имена = {n.lower() for n in имена}

    def knows_team(self, name: str) -> bool:
        return (name or "").lower() in self.имена


def строка(канал: str, заголовок: str, сайт: str, лига: str = "", extra: dict | None = None):
    program = site_says(Program(
        channel_raw=канал, title=заголовок, league_raw=лига, extra=dict(extra or {}),
        start=datetime(2026, 12, 15, 20, 0, tzinfo=ZoneInfo("Europe/Sofia"))), True)
    return pipeline.classify(program, MARKERS, SPORTS, ЛИГИ, {}, None, langs=site_lang.of(сайт))


print("Правила Ц1–Ц4 (`pipeline.league_side`)")
check("в словаре лиг есть болгарские и итальянское названия из живых строк",
      all(ЛИГИ.get(k) for k in ("уефа лига европа", "уефа лига на конференциите", "serie a")),
      [ЛИГИ.get(k) for k in ("уефа лига европа", "уефа лига на конференциите", "serie a")])
check("Ц1: хозяева целиком — лига словаря",
      сторона("УЕФА Лига Европа", "УЕФА Лига на конференциите - обзори", ЛИГИ))
check("Ц1: гости целиком — лига словаря", сторона("Fotbal", "Serie A", ЛИГИ))
check("Ц1: регистр не важен", сторона("FOTBAL", "SERIE A", ЛИГИ))
check("Ц1: метка пола « W» не мешает", сторона("Fotbal W", "Serie A W", ЛИГИ))
check("Ц1: лига самой строки, которой нет в словаре",
      сторона("Studio", "Liga Wymyslona Testowa", {}, "Liga Wymyslona Testowa"))
check("Ц1: лига — только часть стороны: это дело книги 164, здесь пара остаётся",
      not сторона("Häcken", "Manchester C UEFA Women's Champions League", ЛИГИ))
check("Ц2: лига-город из одного слова — имя клуба, пара остаётся («Altach — Salzburg»)",
      bool(ЛИГИ.get("salzburg")) and not сторона("Altach", "Salzburg", ЛИГИ), ЛИГИ.get("salzburg"))
check("Ц3: сторона-страна — не лига",
      not сторона("Costa Rica", "South Africa", {"costa rica": "F", "south africa": "F"}))
check("Ц4: сторону, которую эталон знает командой, не трогаем",
      not сторона("Fotbal", "Serie A", ЛИГИ, "", Знает("Serie A")))
check("Ц4: эталон знает только другую сторону — строка всё равно не матч",
      сторона("Fotbal", "Serie A", ЛИГИ, "", Знает("Fotbal")))
check("обычная пара — не трогаем", not сторона("Juventus", "Milan", ЛИГИ, "Serie A"))
check("пустые стороны — не падает", not сторона("", "", ЛИГИ) and not сторона(None, None, None))

print("Общий отсев (`pipeline.classify`): строка не идёт ни на витрину, ни в очередь")
row = строка("Ring.bg", "УЕФА Лига Европа / УЕФА Лига на конференциите - обзори", "tv.dir.bg")
check("tv.dir.bg: обзор двух еврокубков с пометкой эфира — не матч, причина — «название лиги»",
      (row.ok, row.reason, row.needs_review) == (False, pipeline.LEAGUE_SIDE, False),
      (row.ok, row.reason, row.home, row.away, row.needs_review))
row = строка("Sport1", "Fotbal - Serie A, 14. kolo", "oneplay.cz")
check("oneplay.cz: «Fotbal - Serie A, 14. kolo» — не матч, причина — «название лиги»",
      (row.ok, row.reason, row.needs_review) == (False, pipeline.LEAGUE_SIDE, False),
      (row.ok, row.reason, row.home, row.away, row.needs_review))
row = строка("Sport1", "Juventus - Milan", "oneplay.cz", лига="Serie A")
check("матч той же лиги на том же канале остаётся игрой",
      (row.ok, row.home, row.away, row.league) == (True, "Juventus", "Milan", "Serie A"),
      (row.ok, row.reason, row.home, row.away, row.league))
row = строка("Sport1", "Serie A", "oneplay.cz", extra={pipeline.TOURNAMENT: "Serie A"})
check("трансляция турнира одним куском (книга 138) под правило не попадает",
      row.reason != pipeline.LEAGUE_SIDE, (row.ok, row.reason, row.home, row.away))

print()
print(f"проверок: {total}, зелёных: {green}, красных: {total - green}")
sys.exit(0 if green == total else 1)
