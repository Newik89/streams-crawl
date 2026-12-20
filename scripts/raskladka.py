# -*- coding: utf-8 -*-
r"""Раскладка кусков словаря команд по полкам (книга 219, слово владельца 17.12.2026).

Кусок — написание в словаре команд, где слитно стоят лига, служебные слова и
команда: «TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 6.HAFTA ANTALYASPOR A.Ş»,
«Liga e Kampioneve Shakhtar Donetsk», «Premier League (T26/27): Ipswich».
Какие написания — куски, решает прежнее правило чистки (`canon.title_piece`,
книги 197 и 207). Владелец: кусок не удалять вслепую, а РАЗЛОЖИТЬ и каждую
часть положить на свою полку.

Правила (по порядку):

  Р1. Команда — самое длинное ЧИСТОЕ написание той же команды на краю куска.
      Чистое = не кусок, без служебных слов и не начинается словом тура
      («Hafta Bursaspor» — не чистое).
  Р1б. Чистого на краю нет, но кусок начинается текстом лиги, который уже
      известен (словарь лиг или уверенное голосование Р4), — остаток и есть
      имя («Liga e Kampioneve Liverpoool» → «Liverpoool»). Имя берётся,
      только если похоже на написание этой же команды (`SIMILAR`), не
      записано за ДРУГОЙ командой («UEFA Liga nacija (M): Iceland» у
      Ireland — это ошибочная привязка, а не опечатка; такие идут в показ
      отдельным списком) и у команды нет пометки пола или возраста (« W»,
      « U21» — такой команде голое имя класть нельзя).
  Р2. Служебные слова: слово «матч» (раздел `match_word` файла
      data/markers.json), пометка эфира и записи (`live`, `not_live`), сезон,
      тур с числом, «Son 16 Turu». Слово вида спорта срезается ТОЛЬКО прямо
      перед словом «матч» («FUTBOL KARŞILAŞMASI»): иначе оно — часть названия
      лиги («BKT EuroCup», «Albi Mall Superliga»).
  Р3. Текст лиги — всё, что осталось, без знаков по краям.
  Р4. Какая это лига — голосование: в каких турнирах играли команды, к
      которым привязаны куски с этим текстом (игры базы и её копий). Стадии
      одного турнира («… - League phase») считаются одним турниром; турниры
      с одним названием в разных видах спорта (футбольная и баскетбольная
      «Champions League») — разные.
      НЕ ЛИГА: текст — только стадия или число («Finale», «(parovi)», «13»,
      «Ligová fáze»). Проверяется первым: такие слова бывают ошибочно
      записаны и в словарь лиг. После словаря не лигой считается ещё и текст
      из одних родовых слов («Superliga»: `canon.league_worthy`).
      В СЛОВАРЕ: текст уже есть в словаре лиг («Premier League»). Точное написание куска
      дописываем к той же лиге, только если с ней согласно голосование.
      УВЕРЕННО: за первый турнир голосуют все команды, у которых есть игры,
      и второй набрал меньше половины первого; при одной команде текст лиги
      обязан быть из двух слов и больше.
      Остальное — СПОРНО: показываем владельцу, сами не пишем. Спорно и
      тогда, когда турнир-победитель есть только в копии базы, а в этой базе
      такой лиги нет: писать некуда.

Куда кладём (с `--apply`):
  • уверенный текст лиги → словарь лиг (`league_aliases`);
  • имя по Р1б → словарь команд (`team_aliases`);
  • раскладка куска → книга знаний (`dictionary_errors`, класс «кусок»:
    `truth` — имя команды, `led_to` — лига, `note` — текст лиги и слова);
  • сам кусок из словаря команд снимается.
Не трогаем (кусок остаётся в словаре команд как был): команда не выделена;
текст лиги спорный — ждёт слова владельца («Telekom Baskets Bonn» может
оказаться полным именем клуба, а не «лига + команда»).

Ответ владельца по спорному тексту: `--liga "İTALYA KUPASI=ITALY: Coppa Italia"`
(можно несколько раз); `--liga "текст=-"` — «это не лига, кусок оставить».

    venv/bin/python scripts/raskladka.py --backups /root/backups --report /root/raskladka.txt
    venv/bin/python scripts/raskladka.py --backups /root/backups --apply
По умолчанию только показывает. Перед записью — копия базы (scripts/db_backup.py).
Копия базы локально — переменная STREAMS_DB. К сети не обращается.
"""

