# -*- coding: utf-8 -*-
"""Теннисная пара = два игрока словаря (книга 226, слово владельца 23.12.2026).

Владелец: «тебе нужно просто заучить имена теннисистов, так как пары могут
миксоваться, а фамилии и имена остаются»; «могут быть и другие разделители».

Раньше словарь учил пару ЦЕЛИКОМ («Мухаммад Э./Пегула Дж.» → «Muhammad A./
Pegula J.»): 4905 записей пар, 13 262 написания (замер 23.12), а стоило
игрокам сменить напарника — и пара снова незнакома. Теперь знание — игрок.

Правила (их зовут `app/names.py`, `app/canon.py`, `scripts/tennis_igroki.py`):

  П1. Разделители пары — ПОПОЛНЯЕМЫЙ СПИСОК: раздел `pair_separators` файла
      `data/markers.json` (правится без правки кода). Знак («/») может стоять
      с пробелами и без: «A/B», «A / B», «A/ B». Слово (если появится в
      списке) — только отдельным словом, с пробелами по бокам.
  П2. Тире разделителем пары НЕ бывает никогда, даже если его впишут в
      список: тире делит МАТЧ на стороны («A/B - C/D»).
  П3. Сторона — пара, только если разделитель в ней встретился РОВНО ОДИН
      раз и по обе стороны от него что-то есть. «Almaty /Brussels / Lyon» —
      не пара.
  П4. Игрок — имя словаря с инициалом в конце, как пишет flashscore:
      «Djokovic N.», «Wong T. F.», «Hsieh S-W.», «Auger-Aliassime F.». Страна («Spanje»),
      клуб («Bodø», «St. Pauli») — не игрок.
  П5. Пара собирается, только когда ОБА куска словарь знает игроками:
      «Κρίστιαν Χάρισον / Νιλ Σκούπσκι» → «Harrison C./Skupski N.». Словарь
      знает ту же пару в другом порядке («Skupski N./Harrison C.») — берётся
      запись словаря. Один кусок незнаком — пары нет, сторона читается
      буквами, как раньше. Ничего не угадываем.
      Кусок узнаётся игроком двумя способами (`player_of`):
        а) кусок — написание словаря, и его хозяин — игрок. Но кусок-фамилия,
           которую в словаре носят ДВА игрока и больше, не узнан, даже если
           лежит написанием одного из них: «Wu» записан за «Wu Y.», а в паре
           «Detiuc/Wu» играет «Wu F.» (замер 23.12);
        б) кусок — одна ФАМИЛИЯ («Bolelli/Vavassori» — так пишут sportklub.hr
           и movistarplus.es), и в словаре РОВНО ОДИН игрок с такой фамилией
           (каноническое имя без инициалов, без регистра и надстрочных
           знаков: «Pavić» = «Pavic M.»). Фамилия отдельным написанием в
           общий словарь НЕ кладётся: «Venus», «Park», «Luz», «Paris» — ещё и
           клубы, а здесь фамилия читается только внутри пары.
      Знание (а) — твёрдое, как любое написание словаря. Знание (б) — мягкое:
      оно даёт паре ещё одно чтение для сверки с эталоном, но «стеной
      словаря» (`names.known_team`) не служит — второго игрока с той же
      фамилией словарь может ещё не знать.
  П6. Незнакомый разделитель: в стороне без знака из списка слева и справа
      от ОДНОГО короткого куска (знак или слово до трёх букв) стоят два
      игрока словаря («Harrison C. & Skupski N.») — это запись в книгу
      знаний (`dictionary_errors`, класс «разделитель пары»), а не пара:
      в список разделитель вносят после просмотра.

Модуль ничего не импортирует из `app` — его читают и имена, и словарь.
"""
from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path

#: П2: тире всех видов — никогда не разделитель пары
DASHES = frozenset("-–—−‐‑")
#: П6: слово-связка длиннее — уже не «разделитель», а часть имени
JOINER_WORD_MAX = 3
#: П4: инициал — одна-две буквы с точкой, бывает двойной через дефис:
#: «N.», «Pa.», «S-W.» («Hsieh S-W.»)
_INITIAL = r"[^\W\d_]{1,2}(?:-[^\W\d_]{1,2})?\."
#: П4: имя кончается инициалом с точкой («Djokovic N.», «Wong T. F.»)
_PLAYER_RE = re.compile(r"\S\s+(?:" + _INITIAL + r"\s*)+$")

