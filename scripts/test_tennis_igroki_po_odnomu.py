# -*- coding: utf-8 -*-
r"""Книга 226 (слово владельца 23.12.2026): теннисистов учить по одному.

Владелец: «тебе нужно просто заучить имена теннисистов, так как пары могут
миксоваться, а фамилии и имена остаются»; «могут быть и другие разделители».

Что проверяем (правила — `app/tennis_pair.py` П1–П6, `app/dictionary.py`
И1–И6, `scripts/tennis_igroki.py` Р1–Р6):
  1. разделители пары — пополняемый список в `data/markers.json`; тире
     разделителем не бывает, даже если его вписать в список;
  2. пара собирается из двух игроков словаря; один кусок незнаком — пары нет;
  3. фамилия внутри пары узнаётся, только если такой игрок в словаре один;
     фамилия в общий словарь отдельным написанием не кладётся;
  4. незнакомый разделитель — строка в книгу знаний, пара не собирается;
  5. из записи пары игроки учатся по одному: запись эталона — по месту,
     написание сайта — только доказанное буквами или исключением;
  6. старые записи пар не удаляются: скрипт только дописывает игроков,
     повторный запуск ничего не добавляет.
В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_tennis_igroki_po_odnomu.py
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
sys.stdout.reconfigure(encoding="utf-8")

TMP = Path(tempfile.mkdtemp(prefix="tennis-igroki-test-"))
os.environ["STREAMS_DB"] = str(TMP / "test0.db")

from app import canon, db, dictionary, names, tennis_pair as tp  # noqa: E402
import tennis_igroki  # noqa: E402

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


def написания(conn, canonical: str) -> list:
    return sorted((r[0], r[1]) for r in conn.execute(
        "SELECT a.alias, a.lang FROM team_aliases a JOIN teams t ON t.id = a.team_id "
        "WHERE t.canonical_name = ?", (canonical,)))


def словарь(conn) -> None:
    names.set_overrides(dictionary.team_overrides(conn))


print("П1–П3. Разделители пары — пополняемый список; тире — никогда")
раздел = json.loads((ROOT / "data" / "markers.json").read_text(encoding="utf-8"))["pair_separators"]
проверка("раздел `pair_separators` есть в data/markers.json, в нём косая черта и нет тире",
         ("/" in раздел["знаки"], [s for s in раздел["знаки"] if set(s) & tp.DASHES]), (True, []))
проверка("косая — с пробелами и без: «A/B», «A / B», «A/ B»",
         [tp.split_pair(s) for s in ("Bolelli/Vavassori", "Бу Юньчаокэтэ / Чжан Чжичжэнь", "Paulasek/ Rikl")],
         [("Bolelli", "Vavassori"), ("Бу Юньчаокэтэ", "Чжан Чжичжэнь"), ("Paulasek", "Rikl")])
проверка("тире не делит пару; два разделителя — не пара; пустой кусок — не пара",
         [tp.split_pair(s) for s in ("Bolelli - Vavassori", "Almaty /Brussels / Lyon Open", "Bolelli/", "Bolelli")],
         [None, None, None, None])
свой = TMP / "markers.json"
свой.write_text(json.dumps({"pair_separators": {"знаки": ["/", "&", "and", " - ", "–"]}}), encoding="utf-8")
знаки = tp.load_separators(свой)
проверка("список пополняется без правки кода, а тире из него выбрасывается", знаки, ("/", "&", "and"))
проверка("новый знак и новое слово делят пару; слово — только отдельным словом",
         [tp.split_pair(s, знаки) for s in ("Bolelli & Vavassori", "Bolelli&Vavassori", "Bolelli and Vavassori", "Anderson/Brand")],
         [("Bolelli", "Vavassori"), ("Bolelli", "Vavassori"), ("Bolelli", "Vavassori"), ("Anderson", "Brand")])
проверка("файла нет — остаётся косая черта", tp.load_separators(TMP / "нет.json"), ("/",))

print("П4. Игрок — имя с инициалом в конце")
проверка("игроки", [tp.is_player(x) for x in ("Djokovic N.", "Wong T. F.", "Hsieh S-W.", "Auger-Aliassime F.", "Tsitsipas Pa.")],
         [True] * 5)
проверка("не игроки: страна, клуб, сокращение в начале, пара, приписка «WO»",
         [tp.is_player(x) for x in ("Spain", "St. Pauli", "Atl. Madrid", "D. Zagreb", "Bolelli S./Vavassori A.",
                                    "Alcaraz C. (Esp) WO", "")], [False] * 7)
проверка("пара из двух игроков; «Bodo/Glimt» и пара стран — нет",
         [tp.is_pair_of_players(x) for x in ("Bolelli S./Vavassori A.", "Bodo/Glimt", "Spain/Kazakhstan")],
         [True, False, False])

print("П5. Пара собирается из двух игроков словаря")
names.set_overrides({
    "Κρίστιαν Χάρισον": "Harrison C.", "Νιλ Σκούπσκι": "Skupski N.",
    "Muhammad A.": "Muhammad A.", "Pegula J.": "Pegula J.", "Pavic M.": "Pavic M.",
    "Arevalo M.": "Arevalo M.", "Cash J.": "Cash J.", "Cash R.": "Cash R.", "Cash": "Cash J.",
    "Мухаммад Э./Пегула Дж.": "Pegula J./Muhammad A.",
    "Spanje": "Spain", "Kazachstan": "Kazakhstan", "Bodø/Glimt": "Bodo/Glimt",
    "Paris": "Paris", "Paris J.": "Paris J.", "Venus M.": "Venus M."})
проверка("оба куска — написания словаря: пара собрана, словарь знает её твёрдо",
         (names.pair_of_players("Κρίστιαν Χάρισον / Νιλ Σκούπσκι"),
          names.known_team("Κρίστιαν Χάρισον/Νιλ Σκούπσκι"),
          names.readings("Κρίστιαν Χάρισον / Νιλ Σκούπσκι")[0]),
         ("Harrison C./Skupski N.", "Harrison C./Skupski N.", "HARRISON C SKUPSKI N"))
проверка("собранная пара сходится с эталоном на 100 — и когда игроки сменили напарников",
         (names.similarity("Κρίστιαν Χάρισον / Νιλ Σκούπσκι", "Harrison C./Skupski N."),
          names.pair_of_players("Νιλ Σκούπσκι/Pavić")), (100, "Skupski N./Pavic M."))
проверка("словарь знает ту же пару в другом порядке — берётся запись словаря",
         names.pair_of_players("Muhammad/Pegula"), "Pegula J./Muhammad A.")
проверка("фамилия одного игрока узнаётся внутри пары (без регистра и надстрочных знаков)",
         names.pair_of_players("ARÉVALO/Pavić"), "Arevalo M./Pavic M.")
проверка("…но это мягкое знание: «стеной словаря» пара по фамилиям не служит",
         (names.known_team("ARÉVALO/Pavić"), names.readings("ARÉVALO/Pavić")[0]), ("", "AREVALO M PAVIC M"))
проверка("фамилию носят два игрока — кусок не узнан, даже если лежит написанием одного из них",
         (names.pair_of_players("Cash/Pavic"), names.pair_player("Cash")), ("", ""))
проверка("фамилия вне пары игроком не становится: «Paris» — клуб, «Pavic», «Venus» словарь не знает",
         (names.known_team("Paris"), names.known_team("Pavic"), names.known_team("Venus")), ("Paris", "", ""))
проверка("внутри пары «Paris» — игрок Paris J. (клуб в паре с игроком не стоит)",
         names.pair_of_players("Paris/Pavic"), "Paris J./Pavic M.")
проверка("один кусок незнаком — пары нет, сторона читается буквами как раньше",
         (names.pair_of_players("Muhammad/Smith"), names.readings("Muhammad/Smith")), ("", ("MUHAMMAD SMITH",)))
проверка("пара стран, клуб с косой, пара через тире — не теннисная пара",
         (names.pair_of_players("Spanje/Kazachstan"), names.known_team("Bodø/Glimt"),
          names.pair_of_players("Muhammad - Pegula")), ("", "Bodo/Glimt", ""))

print("П6. Незнакомый разделитель — в книгу знаний, не угадываем")
проверка("два игрока через незнакомый знак: знак найден, пара НЕ собрана",
         (tp.unknown_separator("Muhammad & Pegula", names.pair_player),
          tp.unknown_separator("Muhammad+Pegula", names.pair_player),
          tp.unknown_separator("Muhammad и Pegula", names.pair_player),
          names.pair_of_players("Muhammad & Pegula")),
         (("&", "Muhammad A./Pegula J."), ("+", "Muhammad A./Pegula J."), ("и", "Muhammad A./Pegula J."), ""))
проверка("тире, знакомый разделитель, незнакомый игрок, длинное слово — не находка",
         [tp.unknown_separator(s, names.pair_player) for s in
          ("Muhammad - Pegula", "Muhammad/Pegula", "Muhammad & Smith", "Muhammad versus Pegula", "Muhammad")],
         [None] * 5)

conn = свежая_база()
for имя in ("Muhammad A.", "Pegula J."):
    dictionary.remember_team(conn, имя, имя)
словарь(conn)
игра = {"sport": "T", "home": "Muhammad & Pegula", "away": "Kvxzq Plorb",
        "entries": [{"source": "primer.tv", "raw_title": "Muhammad & Pegula - Kvxzq Plorb"}]}
футбол = dict(игра, sport="F")
новых = canon.note_pair_separators(conn, {"sure": [], "ask": [], "missed": [игра, футбол]})
повтор = canon.note_pair_separators(conn, {"sure": [], "ask": [], "missed": [игра]})
строки = [tuple(r) for r in conn.execute(
    "SELECT alias, class, note, truth, source_domain FROM dictionary_errors")]
проверка("строка книги знаний: сторона, класс «разделитель пары», знак, пара игроков, сайт; "
         "повтор и не-теннис строк не плодят",
         (новых, повтор, строки),
         (1, 0, [("Muhammad & Pegula", "разделитель пары", "&", "Muhammad A./Pegula J.", "primer.tv")]))
conn.close()

print("И1–И6. Из записи пары игроки учатся по одному")
проверка("запись эталона (с языком): строго по месту, буквы не спрашиваем",
         dictionary.player_pairs("Montague A./Уеслаті М. А.", "Montague A./Oueslati M. A.", True),
         [("Montague A.", "Montague A."), ("Уеслаті М. А.", "Oueslati M. A.")])
проверка("написание сайта: полные имена узнаны буквами; сайт записал пару наоборот — куски переставлены",
         (dictionary.player_pairs("Simone Bolelli/Andrea Vavassori", "Bolelli S./Vavassori A.", False),
          dictionary.player_pairs("Andrea Vavassori/Simone Bolelli", "Bolelli S./Vavassori A.", False)),
         ([("Simone Bolelli", "Bolelli S."), ("Andrea Vavassori", "Vavassori A.")],
          [("Andrea Vavassori", "Vavassori A."), ("Simone Bolelli", "Bolelli S.")]))
проверка("написание сайта: кусок другой письменности учится исключением при твёрдом напарнике",
         dictionary.player_pairs("Κρίστιαν Χάρισον/Νιλ Σκούπσκι", "Harrison C./Skupski N.", False),
         [("Κρίστιαν Χάρισον", "Harrison C."), ("Νιλ Σκούπσκι", "Skupski N.")])
проверка("одна фамилия с сайта в общий словарь не идёт (И6); «TBD/TBD» и не-пара — ничего",
         (dictionary.player_pairs("Bolelli/Vavassori", "Bolelli S./Vavassori A.", False),
          dictionary.player_pairs("TBD/TBD", "Badosa P./Sakkari M.", False),
          dictionary.player_pairs("Bodø/Glimt", "Bodo/Glimt", True),
          dictionary.player_pairs("Simone Bolelli", "Bolelli S./Vavassori A.", False)), ([], [], [], []))

conn = свежая_база()
учтено = dictionary.remember_players(conn, "Мухаммад Э./Пегула Дж.", "Muhammad A./Pegula J.", lang="ru", trusted=True)
повтор = dictionary.remember_players(conn, "Мухаммад Э./Пегула Дж.", "Muhammad A./Pegula J.", lang="ru", trusted=True)
проверка("`remember_players`: два игрока заведены, у каждого своё написание; повтор ничего не добавляет",
         (учтено, повтор, написания(conn, "Muhammad A."), написания(conn, "Pegula J.")),
         (2, 0, [("Мухаммад Э.", "ru")], [("Пегула Дж.", "ru")]))
dictionary.remember_team(conn, "Мухаммад Э.", "Muhammad A.")       # то же написание, без языка
dictionary.remember_team(conn, "Ян С.", "Yang X.", lang="uk")
учтено = dictionary.remember_players(conn, "Ян С./Пегула Дж.", "Yan S./Pegula J.", lang="uk", trusted=True)
проверка("И4: кусок уже написание другого игрока — не трогаем (словарь не должен замолчать)",
         (учтено, написания(conn, "Yang X."), написания(conn, "Yan S."), написания(conn, "Pegula J.")),
         (1, [("Ян С.", "uk")], [], [("Пегула Дж.", "ru"), ("Пегула Дж.", "uk")]))
conn.close()

print("Учёба в работе: эталон (`learn_by_id`) и сайт (`canon.apply`)")
conn = свежая_база()
ЭТАЛОН = [{"sport": "T", "home": "Harrison C./Skupski N.", "away": "Krawietz K./Puetz T.",
           "league": "ATP - DOUBLES: Vienna", "fs_id": "abc12345", "start_kyiv": "2026-10-20T15:00",
           "names": {"el": ["Χάρισον Κ./Σκούπσκι Ν.", "Κράβιτς Κ./Πιουτς Τ."],
                     "ru": ["Харрисон К./Скупски Н.", "Кравиц К./Пютц Т."]}}]
canon.learn_by_id(conn, ЭТАЛОН)
проверка("эталон: пара записана целиком, как раньше, И игроки по одному — на каждом языке",
         (написания(conn, "Harrison C./Skupski N."), написания(conn, "Skupski N."), написания(conn, "Puetz T.")),
         ([("Χάρισον Κ./Σκούπσκι Ν.", "el"), ("Харрисон К./Скупски Н.", "ru")],
          [("Σκούπσκι Ν.", "el"), ("Скупски Н.", "ru")], [("Πιουτς Τ.", "el"), ("Пютц Т.", "ru")]))
словарь(conn)
проверка("игроки сменили напарников — пара узнана с первого раза, без записи о ней",
         (names.known_team("Σκούπσκι Ν./Πιουτς Τ."), names.known_team("Кравиц К. / Харрисон К.")),
         ("Skupski N./Puetz T.", "Krawietz K./Harrison C."))
ИГРА = {"sport": "T", "home": "Christian Harrison/Neal Skupski", "away": "Kevin Krawietz/Tim Puetz",
        "league": "ATP Vienna", "start_kyiv": "2026-10-20T15:00",
        "entries": [{"source": "primer.tv", "channel": "Primer 1", "start_kyiv": "2026-10-20T15:00",
                     "raw_title": "Christian Harrison/Neal Skupski - Kevin Krawietz/Tim Puetz"}]}
сведено = canon.align([ИГРА], ЭТАЛОН, {})
canon.apply(conn, сведено)
проверка("сайт: пара сведена с эталоном, игроки с сайта выучены по одному (полные имена)",
         (len(сведено["sure"]), ("Neal Skupski", None) in написания(conn, "Skupski N."),
          ("Tim Puetz", None) in написания(conn, "Puetz T."),
          ("Christian Harrison/Neal Skupski", None) in написания(conn, "Harrison C./Skupski N.")),
         (1, True, True, True))
conn.close()

print("Р1–Р6. Старые записи пар: игроки дописываются, ничего не удаляется")
conn = свежая_база()
for написание, язык, канон in (
        ("Мухаммад Э./Пегула Дж.", "ru", "Muhammad A./Pegula J."),
        ("Muhammad/Pegula", None, "Muhammad A./Pegula J."),
        ("Asia Muhammad/Jessica Pegula", None, "Muhammad A./Pegula J."),
        ("Jovic", None, "Muhammad A./Pegula J."),                  # Р5: одно имя под парой
        ("Чжан Ш./Пегула Дж.", "ru", "Zhang S./Pegula J."),
        ("Чжан Ш./Мухаммад Э.", "ru", "Zhang Z./Muhammad A."),     # Р3: «Чжан Ш.» — два игрока
        ("Ян С./Пегула Дж.", "uk", "Yan S./Pegula J."),
        ("Bodø/Glimt", None, "Bodo/Glimt"),                        # Р1: не пара игроков
        ("Мухаммад Э./Пегула Дж. WO", "ru", "Muhammad A./Pegula J. WO")):
    dictionary.remember_team(conn, написание, канон, lang=язык)
dictionary.remember_team(conn, "Ян С.", "Yang X.", lang="uk")       # Р4: занято другим игроком
до = conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0], \
    conn.execute("SELECT count(*) FROM teams").fetchone()[0]
старое = sorted(tuple(r) for r in conn.execute("SELECT team_id, alias, lang FROM team_aliases"))
план = tennis_igroki.plan(conn)
проверка("отчёт: пары из двух игроков, спорный кусок, занятый кусок, имя без разделителя",
         (план["записей пар"], план["спорные"], [(a, p) for a, p, _ in план["заняты"]],
          [(a, c) for a, _l, c in план["без разделителя"]], sorted(план["не пара игроков"])),
         (4, {"Чжан Ш.": ["Zhang S.", "Zhang Z."]}, [("Ян С.", "Yan S.")],
          [("Jovic", "Muhammad A./Pegula J.")], ["Bodo/Glimt", "Muhammad A./Pegula J. WO"]))
for кусок, язык, игрок in план["учить"]:
    dictionary.remember_team(conn, кусок, игрок, lang=язык)
после = sorted(tuple(r) for r in conn.execute("SELECT team_id, alias, lang FROM team_aliases"))
проверка("ничего не удалено: все прежние записи на месте, пары тоже",
         ([r for r in старое if r not in после], написания(conn, "Muhammad A./Pegula J.")),
         ([], [("Asia Muhammad/Jessica Pegula", None), ("Jovic", None), ("Muhammad/Pegula", None),
               ("Мухаммад Э./Пегула Дж.", "ru")]))
проверка("игроки выучены: имя эталона, написание с языком, полное имя с сайта; одна фамилия с сайта — нет",
         (написания(conn, "Muhammad A."), написания(conn, "Pegula J.")),
         ([("Asia Muhammad", None), ("Muhammad A.", None), ("Мухаммад Э.", "ru")],
          [("Jessica Pegula", None), ("Pegula J.", None), ("Пегула Дж.", "ru"), ("Пегула Дж.", "uk")]))
проверка("спорный и занятый куски не тронуты: «Чжан Ш.» никому, «Ян С.» остался за прежним игроком",
         (conn.execute("SELECT count(*) FROM team_aliases WHERE alias = 'Чжан Ш.'").fetchone()[0],
          написания(conn, "Yang X."), написания(conn, "Yan S.")),
         (0, [("Ян С.", "uk")], [("Yan S.", None)]))
повтор = tennis_igroki.plan(conn)
проверка("повторный запуск ничего не добавляет", (len(повтор["учить"]), len(повтор["новых игроков"])), (0, 0))
conn.close()

всего = зелёных + красных
print(f"\nпроверок: {всего}, зелёных: {зелёных}, красных: {красных}")
sys.exit(1 if красных else 0)