from __future__ import annotations

import argparse
import glob
import json
import re
import sqlite3
import sys
import unicodedata
from collections import Counter, defaultdict
from difflib import SequenceMatcher
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import canon, db, dictionary, leagues  # noqa: E402

#: класс книги знаний для раскладки куска
PIECE = dictionary.PIECE
#: Р1б: с такого сходства остаток куска считается написанием той же команды
SIMILAR = 0.9
#: Р3: знаки, которые снимаются с краёв текста лиги
_EDGE = " -–—:.,/|\"'«»„“”"
#: Р1б: у команды с такой пометкой голое имя в словарь не кладём
_MARKED = re.compile(r"\s(?:W|U-?\d{2})$")


# --- сравнение без регистра -------------------------------------------------

def _fold_char(ch: str) -> str:
    ch = "i" if ch in "İIı" else ch.lower()
    return "".join(c for c in unicodedata.normalize("NFD", ch)
                   if unicodedata.category(c) != "Mn")


def fold(text: str) -> str:
    """Для сравнения: без регистра и надстрочных знаков, турецкие I/ı/İ —
    одна буква, пробелы одиночные."""
    return " ".join("".join(_fold_char(ch) for ch in text or "").split())


def fold_map(text: str) -> tuple[str, list[int]]:
    """То же по буквам, с адресом каждой буквы в исходном тексте — чтобы
    срезать найденное из исходного написания, а не из приведённого."""
    out, where = [], []
    for i, ch in enumerate(text):
        for c in _fold_char(ch):
            out.append(c)
            where.append(i)
    return "".join(out), where


def key(text: str) -> str:
    """Ключ текста лиги: без регистра и знаков — «TRENDYOL 1.LİG» и
    «Trendyol 1. Lig» один текст."""
    return " ".join(re.sub(r"[\W_]+", " ", fold(text)).split())


# --- Р2: служебные слова ----------------------------------------------------

def _strings(node):
    """Все слова раздела книги меток (списки строк), без пояснений «_»."""
    if isinstance(node, list):
        for x in node:
            if isinstance(x, str):
                yield x
            else:
                yield from _strings(x)
    elif isinstance(node, dict):
        for k, v in node.items():
            if k != "_" and not isinstance(v, str):
                yield from _strings(v)


def _words_re(words) -> re.Pattern | None:
    folded = sorted({fold(w) for w in words if len(fold(w)) >= 3}, key=len, reverse=True)
    if not folded:
        return None
    body = "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in folded)
    return re.compile(rf"(?<!\w)(?:{body})(?!\w)")


class Book:
    """Служебные слова из data/markers.json — читаются один раз."""

    def __init__(self, path: Path | None = None):
        data = json.loads((path or ROOT / "data" / "markers.json").read_text(encoding="utf-8"))
        sport = data.get("sport") or {}
        self.match = _words_re(_strings(data.get("match_word")))
        self.air = _words_re(list(_strings(data.get("live"))) + list(_strings(data.get("not_live"))))
        self.sport = _words_re(w for letter in ("F", "B", "T")
                               for w in (sport.get(letter) or {}).get("вид спорта") or [])
        rounds = "|".join(re.escape(fold(w)) for w in leagues._ROUND_WORDS)
        self.round_word = re.compile(rf"^(?:{rounds})(?!\w)|(?<!\w)(?:{rounds})$")
        #: сезон: «(T26/27)», «(T2026)», «2026-2027 Sezonu», «2026/27»
        self.season = re.compile(r"\(t\d{2,4}(?:/\d{2})?\)|20\d\d\s?[-/]\s?(?:20)?\d\d(?:\s+sezonu)?")
        #: тур — слово тура с числом: «6.HAFTA», «9. Hafta», «7a giornata», «6-й тур», «Journée 5»
        self.round = re.compile(
            rf"(?<!\w)\d{{1,2}}\s?(?:[.ηaªº°]|-?[ияе])?\s{{0,3}}(?:{rounds}|tur|tekma)(?!\w)"
            rf"|(?<!\w)(?:{rounds})\s{{0,3}}\d{{1,2}}(?!\w)")
        self.stage = re.compile(r"(?<!\w)son\s+\d+\s+turu(?!\w)")