_MARKERS = Path(__file__).resolve().parent.parent / "data" / "markers.json"
_SEPARATORS: tuple[str, ...] | None = None


def load_separators(file: Path | None = None) -> tuple[str, ...]:
    """П1–П2: список разделителей из `data/markers.json` → `pair_separators`
    → «знаки». Тире выбрасывается. Файла или раздела нет — одна косая черта."""
    try:
        section = json.loads((file or _MARKERS).read_text(encoding="utf-8")) \
            .get("pair_separators") or {}
    except (OSError, ValueError):
        section = {}
    found = [str(s).strip() for s in section.get("знаки") or [] if str(s).strip()]
    clean = [s for s in found if not (set(s) & DASHES)]                # П2
    return tuple(dict.fromkeys(clean)) or ("/",)


def separators() -> tuple[str, ...]:
    """Список разделителей, прочитанный один раз."""
    global _SEPARATORS
    if _SEPARATORS is None:
        _SEPARATORS = load_separators()
    return _SEPARATORS


def _pattern(sep: str) -> str:
    """П1: знак — с пробелами и без; слово — только отдельным словом."""
    if sep.isalnum():
        return r"\s+" + re.escape(sep) + r"\s+"
    return r"\s*" + re.escape(sep) + r"\s*"


def split_pair(text: str, seps: tuple[str, ...] | None = None) -> tuple[str, str] | None:
    """П1–П3: (первый кусок, второй кусок) или None — сторона не пара."""
    text = (text or "").strip()
    if not text:
        return None
    seps = separators() if seps is None else seps
    hits = [m for sep in seps
            for m in re.finditer(_pattern(sep), text, flags=re.IGNORECASE)]
    if len(hits) != 1:                                                  # П3
        return None
    one, two = text[:hits[0].start()].strip(), text[hits[0].end():].strip()
    return (one, two) if one and two else None


def is_player(canon: str) -> bool:
    """П4: имя словаря — игрок (инициал в конце, разделителя пары нет)."""
    canon = (canon or "").strip()
    if not canon or any(re.search(_pattern(s), canon, flags=re.IGNORECASE)
                        for s in separators()):
        return False
    return bool(_PLAYER_RE.search(canon))


def is_pair_of_players(canon: str) -> bool:
    """Каноническое имя — пара из двух игроков («Bolelli S./Vavassori A.»)."""
    parts = split_pair(canon)
    return bool(parts) and is_player(parts[0]) and is_player(parts[1])


def fold(text: str) -> str:
    """Без регистра, надстрочных знаков и лишних пробелов: «Pavić» → «pavic»."""
    plain = unicodedata.normalize("NFKD", text or "")
    return " ".join("".join(c for c in plain if not unicodedata.combining(c))
                    .casefold().split())


_INITIALS_RE = re.compile(r"(?:\s+" + _INITIAL + r")+\s*$")


def surname(canon: str) -> str:
    """П5б: фамилия игрока — каноническое имя без инициалов в конце, в виде
    `fold`: «Van De Zandschulp B.» → «van de zandschulp»."""
    return fold(_INITIALS_RE.sub("", (canon or "").strip()))


def surname_index(canonicals) -> tuple[dict[str, str], frozenset]:
    """П5: (фамилия → игрок — для фамилий, которые в словаре носит РОВНО ОДИН
    игрок; фамилии, которые носят двое и больше). `canonicals` — канонические
    имена словаря (любые: не игроки пропускаются)."""
    seen: dict[str, set[str]] = {}
    for canon in set(canonicals):
        if is_player(canon):
            seen.setdefault(surname(canon), set()).add(canon)
    seen.pop("", None)
    single = {key: next(iter(owners)) for key, owners in seen.items()
              if len(owners) == 1}
    return single, frozenset(key for key, owners in seen.items() if len(owners) > 1)


