"""Книга 212 (12.12.2026): обе стороны пары — названия лиг, и слово «обзоры» в заголовке: это передача, не матч.

Находка сверки 12.12: на витрине канал «BG Ring» (tv.dir.bg) висел на чужой игре Кубка Испании
«CE Europa — Malaga» 15.12 20:00 — его строка «УЕФА Лига Европа / УЕФА Лига на конференциите -
обзори» (передача-обзор) читалась парой и сверка свела её с единственным матчем этого часа.

Два правила (заголовки в тесте — настоящие, из сборов 27.11 и 09–12.12.2026):
  1. Слово: «обзоры» во множественном числе (болг. «обзори», рус. «обзоры», укр. «огляди»,
     серб./макед. «прегледи») — стоп-слово заголовка (`data/markers.json`, stop_title).
  2. Вид строки, `pipeline.league_side`, Ц1–Ц5: обе стороны пары — названия лиг (одна целиком,
     вторая целиком или начинается с лиги); название лиги — от двух слов, не страна; сторону,
     которую эталон знает командой, лигой не считаем; ОДНОЙ стороны-лиги мало — «Davis Cup —
     semifinále» это показ встречи (книги 176, 178, 187), её правило не трогает.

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


print("Правило 2: Ц1–Ц5 (`pipeline.league_side`)")
check("в словаре лиг есть названия из живых строк",
      all(ЛИГИ.get(k) for k in ("уефа лига европа", "уефа лига на конференциите", "serie a")),
      [ЛИГИ.get(k) for k in ("уефа лига европа", "уефа лига на конференциите", "serie a")])
check("Ц1, Ц5: одна сторона — лига целиком, вторая начинается с лиги",
      сторона("УЕФА Лига Европа", "УЕФА Лига на конференциите - обзори", ЛИГИ))
check("Ц1, Ц5: обе стороны — лиги целиком",
      сторона("УЕФА Лига Европа", "УЕФА Лига на конференциите", ЛИГИ))
check("Ц1: регистр не важен, метка пола « W» не мешает",
      сторона("УЕФА ЛИГА ЕВРОПА W", "уефа лига на конференциите W", ЛИГИ))
check("Ц5: обе стороны только НАЧИНАЮТСЯ с лиги — мало, нужна хотя бы одна целиком",
      not сторона("УЕФА Лига Европа - студио", "УЕФА Лига на конференциите - обзори", ЛИГИ))
check("Ц5: одной стороны-лиги мало — «Davis Cup — semifinále» (показ встречи, книги 176/178/187)",
      not сторона("Davis Cup", "semifinále", ЛИГИ) and not сторона("Serie A", "semifinále", ЛИГИ))
check("Ц5: одной стороны-лиги мало — «Fotbal — Serie A» (oneplay.cz; класс «турнир как пара»)",
      not сторона("Fotbal", "Serie A", ЛИГИ))
check("Ц5: лига самой строки стороной не считается — «Formule 1 — Velká cena …» остаётся",
      not сторона("Formule 1", "Velká cena Qatar Airways Kataru 2026", ЛИГИ))
check("Ц1: лига прилипла к имени команды — дело книги 164, пара остаётся",
      not сторона("Häcken", "Manchester C UEFA Women's Champions League", ЛИГИ))
check("Ц2: лига-город из одного слова — имя клуба, пара остаётся («Altach — Salzburg»)",
      bool(ЛИГИ.get("salzburg")) and not сторона("Altach", "Salzburg", ЛИГИ), ЛИГИ.get("salzburg"))
check("Ц3: стороны-страны — не лиги",
      not сторона("Costa Rica", "South Africa", {"costa rica": "F", "south africa": "F"}))
check("Ц4: сторону, которую эталон знает командой, лигой не считаем",
      not сторона("УЕФА Лига Европа", "УЕФА Лига на конференциите", ЛИГИ, Знает("УЕФА Лига Европа")))
check("обычная пара — не трогаем", not сторона("Juventus", "Milan", ЛИГИ))
check("пустые стороны — не падает", not сторона("", "", ЛИГИ) and not сторона(None, None, None))

print("Правило 1: «обзоры» во множественном числе — стоп-слово заголовка")
row = строка("Ring.bg", "УЕФА Лига Европа / УЕФА Лига на конференциите - обзори", "tv.dir.bg")
check("tv.dir.bg: обзор двух еврокубков с пометкой эфира — не матч, ни на витрину, ни в очередь",
      (row.ok, row.needs_review) == (False, False) and "обзори" in row.reason,
      (row.ok, row.reason, row.home, row.away, row.needs_review))
for слово, сайт in (("обзоры", "news.by"), ("огляди", "tv.dir.bg"), ("прегледи", "tv.dir.bg")):
    row = строка("Канал", f"Лига чемпионов УЕФА - {слово}", сайт)
    check(f"слово «{слово}» в заголовке — не матч", (not row.ok) and слово in row.reason, (row.ok, row.reason))

print("Правило 2 в общем отсеве (`pipeline.classify`), слово-обзор убрано из заголовка")
row = строка("Ring.bg", "УЕФА Лига Европа - УЕФА Лига на конференциите", "tv.dir.bg")
check("две лиги через тире без слова «обзори» — не матч, причина — «названия лиг»",
      (row.ok, row.reason, row.needs_review) == (False, pipeline.LEAGUE_SIDE, False),
      (row.ok, row.reason, row.home, row.away, row.needs_review))
row = строка("Sport1", "Juventus - Milan", "oneplay.cz", лига="Serie A")
check("матч на том же канале остаётся игрой",
      (row.ok, row.home, row.away, row.league) == (True, "Juventus", "Milan", "Serie A"),
      (row.ok, row.reason, row.home, row.away, row.league))
row = строка("ČT sport", "Davis Cup - semifinále", "oneplay.cz")
check("«Davis Cup - semifinále» правило не снимает", row.reason != pipeline.LEAGUE_SIDE,
      (row.ok, row.reason, row.home, row.away))

print()
print(f"проверок: {total}, зелёных: {green}, красных: {total - green}")
sys.exit(0 if green == total else 1)