def service(text: str, book: Book) -> tuple[list[tuple[str, str]], str]:
    """Р2. → ([(слова как на сайте, что это)], текст без этих слов)."""
    plain, where = fold_map(text)
    cut = [False] * len(text)
    found: list[tuple[str, str]] = []

    def take(start: int, end: int, label: str) -> None:
        nonlocal plain
        a, b = where[start], where[end - 1] + 1
        found.append((text[a:b], label))
        for i in range(a, b):
            cut[i] = True
        plain = plain[:start] + " " * (end - start) + plain[end:]

    for pattern, label in ((book.season, "сезон"), (book.round, "тур"), (book.stage, "стадия")):
        for m in list(pattern.finditer(plain)):
            take(m.start(), m.end(), label)
    if book.match is not None:
        for m in list(book.match.finditer(plain)):
            start = m.start()
            before = plain[:start].rstrip()
            # слово вида спорта — только вплотную перед словом «матч»
            sport = None
            if book.sport is not None and before:
                for s in book.sport.finditer(before):
                    if s.end() == len(before):
                        sport = s
            take(m.start(), m.end(), "матч")
            if sport is not None:
                take(sport.start(), sport.end(), "вид спорта")
    if book.air is not None:
        for m in list(book.air.finditer(plain)):
            take(m.start(), m.end(), "эфир")
    rest = "".join(" " if cut[i] else ch for i, ch in enumerate(text))
    return found, " ".join(rest.split())


def clean_name(alias: str, book: Book) -> bool:
    """Р1: написание годится в чистые — служебных слов в нём нет и словом
    тура оно не начинается и не кончается."""
    return not service(alias, book)[0] and not book.round_word.search(fold(alias))


# --- Р1: команда на краю куска ----------------------------------------------

def team_edge(piece: str, names, book: Book) -> tuple[str, str]:
    """Р1. `names` — написания той же команды. → (чистое написание, остаток
    куска) или ("", кусок)."""
    piece = " ".join(piece.split())
    plain, where = fold_map(piece)
    best, rest = "", piece
    for name in names:
        low = fold(name)
        if len(low) < 2 or len(low) >= len(plain) or len(low) <= len(fold(best)):
            continue
        if plain.endswith(low) and not plain[-len(low) - 1].isalnum():
            if clean_name(name, book):
                best, rest = name, piece[:where[len(plain) - len(low)]]
        elif plain.startswith(low) and not plain[len(low)].isalnum():
            if clean_name(name, book):
                best, rest = name, piece[where[len(low)]:]
    return best, rest


def league_text(rest: str) -> str:
    """Р3: текст лиги — остаток без знаков по краям и без оборванных скобок."""
    text = " ".join((rest or "").split()).strip(_EDGE)
    for _ in range(3):
        if text.count("(") > text.count(")"):
            text = text.lstrip("(").strip(_EDGE) if text.startswith("(") else text
            if text.count("(") > text.count(")"):
                text = text[:text.rfind("(")].strip(_EDGE)
        elif text.count(")") > text.count("("):
            text = text[text.find(")") + 1:].strip(_EDGE) if not text.endswith(")") else text[:-1].strip(_EDGE)
    return text


def split_piece(piece: str, names, book: Book) -> dict:
    """Р1–Р3 для одного куска."""
    name, rest = team_edge(piece, names, book)
    found, rest = service(rest, book)
    return {"кусок": piece, "чистое": name, "слова": found, "лига_текст": league_text(rest)}


# --- Р4: голосование --------------------------------------------------------

def base(canonical: str) -> str:
    """Турнир без стадии: «EUROPE: Champions League - League phase» →
    «EUROPE: Champions League»."""
    return (canonical or "").split(" - ")[0].strip()


def not_a_league(text: str) -> bool:
    """Р4: текст названием лиги быть не может."""
    return (not any(ch.isalpha() for ch in text) or leagues.stage_only(text)
            or not canon.league_worthy(text))


def _tally(teams, plays: dict) -> tuple[Counter, int]:
    """→ (голоса по турнирам, сколько команд голосовало)."""
    tally: Counter = Counter()
    voters = 0
    for team in set(teams):
        mine = plays.get(team) or ()
        if mine:
            voters += 1
            tally.update(set(mine))
    return tally, voters