def player_of(part: str, lookup, surnames, by_surname: bool = True) -> str:
    """П5а–П5б: игрок словаря, которого называет кусок пары, или пустая
    строка. `lookup(кусок)` — каноническое имя хозяина написания или None;
    `surnames` — `surname_index` словаря; `by_surname=False` — только
    твёрдое знание (П5а)."""
    part = (part or "").strip()
    single, crowded = surnames
    key = fold(part)
    if key in crowded:                              # П5а: фамилия двух игроков
        return ""
    owner = lookup(part) or ""
    if is_player(owner):                                                # П5а
        return owner
    return single.get(key, "") if by_surname else ""                    # П5б


def compose(text: str, player, known_pairs=()) -> str:
    """П5: каноническое имя пары, собранное из двух игроков словаря, или
    пустая строка. `player(кусок)` — игрок словаря или пустая строка
    (`player_of`); `known_pairs` — пары, уже известные словарю (их порядок
    игроков главнее порядка сайта)."""
    parts = split_pair(text)
    if not parts:
        return ""
    one, two = (player(p) or "" for p in parts)
    if not (one and two) or one == two:
        return ""
    straight, flipped = f"{one}/{two}", f"{two}/{one}"
    if straight not in known_pairs and flipped in known_pairs:
        return flipped
    return straight


# ── книга 234: игрок по фамилии в ОДИНОЧНОМ матче ───────────────────────────
# Слово владельца 27.12.2026: «делай правило чтения одной фамилии». Сайты пишут
# сторону одной фамилией («Γκοφ», «Olivetti»), инициалом с фамилией («A. Féry»),
# половиной двойной фамилии («Melichar» — «Melichar-Martinez N.»). В общий
# словарь такие куски не кладём (И6: «Venus», «Paris» — ещё и клубы); читаем их
# только на теннисной стороне, по игрокам словаря:
#   Ф1. Указатель (`reading_index`): фамилия → игроки. Фамилия берётся из
#       канонического имени игрока И из каждого его написания вида «Фамилия И.»
#       (так flashscore пишет на всех языках: «Γκοφ K.», «Рублёв А.») — вместе
#       с первым инициалом ЭТОГО написания (у «Gauff C.» греческий инициал «Κ»).
#       Написание с хвостом («… (Γερ)», «… RETIRED») инициалом не кончается —
#       в указатель не идёт.
#   Ф2. Кусок — написание словаря, хозяин — игрок: это он (твёрдо, как П5а).
#       Но кусок-фамилия без инициала, которую носят двое и больше, не узнан,
#       даже если лежит написанием одного из них («Wu» — за «Wu Y.», П5а).
#   Ф3. Кусок — одна фамилия: игрок, если фамилию в словаре носит РОВНО ОДИН.
#       Двое и больше («Cerundolo», «Wang») — не читаем.
#   Ф4. Кусок — инициал и фамилия в любом порядке («A. Féry», «Féry A.»):
#       игрок, если среди носящих фамилию РОВНО ОДИН с таким первым инициалом
#       (сравнение с инициалом написания той же письменности). Так читается и
#       фамилия двоих: «F. Cerundolo» — «Cerundolo F.».
#   Ф5. Кусок — одно слово, целой фамилией его не носит никто, но это ЧАСТЬ
#       составной фамилии (через пробел или дефис, от четырёх букв) ровно
#       одного игрока: «Melichar», «Zandschulp», «Vasselin». Слово в фамилиях
#       двоих («Martinez») — не читаем. Части берутся только из КАНОНИЧЕСКИХ
#       имён: они есть у каждого игрока, а местные написания — не у всех
#       (замер 27.12: «Μπρονζέτι» читался «Sanchez Bronzetti E.», потому что у
#       «Bronzetti L.» греческого написания без хвоста в словаре нет).
#   Ф6. Имя с фамилией («Kevin Krawietz») здесь не читается: полное имя сайта
#       учится написанием словаря, как раньше.

#: Ф5: часть составной фамилии короче — служебное слово («van», «de», «da»)
SURNAME_PART_MIN = 4
_INITIAL_TOKEN_RE = re.compile(r"^" + _INITIAL + r"$")


