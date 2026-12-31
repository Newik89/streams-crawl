# -*- coding: utf-8 -*-
r"""Слова из трёх вкладок «Названий» (книга 244, слово владельца 31.12.2026).

Повод: 25 открытых вопросов «Вид спорта», 24 отсеянных и ещё 274 разных
заголовка без вида спорта в сборах за месяц (26.11–30.12). Владелец: «много
сырой информации для меня, на основе которой я не могу определить… разобрать,
чтоб сайт в дальнейшем сам определял». Почти каждый вопрос упирался в слово,
которого программа не знала. Слова дописаны в `data/markers.json` → `sport`.
Группу «передачи и записи» владелец 31.12 брать не велел — её здесь нет.

Что сторожится:

1. чужие виды спорта из очереди и из сборов за месяц читаются чужими, и вид —
   тот самый (вкладка «Other Sport»);
2. наши турниры узнаются: Fizz Liga, Лига наций по-венгерски, «UEFA», Кубок
   Германии по-литовски, «EL:» чешского канала, Кубок Дэвиса;
3. Mutua Madrid Open не в апреле–мае — запись, а не матч (правило 1);
4. новое не задело старое: слово чужого вида раньше слова «UEFA» (футзал
   остаётся футзалом), «let» и «el» без двоеточия — обычные слова, «Bob» —
   имя, заголовки настоящих матчей читаются как раньше.

В сеть не ходит, базу не трогает:

    python scripts/test_slova_nazvaniy_87.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import sport                                # noqa: E402
from app.live import greek_plain                     # noqa: E402

passed, failed = 0, []


def check(name, cond, extra=""):
    global passed
    if cond:
        passed += 1
        print("  ✔", name)
    else:
        failed.append(name)
        print("  ✖", name, extra)


SPORTS = sport.load()


def решение(строка: str, пара=None, месяц: int = 0):
    return SPORTS.decide(greek_plain(строка), строка, пара, month=месяц)


# ── 1. чужие виды спорта ─────────────────────────────────────────────────────
print("1. Чужие виды спорта из очереди и сборов за месяц")
ЧУЖИЕ = [
    ("Pallanuoto Maschile: Sardinia Cup 2026 3a giornata: Italia - Croazia", "сёрфинг и вода"),
    ("Παγκόσμιο Κύπελλο Υδατοσφαίρισης Γυναικών: Ελλάδα – Αυστραλία", "сёрфинг и вода"),
    ("Водное поло. Кубок мира. Женщины. Испания - Италия", "сёрфинг и вода"),
    ("MS v curlingu smíšených dvojic 2027 Finsko", "зимние"),
    ("Curling: Schweiz – Sverige", "зимние"),
    ("Freestyle: Coppa del mondo 2026-2027 - Copper Mountain: Half Pipe", "зимние"),
    ("Bob a 4: Coppa del Mondo 2026/27 - Corti", "зимние"),
    ("Monobob. Coppa del Mondo Cortina: Discesa femminile - 1a manche", "зимние"),
    ("Combinata Nordica: Coppa del Mondo 2026 - Ruka: gara 1", "зимние"),
    ("Salto con gli sci: Coppa del Mondo 2026-2027 - Wisla: gara 1", "зимние"),
    ("Rövidpályás gyorskorcsolya világsorozat, műsor, élő adásban", "зимние"),
    ("Terepkerékpár világkupa-sorozat, műsor, élő adásban", "велоспорт"),
    ("WielerZesdaagse Rotterdam - Dag 5", "велоспорт"),
    ("Vívó Európa-bajnokság, műsor, élő adásban", "единоборства"),
    ("Vívó-világbajnokság: Férfi párbajtőr, női kard - csapat elődöntők, döntők", "единоборства"),
    ("Tiro a Volo: Mondiale 2026 - Finale Skeet Uomini", "стрельба и тяжёлая атлетика"),
    ("Tiro a Segno: Coppa del Mondo 2026 - Finali: Carabina 10 mt - Uomini", "стрельба и тяжёлая атлетика"),
    ("Tuffi: Coppa del Mondo 2026 - 3a tappa: Zhaoqing", "плавание"),
    ("LET: Andalucía Costa del Sol - Open de España (4. den)", "гольф"),
    ("CEV Liga mistryň 2026/2027", "волейбол"),
    ("Kvalifikace WBSC Premier 12 mužů 2027", "крикет и бейсбол"),
    ("Investec Champions Cup (T26/27): Leinster - Sale Sharks", "регби"),
    ("Torneo 6 Naciones (T2026): Francia - Inglaterra", "регби"),
    ("CUPRA FIP Finals Tarragona (T2026): Velasco/Eugenio - Caldera/Goenaga", "ракетки"),
    ("Vamos al Frontón (T2026): Laso/Landa - Peña/iztueta (Labrit)", "ракетки"),
    ("Pasaulio U20 čempionatas. Kanada - Latvija", "хоккей"),
    ("Šveicarijos lyga. Bern - Kloten", "хоккей"),
    ("IIHF European Cup of Nations: Norge - Slovakia", "хоккей"),
    ("Golden League: Norge-Holland (k)", "гандбол"),
    ("LIVE Pferdesport Großer Preis von Österreich - Trabrenn-Saisonfinale aus Wien", None),
    ("KEKO RACING TEAM – sezóna 2026", "автоспорт"),
]
for строка, вид in ЧУЖИЕ:
    v = решение(строка)
    check(f"«{строка[:55]}» — {вид or 'чужой'}",
          v.letter == "-" and (вид is None or v.group == вид), (v.letter, v.group, v.word))

# ── 2. наши турниры ──────────────────────────────────────────────────────────
print("2. Наши турниры узнаются")
НАШИ = [
    ("Fizz Liga, műsor, élő adásban", "F"),
    ("UEFA Nemzetek Ligája, műsor, élő adásban", "F"),
    ("УЕФА Еуропа Лигасы-2026/2027. «Андерлехт» — «Хоффенхайм». Тікелей эфир", "F"),
    ('Vokietijos taurė. "Bayer" - "Leipzig"', "F"),
    ("גביע הולנדי: אייאקס - דן בוס", "F"),
    ("קונפרנס ליג: הכוכב האדום - טרבזונספור", "F"),
    ("LALIGA HYPERMOTION (T26/27): CD Leganés - CE Sabadell", "F"),
    ("MC: FC Zlín-FC Viktoria Plzeň", "F"),
    ("EL: Olympiakos Pireus-Real Madrid", "B"),
    ("Copa Davis. Fase Final (T2026): Gran Bretaña - España Partido 2", "T"),
]
for строка, буква in НАШИ:
    v = решение(строка)
    check(f"«{строка[:55]}» → {буква}", v.letter == буква, (v.letter, v.word))

# ── 3. турнир не в свой месяц — запись ───────────────────────────────────────
print("3. Mutua Madrid Open: в мае — теннис, в январе — запись")
строка = "Mutua Madrid Open (T2026): Sinner - Jódar"
v = решение(строка, ("Sinner", "Jódar"), 1)
check("январь — не матч (передача или запись)", v.letter == "-" and v.rule == 1, (v.letter, v.rule, v.group))
v = решение(строка, ("Sinner", "Jódar"), 5)
check("май — теннис", v.letter == "T", (v.letter, v.rule))

# ── 4. новое не задело старое ────────────────────────────────────────────────
print("4. Старое читается как раньше")
v = решение("UEFA Futsal Európa-bajnokság, műsor, élő adásban")
check("футзал УЕФА остаётся футзалом", v.letter == "-" and v.group == "футзал и пляжный", (v.letter, v.group))
v = решение("Футзал. УЕФА Чемпиондар лигасы. 1/8 финал. «Атлетик» — «Семей»")
check("футзал УЕФА (кириллица) остаётся футзалом", v.letter == "-", (v.letter, v.group))
for строка, буква in (
        ("Fotbal: Sparta Praha - Slavia Praha, 130 let derby", "F"),
        ("Fútbol: El Clásico - Real Madrid - Barcelona", "F"),
        ("Tenis: ATP Finals - Bob Bryan / Mike Bryan", "T"),
        ("Basketball: Alba Berlin - Bayern", "B"),
        ("יורוליג: בשיקטאש - מילאנו, מחזור 17, השידור יחל מיד בסיום חדשות הספורט", "B"),
        ("ליגת העל בכדורסל: הפועל גליל עליון - בני הרצליה, מחזור 12", "B"),
        ("Серия А: Милан - Интер", None),
        ("Košarka - NBA liga: Indiana - LA Clippers", "B")):
    v = решение(строка)
    check(f"«{строка[:50]}» → {буква or 'не чужой'}",
          v.letter == буква if буква else v.letter != "-", (v.letter, v.word))

print(f"\nпроверок: {passed + len(failed)}, зелёных: {passed}, "
      f"красных: {len(failed)}")
sys.exit(1 if failed else 0)