def group(canonical: str, sport: str | None) -> str:
    """Турнир для голосования: название без стадии + вид спорта."""
    return f"{base(canonical)} [{sport or '?'}]"


def vote(text: str, teams, plays: dict) -> tuple[str, str, list]:
    """Р4. `plays` — {команда: {турнир без стадии}}. → (вердикт, турнир,
    счёт [(турнир, голосов)]). Вердикт: «уверенно», «спорно», «не лига»."""
    if not_a_league(text):
        return "не лига", "", []
    tally, voters = _tally(teams, plays)
    top = tally.most_common(3)
    if not top:
        return "спорно", "", []
    first, second = top[0][1], (top[1][1] if len(top) > 1 else 0)
    sure = first == voters and second * 2 < first
    if voters == 1 and len(key(text).split()) < 2:
        sure = False
    return ("уверенно" if sure else "спорно"), top[0][0], top


# --- сбор данных из базы ----------------------------------------------------

def _ro(path: str):
    conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def plays_of(conn, backups: str = "") -> tuple[dict, int]:
    """В каких турнирах (`group`) играла каждая команда: эта база и её
    копии `backups/*.db`. → ({команда: {турнир}}, сколько баз прочитано)."""
    plays: dict = defaultdict(set)

    def read(c) -> None:
        for r in c.execute(
                "SELECT l.canonical_name AS league, l.sport AS sport, "
                "e.team_home_id AS h, e.team_away_id AS a "
                "FROM events e JOIN leagues l ON l.id = e.league_id"):
            for team in (r["h"], r["a"]):
                if team:
                    plays[team].add(group(r["league"], r["sport"]))

    read(conn)
    seen = 1
    for path in sorted(glob.glob(str(Path(backups) / "*.db"))) if backups else []:
        try:
            c = _ro(path)
            read(c)
            c.close()
            seen += 1
        except sqlite3.Error:
            continue
    return plays, seen


def league_book(conn) -> tuple[dict, dict]:
    """→ ({ключ написания или канона: (id, канон, турнир)}, {турнир: (id,
    канон)}, {точные написания словаря лиг}). Турнир — `group`. Для записи
    берётся лига, чьё имя и есть турнир без стадии; такой нет — первая из
    его стадий."""
    known: dict = {}
    target: dict = {}
    for r in conn.execute("SELECT id, canonical_name, sport FROM leagues ORDER BY id"):
        name = r["canonical_name"] or ""
        g = group(name, r["sport"])
        known.setdefault(key(name), (r["id"], name, g))
        if ":" in name:
            known.setdefault(key(name.split(":", 1)[1]), (r["id"], name, g))
        if g not in target or name == base(name):
            target[g] = (r["id"], name)
    exact = set()
    for r in conn.execute("SELECT a.alias, l.id, l.canonical_name, l.sport FROM league_aliases a "
                          "JOIN leagues l ON l.id = a.league_id ORDER BY a.id"):
        exact.add(r["alias"])
        known.setdefault(key(r["alias"] or ""),
                         (r["id"], r["canonical_name"], group(r["canonical_name"], r["sport"])))
    return known, target, exact


