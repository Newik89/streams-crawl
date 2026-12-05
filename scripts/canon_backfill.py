# -*- coding: utf-8 -*-
r"""Канон задним числом: пройтись эталоном по играм, уже лежащим в базе.

Заливка ставит `team_id` только новым играм: у тех, кто попал в базу раньше,
чем словарь выучил их имена, канона нет — на витрине это фильтр «Names to
fix» (03.09 — 45 %). Скрипт берёт эталон flashscore из `results/games.json`
(7 дней + имена локалей), доучивает словарь по `fs_id`, сопоставляет игры
без канона с эталоном и проставляет `team_*_id`, лигу и `fs:` в flags;
время одиночных игр подтягивает (`canon.retime`). Сомнительное — в очередь
«Названия». Повторный запуск ничего не дублирует.

Гонять там, где живёт база, — на СЕРВЕРЕ, после обхода и games_import:
    ssh root@157.245.77.140 "cd streams-schedule && venv/bin/python scripts/canon_backfill.py"
Локально (черновая база):
    venv\Scripts\python.exe scripts/canon_backfill.py --file recon/probe_canon3/games.json
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))

from app import broadcast, canon, db, dictionary, etalon_live, names, store  # noqa: E402
from parse_live import REPEAT_GUESS_DOMAINS   # noqa: E402

DEFAULT = ROOT / "results" / "games.json"


def only_marks_differ(current: str, canon_name: str) -> bool:
    """Книга 161: имя команды у эталона (`canon_name`) отличается от нынешней
    команды игры (`current`) ТОЛЬКО пометкой возраста или пола: «Serbia» →
    «Serbia U19» (#3037), «Poland» → «Poland W». Тогда игре с меткой эталона
    ставится команда эталона, хотя написание сайта закреплено за командой
    без пометки. Правила:
      1. у имени эталона есть пометка возраста или пола;
      2. без пометок оно буква в букву (без регистра) равно нынешней команде;
      3. нынешняя команда сама пометок не несёт (иначе это другая команда:
         «Poland U19» ≠ «Poland W»)."""
    canon_name = (canon_name or "").strip()
    current = (current or "").strip()
    if not current or not canon_name:
        return False
    marked = bool(names._AGE_RE.search(canon_name) or names._WOMEN_RE.search(canon_name))     # 1
    bare = " ".join(names._WOMEN_RE.sub(" ", names._AGE_RE.sub(" ", canon_name)).split())
    return marked and bare.lower() == current.lower()                                        # 2, 3


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=str(DEFAULT),
                    help="games.json с ключом «эталон»")
    ap.add_argument("--dry-run", action="store_true",
                    help="посчитать и показать, ничего не записывая")
    args = ap.parse_args()

    path = Path(args.file)
    if not path.exists():
        print(f"нет {path} — сначала обход или git pull")
        return 1
    reference = json.loads(path.read_text(encoding="utf-8")).get("эталон", [])
    if not reference:
        print("в файле нет эталона — обход прошёл без flashscore?")
        return 1

    conn = db.connect()
    try:
        if not args.dry_run:
            teams, leagues = canon.learn_by_id(conn, reference)
            print(f"по fs_id локалей выучено: команд {teams}, лиг {leagues}")
        names.set_overrides(dictionary.team_overrides(conn))

        # Метка flashscore, с которой спорят буквы, — ошибка сверки, а не
        # правда: у футбольных строк maariv стоял баскетбол, и единственным
        # израильским кандидатом оказывался чужой матч Кубка («הפועל ר"ג —
        # מכבי נתניה» = Maccabi Rishon — Ironi Eilat; #2431, #2510, 14.09).
        # Метку и канон снимаем — игра сверяется заново ниже; вид спорта
        # берём у того эталона, где пара узнаётся уверенно
        by_flag = {f"fs:{r['fs_id']}": r for r in reference if r.get("fs_id")}
        sports = sorted({r.get("sport", "F") for r in reference})
        unflagged = 0
        for r in conn.execute(
                "SELECT id, sport, league_auto, team_home_auto, "
                "team_away_auto, start_kyiv, flags FROM events "
                "WHERE flags LIKE 'fs:%'").fetchall():
            ref = by_flag.get(r["flags"])
            if ref is None:
                continue
            game = {"id": r["id"], "sport": r["sport"] or "",
                    "home": r["team_home_auto"] or "",
                    "away": r["team_away_auto"] or "",
                    "league": r["league_auto"] or "",
                    "start_kyiv": r["start_kyiv"], "entries": []}
            # книга 144: пара, записанная сайтом наоборот, — тот же матч
            if not canon.flag_disputed(game, ref):
                continue
            sport = game["sport"]
            for other in sports:
                if other != sport and canon.align(
                        [dict(game, sport=other)], reference,
                        dictionary.league_overrides(conn))["sure"]:
                    sport = other
                    break
            unflagged += 1
            print(f"  метка снята: #{r['id']} {game['home']} — {game['away']}"
                  f" ≠ {ref.get('home')} — {ref.get('away')}"
                  + (f"; вид спорта {game['sport']} → {sport}"
                     if sport != game["sport"] else ""))
            if not args.dry_run:
                conn.execute(
                    "UPDATE events SET flags = NULL, team_home_id = NULL, "
                    "team_away_id = NULL, league_id = NULL, sport = ? "
                    "WHERE id = ?", (sport, r["id"]))
        if unflagged and not args.dry_run:
            conn.commit()

        # Id команды у игры без метки ставил словарь по написанию. Написание
        # оказалось чужим («מכבי ת"א» висело на Hapoel HaEmek — #2460 шла
        # «Hapoel HaEmek — Hapoel Jerusalem»; «Olympique M» — на M. Herzliya).
        # Словарь после чистки отвечает иначе — берём его ответ. Нет ответа,
        # потому что написание спорное («CSKA» — и Москва, и София), а id
        # среди его владельцев — оставляем как было (пакет C, 14.09)
        spelled = dictionary.team_alias_map(conn)
        # С6 (ревизия 09.11): хозяин написания — ВЫЖИВШАЯ команда; запись,
        # оставшаяся у слитой, вторым хозяином не считается
        merged = dictionary.merged_map(conn)
        owners_of: dict[str, set[int]] = {}
        for r in conn.execute("SELECT DISTINCT alias, team_id FROM team_aliases"):
            owners_of.setdefault(r["alias"], set()).add(
                merged.get(r["team_id"], r["team_id"]))
        respelled = 0
        for r in conn.execute(
                "SELECT id, team_home_auto, team_away_auto, team_home_id, "
                "team_away_id FROM events WHERE flags IS NULL AND "
                "(team_home_id IS NOT NULL OR team_away_id IS NOT NULL)"
                ).fetchall():
            sets = {}
            for field, raw in (("team_home_id", r["team_home_auto"]),
                               ("team_away_id", r["team_away_auto"])):
                if r[field] is None:
                    continue
                raw = (raw or "").strip()
                known = spelled.get(raw)
                if known:
                    if known[0] != r[field]:
                        sets[field] = known[0]
                elif r[field] not in owners_of.get(raw, set()):
                    sets[field] = None
            if not sets:
                continue
            respelled += 1
            if respelled <= 10:
                print(f"  канон по словарю: #{r['id']} {r['team_home_auto']} — "
                      f"{r['team_away_auto']}: {sets}")
            if not args.dry_run:
                conn.execute("UPDATE events SET " +
                             ", ".join(f"{k} = ?" for k in sets) +
                             " WHERE id = ?", (*sets.values(), r["id"]))
        if respelled:
            if not args.dry_run:
                conn.commit()
            print(f"канон по словарю поправлен у игр без метки: {respelled}")

        # Имена по эталону (#2471, владелец 14.09): у игры с меткой flashscore
        # id команд ставил словарь ещё при заливке, а сверка дописывала только
        # пустые. «Racing» висит и на Racing Club, и на Racing Santander, и
        # аргентинский матч шёл «Racing Santander — Sarmiento Junin» при
        # верной метке. Эталон прав (владелец 04.09): id берём по его именам.
        # Не трогаем, только когда написание в словаре одно и закреплено за
        # своей командой — так держится ручная правка владельца (кнопка ✎)
        renamed = 0
        for r in conn.execute(
                "SELECT id, team_home_auto, team_away_auto, team_home_id, "
                "team_away_id, flags FROM events WHERE flags LIKE 'fs:%'"
                ).fetchall():
            ref = by_flag.get(r["flags"])
            if ref is None:
                continue
            sets = {}
            for field, raw, canon_name in (
                    ("team_home_id", r["team_home_auto"], ref.get("home")),
                    ("team_away_id", r["team_away_auto"], ref.get("away"))):
                canon_name = (canon_name or "").strip()
                if not canon_name or names.is_placeholder(canon_name):
                    continue
                # С5 (ревизия 09.11): имя эталона — обрывок пары — не команда,
                # даже если такая «команда» в базе уже лежит: сторону не трогаем
                if dictionary.is_blocked_pair(conn, canon_name):
                    continue
                # С6 (ревизия 09.11): команда по имени эталона — ВЫЖИВШАЯ;
                # слитая (`merged_into`) больше игр не получает
                known_id = dictionary.team_id_by_name(conn, canon_name)
                if known_id is not None and known_id == r[field]:
                    continue
                if r[field] is not None \
                        and owners_of.get((raw or "").strip()) == {r[field]}:
                    # написание твёрдо за своей командой — держим ручные
                    # правки. НО если канон эталона отличается лишь
                    # ВОЗРАСТОМ (Serbia → Serbia U19, #3037 22.09), событию
                    # ставим возрастную команду: словарь и закреплённое
                    # написание не трогаются, меняется только эта игра
                    # Книга 161: то же — если канон эталона отличается лишь
                    # ПОЛОМ («France — Australia W» у встречи Кубка Билли Джин
                    # Кинг: «Polska» твёрдо за Poland, «AUSTRÁLIA» ни за кем —
                    # и на витрине стояла пара с W у одной стороны)
                    cur = conn.execute("SELECT canonical_name FROM teams "
                                       "WHERE id = ?", (r[field],)).fetchone()
                    if not only_marks_differ(cur["canonical_name"] if cur else "",
                                             canon_name):
                        continue
                sets[field] = (known_id, canon_name)
            if not sets:
                continue
            renamed += 1
            if renamed <= 10:
                print(f"  имена по эталону: #{r['id']} {r['team_home_auto']} — "
                      f"{r['team_away_auto']} → {ref.get('home')} — {ref.get('away')}")
            if args.dry_run:
                continue
            # С5 (ревизия 09.11): имя эталона — обрывок пары («La Duchere -
            # Feurs») — команды нет (`event_team_id` → None): сторону не
            # трогаем. Раньше сюда шёл 0, и UPDATE падал на внешнем ключе
            values = {field: team_id or dictionary.event_team_id(conn, canon_name)
                      for field, (team_id, canon_name) in sets.items()}
            values = {field: team_id for field, team_id in values.items() if team_id}
            if not values:
                continue
            conn.execute("UPDATE events SET " +
                         ", ".join(f"{k} = ?" for k in values) +
                         " WHERE id = ?", (*values.values(), r["id"]))
        if renamed:
            if not args.dry_run:
                conn.commit()
            print(f"имена поставлены по эталону у игр с меткой: {renamed}")

        rows = conn.execute(
            "SELECT id, sport, league_auto, team_home_auto, team_away_auto, "
            "start_kyiv FROM events "
            "WHERE team_home_id IS NULL OR team_away_id IS NULL").fetchall()
        games = [{"id": r["id"], "sport": r["sport"] or "",
                  "home": r["team_home_auto"] or "",
                  "away": r["team_away_auto"] or "",
                  "league": r["league_auto"] or "",
                  "start_kyiv": r["start_kyiv"], "entries": []}
                 for r in rows]
        print(f"игр без канона: {len(games)}")
        aligned = canon.align(games, reference,
                              dictionary.league_overrides(conn),
                              dictionary.league_label_countries(conn))
        print(f"сопоставлено уверенно {len(aligned['sure'])}, "
              f"на подтверждение {len(aligned['ask'])}, "
              f"не нашлось в эталоне {len(aligned['missed'])}")
        # Вид спорта у игры стоит чужой (владелец 02.10: #4335/#4336 —
        # баскетбольный Еврокубок записан футболом по авто-подсказке, #4328 —
        # футбольный товарищеский баскетболом по лиге словаря): в СВОЁМ виде
        # эталон пару не знает вовсе, а в другом знает почти точно (≥ 95) в
        # тот же час. Меняем вид спорта и канон берём оттуда. Заливка
        # (`store`) вид спорта у существующей игры не трогает — чиним здесь
        overrides = dictionary.league_overrides(conn)
        # и игры, у которых канон уже есть (имена по словарю), а метки `fs:`
        # нет: #4336 «Aris — San Pablo Burgos» и #4328 «Colombia — Peru»
        # получили канон, но вид спорта так и остался чужим (02.10 22:30)
        with_canon = [{"id": r["id"], "sport": r["sport"] or "",
                       "home": r["home"] or "", "away": r["away"] or "",
                       "league": r["league_auto"] or "",
                       "start_kyiv": r["start_kyiv"], "entries": []}
                      for r in conn.execute(
                          "SELECT e.id, e.sport, e.league_auto, e.start_kyiv, "
                          "th.canonical_name AS home, ta.canonical_name AS away "
                          "FROM events e JOIN teams th ON th.id = e.team_home_id "
                          "JOIN teams ta ON ta.id = e.team_away_id "
                          "WHERE e.flags IS NULL").fetchall()]
        canon_missed = (canon.align(with_canon, reference, overrides)["missed"]
                        if with_canon else [])
        resported = 0
        for game in list(aligned["missed"]) + canon_missed:
            for other in sports:
                if other == (game["sport"] or ""):
                    continue
                res = canon.align([dict(game, sport=other)], reference, overrides)
                # мост «лига + время» отдаёт условный балл SURE (85), а не
                # счёт пары — считаем пару сами: #4336 «Aris — Burgos» и #4328
                # «קולומביה — פרו» шли мостом и не проходили порог (02.10)
                hit = [(g, ref, s) for g, ref, s in res["sure"]
                       if s >= 95 or canon._pair_score(
                           dict(game, sport=other), ref) >= 95]
                if not hit:
                    continue
                g, ref, s = hit[0]
                resported += 1
                if resported <= 10:
                    print(f"  вид спорта по эталону: #{game['id']} {game['home']} — "
                          f"{game['away']} {game['sport'] or '?'} → {other} "
                          f"({ref['home']} — {ref['away']}, {ref.get('league')})")
                if not args.dry_run:
                    conn.execute("UPDATE events SET sport=? WHERE id=?",
                                 (other, game["id"]))
                game["sport"] = other
                if game in aligned["missed"]:
                    aligned["sure"].append((game, ref, s))
                    aligned["missed"].remove(game)
                break
        if resported:
            if not args.dry_run:
                conn.commit()
            print(f"вид спорта исправлен по эталону: {resported}")
        if args.dry_run:
            for game, ref, score in aligned["sure"][:15]:
                print(f"  {score:3}  {game['home']} - {game['away']}  →  "
                      f"{ref['home']} - {ref['away']}")
            return 0

        fixed, queued = canon.apply(conn, aligned)
        retimed = canon.retime(aligned)
        # Старые события лежат с именами БЕЗ пометки пола («Турция» при
        # эталонном «Turkey W»): глобальный алиас такой паре запрещён
        # (заражал бы мужские игры — canon._learnable), но САМОМУ событию
        # канон известен наверняка — проставляем id напрямую (06.09)
        direct = 0
        for game, ref, _ in aligned["sure"]:
            sets: dict[str, int] = {}
            for field, canon_name in (("team_home_id", ref.get("home")),
                                      ("team_away_id", ref.get("away"))):
                canon_name = (canon_name or "").strip()
                # С5/С6 (ревизия 09.11): обрывок пары — None, сторону не
                # ставим; слитая команда — выжившая
                team_id = dictionary.event_team_id(conn, canon_name) \
                    if canon_name else None
                if team_id:
                    sets[field] = team_id
            if sets:
                direct += conn.execute(
                    "UPDATE events SET " +
                    ", ".join(f"{k}=?" for k in sets) +
                    " WHERE id=? AND (team_home_id IS NULL "
                    "OR team_away_id IS NULL)",
                    (*sets.values(), game["id"])).rowcount
        # Э1–Э5 (книга 102): сторона без команды, чьё имя ЦЕЛИКОМ — страна из
        # справочника сборных («Scotia», «Suomi», «Liettua W»), — это сборная:
        # написание уходит в словарь, номер команды поставит шаг ниже
        loose = [raw for r in conn.execute(
            "SELECT team_home_id, team_away_id, team_home_auto, team_away_auto "
            "FROM events WHERE team_home_id IS NULL OR team_away_id IS NULL").fetchall()
            for team_id, raw in ((r["team_home_id"], r["team_home_auto"]),
                                 (r["team_away_id"], r["team_away_auto"]))
            if team_id is None]
        countries = dictionary.learn_country_sides(conn, loose)
        if countries["выучено"]:
            print(f"сборные по справочнику стран: выучено написаний "
                  f"{len(countries['выучено'])}")
            for raw, team in countries["выучено"][:10]:
                print(f"  {raw} → {team}")
        # что не выучено — тоже в журнал: страна без сборной в словаре, две
        # команды на страну, написание занято другой командой (книга 104)
        for label in ("нет сборной", "спор", "занято"):
            if countries[label]:
                print(f"сборные по справочнику стран — {label}: {len(countries[label])} "
                      f"({', '.join(countries[label][:6])})")
        # свежие алиасы → проставить id всем событиям, чьи сырые имена
        # словарь теперь знает (не только сопоставленным сейчас)
        # только бесспорные написания: «Dinamo» трёх клубов id не ставит
        alias_ids = {alias: team_id for alias, (team_id, _)
                     in dictionary.team_alias_map(conn).items()}
        league_ids = {alias: league_id for alias, (league_id, _)
                      in dictionary.league_alias_map(conn).items()}
        stamped = 0
        for r in conn.execute(
                "SELECT id, league_auto, team_home_auto, team_away_auto "
                "FROM events WHERE team_home_id IS NULL "
                "OR team_away_id IS NULL").fetchall():
            sets = {}
            home_id = alias_ids.get((r["team_home_auto"] or "").strip())
            away_id = alias_ids.get((r["team_away_auto"] or "").strip())
            if home_id:
                sets["team_home_id"] = home_id
            if away_id:
                sets["team_away_id"] = away_id
            league_id = league_ids.get((r["league_auto"] or "").strip())
            if league_id:
                sets["league_id"] = league_id
            if sets:
                conn.execute("UPDATE events SET " +
                             ", ".join(f"{k}=?" for k in sets) +
                             " WHERE id=?", (*sets.values(), r["id"]))
                stamped += 1
        # подтянутое время — обратно в базу по id игры. Время в базе —
        # через пробел (`store.db_time`): с «T» поиск игры его не видит, и
        # следующая заливка заводит дубль (#5904/#6039, 12.10). И время UTC
        # вместе с киевским: раньше двигалось только киевское
        for game, ref, _ in aligned["sure"]:
            conn.execute("UPDATE events SET start_kyiv=?, "
                         "start_utc = COALESCE(?, start_utc), "
                         "flags = COALESCE(flags, ?) WHERE id=?",
                         (store.db_time(game["start_kyiv"]),
                          store.db_time(game.get("start_utc") or "") or None,
                          f"fs:{ref['fs_id']}" if ref.get("fs_id") else None,
                          game["id"]))
        conn.commit()

        # Метка fs: всем событиям, которые эталон узнал, — и дедуп: два
        # события с одной меткой suть один матч. Кейс #672/#677 (03.09):
        # tring писал «Porto - Man.City», склейка не дотянулась до
        # «FC PORTO - MANCHESTER CITY», и матч жил дублем — каналы дубля
        # переезжают в основное событие, дубль убирается.
        rows = conn.execute(
            "SELECT id, sport, league_auto, team_home_auto, team_away_auto, "
            "start_kyiv FROM events WHERE flags IS NULL").fetchall()
        всё = [{"id": r["id"], "sport": r["sport"] or "",
                "home": r["team_home_auto"] or "",
                "away": r["team_away_auto"] or "",
                "league": r["league_auto"] or "",
                "start_kyiv": r["start_kyiv"], "entries": []} for r in rows]
        relabel = canon.align(всё, reference, dictionary.league_overrides(conn))
        for game, ref, _ in relabel["sure"]:
            if ref.get("fs_id"):
                conn.execute("UPDATE events SET flags=? WHERE id=? "
                             "AND flags IS NULL",
                             (f"fs:{ref['fs_id']}", game["id"]))
        # Книга 103 (решение владельца 12.11): сайт канала назвал соперника,
        # которого у сборной в эту минуту по эталону нет («Anglia - Scotia»
        # при England - Croatia). Игра остаётся как на сайте, а витрина красит
        # её розовым и ставит знак вопроса. Список считается заново каждой
        # сверкой: сайт исправился или игра прошла — пометка уходит сама
        doubts = {str(game["id"]): game[canon.RIVAL_DOUBT]
                  for game in relabel["missed"] if game.get(canon.RIVAL_DOUBT)}
        db.set_setting(conn, "rival_doubts", json.dumps(doubts, ensure_ascii=False))
        if doubts:
            print(f"сайт называет другого соперника, чем эталон: {len(doubts)}")
            for event_id, real in list(doubts.items())[:10]:
                print(f"  #{event_id}: у эталона в эту минуту {real}")
        # Событие лежит в базе ПЕРЕВЁРНУТЫМ (#4512, владелец 03.10): ранняя
        # заливка завела «Bosna BH Telecom — Spartak Office Shoes», эталон
        # знает «Spartak Subotica — KK Bosna». Заливка такое событие находит
        # (склейка проверяет и обратный порядок), но сторон не меняет, а
        # сверка смотрит пару только прямо — игра оставалась без метки
        # навсегда. Пробуем оставшихся без метки наоборот — и строго: ОБЕ
        # команды сошлись сами почти дословно (≥ 95, без мостов по лиге и
        # одной стороне) и турнир тот же. Порога 85 мало: «Madrid CFF —
        # Athletic» наоборот ложилась на чужой матч «Atl. Paso — Real
        # Madrid C» (87; поймано на пробе 03.10). Тогда разворачиваем событие
        # под порядок эталона и ставим метку.
        без_метки = {r["id"] for r in conn.execute(
            "SELECT id FROM events WHERE flags IS NULL")}
        наоборот = [dict(g, home=g["away"], away=g["home"]) for g in всё
                    if g["id"] in без_метки and g["home"] and g["away"]
                    and not names.is_placeholder(g["home"])
                    and not names.is_placeholder(g["away"])]
        flipped = 0
        for game, ref, _ in canon.align(
                наоборот, reference, dictionary.league_overrides(conn))["sure"]:
            if not ref.get("fs_id") or canon._pair_score(game, ref) < 95:
                continue
            лига = (game.get("league") or "").strip()
            лига = overrides.get(лига, лига)
            if not лига or canon._league_core(лига).lower() != \
                    canon._league_core(ref.get("league") or "").lower():
                continue
            hit = conn.execute(
                "UPDATE events SET flags = ?, "
                "team_home_auto = team_away_auto, "
                "team_away_auto = team_home_auto, "
                "team_home_id = team_away_id, team_away_id = team_home_id "
                "WHERE id = ? AND flags IS NULL",
                (f"fs:{ref['fs_id']}", game["id"])).rowcount
            flipped += hit
            if hit and flipped <= 10:
                print(f"  развёрнута под эталон: #{game['id']} {game['away']} — "
                      f"{game['home']} → {ref['home']} — {ref['away']}")
        if flipped:
            print(f"перевёрнутых игр развёрнуто под эталон: {flipped}")
        groups: dict[str, list] = {}
        for r in conn.execute("SELECT id, team_home_id, team_away_id, flags "
                              "FROM events WHERE flags LIKE 'fs:%'"):
            groups.setdefault(r["flags"], []).append(r)
        doubles = 0
        for rows in groups.values():
            if len(rows) < 2:
                continue
            # главным остаётся событие с каноном, при равенстве — раннее
            rows.sort(key=lambda r: (-(int(bool(r["team_home_id"]))
                                       + int(bool(r["team_away_id"]))), r["id"]))
            main = rows[0]
            for dup in rows[1:]:
                # отметка есть у обоих — главному достаётся ЛУЧШИЙ (меньший)
                # счётчик погашения: дубль как раз и рождался из свежей
                # строки сайта, и его подтверждение (miss 0) раньше
                # выбрасывалось вместе с дублем — SPORT TV + у Шеффилд -
                # Вулвз оставался спрятанным (владелец 12.09)
                conn.execute(
                    "UPDATE event_channels SET miss_count = ("
                    " SELECT MIN(d.miss_count, event_channels.miss_count)"
                    " FROM event_channels d WHERE d.event_id = ?"
                    "  AND d.channel_id = event_channels.channel_id"
                    "  AND d.source_id = event_channels.source_id) "
                    "WHERE event_id = ? AND EXISTS ("
                    " SELECT 1 FROM event_channels d WHERE d.event_id = ?"
                    "  AND d.channel_id = event_channels.channel_id"
                    "  AND d.source_id = event_channels.source_id)",
                    (dup["id"], main["id"], dup["id"]))
                conn.execute("UPDATE OR IGNORE event_channels SET event_id=? "
                             "WHERE event_id=?", (main["id"], dup["id"]))
                conn.execute("DELETE FROM event_channels WHERE event_id=?",
                             (dup["id"],))
                conn.execute("DELETE FROM events WHERE id=?", (dup["id"],))
                doubles += 1
        conn.commit()
        # лига из эталона — событию с fs-меткой, но без лиги: ивритский турнир
        # словарь знает не всегда, и связанный мостом матч висел с пустой колонкой
        # (кейс #1025 «ISRAEL: League Cup», 04.09)
        league_by_flag = {}
        for e in reference:
            if e.get("fs_id") and e.get("league"):
                league_by_flag.setdefault(f"fs:{e['fs_id']}", e["league"])
        leagued = 0
        for r in conn.execute("SELECT id, flags FROM events "
                              "WHERE flags LIKE 'fs:%' "
                              "AND league_id IS NULL").fetchall():
            canon_league = league_by_flag.get(r["flags"])
            row = canon_league and conn.execute(
                "SELECT id FROM leagues WHERE canonical_name = ?",
                (canon_league,)).fetchone()
            if row:
                conn.execute("UPDATE events SET league_id=? WHERE id=?",
                             (row["id"], r["id"]))
                leagued += 1
        # Лига из эталона и при УЖЕ стоящей лиге, если сырое написание
        # спорное — висит в словаре сразу на нескольких лигах: «efbet Лига»
        # числилась и за первой, и за второй лигой Болгарии, и #2545 шла
        # второй лигой при верной метке flashscore (владелец 15.09).
        # Бесспорное написание не трогаем: так его закрепляет ✎ владельца
        спорные = {r["alias"] for r in conn.execute(
            "SELECT alias FROM league_aliases GROUP BY alias "
            "HAVING COUNT(DISTINCT league_id) > 1")}
        for r in conn.execute(
                "SELECT e.id, e.flags, e.league_auto, l.canonical_name "
                "FROM events e JOIN leagues l ON l.id = e.league_id "
                "WHERE e.flags LIKE 'fs:%'").fetchall():
            canon_league = league_by_flag.get(r["flags"])
            raw = (r["league_auto"] or "").strip()
            if not canon_league or canon_league == r["canonical_name"]:
                continue
            # книга 095: подпись сайта словарь знает, но страна у неё не та,
            # что у лиги эталона («Чемпионат Дании. Superliga» при St. Gallen
            # — Lugano в SWITZERLAND: Super League) — лига по эталону, как у
            # спорных написаний
            if raw not in спорные and not canon.countries_differ(
                    overrides.get(raw, ""), canon_league):
                continue
            row = conn.execute("SELECT id FROM leagues WHERE canonical_name = ?",
                               (canon_league,)).fetchone()
            if row:
                conn.execute("UPDATE events SET league_id=? WHERE id=?",
                             (row["id"], r["id"]))
                leagued += 1
        # время из эталона — всем событиям с fs-меткой: заливка перетирает
        # его временем сеток, а правило владельца — «время по flashscore»
        # (кейсы #88, #629, #106; закреплено в CLAUDE.md)
        from datetime import datetime as _dt
        from zoneinfo import ZoneInfo as _Z
        times_by_flag: dict[str, list] = {}
        for e in reference:
            if not etalon_live.knows_start(e):
                # книга 186 (`app/etalon_live.py`, Ж5): идущий матч, начало
                # которого эталон не знает (в записи — время разбора), —
                # у события остаётся прежнее время
                continue
            try:
                t = _dt.fromisoformat(e.get("start_kyiv") or "")
            except ValueError:
                continue
            if e.get("fs_id"):
                times_by_flag.setdefault(f"fs:{e['fs_id']}", []).append(t)
        fs_retimed = 0
        for r in conn.execute("SELECT id, flags, start_kyiv FROM events "
                              "WHERE flags LIKE 'fs:%'").fetchall():
            cands = times_by_flag.get(r["flags"])
            if not cands:
                continue
            try:
                ours = _dt.fromisoformat((r["start_kyiv"] or "")
                                         .replace(" ", "T"))
            except ValueError:
                continue
            best = min(cands, key=lambda t: abs((t - ours).total_seconds()))
            diff = abs((best - ours).total_seconds())
            if 0 < diff <= 6 * 3600:
                conn.execute(
                    "UPDATE events SET start_kyiv=?, start_utc=? WHERE id=?",
                    (best.strftime("%Y-%m-%d %H:%M"),
                     # киевское → UTC по календарю, а не жёсткие −3 ч:
                     # зимой смещение +2 (C1 аудита, как в canon.retime)
                     best.replace(tzinfo=_Z("Europe/Kyiv"))
                         .astimezone(_Z("UTC")).strftime("%Y-%m-%d %H:%M"),
                     r["id"]))
                fs_retimed += 1
        # Двойня по полу (14.09): разбор научился видеть пол в лиге sport5
        # («ליגה צרפתית בכדורגל הנשים»), и старая строка «מונפלייה — מארסיי»
        # живёт рядом с новой «מונפלייה W — מארסיי W». Один канал того же
        # сайта в одно время двух матчей не показывает: если ВСЕ отметки
        # строки без W есть и у женской — строка лишняя (лишний W лучше
        # потерянного), её убираем
        gender_twins = 0
        for w in conn.execute(
                "SELECT id, sport, team_home_auto, team_away_auto, start_kyiv "
                "FROM events WHERE team_home_auto LIKE '% W' "
                "AND team_away_auto LIKE '% W'").fetchall():
            try:
                w_start = _dt.fromisoformat(w["start_kyiv"].replace(" ", "T"))
            except ValueError:
                continue
            for m in conn.execute(
                    "SELECT id, start_kyiv FROM events WHERE id <> ? "
                    "AND sport = ? AND flags IS NULL AND team_home_auto = ? "
                    "AND team_away_auto = ?",
                    (w["id"], w["sport"], w["team_home_auto"][:-2].strip(),
                     w["team_away_auto"][:-2].strip())).fetchall():
                try:
                    m_start = _dt.fromisoformat(
                        m["start_kyiv"].replace(" ", "T"))
                except ValueError:
                    continue
                if abs((m_start - w_start).total_seconds()) > 30 * 60:
                    continue
                marks = conn.execute(
                    "SELECT channel_id, source_id FROM event_channels "
                    "WHERE event_id = ?", (m["id"],)).fetchall()
                if not marks or not all(conn.execute(
                        "SELECT 1 FROM event_channels WHERE event_id = ? "
                        "AND channel_id = ? AND source_id IS ?",
                        (w["id"], x["channel_id"], x["source_id"])).fetchone()
                        for x in marks):
                    continue
                gender_twins += 1
                print(f"  двойня по полу: #{m['id']} убрана в пользу #{w['id']} "
                      f"{w['team_home_auto']} — {w['team_away_auto']}")
                conn.execute("DELETE FROM event_channels WHERE event_id = ?",
                             (m["id"],))
                conn.execute("DELETE FROM events WHERE id = ?", (m["id"],))
        if gender_twins:
            conn.commit()

        # эхо-повторы дальних дней (владелец 05.09: «10-е собрано плохо»):
        # сетки повторов ставят прошедшие матчи на будущие даты. Событие
        # без fs-метки, чья пара по эталону играла ТОЛЬКО РАНЬШЕ дня
        # события (день события эталоном покрыт, а пары на него нет), с
        # отметками максимум двух источников — снимается как запись
        pair_days: dict[tuple, set] = {}
        all_days: set = set()
        for e in reference:
            day = (e.get("start_kyiv") or "")[:10]
            h = (e.get("home") or "").strip().lower()
            a = (e.get("away") or "").strip().lower()
            if day:
                all_days.add(day)
            if h and a and day:
                pair_days.setdefault((h, a), set()).add(day)
        last_ref_day = max(all_days) if all_days else ""
        echoes = 0
        for r in conn.execute(
                "SELECT e.id, e.start_kyiv, th.canonical_name h, "
                "ta.canonical_name a FROM events e "
                "JOIN teams th ON th.id=e.team_home_id "
                "JOIN teams ta ON ta.id=e.team_away_id "
                "WHERE e.flags IS NULL").fetchall():
            day = (r["start_kyiv"] or "")[:10]
            days = pair_days.get(((r["h"] or "").strip().lower(),
                                  (r["a"] or "").strip().lower()))
            if not days or not day or day > last_ref_day or day in days:
                continue
            if any(d >= day for d in days):     # будущий матч есть — не эхо
                continue
            srcs = [row["d"] for row in conn.execute(
                "SELECT DISTINCT s.domain d FROM event_channels ec "
                "JOIN sources s ON s.id = ec.source_id "
                "WHERE ec.event_id=?", (r["id"],))]
            # порог «больше двух сайтов — верим» не работает, когда ВСЕ
            # сайты — угадывающие (эфира не помечают): три телегида хором
            # ставили повтор Valencia - Barcelona на 11.09 при матче 06.09
            # (#1405, номер владельца 06.09)
            guessed_all = bool(srcs) and all(
                d in REPEAT_GUESS_DOMAINS for d in srcs)
            # кубок — не повтор: «הסופר קאפ החברתי: מכבי ת"א - הפועל ת"א»
            # 17.09 — те же клубы через три дня после дерби лиги, но другой
            # турнир; с верными именами правило снимало живую игру (#2460)
            import re as _re
            titles = " ".join(row["t"] or "" for row in conn.execute(
                "SELECT raw_title t FROM event_channels WHERE event_id=?",
                (r["id"],)))
            if _re.search(r"קאפ|גביע|cup\b|kup|copa|coppa|coupe|pokal|puchar"
                          r"|ta[cç]a|кубок|купа", titles, _re.I):
                continue
            if len(srcs) <= 2 or guessed_all:
                conn.execute("DELETE FROM event_channels WHERE event_id=?",
                             (r["id"],))
                conn.execute("DELETE FROM events WHERE id=?", (r["id"],))
                echoes += 1
        conn.commit()
        print(f"имён закреплено {fixed}, в очередь {queued}, "
              f"время подтянуто {retimed}, событий обновлено {stamped}, "
              f"канон напрямую {direct}, "
              f"дублей схлопнуто {doubles}, лиг из эталона {leagued}, "
              f"время по эталону {fs_retimed}, эхо-повторов снято {echoes}")
        # трансляции турниров без пары игроков («ATP 500 Tokyo — 1/4 Finale»)
        # канона не имеют по природе — в долю «без канона» их не кладём,
        # считаем отдельной строкой (04.10: 48 из 84 «без канона» были ими)
        titles = left = 0
        for r in conn.execute(
                "SELECT sport, team_home_auto, team_away_auto, flags FROM events "
                "WHERE team_home_id IS NULL OR team_away_id IS NULL"):
            if not str(r["flags"] or "").startswith("fs:") and broadcast.is_title(
                    r["sport"], r["team_home_auto"] or "", r["team_away_auto"] or ""):
                titles += 1
            else:
                left += 1
        total = conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] - titles
        print(f"без канона осталось {left} из {total} "
              f"({100 * left / max(total, 1):.0f}%)"
              + (f"; трансляций турниров без пары: {titles}" if titles else ""))
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