def _first_initial(text: str) -> str:
    """Первая буква первого инициала в конце имени игрока: «Wong T. F.» → «t»."""
    found = _INITIALS_RE.search((text or "").strip())
    return fold(found.group(0))[:1] if found else ""


def reading_index(names: dict) -> tuple[dict, dict]:
    """Ф1: (фамилия → {(игрок, инициал написания)}, часть составной фамилии →
    {игроки}). `names` — «написание → каноническое имя» словаря."""
    owners: dict[str, set[tuple[str, str]]] = {}
    players: dict[str, bool] = {}
    for alias, canon in names.items():
        if canon not in players:
            players[canon] = is_player(canon)
            if players[canon]:
                owners.setdefault(surname(canon), set()).add((canon, _first_initial(canon)))
        if players[canon] and alias != canon and is_player(alias):
            owners.setdefault(surname(alias), set()).add((canon, _first_initial(alias)))
    owners.pop("", None)
    parts: dict[str, set[str]] = {}
    for canon, is_one in players.items():
        words = re.split(r"[\s\-]+", surname(canon)) if is_one else []
        if len(words) > 1:
            for word in words:
                if len(word) >= SURNAME_PART_MIN:
                    parts.setdefault(word, set()).add(canon)
    return owners, parts


def side_player(part: str, lookup, index) -> str:
    """Ф2–Ф6: игрок словаря, которого называет сторона одиночного матча, или
    пустая строка. `lookup(кусок)` — каноническое имя хозяина написания или
    None; `index` — `reading_index` словаря."""
    part = (part or "").strip()
    if not part or split_pair(part):
        return ""
    owners, parts = index
    tokens = part.split()
    marks = [bool(_INITIAL_TOKEN_RE.match(t)) for t in tokens]
    count = sum(marks)
    rest = [t for t, mark in zip(tokens, marks) if not mark]
    key = fold(" ".join(rest))
    found = owners.get(key)
    if not count and found and len({canon for canon, _ in found}) > 1:
        return ""                                   # Ф2: фамилия двух игроков
    owner = lookup(part) or ""
    if is_player(owner):                                                # Ф2
        return owner
    if not rest or (count and not (all(marks[:count]) or all(marks[-count:]))):
        return ""                                   # инициал посреди имени
    if found:
        if count:                                                       # Ф4
            letter = fold(next(t for t, mark in zip(tokens, marks) if mark))[:1]
            who = {canon for canon, initial in found if initial == letter}
        else:                                                           # Ф3
            who = {canon for canon, _ in found}
        return next(iter(who)) if len(who) == 1 else ""
    if not count and len(rest) == 1:                                    # Ф5
        who = parts.get(key) or ()
        return next(iter(who)) if len(who) == 1 else ""
    return ""


def unknown_separator(text: str, player) -> tuple[str, str] | None:
    """П6: (незнакомый разделитель, «Игрок/Игрок») или None. Сторона со
    знакомым разделителем сюда не относится — её читает `compose`.
    `player(кусок)` — игрок словаря или пустая строка (`player_of`)."""
    text = (text or "").strip()
    if not text or any(re.search(_pattern(s), text, flags=re.IGNORECASE)
                       for s in separators()):
        return None
    found: dict[str, str] = {}
    # разделитель отдельным куском: «A & B», «A и B»
    words = text.split()
    for i in range(1, len(words) - 1):
        joiner = words[i]
        if set(joiner) & DASHES or joiner.endswith("."):
            continue                                  # П2; «Wong T. F.» — инициал
        if joiner.isalnum() and (len(joiner) > JOINER_WORD_MAX or joiner.isdigit()):
            continue
        one, two = player(" ".join(words[:i])), player(" ".join(words[i + 1:]))
        if one and two and one != two:
            found[joiner] = f"{one}/{two}"
    # разделитель знаком вплотную: «A&B», «A+B»
    for m in re.finditer(r"(?<=\w)[^\w\s.'’`()]+(?=\w)", text):
        joiner = m.group(0)
        if set(joiner) & DASHES:
            continue                                                    # П2
        one, two = player(text[:m.start()].strip()), player(text[m.end():].strip())
        if one and two and one != two:
            found[joiner] = f"{one}/{two}"
    if len(found) != 1:
        return None
    return next(iter(found.items()))
