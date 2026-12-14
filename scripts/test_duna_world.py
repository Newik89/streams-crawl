# -*- coding: utf-8 -*-
r"""mediaklikk.hu: канал Duna World (книга 218).

Жалоба владельца 14.12.2026 (игра #13545): Ferencváros — Puskás Akadémia
показывал Duna World, а мы у MTVA брали только M4 Sport и M4 Sport+.

1. разборщик знает номер 4 — «Duna World», матч из его блока читается;
2. каналы, которые не опознаны (номер 3 — Duna), по-прежнему пропускаются;
3. отбор по списку каналов обхода работает и для Duna World;
4. сценарий плана шлёт сайту три канала, в том же порядке, с хвостовой запятой.

В сеть не ходит:
    python scripts/test_duna_world.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

from app.parsers import mediaklikk_hu  # noqa: E402
import add_mediaklikk_days as plan  # noqa: E402

всего = красных = 0


def проверка(имя, условие, подробно=""):
    global всего, красных
    всего += 1
    if not условие:
        красных += 1
    print(("✅ " if условие else "❌ ") + имя + (f" — {подробно}" if подробно and not условие else ""))


def блок(номер, передачи):
    строки = "".join(
        f'<li class="program_body" data-from="{когда}"><div class="time"><time>'
        f'{когда[11:16]}</time></div><div class="elo dn" style="display: none">Élő</div>'
        f'<div class="program_info"><h1>{заголовок}</h1><p>{подзаголовок}</p></div></li>'
        for когда, заголовок, подзаголовок in передачи)
    return (f'<div class="tvguide channel mainsite"><div class="channel_logo" '
            f'style="background-image: url(/channel_logos_small/{номер}_h.png)"></div>'
            f'<p class="channel_name"></p><ul>{строки}</ul></div>')


# разметка пробы #677 (14.12.2026), сокращённая до нужных строк
СТРАНИЦА = (
    блок(3, [("2026-12-14 19:30:00+0100", "Híradó", "")])
    + блок(30, [("2026-12-14 19:50:00+0100", "Női kézilabda",
                 "Győri Audi ETO KC - FTC-Rail Cargo Hungaria mérkőzés")])
    + блок(4, [("2026-12-14 13:24:12+0100", "Telesport", "237. rész"),
               ("2026-12-14 19:20:00+0100", "OTP Bank Liga",
                "Ferencvárosi TC - Puskás Akadémia FC mérkőzés")]))

print("1. Duna World опознан по номеру 4")
все = mediaklikk_hu.parse(СТРАНИЦА)
дуна = [p for p in все if p.channel_raw == "Duna World"]
проверка("номер 4 в разборщике — «Duna World»", mediaklikk_hu.CHANNELS.get("4") == "Duna World")
проверка("из блока Duna World прочитаны обе передачи", len(дуна) == 2, str(дуна))
матч = [p for p in дуна if p.title == "OTP Bank Liga"]
проверка("матч Ferencváros — Puskás Akadémia на Duna World в 19:20",
         bool(матч) and матч[0].raw_time == "19:20"
         and "Ferencvárosi TC" in матч[0].match_raw
         and "Puskás Akadémia FC" in матч[0].match_raw
         and "mérkőzés" not in матч[0].match_raw, str(матч))
проверка("первый показ пары помечен эфиром", bool(матч) and матч[0].live_raw == "élő", str(матч))

print("2. неопознанные каналы пропускаются, прежние целы")
проверка("номер 3 (Duna) в обход не взят", "3" not in mediaklikk_hu.CHANNELS
         and not [p for p in все if p.title == "Híradó"])
проверка("M4 Sport читается как раньше",
         [p.title for p in все if p.channel_raw == "M4 Sport"] == ["Női kézilabda"])
проверка("M4 Sport и M4 Sport+ на своих номерах",
         mediaklikk_hu.CHANNELS.get("30") == "M4 Sport"
         and mediaklikk_hu.CHANNELS.get("34") == "M4 Sport+")

print("3. отбор по каналам обхода")
только_м4 = mediaklikk_hu.parse(СТРАНИЦА, channels={"M4 Sport"})
проверка("без Duna World в списке обхода его строки не берутся",
         {p.channel_raw for p in только_м4} == {"M4 Sport"})
только_дуна = mediaklikk_hu.parse(СТРАНИЦА, channels={"Duna World"})
проверка("с Duna World в списке — берутся только они",
         {p.channel_raw for p in только_дуна} == {"Duna World"} and len(только_дуна) == 2)

print("4. сценарий плана")
проверка("сайту шлются три номера с хвостовой запятой",
         plan.POST_FIELDS["ChannelIds"] == "30,34,4,", plan.POST_FIELDS["ChannelIds"])
проверка("короткие коды в том же порядке",
         plan.POST_FIELDS["ShortCodes"] == "m4,m4p,dw,", plan.POST_FIELDS["ShortCodes"])
проверка("имена в том же порядке",
         plan.POST_FIELDS["Names"] == "M4 Sport,M4 Sport +,Duna World,", plan.POST_FIELDS["Names"])
проверка("каждый номер сценария известен разборщику под тем же именем",
         all(mediaklikk_hu.CHANNELS.get(n) == имя for n, _, _, имя in plan.CHANNELS))

print(f"\nпроверок: {всего}, зелёных: {всего - красных}, красных: {красных}")
raise SystemExit(1 if красных else 0)
