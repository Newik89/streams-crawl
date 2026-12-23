# -*- coding: utf-8 -*-
r"""Книга 227 (находка 23.12.2026, слово владельца «Да, чини»): пометка итога
матча в строке эталона — не часть имени.

Зеркало flashscore приписывает к стороне матча пометку итога: «Alcaraz C.
(Esp) WO» (отказ без игры), «Darderi V. A. (Ita) RETIRED» (снялся), на языках
зеркал — «Янкович М. (Сер) ОТКАЗ», «Čížek J. (Cze) SKREČ». Раньше разборщик
эталона брал строку целиком, и словарь заводил отдельную команду «Alcaraz C.
(Esp) WO»: за ней ложились написания сайтов («Alcaraz»), и витрина показывала
игру с хвостом в имени. В живом словаре 23.12 таких записей было 776.

Правила по порядку:
  С1. Пометки итога — ПОПОЛНЯЕМЫЙ СПИСОК: раздел `etalon_status` файла
      `data/markers.json`, по языкам. Сравнение дословное, заглавными, как
      печатает зеркало: имя «Wo» или «Retired» пометкой не считается.
  С2. Пометка стоит ПОСЛЕДНЕЙ в имени отдельным словом (словами): «Cameroon W
      WO», «Cash R./Nakashima B. WO», «… (Bra) GERI ÇEKILDI». `strip` срезает
      её одну; код страны в скобках остаётся — его снимает разборщик эталона
      своим правилом, как и раньше.
  С3. Имя, которое после среза пусто, не трогаем: вернётся как было.
  С4. Незнакомая пометка не угадывается: если за кодом страны в скобках стоит
      хвост из слов заглавными буквами (каждое от трёх букв, не римская
      цифра), которого нет в списке, — `unknown_tail` отдаёт этот хвост.
      Словарь такое имя не учит, в книгу знаний ложится строка класса «статус
      эталона» (`canon.learn_by_id`); слово вносят в список после просмотра.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

MARKERS = Path(__file__).resolve().parent.parent / "data" / "markers.json"

#: С4: код страны в скобках, за ним хвост до конца имени
_AFTER_TAG = re.compile(r"\([^()\d]{2,4}\)\s+(?P<tail>\S.*)$")
_ROMAN = re.compile(r"^[IVX]+$")


@lru_cache(maxsize=4)
def tails(path: str | None = None) -> tuple[str, ...]:
    """С1: пометки итога из `data/markers.json` → `etalon_status` → `хвосты`
    (по языкам), длинные первыми — «GERI ÇEKILDI» раньше любого его куска."""
    section = (json.loads(Path(path or MARKERS).read_text(encoding="utf-8"))
               .get("etalon_status") or {})
    found = {" ".join(str(w).split()) for words in (section.get("хвосты") or {}).values()
             for w in words}
    return tuple(sorted((w for w in found if w), key=lambda w: (-len(w), w)))


def split(name: str, path: str | None = None) -> tuple[str, str]:
    """С2–С3: (имя без пометки итога, сама пометка или «»)."""
    text = " ".join((name or "").split())
    for tail in tails(path):
        if text.endswith(" " + tail) and text[:-len(tail)].strip():
            return text[:-len(tail)].strip(), tail
    return text, ""


def strip(name: str, path: str | None = None) -> str:
    """С2: имя без пометки итога в конце."""
    return split(name, path)[0]


def unknown_tail(name: str, path: str | None = None) -> str:
    """С4: незнакомая пометка итога за кодом страны — или «»."""
    text, _known = split(name, path)       # знакомая пометка уже срезана
    m = _AFTER_TAG.search(text)
    if not m:
        return ""
    words = m.group("tail").split()
    for w in words:
        letters = w.replace("-", "").replace(".", "")
        if len(letters) < 3 or not letters.isalpha() or letters != letters.upper() \
                or letters == letters.lower() or _ROMAN.match(letters):
            return ""
    return " ".join(words)
