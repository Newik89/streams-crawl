"""Книга 220: лига «вид спорта: название» не мешает узнать страну подписи.

Жалоба владельца 19.12.2026 (#14274): sport5.co.il, заголовок «NBA: ל.א.
קליפרס - גולדן סטייט, עונה סדירה», 24.12 05:30. На витрине игра стояла
«L.a. Kliprs vs Golden State Warriors», лига «NBA» — без полного имени
хозяев и без лиги «USA: NBA», хотя в эталоне в ту же минуту есть матч
«Los Angeles Clippers — Golden State Warriors».

Причина (воспроизведено на базе сервера 20.12):

  * написания «ל.א. קליפרס» словарь не знает (сходство с именем эталона 92,
    ниже порога) — пару буквами не свести;
  * страховочное правило книги 192 (`canon._firm_side_minute`: одна сторона
    твёрдо, та же минута, страна лиги) молчало на условии М2: подпись «NBA»
    записана у четырёх лиг — трёх «USA: …» и старой «BASKETBALL: NBA», у
    которой перед двоеточием вид спорта, а не страна. Страны «разные» —
    страны у подписи не было.

Правило 5 в `dictionary.league_label_countries`: лига с видом спорта вместо
страны в счёт не идёт. Проверяется:

  * правило 5 и прежние правила 3–4 страны подписи;
  * игра жалобы сводится с матчем эталона (`HOW_MINUTE`), без правила 5
    (страны у подписи нет) — остаётся «мимо»;
  * `apply`: написание хозяев ложится в словарь ответом программы.

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_strana_podpisi_vid_sporta.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="strana-podpisi-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, dictionary, names  # noqa: E402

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


#: как в базе сервера 20.12: написание гостей словарь знает, хозяев — нет
СЛОВАРЬ = {"גולדן סטייט": "Golden State Warriors"}
ХОЗЯЕВА, ГОСТИ = "ל.א. קליפרס", "גולדן סטייט"
ВРЕМЯ = "2026-12-24T05:30"
#: матч эталона жалобы и его сосед по часу
CLIPPERS = {"sport": "B", "home": "Los Angeles Clippers",
            "away": "Golden State Warriors", "league": "USA: NBA",
            "fs_id": "ObWqJZBs", "start_kyiv": ВРЕМЯ,
            "names": {"ru": ["Лос-Анджелес Клипперс", "Голден Стэйт Уорриорз"],
                      "el": ["Λος Άντζελες Κλίπερς", "Γκόλντεν Στέιτ Γουόριορς"]}}
СОСЕД = {"sport": "B", "home": "Memphis Grizzlies", "away": "Toronto Raptors",
         "league": "USA: NBA", "fs_id": "A95tAdZQ",
         "start_kyiv": "2026-12-24T03:00"}
#: подпись «NBA» в словаре сервера: четыре лиги, одна — с видом спорта
ЛИГИ_NBA = ("BASKETBALL: NBA", "USA: NBA", "USA: NBA - Pre-season",
            "USA: NBA Cup - Play Offs")


def игра():
    return {"home": ХОЗЯЕВА, "away": ГОСТИ, "league": "NBA", "sport": "B",
            "start_kyiv": ВРЕМЯ}


def где(aligned: dict, game: dict) -> str:
    for key in ("sure", "ask"):
        if any(g is game for g, _, _ in aligned[key]):
            return key
    return "missed" if any(g is game for g in aligned["missed"]) else "нигде"


def пара(aligned: dict, game: dict) -> str | None:
    for g, ref, _ in aligned["sure"]:
        if g is game:
            return ref.get("fs_id")
    return None


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")

    print("Страна подписи лиги: правило 5 (лига с видом спорта вместо страны)")
    conn = свежая_база()
    for подпись, лига in ([("NBA", лига) for лига in ЛИГИ_NBA] + [
            ("Friendly", "BASKETBALL: Friendly"),
            ("Friendly", "TENNIS: Friendly"),
            ("Kup", "SPAIN: Copa del Rey"),
            ("Kup", "ITALY: Coppa Italia"),
            ("Kup", "BASKETBALL: Cup"),
            ("Liga", "SPAIN: LaLiga"),
            ("Liga", "Liga bez strany"),
            ("Liga", "FOOTBALL: Liga"),
            ("Liga włoska", "ITALY: Serie A")]):
        dictionary.remember_league(conn, подпись, лига)
    conn.commit()
    страны = dictionary.league_label_countries(conn)
    проверка("«NBA»: три лиги USA и «BASKETBALL: NBA» — страна USA",
             страны.get("NBA"), "USA")
    проверка("все лиги подписи — с видом спорта: страны нет",
             страны.get("Friendly"), None)
    проверка("страны разные — страны нет, лига с видом спорта не спасает",
             страны.get("Kup"), None)
    проверка("у одной из лиг страны нет вовсе — страны нет",
             страны.get("Liga"), None)
    проверка("подпись одной лиги — её страна (как прежде)",
             страны.get("Liga włoska"), "ITALY")
    проверка("перевода у спорной подписи «NBA» по-прежнему нет",
             dictionary.league_overrides(conn).get("NBA"), None)

    print("Жалоба #14274: ל.א. קליפרס — גולדן סטייט")
    names.set_overrides(СЛОВАРЬ)
    проверка("буквами хозяева не читаются — ниже порога твёрдой стороны",
             canon._side_scores(игра(), CLIPPERS)[0] < canon.FIRM_SIDE, True)
    g = игра()
    a = canon.align([g], [CLIPPERS, СОСЕД], {}, {})
    проверка("старое поведение: страны у подписи нет — игра «мимо»",
             (где(a, g), g.get("канон_как")), ("missed", None))
    g = игра()
    a = canon.align([g], [CLIPPERS, СОСЕД], dictionary.league_overrides(conn),
                    страны)
    проверка("со страной подписи игра сведена с матчем эталона",
             (где(a, g), пара(a, g)), ("sure", "ObWqJZBs"))
    проверка("пометка решения программы", g.get("канон_как"), canon.HOW_MINUTE)
    g = игра()
    другая = dict(CLIPPERS, league="SPAIN: ACB")
    a = canon.align([g], [другая, СОСЕД], dictionary.league_overrides(conn),
                    страны)
    проверка("М7 цело: матч эталона в лиге другой страны — «мимо»",
             (где(a, g), g.get("канон_как")), ("missed", None))

    print("apply: написание хозяев — в словарь ответом программы")
    conn = свежая_база()
    for лига in ЛИГИ_NBA:
        dictionary.remember_league(conn, "NBA", лига)
    conn.commit()
    names.set_overrides(СЛОВАРЬ)
    g = игра()
    canon.apply(conn, canon.align([g], [CLIPPERS, СОСЕД],
                                  dictionary.league_overrides(conn),
                                  dictionary.league_label_countries(conn)))
    row = conn.execute("SELECT t.canonical_name FROM team_aliases a JOIN teams t "
                       "ON t.id = a.team_id WHERE a.alias = ?",
                       (ХОЗЯЕВА,)).fetchone()
    проверка("«ל.א. קליפרס» записано за Los Angeles Clippers",
             row[0] if row else None, "Los Angeles Clippers")
    строки = conn.execute("SELECT status, answered_by FROM moderation "
                          "WHERE kind = 'team' AND raw_value = ?",
                          (ХОЗЯЕВА,)).fetchall()
    проверка("строка очереди «Названия» закрыта программой",
             [(r["status"], r["answered_by"].startswith(dictionary.PROGRAM_MARK))
              for r in строки], [("done", True)])
    names.set_overrides({})

    print(f"\nИтог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