def plan(conn, backups: str = "", answers: dict | None = None, book: Book | None = None) -> dict:
    """Вся раскладка, без записи. `answers` — слово владельца по спорным
    текстам: {текст лиги: канон лиги или «-»}."""
    book = book or Book()
    answers = {key(k): v for k, v in (answers or {}).items()}
    league_names = _league_names(conn)
    know = canon.title_know(conn)
    rows = conn.execute(
        "SELECT a.id, a.alias, a.lang, a.team_id, t.canonical_name AS canon "
        "FROM team_aliases a JOIN teams t ON t.id = a.team_id ORDER BY a.id").fetchall()
    found = [r for r in rows if canon.title_piece(r["alias"], r["canon"], league_names, know)]
    bad = {(r["team_id"], r["alias"]) for r in found}
    own: dict = defaultdict(list)
    for r in rows:
        if not own[r["team_id"]]:
            own[r["team_id"]].append(r["canon"])
        if (r["team_id"], r["alias"]) not in bad:
            own[r["team_id"]].append(r["alias"])

    pieces = []
    for r in found:
        item = split_piece(r["alias"], own[r["team_id"]], book)
        item.update(id=r["id"], lang=r["lang"], команда_id=r["team_id"], команда=r["canon"])
        pieces.append(item)

    plays, seen = plays_of(conn, backups)
    known, target, exact = league_book(conn)
    # чьё это имя: написание → команды, за которыми оно записано
    holders: dict = defaultdict(set)
    names_of = {}
    for r in rows:
        names_of[r["team_id"]] = r["canon"]
        holders[fold(r["canon"])].add(r["team_id"])
        if (r["team_id"], r["alias"]) not in bad:
            holders[fold(r["alias"])].add(r["team_id"])

    def others(name: str, team: int) -> list[str]:
        return sorted(names_of[t] for t in holders.get(fold(name), ()) if t != team)

    def verdicts() -> dict:
        groups: dict = defaultdict(list)
        for p in pieces:
            if p["чистое"] and p["лига_текст"]:
                groups[key(p["лига_текст"])].append(p)
        out = {}
        for k, items in groups.items():
            forms = [f for f, _ in Counter(p["лига_текст"] for p in items).most_common()]
            teams = {p["команда_id"] for p in items}
            v = {"текст": forms[0], "написания": forms, "кусков": len(items),
                 "команд": len(teams), "счёт": [], "лига": "", "id": None, "дописать": [],
                 "примеры": [p["кусок"] for p in items[:3]]}
            if k in answers:                                   # слово владельца
                word = answers[k]
                row = conn.execute("SELECT id FROM leagues WHERE canonical_name = ?", (word,)).fetchone()
                if word == "-":
                    v["вердикт"] = "оставить"
                elif row:
                    v.update(вердикт="уверенно", лига=word, id=row["id"], кто=dictionary.OWNER)
                else:
                    v.update(вердикт="спорно", лига=f"лиги «{word}» в базе нет")
            elif not any(ch.isalpha() for ch in forms[0]) or leagues.stage_only(forms[0]):
                v["вердикт"] = "не лига"       # раньше словаря: «FINALE» бывает записано и туда
            elif k in known:
                league_id, name, g = known[k]
                tally = _tally(teams, plays)[0]
                v.update(вердикт="в словаре", лига=name, id=league_id)
                if tally and tally[g] == max(tally.values()):   # голосование согласно со словарём
                    v["дописать"] = [f for f in forms if f not in exact]
            else:
                verdict, league, tally = vote(forms[0], teams, plays)
                v.update(вердикт=verdict, счёт=tally)
                if league and league in target:
                    v.update(id=target[league][0], лига=target[league][1])
                elif league:
                    # Турнир победил по играм КОПИИ базы, а в этой базе такой
                    # лиги уже нет (переименована, сменила вид спорта): писать
                    # некуда — спорно, владельцу в показ (20.12: на живой базе
                    # показ падал на «WORLD: Friendly International [B]»).
                    v.update(вердикт="спорно", лига=f"турнира «{league}» в этой базе нет (есть в копии)")
            out[k] = v
        return out

    leagues_out = verdicts()
    # Р1б: кусок без команды начинается или кончается известным текстом лиги
    sure = {k for k, v in leagues_out.items() if v["вердикт"] in ("уверенно", "в словаре")}
    again = False
    for p in pieces:
        if p["чистое"] or _MARKED.search(p["команда"] or ""):
            continue
        _, rest = service(" ".join(p["кусок"].split()), book)
        words = rest.split()
        for n in range(len(words) - 1, 0, -1):
            head, tail = " ".join(words[:n]), " ".join(words[n:])
            for league, name in ((head, tail), (tail, head)):
                name = name.strip(_EDGE)
                k = key(league_text(league))
                if not (k in sure or k in known) or len(name) < 3 or not clean_name(name, book):
                    continue
                foreign = others(name, p["команда_id"])
                if foreign:                        # имя записано за другой командой
                    p["чужое_имя"] = [name, foreign]
                    continue
                if max((SequenceMatcher(None, fold(name), fold(a)).ratio()
                        for a in own[p["команда_id"]]), default=0) < SIMILAR:
                    continue
                p.update(чистое=name, новое_имя=True, лига_текст=league_text(league))
                again = True
                break
            if p["чистое"]:
                break
    if again:
        leagues_out = verdicts()
    for p in pieces:
        v = leagues_out.get(key(p["лига_текст"])) if p["чистое"] else None
        p["лига"] = v["лига"] if v and v["вердикт"] in ("уверенно", "в словаре") else ""
        # снимаем кусок, только когда всё в нём объяснено: имя есть, а текст
        # лиги — пусто, стадия, лига из словаря или уверенная лига
        p["снять"] = bool(p["чистое"]) and (v is None or v["вердикт"] in ("уверенно", "в словаре", "не лига"))
        if p["чистое"] and not p.get("новое_имя"):
            also = others(p["чистое"], p["команда_id"])
            if also:
                p["имя_также_у"] = also
    return {"куски": pieces, "лиги": leagues_out, "баз": seen}


