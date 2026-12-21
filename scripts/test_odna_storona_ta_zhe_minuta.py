"""Книга 192: одна сторона твёрдо, та же минута, вид спорта и страна лиги.

Жалоба владельца 04.12.2026 (#12928): sportklub.hr подписал баскетбольный матч
«Košarka - Španjolska liga: Monbus - Bilbao». «Monbus» — спонсор клуба
Obradoiro CAB, буквами имя не читается (26); «Španjolska liga» словарь лиг
переводит в футбольную SPAIN: LaLiga. Игра стояла на витрине второй строкой
рядом с настоящей «Obradoiro CAB — Bilbao» (SPAIN: ACB, та же минута).

Правило `canon._firm_side_minute` (М1–М10) и последний ход сверки
`canon._minute_pass`. Проверяется:

  * живые пары замера по сохранённым сборам сводятся (`HOW_MINUTE`);
  * каждое условие М2–М10 по отдельности возвращает игру в «мимо»;
  * прежние решения сверки правило не трогает;
  * `apply`: слабая сторона учится ответом «ответила программа», подпись
    лиги сайта к лиге эталона НЕ вяжется.

В сеть не ходит. База — пустая, во временной папке. Запуск:

    python scripts/test_odna_storona_ta_zhe_minuta.py
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = Path(tempfile.mkdtemp(prefix="odna-storona-test-"))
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


МИНУТА = canon.HOW_MINUTE
ВРЕМЯ = "2026-12-05T20:30"
#: словарь лиг: подпись сайта → лига по словарю. «Španjolska liga» и «Liga
#: włoska» словарь знает футбольными — так и было в сборах 04.12
ЛИГИ = {"Španjolska liga": "SPAIN: LaLiga", "Liga włoska": "ITALY: Serie A",
        "LP Azije ELITE": "ASIA: AFC Champions League 2"}


def игра(home, away, league="Španjolska liga", sport="B", start=ВРЕМЯ):
    return {"home": home, "away": away, "league": league, "sport": sport,
            "start_kyiv": start}


def эталон(home, away, league="SPAIN: ACB", sport="B", start=ВРЕМЯ, fs=""):
    return {"home": home, "away": away, "league": league, "sport": sport,
            "start_kyiv": start, "fs_id": fs or f"{home}-{away}"}


#: настоящий матч жалобы #12928 и сосед по часу (чужая страна)
OBRADOIRO = эталон("Obradoiro CAB", "Bilbao", fs="n5mx85Bb")
СОСЕД = эталон("Nancy", "Paris", league="FRANCE: LNB")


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


def итог(g, refs, лиги=None):
    a = canon.align([g], refs, ЛИГИ if лиги is None else лиги)
    return где(a, g), g.get("канон_как")


def moderation(conn, raw):
    return conn.execute("SELECT status, answered_by, suggestion FROM moderation "
                        "WHERE kind = 'team' AND raw_value = ?",
                        (raw,)).fetchall()


def алиас(conn, raw):
    row = conn.execute("SELECT t.canonical_name FROM team_aliases a JOIN teams t "
                       "ON t.id = a.team_id WHERE a.alias = ?", (raw,)).fetchone()
    return row[0] if row else None


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    names.set_overrides({})

    print("Жалоба #12928: Monbus — Bilbao")
    g = игра("Monbus", "Bilbao")
    a = canon.align([g], [OBRADOIRO, СОСЕД], ЛИГИ)
    проверка("игра сведена с матчем эталона", (где(a, g), пара(a, g)),
             ("sure", "n5mx85Bb"))
    проверка("пометка решения программы", g.get("канон_как"), МИНУТА)
    проверка("буквами пара не читается — решило правило, не буквы",
             names.similarity("Monbus", "Obradoiro CAB") < canon.SURE, True)

    print("Живые пары замера по сохранённым сборам")
    g = игра("Umana Reyer Wenecja", "Bertram Derthona Tortona",
             league="Liga włoska", start="2026-12-05T20:25")
    venezia = эталон("Venezia", "Tortona", league="ITALY: Lega A", fs="venezia")
    проверка("teleman.pl: показ на 5 минут раньше матча — правило его берёт",
             canon._firm_side_minute(g, [(venezia, canon._parse("2026-12-05T20:30"))],
                                     canon._parse(g["start_kyiv"]), ЛИГИ) is venezia,
             True)
    a = canon.align([g], [venezia], ЛИГИ)
    проверка("в сверке целиком эта пара сведена (решение программы)",
             (где(a, g), пара(a, g), bool(g.get("канон_как"))),
             ("sure", "venezia", True))
    g = игра("JOHOR DARUL FC", "DAEJEON CITIZEN", league="LP Azije ELITE",
             sport="F", start="2026-12-01T14:15")
    a = canon.align([g], [эталон("Johor DT", "Daejeon", sport="F",
                                 league="ASIA: AFC Champions League - League phase",
                                 start="2026-12-01T14:15", fs="johor")], ЛИГИ)
    проверка("футбол, Лига чемпионов Азии: твёрдая сторона — гости",
             (где(a, g), пара(a, g)), ("sure", "johor"))

    print("Условия М2–М10: каждое по отдельности возвращает «мимо»")
    проверка("М2: подпись лиги словарю не знакома — правило молчит",
             итог(игра("Monbus", "Bilbao", league="Neka liga"),
                  [OBRADOIRO, СОСЕД]), ("missed", None))
    проверка("М2: лиги у игры нет вовсе, показ на 5 минут раньше матча — "
             "правило молчит (минута в минуту — книга 223, свой тест)",
             итог(игра("Monbus", "Bilbao", league="", start="2026-12-05T20:25"),
                  [OBRADOIRO, СОСЕД]), ("missed", None))
    поздно = эталон("Obradoiro CAB", "Bilbao", start="2026-12-05T22:00")
    проверка("М3: матч начинается через полтора часа после показа — не эфир",
             итог(игра("Monbus", "Bilbao"), [поздно, СОСЕД]), ("missed", None))
    рано = эталон("Obradoiro CAB", "Bilbao", start="2026-12-05T20:00")
    проверка("М3: матч начался за полчаса до показа — не эфир",
             итог(игра("Monbus", "Bilbao"), [рано, СОСЕД]), ("missed", None))
    футбол = эталон("Obradoiro CAB", "Bilbao", sport="F")
    проверка("М3: тот же час, но другой вид спорта — не кандидат",
             итог(игра("Monbus", "Bilbao"), [футбол, СОСЕД]), ("missed", None))
    второй = эталон("Bilbao", "Zaragoza", start="2026-12-05T21:00")
    проверка("М4: в окне эфира два матча с твёрдой стороной — не знаем",
             итог(игра("Monbus", "Bilbao"),
                  [OBRADOIRO, эталон("Gran Canaria", "Bilbao",
                                     start="2026-12-05T21:00")]),
             ("missed", None))
    проверка("М3: твёрдая сторона считается ПО МЕСТАМ (Bilbao дома — не то)",
             итог(игра("Monbus", "Bilbao"), [второй, СОСЕД]), ("missed", None))
    проверка("М6: у эталона женский матч, у сайта пола нет",
             итог(игра("Monbus", "Bilbao"),
                  [эталон("Obradoiro CAB W", "Bilbao W")]), ("missed", None))
    проверка("М7: матч эталона в лиге другой страны",
             итог(игра("Monbus", "Bilbao"),
                  [эталон("Obradoiro CAB", "Bilbao", league="FRANCE: LNB")]),
             ("missed", None))
    проверка("М8: у эталона третий состав клуба, у сайта пометки состава нет",
             итог(игра("Real Betis", "Rayo Vallecano", sport="F"),
                  [эталон("Betis C", "Xerez", sport="F",
                          league="SPAIN: Tercera RFEF")]), ("missed", None))
    names.set_overrides({"Monbus": "Real Madrid"})
    проверка("М9: словарь знает слабую сторону другой командой — стена",
             итог(игра("Monbus", "Bilbao"), [OBRADOIRO, СОСЕД]), ("missed", None))
    names.set_overrides({})
    в_другом = эталон("Gran Canaria", "Monbus", start="2026-12-05T22:30")
    проверка("М10: слабая сторона твёрдо узнана в другом матче окна",
             итог(игра("Monbus", "Bilbao"), [OBRADOIRO, в_другом]),
             ("missed", None))
    проверка("М1: вместо соперника заглушка — правило молчит",
             итог(игра("TBA", "Bilbao"), [OBRADOIRO, СОСЕД])[1], None)

    print("Страна подписи лиги, у которой нет перевода (словарь сервера)")
    g = игра("Monbus", "Bilbao")
    a = canon.align([g], [OBRADOIRO, СОСЕД], {}, {"Španjolska liga": "SPAIN"})
    проверка("перевода подписи нет, страна подписи известна — пара сведена",
             (где(a, g), пара(a, g), g.get("канон_как")),
             ("sure", "n5mx85Bb", МИНУТА))
    g = игра("Monbus", "Bilbao")
    a = canon.align([g], [OBRADOIRO, СОСЕД], {}, {"Španjolska liga": "ITALY"})
    проверка("страна подписи другая — «мимо»", (где(a, g), g.get("канон_как")),
             ("missed", None))
    conn = свежая_база()
    for подпись, лига in (("Španjolska liga", "SPAIN: LaLiga"),
                          ("Španjolska liga", "SPAIN: ACB"),
                          ("Kup", "SPAIN: Copa del Rey"),
                          ("Kup", "ITALY: Coppa Italia"),
                          ("Liga włoska", "ITALY: Serie A")):
        dictionary.remember_league(conn, подпись, лига)
    conn.commit()
    страны = dictionary.league_label_countries(conn)
    проверка("подпись двух лиг одной страны — страна названа",
             страны.get("Španjolska liga"), "SPAIN")
    проверка("подпись лиг разных стран — страны нет", страны.get("Kup"), None)
    проверка("подпись одной лиги — её страна", страны.get("Liga włoska"), "ITALY")
    проверка("перевода у спорной подписи по-прежнему нет",
             dictionary.league_overrides(conn).get("Španjolska liga"), None)

    print("Прежние решения сверки не тронуты")
    g = игра("Obradoiro CAB", "Bilbao")
    проверка("пара сошлась буквами — пометки нет",
             итог(g, [OBRADOIRO, СОСЕД]), ("sure", None))
    g = игра("Obradoiro CAB", "Kvxzq Plorb", league="ACB")
    проверка("та же лига, единственный кандидат — прежний «мост по лиге»",
             итог(g, [OBRADOIRO], {"ACB": "SPAIN: ACB"}),
             ("sure", canon.HOW_BRIDGE))

    print("apply: слабая сторона — «ответила программа», подпись лиги не учится")
    conn = свежая_база()
    g = игра("Monbus", "Bilbao")
    canon.apply(conn, canon.align([g], [OBRADOIRO, СОСЕД], ЛИГИ))
    строки = moderation(conn, "Monbus")
    проверка("строка очереди «Названия» закрыта программой",
             [(r["status"], r["answered_by"]) for r in строки],
             [("done", f"{dictionary.PROGRAM_MARK}: одна сторона твёрдо, "
                       "та же минута и страна лиги")])
    проверка("написание легло в словарь", алиас(conn, "Monbus"), "Obradoiro CAB")
    проверка("запись видна во вкладке «Ответила программа»",
             [r["raw_value"] for r in dictionary.auto_answered(conn, "team")],
             ["Monbus"])
    лига = conn.execute("SELECT l.canonical_name FROM league_aliases a JOIN leagues l "
                        "ON l.id = a.league_id WHERE a.alias = 'Španjolska liga'"
                        ).fetchall()
    проверка("подпись «Španjolska liga» к баскетбольной SPAIN: ACB не привязана",
             [r[0] for r in лига if r[0] == "SPAIN: ACB"], [])
    canon.apply(conn, canon.align([игра("Monbus", "Bilbao")],
                                  [OBRADOIRO, СОСЕД], ЛИГИ))
    проверка("повторная заливка не плодит строк", len(moderation(conn, "Monbus")), 1)

    conn = свежая_база()
    conn.execute("INSERT INTO moderation (kind, raw_value, suggestion, status) "
                 "VALUES ('team', 'Monbus', 'Obradoiro CAB', 'skipped')")
    conn.commit()
    canon.apply(conn, canon.align([игра("Monbus", "Bilbao")],
                                  [OBRADOIRO, СОСЕД], ЛИГИ))
    проверка("владелец уже отвечал по имени — программа его не переучивает",
             алиас(conn, "Monbus"), None)

    print(f"\nитог: зелёных {зелёных}, красных {красных}")
    return 1 if красных else 0


if __name__ == "__main__":
    sys.exit(main())
