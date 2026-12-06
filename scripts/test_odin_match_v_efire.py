# -*- coding: utf-8 -*-
r"""Книга 199 — один матч лиги в окне эфира (жалоба #12845, владелец 03.12.2026:
«запусти агента пусть проверит что это за игра почему она без перевода и не
снята с эталона»).

yallakora.com показал «طلائع الجيش — الاتحاد السكندري» (Кубок лиги Египта,
03.12 20:00). Эталон матч знает минута в минуту — «El Gaish — Al Ittihad», но
арабских написаний в словаре не было, а буквами арабское письмо (без гласных)
твёрдо не читается; мост «лига + время» видел в ±3 часа два матча Кубка лиги и
выбрать не смог. Правило `canon._lone_in_air` (О1–О9) берёт матч, когда в окне
ЭФИРА показа у эталона один матч этой лиги И буквы обеих сторон на него
похожи. Без букв нельзя: замер 06.12 на 40 сборах — «один матч лиги в окне
эфира» у пяти игр из семи был ЧУЖИМ (матча сайта у эталона нет вовсе).

Проверки:
  1. сама жалоба: игра сводится, пометка `HOW_AIR`;
  2. ловушки из живых сборов: чужой единственный матч лиги (четыре игры на
     иврите), два матча лиги в окне эфира, латиница, порядок сторон, стена
     словаря, сторона узнана в другом матче, женский матч, края окна эфира;
  3. словарь: обе стороны учатся ответом «ответила программа»;
  4. самопроверка сбора, проверка 16: что сервер сведёт сам — в справку, что
     не сведёт — подозрение;
  5. место правил в коде.

В сеть не ходит, базу берёт временную:
    python scripts/test_odin_match_v_efire.py
"""

from __future__ import annotations

import inspect
import os
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

