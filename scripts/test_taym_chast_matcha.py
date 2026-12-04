# -*- coding: utf-8 -*-
r"""Книга 191 (01.12.2026): тайм — часть матча, а не передача вокруг него.

Вопрос владельца 01.12: «https://npo.nl/start/live глянь почему не собрано расписание с этого сайта»;
03.12: «ты разберись с NPO для начала». npo.nl режет одну трансляцию матча на части: «… voorbeschouwing»,
«… 1e helft», «… wedstrijdanalyse», «… 2e helft», «… nabeschouwing». С 20.09 «1e helft» и «2e helft» стояли в
стоп-словах, и матчи NOS снимались целиком. Правила:
  Ч1. `live.cut_part`: слово ПЕРВОЙ части (`match_part` → «первая» в `data/markers.json`) вырезается из
      заголовка и пары — строка читается как показ матча;
  Ч2. `live.next_part`: строка со словом СЛЕДУЮЩЕЙ части («следующая») — продолжение того же показа,
      отсеивается причиной `live.NEXT_PART` и новой игрой не становится;
  Ч3. передачи вокруг матча (voorbeschouwing, wedstrijdanalyse, nabeschouwing) — стоп-слова, как были;
  О3 (книга 133, `pipeline.trim_by_reference`): срез лишних слов принимает и ответ эталона «метки из
      эталона» — сайт не написал, что матч женский, обе стороны сошлись, такой матч в окне один.
В сеть не ходит. Запуск: python scripts/test_taym_chast_matcha.py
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
sys.stdout.reconfigure(encoding="utf-8")
# базу не открываем, но на всякий случай — не боевая
os.environ.setdefault("STREAMS_DB", str(Path(tempfile.gettempdir()) / "taym-none.db"))

from app import live, pipeline  # noqa: E402
from app.parsers import Program  # noqa: E402
from app.reference import MARKS_HOW, Reference  # noqa: E402

KYIV = ZoneInfo("Europe/Kyiv")
MARKERS = live.load()
TITLE = "NOS WK-kwalificatie Voetbal Slovenië - Nederland"
#: запись эталона сбора #588 (01.12.2026), как она лежит в games.json
WOMEN = {"sport": "F", "home": "Slovenia W", "away": "Netherlands W",
         "league": "EUROPE: World Cup Women - Qualification - Promotion - Play Offs",
         "fs_id": "nm0plbfM", "start_kyiv": "2026-12-01T18:00",
         "names": {"nl": ["Slovenië V", "Nederland V"], "de": ["Slowenien F", "Niederlande F"]}}


def _program(tail: str, hour: int, minute: int) -> Program:
    """Строка npo.nl: заголовок и пара — как их отдаёт разборщик сайта."""
    title = f"{TITLE} {tail}".strip()
    return Program(channel_raw="NPO1", title=title,
                   start=datetime(2026, 12, 1, hour, minute, tzinfo=KYIV),
                   raw_time=f"{hour:02d}:{minute:02d}", description="", league_raw="",
                   sport_raw="Sport", live_raw="live broadcast", match_raw=title,
                   source_url="https://npo.nl/start/api/domain/guide-channel", extra={})


def test_ch1_slovo_pervoy_chasti_vyrezaetsya():
    assert live.cut_part(MARKERS, f"{TITLE} 1e helft") == TITLE
    assert live.cut_part(MARKERS, TITLE) == TITLE              # слова нет — текст как был
    assert live.cut_part(MARKERS, " ") == " "                  # «пары нет» остаётся «пары нет»
    assert live.cut_part(MARKERS, "") == ""


def test_ch1_pervyy_taym_eto_pokaz_matcha():
    verdict = live.check(_program("1e helft", 17, 50), MARKERS)
    assert verdict.ok, verdict.reason
    assert verdict.away == "Nederland", verdict.away           # «1e helft» в имя гостей не попало
    assert verdict.home.endswith("Slovenië"), verdict.home


def test_ch2_vtoroy_taym_prodolzhenie_a_ne_igra():
    verdict = live.check(_program("2e helft", 19, 0), MARKERS)
    assert not verdict.ok
    assert verdict.reason == live.NEXT_PART + "2e helft", verdict.reason
    assert live.next_part(MARKERS, f"{TITLE} 1e helft") == ""   # первая часть — не продолжение


def test_ch3_peredachi_vokrug_matcha_otsev_kak_byli():
    for tail in ("voorbeschouwing", "wedstrijdanalyse", "nabeschouwing"):
        verdict = live.check(_program(tail, 17, 30), MARKERS)
        assert not verdict.ok and verdict.reason == f"стоп-слово в заголовке: {tail}", (tail, verdict.reason)


def test_ch3_taymy_ne_stop_slova():
    assert MARKERS.found(MARKERS.stop_title, f"{TITLE} 1e helft") == ""
    assert MARKERS.found(MARKERS.stop_title, f"{TITLE} 2e helft") == ""


def test_o3_srez_prinimaet_metki_iz_etalona():
    judge = Reference([WOMEN])
    at = datetime(2026, 12, 1, 17, 50, tzinfo=KYIV)
    cut = pipeline.trim_by_reference([("NOS WK-kwalificatie Voetbal Slovenië", "Nederland")], judge, at)
    assert cut is not None, "срез не нашёл женский матч без пометки пола"
    home, away, got, mark = cut
    assert (home, away) == ("Slovenië", "Nederland"), (home, away)
    assert got.how == MARKS_HOW and got.entry["fs_id"] == "nm0plbfM", (got.how, got.entry["fs_id"])
    assert mark["срезано"] == "NOS WK-kwalificatie Voetbal", mark


def test_o3_bez_matcha_v_etalone_sreza_net():
    other = dict(WOMEN, home="Slovakia W", away="Norway W", fs_id="xxxxxxxx",
                 names={"nl": ["Slowakije V", "Noorwegen V"]})
    at = datetime(2026, 12, 1, 17, 50, tzinfo=KYIV)
    assert pipeline.trim_by_reference(
        [("NOS WK-kwalificatie Voetbal Slovenië", "Nederland")], Reference([other]), at) is None


def test_o1_metki_iz_etalona_musor_srezaetsya():
    """Пара с мусором сошлась «метками из эталона» (сравнение терпит лишние слова) — срез её чистит."""
    judge = Reference([WOMEN])
    at = datetime(2026, 12, 1, 17, 50, tzinfo=KYIV)
    program = _program("1e helft", 17, 50)
    verdict = live.check(program, MARKERS)
    cleaned = pipeline.trim_over_pair(program, verdict, judge, at)
    assert cleaned is not None, "мусор перед хозяевами остался в имени"
    assert (cleaned.home, cleaned.away) == ("Slovenië", "Nederland"), (cleaned.home, cleaned.away)


def test_o1_chistaya_para_s_metkami_ne_rezhetsya():
    """Чистую пару, сошедшуюся метками, срез не трогает."""
    judge = Reference([WOMEN])
    at = datetime(2026, 12, 1, 17, 50, tzinfo=KYIV)
    verdict = live.Verdict(True, "", live_marker="live broadcast", home="Slovenië", away="Nederland")
    assert pipeline.trim_over_pair(_program("", 17, 50), verdict, judge, at) is None


if __name__ == "__main__":
    for name, fn in sorted(globals().items()):
        if name.startswith("test_") and callable(fn):
            fn()
            print("ok", name)
    print("все тесты прошли")
