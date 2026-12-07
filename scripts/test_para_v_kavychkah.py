# -*- coding: utf-8 -*-
"""Книга 203: пара, взятая в кавычки целиком, — кавычка стоит на границе имени.

trt.net.tr пишет заголовок так: «FA Cup 2. Tur Futbol Karşılaşması "Salisbury
- Blackpool"». Тире пары режет его внутри кавычек; делителей заголовка перед
именем нет, и учёба словаря (`canon.apply`) клала в словарь команд
«Tur Futbol Karşılaşması Salisbury» (#316456, 06.12 — записанный предел книги
197). Замер по 14 сборам (5257 строк): таких заголовков 7, все trt.net.tr;
правило К6 меняет стороны только у них. Правило — `app/canon.py`, раздел
«Книга 203».

Заголовки ниже — живые, из сборов 01–07.12.2026.

Запуск: venv\\Scripts\\python.exe scripts/test_para_v_kavychkah.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="kavychka-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, names  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def стороны(заголовок: str) -> tuple[str, str]:
    """Что `_entry_sides` отдаёт для одного заголовка."""
    got = list(canon._entry_sides({"entries": [{"raw_title": заголовок}]}))
    return got[0] if got else ("", "")


def имена(заголовок: str, хозяева: str, гости: str) -> tuple[str, str]:
    """Имена из заголовка против команд игры — как их берёт учёба словаря."""
    h, a = стороны(заголовок)
    return (canon.title_name(h, True, хозяева, хозяева),
            canon.title_name(a, False, гости, гости))


#: заголовок trt.net.tr, команды игры, имена, которые должны выйти
ПАРА_В_КАВЫЧКАХ = (
    ('FA Cup 2. Tur Futbol Karşılaşması "Salisbury - Blackpool"',
     "Salisbury FC", "Blackpool FC", ("Salisbury", "Blackpool")),
    ('FA Cup 2. Tur Futbol Karşılaşması "Wimborne Town - Bradford City"',
     "Wimborne Town FC", "Bradford City", ("Wimborne Town", "Bradford City")),
    ('FA Cup 2. Tur Futbol Karşılaşması "AFC Fylde - Luton Town"',
     "AFC Fylde", "Luton Town", ("AFC Fylde", "Luton Town")),
    ('FA Cup 2. Tur Futbol Karşılaşması "Plymouth Parkway - Barnet"',
     "Plymouth Parkway", "Barnet FC", ("Plymouth Parkway", "Barnet")),
    ('FA Cup 2. Tur Futbol Karşılaşması "Barrow AFC - Kidderminster Harriers"',
     "Barrow FC", "Kidderminster", ("Barrow AFC", "Kidderminster Harriers")),
    ('FA Cup 2. Tur Futbol Karşılaşması "Dover Athletic - Leicester City"',
     "Dover", "Leicester", ("Dover Athletic", "Leicester City")),
    # кавычки отдельно от слов, пробел с обеих сторон
    ('TFF 1.LİG " Mısırlıcomtr Fatih Karagümrük A.Ş - Artı Değer Van Spor Futbol Kulubü "',
     "Mısırlıcomtr Fatih Karagümrük", "Artı Değer Van Spor",
     ("Mısırlıcomtr Fatih Karagümrük A.Ş", "Artı Değer Van Spor Futbol Kulubü")),
)

#: заголовок, сайт — стороны обязаны остаться, какими были до правила
НЕ_ТРОГАТЬ = (
    ('Чемпионат Италии. Прямая трансляция. "Венеция" - "Сассуоло"', "ntvplus.tv: кавычки парами"),
    ('Альфа-Банк Российская Премьер-Лига. тур 17. Live. "Спартак" - "Динамо" (Москва)', "ntvplus.tv: город за кавычкой"),
    ('Europos taurė. "Neptūnas" - "Niners Chemnitz"', "tv3.lt: кавычки парами"),
    ("Футбол. Англия кубогы. 1/6 финал. «Гуисли» — «Ноттс Каунти». Прямая трансляция", "sports.kz: ёлочки парами"),
    ('ליגה לאומית בכדורסל: מכבי פ"ת - א.ס. אשקלון/קרית גת, מחזור 10', "sport5.co.il: сокращение у хозяев"),
    ('הפועל ר"ג - מכבי חיפה', "sport1.maariv.co.il: сокращение у хозяев"),
    ('מכבי נתניה - מכבי פ"ת', "sport1.maariv.co.il: сокращение у гостей"),
    ('יורוליג: בסקוניה - מכבי ת"א, מחזור 15', "sport5.co.il: сокращение у гостей"),
    ('מכבי פ"ת - הפועל ת"א', "иврит: сокращения у обеих сторон"),
    ('FIBA čempionų lyga. Trabzonspor" - Vilniaus "Rytas', "tv3.lt: опечатка, кавычки наизнанку"),
    ('Альфа-Банк Российская Премьер-Лига. Тур 17. Прямая трансляция. "Родина" - ЦСКА', "ntvplus.tv: кавычки только у хозяев"),
    ('Portugalijos "Primeira" futbolo lyga. Santa Clara - FC Porto', "tv3.lt: кавычки у лиги"),
    ('Баскетбол. Winline Basket Cup. Прямая трансляция. ЦСКА - "Зенит" (Санкт-Петербург)', "ntvplus.tv: кавычки только у гостей"),
    ('FIBA čempionų lyga. A grupė. Nantero "92" - Vilniaus "Rytas"', "кавычки внутри имени, парами"),
    ('Kupa "Salisbury - Blackpool', "закрывающей нет — одной кавычки мало"),
    ('Kupa Salisbury - Blackpool"', "открывающей нет — одной кавычки мало"),
)

EDGE = " «»\"'."


def прежние_стороны(заголовок: str) -> tuple[str, str]:
    """Стороны, как их резали до книги 203 (без правила К6)."""
    title = canon.bare_title(заголовок)
    for sep in canon._SEPS:
        if sep in title:
            h, _, a = title.partition(sep)
            if 0 < len(h.strip()) <= 60 and 0 < len(a.strip()) <= 60:
                return h.strip(EDGE), a.strip(EDGE)
            break
    return "", ""


def main() -> int:
    print("Пара в кавычках целиком: имена без заголовка (живые заголовки trt.net.tr)")
    for заголовок, хозяева, гости, ждём in ПАРА_В_КАВЫЧКАХ:
        проверка(заголовок[:70], имена(заголовок, хозяева, гости), ждём)
        проверка("  стороны: слов заголовка нет", стороны(заголовок), ждём)

    print("Кавычки другого вида — правило то же")
    проверка("“…” типографские",
             стороны("FA Cup 2. Tur Futbol Karşılaşması “Salisbury - Blackpool”"), ("Salisbury", "Blackpool"))
    проверка("«…» ёлочки",
             стороны("Кубок Англии 2 тур «Солсбери — Блэкпул»"), ("Солсбери", "Блэкпул"))
    проверка("„…“ лапки",
             стороны("FA Cup 2. Runde „Salisbury - Blackpool“"), ("Salisbury", "Blackpool"))
    проверка("после пары — хвост заголовка",
             стороны('Kupa maçı "Salisbury - Blackpool" canlı yayın'), ("Salisbury", "Blackpool"))
    проверка("перед парой — название в кавычках и пара в кавычках",
             canon.quoted_sides('Кубок "Пари". "Спартак', 'Динамо" прямой эфир'), ("Спартак", "Динамо"))
    проверка("заголовок начинается с пары в кавычках",
             стороны('"Salisbury - Blackpool"'), ("Salisbury", "Blackpool"))

    print("Не трогаем: кавычки парами, сокращения иврита, опечатки, одна кавычка")
    for заголовок, что in НЕ_ТРОГАТЬ:
        проверка(f"{что}: «{заголовок[:60]}»", стороны(заголовок), прежние_стороны(заголовок))
    проверка("иврит: сокращение осталось в имени",
             стороны('מכבי פ"ת - הפועל ת"א'), ('מכבי פ"ת', 'הפועל ת"א'))
    проверка("кавычки парами: `quoted_sides` отдаёт стороны как были",
             canon.quoted_sides('Прямая трансляция. "Венеция"', '"Сассуоло"'),
             ('Прямая трансляция. "Венеция"', '"Сассуоло"'))
    проверка("после кавычки у хозяев пусто — не граница",
             canon.quoted_sides('Kupa Salisbury "', 'Blackpool"'), ('Kupa Salisbury "', 'Blackpool"'))
    проверка("до кавычки у гостей пусто — не граница",
             canon.quoted_sides('Kupa "Salisbury', '" Blackpool'), ('Kupa "Salisbury', '" Blackpool'))

    print("Сквозная: `apply` пишет в словарь имя, а не кусок заголовка")
    conn = db.connect()
    db.init_db(conn)
    names.set_overrides({})
    время = "2026-12-06T16:00"
    игра = {"home": "Salisbury", "away": "Blackpool", "league": "FA Cup", "sport": "F",
            "start_kyiv": время,
            "entries": [{"source": "trt.net.tr", "raw_title":
                         'FA Cup 2. Tur Futbol Karşılaşması "Salisbury - Blackpool"'}]}
    эталон = {"home": "Salisbury FC", "away": "Blackpool FC", "league": "ENGLAND: FA Cup",
              "sport": "F", "start_kyiv": время, "fs_id": "test203"}
    aligned = canon.align([игра], [эталон], {})
    проверка("пара сведена уверенно", len(aligned["sure"]), 1)
    canon.apply(conn, aligned)
    записано = {r["alias"] for r in conn.execute("SELECT alias FROM team_aliases")}
    куски = sorted(a for a in записано if "Karşılaşması" in a or "Tur" in a or "Cup" in a or '"' in a)
    проверка("кусков заголовка в словаре нет", куски, [])
    проверка("имена сайта в словаре есть", {"Salisbury", "Blackpool"} <= записано, True)
    conn.close()

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