TMP = Path(tempfile.mkdtemp(prefix="odin-match-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, dictionary, names  # noqa: E402
import audit_run  # noqa: E402

KYIV = ZoneInfo("Europe/Kyiv")
зелёных = красных = 0


def проверка(имя: str, вышло, ждём) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


def свежая_база():
    # своя база на сценарий: прошлую Windows держит открытой до конца
    свежая_база.n = getattr(свежая_база, "n", 0) + 1
    os.environ["STREAMS_DB"] = str(TMP / f"test{свежая_база.n}.db")
    conn = db.connect()
    db.init_db(conn)
    names.set_overrides({})
    return conn


#: словарь лиг: подпись сайта → лига по словарю (как на сервере 03.12)
ЛИГИ = {"Egyptian League Cup": "EGYPT: League Cup",
        "ליגה צרפתית שנייה": "FRANCE: Ligue 2",
        "ליגת האלופות בכדורסל": "EUROPE: Champions League",
        "ליגת העל בכדורגל": "ISRAEL: Ligat ha'Al",
        "دوري المحترفين": "EGYPT: Division 2 A"}


def игра(home, away, league="Egyptian League Cup", sport="F", start="2026-12-03T20:00"):
    return {"home": home, "away": away, "league": league, "sport": sport,
            "start_kyiv": start}


def эталон(home, away, league, start, sport="F", местные=None):
    return {"home": home, "away": away, "league": league, "sport": sport,
            "start_kyiv": start, "fs_id": f"{home}-{away}", "names": местные or {}}


# ── живые записи эталона (сборы 31.10–03.12, местные написания — как у flashscore)
ГАИШ = эталон("El Gaish", "Al Ittihad", "EGYPT: League Cup", "2026-12-03T20:00", местные={
    "el": ["Τάλα Ελ Γκαΐς", "Αλ Ιτιχάντ"], "bg": ["Ел Гаиш", "Ал Итихат"],
    "hu": ["El Gaish", "Al Ittihad"], "tr": ["El Gaish", "Al Ittihad"],
    "ru": ["Тала Аль Гаиш", "Аль-Иттихад"], "uk": ["Ель-Гаїш", "Аль-Іттіхад"]})
ГАИШ["fs_id"] = "0bMR1A6s"
#: второй матч Кубка лиги в тот же вечер — из-за него мост ±3 ч и молчал
АСЬЮТ = эталон("Asyut Petroleum", "Arab Contractors", "EGYPT: League Cup", "2026-12-03T17:00", местные={
    "el": ["Ασιούτ Πετρόλιουμ", "Αλ Μοκαουλούν"], "bg": ["Асют Петролиум", "Арабски изпълнители"],
    "ru": ["Асьют Петролеум", "Араб Контракторс"], "uk": ["Асьют Петролеум", "Араб Контракторс"]})
#: сосед по минуте из другой страны
СОСЕД = эталон("Nancy", "Paris FC", "FRANCE: Ligue 2", "2026-12-03T20:00")
ЖАЛОБА = ("طلائع الجيش", "الاتحاد السكندري")

#: чужие единственные матчи лиги в окне эфира: игра сайта и то, что стояло у эталона
ЧУЖИЕ = [
    ("«ריימס — סושו» (Reims — Sochaux) и Annecy — Montpellier",
     игра("ריימס", "סושו", "ליגה צרפתית שנייה", start="2026-10-31T14:55"),
     эталон("Annecy", "Montpellier", "FRANCE: Ligue 2", "2026-10-31T15:00", местные={
         "el": ["Ανεσί", "Μονπελιέ"], "bg": ["Анеси", "Монпелие"], "ru": ["Анси", "Монпелье"],
         "uk": ["Аннесі", "Монпельє"]})),
    ("«מונפלייה — מץ» (Montpellier — Metz) и Clermont — Rodez",
     игра("מונפלייה", "מץ", "ליגה צרפתית שנייה", start="2026-11-07T14:55"),
     эталон("Clermont", "Rodez", "FRANCE: Ligue 2", "2026-11-07T15:00", местные={
         "el": ["Κλερμόν", "Ροντέ"], "bg": ["Клермон", "Роде"], "ru": ["Клермон", "Родез"],
         "uk": ["Клермон", "Родез"]})),
    ("«לגיה ורשה — גלאטסראיי» (Legia — Galatasaray) и Salon Vilpas — Antwerp Giants",
     игра("לגיה ורשה", "גלאטסראיי", "ליגת האלופות בכדורסל", sport="B", start="2026-11-03T18:55"),
     эталон("Salon Vilpas", "Antwerp Giants", "EUROPE: Champions League", "2026-11-03T19:30", sport="B",
            местные={"el": ["Σαλόν Βίλπας", "Αντβέρπ Τζάιαντς"], "ru": ["Вилпас", "Антверпен"]})),
    ("«הפועל גליל עליון — עירוני נס ציונה» и Maccabi Petah Tikva — H. Beer Sheva",
     игра("הפועל גליל עליון", "עירוני נס ציונה", "ליגת העל בכדורגל", start="2026-11-01T20:00"),
     эталон("Maccabi Petah Tikva", "H. Beer Sheva", "ISRAEL: Ligat ha'Al", "2026-11-01T20:00")),
]


def где(aligned: dict, game: dict) -> str:
    for key in ("sure", "ask"):
        if any(g is game for g, _, _ in aligned[key]):
            return key
    return "missed" if any(g is game for g in aligned["missed"]) else "нигде"


def итог(g, refs):
    a = canon.align([g], refs, ЛИГИ)
    fs = next((ref.get("fs_id") for x, ref, _ in a["sure"] if x is g), None)
    return где(a, g), g.get("канон_как"), fs


def рядом(g, refs):
    # окно ±3 ч так, как его строит `align`
    start = canon._parse(g["start_kyiv"])
    near = [(r, canon._parse(r["start_kyiv"])) for r in refs]
    return [(r, s) for r, s in near if abs(start - s) <= canon.WINDOW], start


def один(g, refs):
    near, start = рядом(g, refs)
    pick = canon._lone_in_air(g, near, start, ЛИГИ)
    return pick.get("fs_id") if pick else None


def moderation(conn, raw):
    return conn.execute("SELECT status, answered_by, suggestion FROM moderation "
                        "WHERE kind = 'team' AND raw_value = ?", (raw,)).fetchall()


def алиас(conn, raw):
    row = conn.execute("SELECT t.canonical_name FROM team_aliases a JOIN teams t "
                       "ON t.id = a.team_id WHERE a.alias = ?", (raw,)).fetchone()
    return row[0] if row else None


def строка(home, away, league, when, sport="F"):
    return SimpleNamespace(home=home, away=away, sport=sport, league=league,
                           start_kyiv=datetime.fromisoformat(when).replace(tzinfo=KYIV),
                           program=SimpleNamespace(league_raw=league))


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    names.set_overrides({})

    print("1. жалоба #12845: арабская пара, в окне эфира один матч Кубка лиги")
    g = игра(*ЖАЛОБА)
    проверка("игра сводится с El Gaish — Al Ittihad, решение программы — «один матч лиги в окне эфира»",
             итог(g, [АСЬЮТ, ГАИШ, СОСЕД]), ("sure", canon.HOW_AIR, "0bMR1A6s"))
    проверка("похожесть сторон по местам — выше порогов (слабая 60, сильная 70)",
             (min(canon._side_scores(g, ГАИШ)) >= canon.AIR_WEAK,
              max(canon._side_scores(g, ГАИШ)) >= canon.AIR_STRONG), (True, True))
    проверка("пороги: слабая сторона 60, сильная 70", (canon.AIR_WEAK, canon.AIR_STRONG), (60, 70))
    g = игра(*ЖАЛОБА, start="2026-12-03T19:45")
    проверка("показ начат за 15 минут до матча (студия) — сводится",
             итог(g, [АСЬЮТ, ГАИШ, СОСЕД])[:2], ("sure", canon.HOW_AIR))

    print("2. ловушки")
    for имя, g, ref in ЧУЖИЕ:
        проверка(f"чужой единственный матч лиги: {имя} — не сводится",
                 (один(g, [ref]), итог(g, [ref])[0]), (None, "missed"))
    вторая = эталон("Zamalek", "Pyramids", "EGYPT: League Cup", "2026-12-03T20:30")
    g = игра(*ЖАЛОБА)
    проверка("О4: два матча лиги в окне эфира — правило молчит", один(g, [ГАИШ, вторая, АСЬЮТ]), None)
    проверка("О4: … и игра остаётся как на сайте", итог(g, [ГАИШ, вторая, АСЬЮТ])[0], "missed")
    g = игра(*ЖАЛОБА, league="")
    проверка("О3: лиги у игры нет — правило молчит", один(g, [ГАИШ, АСЬЮТ]), None)
    g = игра(*ЖАЛОБА, league="كأس الرابطة")
    проверка("О3: подпись лиги словарь не перевёл — правило молчит", один(g, [ГАИШ, АСЬЮТ]), None)
    g = игра("Tlai Al Jysh", "Al Athad Al Skndry")
    проверка("О2: та же пара латиницей — правило молчит (латиница читается по буквам)",
             один(g, [ГАИШ, АСЬЮТ]), None)
    g = игра(ЖАЛОБА[1], ЖАЛОБА[0])
    проверка("О6: стороны записаны наоборот — по местам не похоже, правило молчит",
             один(g, [ГАИШ, АСЬЮТ]), None)
    g = игра(*ЖАЛОБА)
    проверка("О1: сторона-заглушка — правило молчит",
             один(игра(ЖАЛОБА[0], "TBA"), [ГАИШ, АСЬЮТ]), None)
    женский = dict(ГАИШ, home="El Gaish W", away="Al Ittihad W")
    проверка("О5: у эталона женский матч — правило молчит", один(g, [женский, АСЬЮТ]), None)
    names.set_overrides({ЖАЛОБА[0]: "Zamalek"})
    проверка("О8: словарь знает сторону другой командой — стена", один(игра(*ЖАЛОБА), [ГАИШ, АСЬЮТ]), None)
    names.set_overrides({ЖАЛОБА[1]: "Al Ittihad"})
    другой = эталон("Smouha", "Al Ittihad", "EGYPT: Premier League", "2026-12-03T18:00")
    проверка("О9: сторона узнана твёрдо в другом матче окна — сайт показывает тот матч",
             (один(игра(*ЖАЛОБА), [ГАИШ, АСЬЮТ]), один(игра(*ЖАЛОБА), [ГАИШ, АСЬЮТ, другой])),
             ("0bMR1A6s", None))
    names.set_overrides({})
    for сдвиг, ждём in ((-15, "0bMR1A6s"), (-16, None), (60, "0bMR1A6s"), (61, None)):
        матч = dict(ГАИШ, start_kyiv=(datetime(2026, 12, 3, 20, 0)
                                      + timedelta(minutes=сдвиг)).isoformat(timespec="minutes"))
        проверка(f"О4: матч на {сдвиг:+d} мин от показа — {'берётся' if ждём else 'вне окна эфира'}",
                 один(игра(*ЖАЛОБА), [матч]), ждём)

    print("3. словарь: обе стороны — «ответила программа»")
    conn = свежая_база()
    g = игра(*ЖАЛОБА)
    canon.apply(conn, canon.align([g], [АСЬЮТ, ГАИШ, СОСЕД], ЛИГИ))
    ответ = f"{dictionary.PROGRAM_MARK}: один матч лиги в окне эфира, обе стороны похожи"
    for написание, команда in zip(ЖАЛОБА, ("El Gaish", "Al Ittihad")):
        проверка(f"«{написание}» → {команда}: строка «Названий» закрыта программой",
                 [(r["status"], r["answered_by"], r["suggestion"]) for r in moderation(conn, написание)],
                 [("done", ответ, команда)])
        проверка(f"«{написание}» лежит в словаре за {команда}", алиас(conn, написание), команда)
    проверка("обе записи видны во вкладке «Ответила программа»",
             sorted(r["raw_value"] for r in dictionary.auto_answered(conn, "team")), sorted(ЖАЛОБА))
    names.set_overrides(dictionary.team_overrides(conn))
    g = игра(*ЖАЛОБА)
    проверка("следующая заливка сводит пару уже по словарю, без решения программы",
             итог(g, [АСЬЮТ, ГАИШ, СОСЕД]), ("sure", None, "0bMR1A6s"))
    names.set_overrides({})

    print("4. самопроверка сбора, проверка 16")
    audit_run._TEAM_CANON.clear()
    audit_run._TEAM_CANON.update({"": "", "ריימס": "Reims"})      # словарь знает только Реймс
    слабый = эталон("Maleyeit Kafr El Zayiat", "WE SC", "EGYPT: Division 2 A", "2026-12-03T15:00")
    игры = {"эталон": [АСЬЮТ, ГАИШ, СОСЕД, слабый, ЧУЖИЕ[0][2], ЧУЖИЕ[1][2]],
            "games": [{"start_kyiv": "2026-12-03T20:00"}, {"start_kyiv": "2026-10-31T15:00"},
                      {"start_kyiv": "2026-11-07T15:00"}]}
    site = audit_run.Site("yallakora.com")
    site.rows = [(строка(*ЖАЛОБА, "Egyptian League Cup", "2026-12-03T20:00"), "p"),
                 (строка(*ЖАЛОБА, "Egyptian League Cup", "2026-12-03T20:00"), "p"),       # та же строка дважды
                 (строка("مالية كفر الزيات", "المصرية للاتصالات", "دوري المحترفين", "2026-12-03T15:00"), "p")]
    иврит = audit_run.Site("sport5.co.il")
    иврит.rows = [(строка("ריימס", "סושו", "ליגה צרפתית שנייה", "2026-10-31T14:55"), "p"),
                  (строка("מונפלייה", "מץ", "ליגה צרפתית שנייה", "2026-11-07T14:55"), "p")]
    сайты = {"yallakora.com": site, "sport5.co.il": иврит}
    подозрения, справка = audit_run.check_lone_in_air(сайты, игры, ЛИГИ)
    проверка("жалоба #12845 — сервер сведёт сам: не подозрение, одна строка справки",
             ([x for x in подозрения if ЖАЛОБА[0] in x],
              [x for x in справка if x.startswith("yallakora.com: 1 ")] != []), ([], True))
    проверка("арабская пара со слабой стороной (83 и 28) — подозрение с матчем эталона",
             [("مالية كفر الزيات" in x and "Maleyeit Kafr El Zayiat — WE SC" in x and "Названиях" in x)
              for x in подозрения if x.startswith("yallakora.com")], [True])
    проверка("словарь знает одну сторону («ריימס» = Reims) — пару ведут другие правила, не подозрение",
             [x for x in подозрения if "ריימס" in x], [])
    проверка("обе стороны не известны, единственный матч лиги чужой — подозрение (решит человек)",
             len([x for x in подозрения if "מונפלייה" in x and "Clermont — Rodez" in x]), 1)
    проверка("подозрений всего два", len(подозрения), 2)
    вторая = эталон("Zamalek", "Pyramids", "EGYPT: Division 2 A", "2026-12-03T15:30")
    игры2 = dict(игры, эталон=игры["эталон"] + [вторая])
    проверка("два матча лиги в окне эфира — не подозрение",
             [x for x in audit_run.check_lone_in_air(сайты, игры2, ЛИГИ)[0] if "مالية" in x], [])
    проверка("без эталона молчит", audit_run.check_lone_in_air(сайты, {"эталон": []}, ЛИГИ), ([], []))
    audit_run._TEAM_CANON.clear()

    print("5. место правил в коде")
    проверка("последний ход сверки зовёт `_lone_in_air` после правил книг 192 и 193",
             inspect.getsource(canon._minute_pass).index("_firm_side_minute(")
             < inspect.getsource(canon._minute_pass).index("_rival_mixup(")
             < inspect.getsource(canon._minute_pass).index("_lone_in_air("), True)
    проверка("самопроверка печатает раздел 16 и зовёт `check_lone_in_air`",
             ("check_lone_in_air(sites, games)" in inspect.getsource(audit_run.main),
              '"16. ' in inspect.getsource(audit_run.main)), (True, True))
    проверка("правило и самопроверка смотрят одно окно эфира (`air_league_matches`)",
             ("air_league_matches(" in inspect.getsource(canon._lone_in_air),
              "air_league_matches(" in inspect.getsource(audit_run.check_lone_in_air)), (True, True))

    print(f"\nитог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
