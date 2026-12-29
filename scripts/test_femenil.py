# -*- coding: utf-8 -*-
r"""Мексиканское «femenil» — женская пометка (книга 239, слово владельца
29.12.2026: «должно давать»).

Повод: аудит 07.09, пункт C5. Испанское «femenino» программа знала, а
мексиканское «femenil» («Liga MX Femenil», «América Femenil») — нет: матч
женской лиги шёл мужским и мог слиться с мужским матчем тех же клубов.

ПРАВИЛА (что сторожится):
  1. заголовок или лига (`leagues.category`): «femenil», «femeniles» → W на
     сайте любого языка — это имя собственное лиги, его так пишут и
     английские, и испанские сайты;
  2. имя команды (`names.category`): «América Femenil» → W;
  3. пара (`names.pair_category`): слово у одной команды или в турнире —
     пара женская;
  4. чужие слова не задеты: «Liga MX», «Femenino» (как раньше W),
     «Fenil», «Femenilla» — не пол.

В сеть не ходит, база не нужна:
    python scripts/test_femenil.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import leagues, names  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


print("1. заголовок и лига — на сайте любого языка")
for текст, языки, ждём in (
        ("Liga MX Femenil", None, "W"),
        ("Liga MX Femenil", ("en",), "W"),
        ("Liga MX Femenil", ("es",), "W"),
        ("LIGA MX FEMENIL: América - Tigres", ("de",), "W"),
        ("Selecciones Femeniles", ("es",), "W"),
        ("Liga MX Femenil Sub-19", ("es",), "U19 W")):
    проверка(f"«{текст}» {языки} → «{ждём}»", leagues.category(текст, языки), ждём)

print("2. имя команды")
for имя, ждём in (("América Femenil", "W"), ("Tigres UANL Femenil", "W"),
                  ("Chivas Femenil U19", "U19 W")):
    проверка(f"«{имя}» → «{ждём}»", names.category(имя), ждём)

print("3. пара")
проверка("слово у одной команды", names.pair_category("América Femenil", "Tigres", ""), "W")
проверка("слово в турнире", names.pair_category("América", "Tigres", "Liga MX Femenil"), "W")

print("4. чужие слова не задеты")
for текст, ждём in (("Liga MX", ""), ("Femenino", "W"), ("Fenil", ""), ("Femenilla", "")):
    проверка(f"лига «{текст}» → «{ждём}»", leagues.category(текст, ("es",)), ждём)
for имя, ждём in (("América", ""), ("Tigres UANL", ""), ("Femenilla CF", "")):
    проверка(f"команда «{имя}» → «{ждём}»", names.category(имя), ждём)

print(f"\nитог: зелёных {зелёных}, красных {красных}")
sys.exit(1 if красных else 0)