def _league_names(conn) -> frozenset:
    """Подписи лиг, как их видит чистка (`dict_clean.league_names`)."""
    out = set()
    for r in conn.execute("SELECT alias AS name FROM league_aliases "
                          "UNION SELECT canonical_name FROM leagues"):
        name = (r["name"] or "").strip().casefold()
        if name:
            out.add(name)
            if ":" in name:
                out.add(name.split(":", 1)[1].strip())
    return frozenset(out)


# --- запись -----------------------------------------------------------------

def counts(conn) -> dict:
    return {
        "написаний команд": conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0],
        "написаний лиг": conn.execute("SELECT count(*) FROM league_aliases").fetchone()[0],
        "записей «кусок» в книге": conn.execute(
            "SELECT count(*) FROM dictionary_errors WHERE class = ?", (PIECE,)).fetchone()[0],
    }


def apply(conn, result: dict) -> dict:
    """Записать раскладку. → сколько чего сделано."""
    done = {"лиг записано": 0, "имён записано": 0, "кусков снято": 0, "в книгу": 0}
    for v in result["лиги"].values():
        if v["вердикт"] == "уверенно" and v["id"]:
            forms = v["написания"]
        elif v["вердикт"] == "в словаре" and v["id"]:
            forms = v["дописать"]
        else:
            continue
        for form in forms:
            before = conn.execute("SELECT count(*) FROM league_aliases").fetchone()[0]
            dictionary._attach(conn, "league_aliases", "league_id", v["id"], form, None, False)
            done["лиг записано"] += conn.execute(
                "SELECT count(*) FROM league_aliases").fetchone()[0] - before
    for p in result["куски"]:
        if not p["снять"]:
            continue
        if p.get("новое_имя"):
            before = conn.execute("SELECT count(*) FROM team_aliases").fetchone()[0]
            dictionary._attach(conn, "team_aliases", "team_id", p["команда_id"],
                               p["чистое"], p["lang"], False)
            done["имён записано"] += conn.execute(
                "SELECT count(*) FROM team_aliases").fetchone()[0] - before
        note = json.dumps({"лига_текст": p["лига_текст"], "слова": p["слова"]}, ensure_ascii=False)
        if dictionary.note_error(conn, p["кусок"], PIECE, lang=p["lang"], team_id=p["команда_id"],
                                 led_to=p["лига"] or None, truth=p["чистое"], note=note):
            done["в книгу"] += 1
        done["кусков снято"] += conn.execute(
            "DELETE FROM team_aliases WHERE id = ?", (p["id"],)).rowcount
    conn.commit()
    return done


# --- показ ------------------------------------------------------------------

