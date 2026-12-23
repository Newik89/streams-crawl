# -*- coding: utf-8 -*-
r"""Книга 227 (находка 23.12.2026, слово владельца «Да, чини»): пометка итога
матча в строке эталона — не часть имени.

На витрине стояли игры «Zverev A. - Alcaraz C. (Esp) WO»: зеркало flashscore
приписало к имени «WO» (отказ без игры), словарь завёл отдельную команду.

Что проверяем (правила — `app/etalon_status.py` С1–С4,
`scripts/status_hvost.py` Р1–Р5):
  1. пометки итога — пополняемый список в `data/markers.json`; срезается
     только последнее слово заглавными, имя «Wo» и «Retired» не трогаем;
  2. разборщик эталона отдаёт имя без пометки и без кода страны;
  3. незнакомая пометка за кодом страны не угадывается: имя не учится,
     в книгу знаний — строка «статус эталона»;
  4. старая запись с пометкой сливается в чистую: написания и игра
     переезжают, ничего не стирается, написание без пометки выучено;
     нет чистой записи — не трогаем; повторный запуск ничего не находит.
В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_status_hvost.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="status-hvost-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, dictionary, etalon_status as es, names  # noqa: E402
from app.parsers import flashscore_mobi  # noqa: E402
import status_hvost  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём=True) -> None:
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


def команда(conn, имя: str):
    return conn.execute("SELECT id, merged_into FROM teams WHERE canonical_name = ?",
                        (имя,)).fetchone()


def написания(conn, номер: int) -> list:
    return sorted((r[0], r[1]) for r in conn.execute(
        "SELECT alias, lang FROM team_aliases WHERE team_id = ?", (номер,)))


print("С1–С3. Пометка итога — пополняемый список, срезается только в конце")
раздел = json.loads((ROOT / "data" / "markers.json").read_text(encoding="utf-8"))["etalon_status"]
слова = {w for ws in раздел["хвосты"].values() for w in ws}
проверка("в списке WO, RETIRED и слова зеркал",
         {"WO", "RETIRED", "ОТКАЗ", "ВІДМОВА", "KRECZ", "SKREČ", "ΠΑΡΑΙΤΉΘΗΚΕ",
          "FELADTA", "GERI ÇEKILDI", "RETRAS"} <= слова)
for было, стало, пометка in (
        ("Alcaraz C. (Esp) WO", "Alcaraz C. (Esp)", "WO"),
        ("Darderi V. A. (Ita) RETIRED", "Darderi V. A. (Ita)", "RETIRED"),
        ("Cash R./Nakashima B. WO", "Cash R./Nakashima B.", "WO"),
        ("Cameroon W WO", "Cameroon W", "WO"),
        ("Янкович М. (Сер) ОТКАЗ", "Янкович М. (Сер)", "ОТКАЗ"),
        ("Zormann Da Silva M. (Bra) GERI ÇEKILDI", "Zormann Da Silva M. (Bra)", "GERI ÇEKILDI"),
        ("Χόρχε Φ. (Πορ) ΠΑΡΑΙΤΉΘΗΚΕ", "Χόρχε Φ. (Πορ)", "ΠΑΡΑΙΤΉΘΗΚΕ"),
        ("Čížek J. (Cze) SKREČ", "Čížek J. (Cze)", "SKREČ")):
    проверка(f"«{было}» → «{стало}»", es.split(было), (стало, пометка))
for имя in ("Alcaraz C.", "Wo Y.", "Retired FC", "Kim Wo", "WOLVES", "Arsenal W", "WO",
            "Al Hilal Omdurman II", "Morocco W (Mar)"):
    проверка(f"«{имя}» — имя без пометки, не трогаем", es.split(имя), (имя, ""))
свой = TMP / "markers.json"
свой.write_text(json.dumps({"etalon_status": {"хвосты": {"английский": ["WO", "ABANDONED"]}}}),
                encoding="utf-8")
проверка("слово, вписанное в список, начинает срезаться",
         es.split("Ruud C. (Nor) ABANDONED", str(свой)), ("Ruud C. (Nor)", "ABANDONED"))
проверка("а без него в списке — остаётся", es.split("Ruud C. (Nor) ABANDONED")[1], "")

print("С2. Разборщик эталона отдаёт имя без пометки и без кода страны")
страница = ('<html lang="en"><h4>ATP - SINGLES: Vienna (Austria), hard (indoor)</h4>'
            '<span>09:20</span>De Minaur A. (Aus) WO - Alcaraz C. (Esp) WO'
            '<a href="/match/abc12345/" class="sched">-:-</a><br />'
            '<span>10:40</span>Zverev A. (Ger) - Darderi V. A. (Ita) RETIRED'
            '<a href="/match/abc12346/" class="sched">-:-</a><br />'
            '<span>12:00</span>Shelton B. (Usa) - Ruud C. (Nor)'
            '<a href="/match/abc12347/" class="sched">-:-</a><br /></html>')
пары = [p.match_raw for p in flashscore_mobi.parse(
    страница, day=date(2026, 12, 26), url="https://www.flashscore.mobi/tennis/")]
проверка("три строки эталона, имена чистые", пары,
         ["De Minaur A. - Alcaraz C.", "Zverev A. - Darderi V. A.", "Shelton B. - Ruud C."])
страница_ru = ('<html lang="ru"><h4>ATP</h4><span>09:20</span>Де Минаур А. (Авс) WO - '
               'Янкович М. (Сер) ОТКАЗ<a href="/match/abc12345/" class="sched">-:-</a></html>')
пары = [p.match_raw for p in flashscore_mobi.parse(
    страница_ru, day=date(2026, 12, 26), url="https://www.flashscore.com.ua/tennis/")]
проверка("зеркало: пометка срезана, код страны кириллицей остаётся как раньше", пары,
         ["Де Минаур А. (Авс) - Янкович М. (Сер)"])

print("С4. Незнакомая пометка за кодом страны — в книгу знаний, имя не учим")
проверка("хвост заглавными за кодом страны", es.unknown_tail("Ruud C. (Nor) ABANDONED"), "ABANDONED")
проверка("два слова", es.unknown_tail("Руд К. (Нор) МАТЧ ОТМЕНЁН"), "МАТЧ ОТМЕНЁН")
for имя in ("Alcaraz C. (Esp) WO", "New College (FL) W", "Kings (PA) Monarchs",
            "Al-Rayyan (Qat) 2", "Werder (Ger) II", "Monroe (NY) Mustangs W", "Alcaraz C.",
            "Miami (OH) - Middletown", "Уилмингтон Уайлдкатс (ДЕ) (Ж)"):
    проверка(f"«{имя}» — не пометка", es.unknown_tail(имя), "")
conn = свежая_база()
эталон = [{"fs_id": "abc1", "sport": "Tennis", "home": "Ruud C.", "away": "Shelton B.",
           "league": "ATP", "names": {"ru": ["Руд К. (Нор) МАТЧ ОТМЕНЁН", "Шелтон Б. (США)"]}}]
canon.learn_by_id(conn, эталон)
conn.commit()
проверка("имя с незнакомой пометкой словарь не выучил",
         conn.execute("SELECT count(*) FROM team_aliases WHERE alias LIKE '%ОТМЕНЁН%'").fetchone()[0], 0)
проверка("соседнее имя той же строки выучено",
         conn.execute("SELECT count(*) FROM team_aliases WHERE alias = 'Шелтон Б. (США)'").fetchone()[0], 1)
строка = conn.execute("SELECT alias, lang, truth, note FROM dictionary_errors WHERE class = ?",
                      (dictionary.ETALON_STATUS,)).fetchone()
проверка("в книге знаний строка «статус эталона»", tuple(строка) if строка else None,
         ("Руд К. (Нор) МАТЧ ОТМЕНЁН", "ru", "Ruud C.", "МАТЧ ОТМЕНЁН"))
conn.close()

print("Р1–Р5. Старая запись с пометкой сливается в чистую, ничего не стирается")
conn = свежая_база()
dictionary.remember_team(conn, "Алькарас К. (Исп)", "Alcaraz C.", lang="ru")
dictionary.remember_team(conn, "Алькарас К. (Исп) WO", "Alcaraz C. (Esp) WO", lang="ru")
dictionary.remember_team(conn, "Алькарас Гарфія К. (Esp) WO", "Alcaraz C. (Esp) WO", lang="uk")
dictionary.remember_team(conn, "Alcaraz", "Alcaraz C. (Esp) WO")
dictionary.remember_team(conn, "Ноче Дж. (Ита) ОТКАЗ", "Noce G. M. (Ita) RETIRED", lang="ru")
dictionary.remember_team(conn, "Гранольерс М./Себальос О. WO", "Granollers M./Zeballos H. WO", lang="ru")
dictionary.remember_team(conn, "Гранольерс М./Себальос О.", "Granollers M./Zeballos H.", lang="ru")
conn.commit()
чистый, хвост = команда(conn, "Alcaraz C.")["id"], команда(conn, "Alcaraz C. (Esp) WO")["id"]
conn.execute("INSERT INTO events (sport, team_home_id, team_away_id, start_utc, start_kyiv) "
             "VALUES ('T', ?, ?, '2026-12-26 07:20', '2026-12-26 09:20')", (хвост, чистый))
conn.commit()
было_написаний = conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0]
было_команд = conn.execute("SELECT count(*) FROM teams").fetchone()[0]
dictionary.remember_team(conn, "Янкович М. (Сер) ОТКАЗ", "Jankovic M. (Srb) RETIRED WO", lang="ru")
dictionary.remember_team(conn, "Янкович М. (Сер)", "Jankovic M.", lang="ru")
conn.commit()
было_написаний = conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0]
было_команд = conn.execute("SELECT count(*) FROM teams").fetchone()[0]
копия = status_hvost.copy_in_memory(os.environ["STREAMS_DB"])
отчёт = status_hvost.run(копия, [])
копия.close()
проверка("отчёт (копия в памяти) насчитал три слияния", отчёт["слияний"], 3)
проверка("отчёт живую базу не меняет: слитых нет, написаний столько же",
         (conn.execute("SELECT count(*) FROM teams WHERE merged_into IS NOT NULL").fetchone()[0],
          conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0]), (0, было_написаний))
журнал: list = []
итог = status_hvost.run(conn, журнал)
conn.commit()
проверка("записей с пометкой найдено четыре", итог["записей с пометкой итога"], 4)
проверка("слияний три (одиночник, пара, две пометки подряд)", итог["слияний"], 3)
проверка("две пометки подряд — сразу в чистую запись",
         команда(conn, "Jankovic M. (Srb) RETIRED WO")["merged_into"], команда(conn, "Jankovic M.")["id"])
проверка("«Noce G. M. (Ita) RETIRED» без чистой записи не тронута",
         (итог["нет чистой записи — не тронуто"], команда(conn, "Noce G. M. (Ita) RETIRED")["merged_into"]),
         (1, None))
проверка("запись с хвостом слита в чистую", команда(conn, "Alcaraz C. (Esp) WO")["merged_into"], чистый)
проверка("ни одна команда и ни одно написание не стёрты",
         (conn.execute("SELECT count(*) FROM teams").fetchone()[0] == было_команд,
          conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0] >= было_написаний),
         (True, True))
у_чистого = написания(conn, чистый)
проверка("написание сайта «Alcaraz» переехало к чистой записи", ("Alcaraz", None) in у_чистого)
проверка("написания с хвостом тоже переехали (не стёрты)", ("Алькарас К. (Исп) WO", "ru") in у_чистого)
проверка("украинское написание без пометки выучено", ("Алькарас Гарфія К. (Esp)", "uk") in у_чистого)
проверка("игра переехала на чистую запись",
         tuple(conn.execute("SELECT team_home_id, team_away_id FROM events").fetchone()),
         (чистый, чистый))
проверка("в книге знаний строка «слито»",
         conn.execute("SELECT truth FROM dictionary_errors WHERE class = 'слито' AND alias = ?",
                      ("Alcaraz C. (Esp) WO",)).fetchone()[0], "Alcaraz C.")
проверка("журнал переноса не пуст — слияние откатывается", len(журнал) > 4)
проверка("пара с хвостом слита в чистую пару",
         команда(conn, "Granollers M./Zeballos H. WO")["merged_into"],
         команда(conn, "Granollers M./Zeballos H.")["id"])
второй = status_hvost.run(conn, [])
проверка("повторный запуск ничего не сливает", второй["слияний"], 0)
conn.close()

print(f"\nИТОГ: зелёных {зелёных}, красных {красных}")
sys.exit(1 if красных else 0)