def report(result: dict, log) -> None:
    pieces, book = result["куски"], result["лиги"]
    with_team = [p for p in pieces if p["чистое"]]
    log(f"кусков: {len(pieces)}; баз для голосования: {result['баз']}")
    log(f"будет разложено и снято: {sum(1 for p in pieces if p['снять'])}; "
        f"остаётся как есть: {sum(1 for p in pieces if not p['снять'])}")
    log(f"команда выделена: {len(with_team)} (из них новым именем по Р1б: "
        f"{sum(1 for p in pieces if p.get('новое_имя'))}); не выделена: {len(pieces) - len(with_team)}")
    log(f"с текстом лиги: {sum(1 for p in with_team if p['лига_текст'])}; разных текстов: {len(book)}")

    def tally(v) -> str:
        return "; ".join(f"{name} ×{n}" for name, n in v["счёт"]) or "голосов нет"

    for verdict, title in (("уверенно", "ЛИГА УВЕРЕННО — пишем в словарь лиг"),
                           ("спорно", "СПОРНО — владельцу, сами не пишем, куски не трогаем"),
                           ("оставить", "слово владельца: не лига, куски оставить"),
                           ("в словаре", "уже в словаре лиг (в скобках — точные написания, что допишем)"),
                           ("не лига", "не лига (стадия, число, одно родовое слово)")):
        rows = sorted((v for v in book.values() if v["вердикт"] == verdict),
                      key=lambda v: -v["кусков"])
        log(f"\n=== {title}: {len(rows)} ===")
        for v in rows:
            log(f"{v['кусков']:>3} кус. | {v['команд']:>2} ком. | «{v['текст']}» → {v['лига'] or '?'}"
                + (f"  [{tally(v)}]" if v["счёт"] else "")
                + (f"  (допишем: {', '.join('«' + f + '»' for f in v['дописать'])})" if v["дописать"] else "")
                + f"  напр. «{v['примеры'][0]}»")
    log("\n=== имя по Р1б (новое написание команды) ===")
    for p in pieces:
        if p.get("новое_имя"):
            log(f"   «{p['кусок']}» → «{p['чистое']}» у «{p['команда']}»")
    log("\n=== ПОХОЖЕ НА ОШИБОЧНУЮ ПРИВЯЗКУ: имя в куске записано за другой командой ===")
    for p in pieces:
        if p.get("чужое_имя"):
            log(f"   «{p['кусок']}» висит на «{p['команда']}», а «{p['чужое_имя'][0]}» — "
                f"это {', '.join(p['чужое_имя'][1])}")
    log("\n=== имя куска записано ещё и за другой командой (спорное написание) ===")
    for p in pieces:
        if p.get("имя_также_у"):
            log(f"   «{p['кусок']}» → {p['команда']}; «{p['чистое']}» также у: {', '.join(p['имя_также_у'])}")
    log("\n=== команда не выделена — кусок не трогаем ===")
    for p in pieces:
        if not p["чистое"]:
            log(f"   «{p['кусок']}» → {p['команда']}")
    log("\n=== все куски: кусок | команда | имя | слова | текст лиги | лига ===")
    for p in with_team:
        words = ", ".join(f"{w} ({label})" for w, label in p["слова"])
        log(f"   {'снять   ' if p['снять'] else 'оставить'} «{p['кусок']}» | {p['команда']} | «{p['чистое']}» | "
            f"{words} | «{p['лига_текст']}» | {p['лига']}")


def main() -> int:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    ap.add_argument("--backups", default="", help="папка с копиями базы — для голосования")
    ap.add_argument("--liga", action="append", default=[],
                    help="слово владельца: «текст лиги=Канон лиги» или «текст=-» (не лига)")
    ap.add_argument("--apply", action="store_true", help="записать (без него — только показ)")
    ap.add_argument("--report", default="", help="куда записать построчно")
    ap.add_argument("--json", default="", help="куда записать раскладку целиком")
    args = ap.parse_args()

    answers = {}
    for word in args.liga:
        text, _, league = word.partition("=")
        answers[text.strip()] = league.strip()
    lines: list[str] = []
    conn = db.connect()
    try:
        result = plan(conn, args.backups, answers)
        report(result, lines.append)
        if args.json:
            Path(args.json).write_text(json.dumps(result, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
        before = counts(conn)
        if args.apply:
            done = apply(conn, result)
            after = counts(conn)
            lines.append("\n=== ЗАПИСАНО ===")
            lines.append("; ".join(f"{k}: {v}" for k, v in done.items()))
            for k in before:
                lines.append(f"{k}: было {before[k]}, стало {after[k]} ({after[k] - before[k]:+d})")
        else:
            lines.append("\nтолько показ — для записи добавьте --apply")
            lines.append("; ".join(f"{k}: {v}" for k, v in before.items()))
    finally:
        conn.close()
    if args.report:
        Path(args.report).write_text("\n".join(lines) + "\n", encoding="utf-8")
        head = [l for l in lines if l.startswith(("кусков", "будет разложено", "команда выделена", "с текстом", "==="))
                or "было" in l or "записано" in l or "только показ" in l]
        print("\n".join(head))
        print(f"построчно: {args.report}")
    else:
        print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
