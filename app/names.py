# -*- coding: utf-8 -*-
"""Названия команд: приведение к сравнимому виду и похожесть (ТЗ разд. 8).

Задача одна: понять, что `FC St. Pauli` с польского сайта и `Санкт Паули` с
болгарского — одна команда, а `Манчестер Юнайтед` и `Манчестер Сити` — разные.

Четыре приёма, каждый закрывает свою беду:

1. **Два чтения кириллицы.** Таблица в `app/translit.py` украинская: «г»→h,
   «и»→y. На болгарском те же буквы читаются иначе, и `Фрайбург` становится
   `FRAIBURH` вместо `FREIBURG`. Язык источника не угадываем — даём имени оба
   чтения и берём то, которое совпало лучше.
2. **Словарь `data/aliases.json`.** Транслитерация даёт звучание, а не имя:
   `Манчестър Юнайтед` → `Manchestar Yunaited`. Плюс языки называют города
   по-своему: `Brema` = `Bremen`, `Mediolan` = `Milão` = `Milan`. Это словарь,
   а не код: он пополняется владельцем через очередь модерации.
3. **Сравнение ПОСЛОВНО, не сплошной строкой.** У клубов одного города общая
   часть имени перевешивает различие: как строки `Manchester United` и
   `Manchester City` похожи на 81, `Sparta Praga` и `Slavia Praga` — на 75,
   то есть выше любого разумного порога. Пословно `United` не находит себе
   пары — и оценка падает до 40.
4. **Категория — стена.** Женская команда, возраст и второй состав никогда не
   склеиваются со взрослой основой, какой бы похожей ни была запись:
   `Levski W` и `Levski` совпадают на 100, `SL Benfica B` и `SL Benfica` тоже.

Проверять порог только на «своих» парах нельзя — так и была пропущена
склейка Манчестеров. Рядом всегда держим список заведомо разных команд:
`scripts/merge_report.py --scale`.
"""

from __future__ import annotations

import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

from rapidfuzz import fuzz

from . import tennis_pair
from .translit import hebrew_name_readings, to_english

ROOT = Path(__file__).resolve().parent.parent
ALIASES_FILE = ROOT / "data" / "aliases.json"
#: справочник стран (книга 104): английское имя → написания на языках сайтов
COUNTRIES_FILE = ROOT / "data" / "countries.json"

# Порог похожести: 85 и выше — одна команда. Подобран на живом обходе 30.08
# (`results/matches.md`): свои пары дают 85–100, заведомо разные — не выше 54.
SIMILAR_ENOUGH = 85

#: разделитель пары ВНУТРИ имени: имя команды само парой быть не может.
#: «Villarreal - Paris-SG et FK Bodø/Glimt» — студия programme-tv с двумя
#: матчами в одной передаче (02.11, книга 094): склейка такое написание не
#: показывает (`merge.Game._readable`), словарь его не учит (`canon._learnable`)
_PAIR_INSIDE = re.compile(r"\s(?:[-–—]|[xX]|[vV][sS]\.?|[vV]\.)\s")


def looks_like_pair(name: str) -> bool:
    """В написании — целая пара («A - B»), а не одна команда."""
    return bool(_PAIR_INSIDE.search(name or ""))

# Формы клуба и предлоги: у каждого сайта свои, к делу не относятся.
# `Real`, `Sporting`, `Athletic` НЕ трогаем — они различают клубы
# (`Real Madrid` и `Real Sociedad`).
_NOISE_WORDS = {
    "FC", "SC", "AFC", "CF", "AC", "SS", "SSC", "US", "AS", "SL", "GD", "CD",
    "BC", "CA", "SV", "CFC", "VFL", "VFB", "SK", "FK", "OGC", "OL", "OM",
    "TSV", "RC", "AJ", "CP", "MFK", "TSG", "BSC", "CLUB", "CALCIO", "KALCIO",
    "STADE", "OLYMPIQUE",
    "DE", "DEL", "DI", "DA", "LE", "LA", "EL", "LOS", "VAN", "OF", "THE",
    "AND", "I",
}

# Болгарское чтение кириллицы — второй вариант к украинскому из `translit.py`.
_BULGARIAN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "i", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "sht", "ъ": "a",
    "ь": "", "ю": "yu", "я": "ya", "ы": "y", "э": "e", "ё": "e",
}

#: Третье чтение кириллицы — русское. Отличается от болгарского ровно там,
#: где расходятся сами языки: "й" русские передают через "y" ("Райо" -> "Rayo",
#: а не "Raio"), "х" через "kh". Понадобилось, когда ленту стал наполнять
#: `ntvplus.tv`: его "Райо Вальекано" не склеивался с чешским
#: "Rayo Vallecano" — 75 при пороге 85.
_RUSSIAN = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n",
    "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f",
    "х": "kh", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "",
    "ь": "", "ю": "yu", "я": "ya", "ы": "y", "э": "e", "ё": "e",
}

_FOUNDED_RE = re.compile(r"\b(1[89]\d{2}|0[0-9]|9[0-9])\b")   # `Como 1907`
_NUM_PREFIX_RE = re.compile(r"^\s*\d+\.\s*")                  # `1. FC Magdeburg`
_NON_WORD_RE = re.compile(r"[^A-Z0-9 ]+")
# «Sub-23» — португальский и испанский возраст («Benfica Sub-23», 12.10)
_AGE_RE = re.compile(r"\bU\s?-?(\d{2})\b|\b(?:under|sub)[\s-]{0,3}(\d{2})\b(?![.:]\d)", re.I)
# «женщин(ы)», «žen(y)» и одиночные буквы пола — сербская «ž», кириллическая
# «ж» («Австралия (Ж)»), греческая «γ» («Τουρκία Γ») — женские пометки
# источников, чьи команды шли мужскими (женский ЧМ по баскету, 06.09).
# «женск»/«жен» префиксом брать нельзя — срезал бы Женеву (Серветт Женева)
#
# Одиночная буква пола (W, Ž, Ж, Γ) — «женская» ТОЛЬКО так (книга 086,
# слово владельца 27.10):
#   1. последней в имени: «Arsenal W», «Νυρεμβέργη Γ», «Penarol Ž»;
#      после неё могут стоять лишь страна в скобках, «WO», «RETIRED»,
#      возраст и номер состава («Spain W (Esp)», «Arsenal W U19»,
#      «Werder W II»);
#   2. или в скобках: «Spain (W)», «Австралия (Ж)»;
#   3. с точкой — это сокращение или инициал, не пол: «Μάντσεστερ Γ.»
#      (Манчестер Юнайтед у Novasports — матч МЮ стал женским, канал
#      пропал у 4 игр), «Polonia W.» (Варшава), теннисное «Zheng W.»;
#   4. «& W» — тоже не пол: «Havant & W» (Havant & Waterlooville).
# В середине имени буква — часть имени («Εμπράικα γ Μακάμπι»).
_MARK_TAIL = (r"(?=(?:\s+(?:\([^()]*\)|WO|RETIRED|U\s?-?\d{2}|B|II|III|2)"
              r"(?!\w))*\s*$)")
#: «(F)», «(FEM)» — пометка пола у movistar, ipko, allente, sporttv (086)
_WOMEN_RE = re.compile(r"(?<![\w&])(?<!&\s)W" + _MARK_TAIL
                       + r"|\bwomen\b|\bfem[ei]nin"
                       # мексиканское «femenil»: «América Femenil» (книга 239)
                       r"|\bfemenil(?:es)?\b"
                       r"|\bженщин\w*\b|\bženy\b|\bžen\b|\bmoter\w*\b"
                       # иврит: «נשים», у sport5 с артиклем — «הנשים» (14.09),
                       # с предлогом — «לנשים» (очередь #2074, 06.10)
                       r"|(?<!\w)[žжγ]" + _MARK_TAIL
                       + r"|\([žжγw]\)|\((?:f|fem)\)|\b[הל]?נשים\b", re.I)
# Второй состав: `SL Benfica B`, `Werder Bremen II`. От основы отличается одной
# буквой — фаззи не различит, поэтому выносим в категорию.
#
# Книга 195 (слово владельца 06.12, #12482 и #12579): второй состав читается
# на языке сайта, а не только латиницей. Замер 06.12 по эталону на 19 языках
# и по всем сайтам двух сборов: греческую «Β» (86 команд эталона, ert.gr пишет
# «Β’»), русское «(Б)» (80 команд) и голландское «Jong» прежнее правило не
# знало, а «Willem II» (основной клуб) считало дублем. Правила (`_split_reserve`):
#   В1. пометки пола и возраста в конце снимаются раньше: метка состава
#       стоит перед ними — «Tenerife B W», «Айнтрахт Б U19», «Lulea 2 W»;
#   В2. метка — отдельное слово в КОНЦЕ имени: латинские «B», «II», «III»,
#       «2», греческая «Β», «ІІ» кириллицей, «ΙΙ» по-гречески («III» — той
#       же меткой, что второй состав, как в правиле В8: главное — не склеить
#       с основой; до правки «Sroda III W» так и читалась). Русская «Б» без
#       скобок меткой НЕ считается: в словаре сервера «Айнтрахт Б» — это
#       Айнтрахт Брауншвейг (сокращение города), а второй состав русский
#       эталон пишет только в скобках (63 из 63);
#   В3. после греческой «Β» может стоять апостроф: «Αστέρας Τρίπολης Β’»;
#   В4. метка в скобках — тоже: «Бенфика (Б)» (здесь и русская «Б»);
#   В5. точка ПОСЛЕ буквы — инициал или сокращение, не состав: «Malla B.»,
#       «Steaua Roșie B.», «Dinamo B.» (Bucureşti);
#   В6. точка ПЕРЕД меткой не мешает: «Asteras T. B», «Tanjong P. II»;
#   В7. слово второго состава в НАЧАЛЕ имени: «Jong Ajax», «Йонг Аякс»,
#       «Γιόνγκ Άγιαξ» (livesoccertv.com тот же клуб пишет «Ajax II»);
#   В8. поляки ставят номер состава в СЕРЕДИНУ имени: «Korona II Kielce»,
#       «Legia II Warszawa» (01.09);
#   В9. клуб, у которого римская цифра — часть ИМЕНИ, вторым составом не
#       считается: «Willem II» (Tilburg) на любом языке (`_NUMERAL_IS_NAME`);
#       новый такой клуб — строкой в этот список.
# Венгерское «(Am.)» и греческое «(Ερασ.)» — книга 204, правила Л1–Л3 ниже.
#
# Книга 198 (очередь 06.12): третий состав — СВОЯ метка «C», отдельная и от
# основы, и от второго состава. Замер 06.12: в эталоне каждого из 12 сборов
# стоят десять испанских третьих составов («Real Madrid C», «Sevilla FC C»)
# и два с «III» (Ludogorets, Werder Bremen). «Real Madrid C» читался как
# основа (категория пустая, похожесть с «Real Madrid» 100), «Werder Bremen
# III» — как второй состав; вторые составы тех же клубов сайты показывают.
# Правила (`_split_reserve`):
#   Т1. метка третьего состава — отдельное слово в КОНЦЕ имени: латинская
#       «C» («Реал Мадрид C», «FC Séville C»), «III» (и «ІІІ», «ΙΙΙ»), то же
#       в скобках; «III» в середине имени у поляков («Legia III Warszawa»).
#       Правила В1 (пол и возраст снимаются раньше), В5 (точка после буквы —
#       инициал: «Burel C.», «Alcaraz C.»), В6 и В9 — те же, что у второго;
#   Т2. кириллическая «С» и цифра «3» меткой НЕ считаются: «Суиндън С» —
#       сокращение, «dan 3», «Day 3» — день турнира (замер по сайтам);
#   Т3. греческая «Γ» в конце остаётся ЖЕНСКОЙ пометкой: третьих составов
#       сайты не показывают, а женских команд с «Γ» в эталоне 2690 против
#       11. Греческое зеркало эталона пишет третий состав той же буквой
#       («Ρεάλ Μαδρίτης Γ» = Real Madrid C) — такую запись за командой
#       третьего состава словарь не читает (`dictionary.women_for_third`);
#   Т4. в категории третий состав — «C»; у пары бывают обе метки («Getafe B
#       — Betis C» → «B C»). Из названия турнира состав не берётся («Serie
#       C», «Group C» — `canon._league_marks`, `canon._bridge_category`);
#   Т5. голая буква «C» у сайта бывает сокращением слова («Derby C» — Derby
#       County, «Manchester C W» — Manchester City W): решает доводка Д2
#       (`reserve_initial`, `canon._reserve_same`), как у буквы «B».
# Чего правило не знает: цифра «3» у настоящего третьего состава («Rodina
# Moscow 3»). Замер книги 204 (07.12, 36 сборов 25.11–07.12 и словарь
# сервера, 138905 написаний): такая команда одна на весь словарь, в эталоне
# и у сайтов за 36 сборов её нет, а цифра «3» в конце имени у сайтов — только
# день турнира («dan 3», «Day 3»). Правило писать не на чем — предел остаётся.
#
# Книга 204 (очередь 07.12): любители клуба — его ВТОРАЯ команда. Замер
# 07.12: у сайтов за 36 сборов пометки нет, в эталоне она есть — венгерское
# зеркало пишет «(Am.)», греческое «(Ερασ.)», а английское имя бывает и с
# «(Am)» («Wolfsberger AC (Am)»), и вовсе без пометки: «Austria Vienna» в
# AUSTRIA: 2. Liga — любители («Austria Wien (Am.)», по-русски «Аустрия II»),
# «Austria Vienna» в Bundesliga — основа. В словаре сервера 110 таких
# написаний у 41 команды, все — любители: клубов (австрийские вторые
# команды) и сборных регионов и стран (UEFA Regions' Cup: «Malta (Am.)» —
# не сборная Мальты). Правила:
#   Л1. «(Am)», «(Am.)», «(Ερασ.)» после имени — метка второго состава «B»
#       (`_AMATEUR_RE`): перед пометками пола и возраста (В1), а греческое
#       зеркало ставит после неё ещё и страну — «Βόλφσμπεργκερ (Ερασ.)
#       (Αυτ)» (скобка страны остаётся в имени);
#   Л2. слова «Amateure», «Amatör» без скобок меткой НЕ считаются — за 36
#       сборов таких имён нет ни у сайтов, ни в эталоне;
#   Л3. метку состава пишет зеркало эталона, а английское имя её потеряло —
#       сайт с той же меткой сводится с такой записью (`canon._reserve_same`,
#       правило Д4): «Аустрия II — Ваккер», «Austria Wien (Am.) — Innsbruck».
_APOSTROPHES = "'’´ʹ΄`"
_RESERVE_RE = re.compile(
    r"(?<=[\w.)])\s+(?:B|II|2|ІІ|ΙΙ|Β[" + _APOSTROPHES + r"]?"         # В2, В3, В6
    r"|\((?:B|II|2|Б|ІІ|ΙΙ|Β)\))\s*$", re.I)                         # В4
_RESERVE_MID_RE = re.compile(r"(?<=\w)\s+II\s+(?=\w)")                 # В8
_THIRD_RE = re.compile(                                                  # Т1
    r"(?<=[\w.)])\s+(?:C|III|ІІІ|ΙΙΙ|\((?:C|III|ІІІ|ΙΙΙ)\))\s*$", re.I)
_THIRD_MID_RE = re.compile(r"(?<=\w)\s+III\s+(?=\w)")                  # Т1
_AMATEUR_RE = re.compile(                                                # Л1
    r"(?<=[\w.)])\s*\((?:Am|Ερασ)\.?\)(?=\s*(?:\([^()\d]{2,4}\)\s*)?$)", re.I)
#: порядок снятия меток состава: (правило, чем заменить, метка)
_SQUAD_STEPS = ((_AMATEUR_RE, "", "B"), (_THIRD_RE, "", "C"), (_RESERVE_RE, "", "B"),
                (_THIRD_MID_RE, " ", "C"), (_RESERVE_MID_RE, " ", "B"))
_RESERVE_HEAD_RE = re.compile(r"^(?:Jong|Йонг|Γι[όο]νγκ)\s+(?=\S)", re.I)  # В7
_NUMERAL_IS_NAME = re.compile(                                            # В9
    r"(?<!\w)(?:Willem|Вилем|Виллем|Віллем|Βίλεμ|Βιλεμ|ווילם)\s+(?:II|ІІ|ΙΙ)(?!\w)", re.I)
#: знак, которым на время проверки прячется пробел внутри «Willem II»
_SHIELD = "\x00"
_CYRILLIC_RE = re.compile(r"[а-яёА-ЯЁ]")
#: письменность иврита — по ней включаем многовариантное чтение
_HEBREW_RE = re.compile(r"[֐-׿]")
#: гласные — их выбрасывает `_skeleton` при сверке ивритских чтений
_VOWELS_RE = re.compile(r"[AEIOUY]")


# Подтверждённые владельцем имена: сырое написание → каноническое. Живут в
# базе (`team_aliases`), сюда их кладёт разбор через `set_overrides()`. Держим
# отдельно от словаря слов: те правит ассистент, эти — владелец, и они
# сильнее — если имя подтверждено, гадать по буквам уже не нужно.
_OVERRIDES: dict[str, str] = {}
#: книга 226: теннисные пары, которые словарь уже знает целиком, — их порядок
#: игроков главнее порядка сайта (`tennis_pair.compose`, правило П5)
_KNOWN_PAIRS: frozenset = frozenset()
#: книга 226, П5: фамилии игроков словаря (`tennis_pair.surname_index`);
#: None — ещё не считали (считается при первой паре, а не на каждую смену словаря)
_PLAYER_SURNAMES: tuple | None = None


def set_overrides(mapping: dict[str, str] | None) -> None:
    """Задать подтверждённые имена (`app.dictionary.team_overrides`)."""
    global _OVERRIDES, _KNOWN_PAIRS, _PLAYER_SURNAMES
    _OVERRIDES = dict(mapping or {})
    _KNOWN_PAIRS = frozenset()
    _PLAYER_SURNAMES = None
    readings.cache_clear()


def _pair_book() -> tuple:
    """Книга 226: словарь фамилий игроков (П5б) и список известных пар —
    считаются один раз на словарь, при первой встреченной паре."""
    global _KNOWN_PAIRS, _PLAYER_SURNAMES
    if _PLAYER_SURNAMES is None:
        canonicals = set(_OVERRIDES.values())
        _PLAYER_SURNAMES = tennis_pair.surname_index(canonicals)
        _KNOWN_PAIRS = frozenset(c for c in canonicals if tennis_pair.split_pair(c))
    return _PLAYER_SURNAMES


def pair_player(part: str, by_surname: bool = True) -> str:
    """Книга 226, П5а–П5б: игрок словаря, которого называет кусок теннисной
    пары, или пустая строка (`tennis_pair.player_of`). `by_surname=False` —
    только твёрдое знание: кусок — написание словаря (П5а)."""
    return tennis_pair.player_of(part, _OVERRIDES.get, _pair_book(), by_surname)


def _pair_player_firm(part: str) -> str:
    return pair_player(part, by_surname=False)


def pair_of_players(name: str, firm: bool = False) -> str:
    """Книга 226, П5: сторона — теннисная пара, и ОБА её игрока словарь знает
    по одному («Κρίστιαν Χάρισον / Νιλ Σκούπσκι» → «Harrison C./Skupski N.»).
    Каноническое имя пары или пустая строка. Спрашивают после того, как
    словарь не узнал сторону целиком. `firm` — только твёрдое знание (оба
    куска — написания словаря, П5а), без узнавания по одной фамилии (П5б).
    Правила — `app/tennis_pair.py`."""
    name = (name or "").strip()
    if not tennis_pair.split_pair(name):
        return ""
    _pair_book()
    return tennis_pair.compose(name, _pair_player_firm if firm else pair_player,
                               _KNOWN_PAIRS)


@lru_cache(maxsize=1)
def aliases() -> dict[str, str]:
    """Словарь из `data/aliases.json`. В файле он разложен по кучкам («города»,
    «сокращения») — для чтения человеком; коду нужен один плоский список."""
    if not ALIASES_FILE.exists():
        return {}
    raw = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
    flat: dict[str, str] = {}
    for key, block in raw.items():
        if key.startswith("_") or not isinstance(block, dict):
            continue
        for k, v in block.items():
            if isinstance(v, str):
                flat[k.upper()] = v.upper()
    return flat


@lru_cache(maxsize=1)
def _strip_rules() -> tuple:
    """Мусор в имени (6е, A3): спонсоры (`Asteras AKTOR`), хвосты стадий
    (`csoportkör mérkőzés`, `Etapa 2`), метки `(Z)`/`(L)`. Лежат в
    `data/aliases.json`, раздел `strip` — список регулярок по уже
    ОЧИЩЕННОМУ имени: ASCII, капс, без знаков (`METRO HOLDING`, не
    `METRO HOLDİNG`)."""
    if not ALIASES_FILE.exists():
        return ()
    raw = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
    out = []
    for key, block in raw.items():
        if key.startswith("strip") and isinstance(block, list):
            out.extend(re.compile(pat) for pat in block)
    return tuple(out)


@lru_cache(maxsize=1)
def _whole_exonyms() -> dict[str, str]:
    """Экзонимы, меняющие имя только ЦЕЛИКОМ: `Magyarország` = Hungary,
    `SAD` = USA, `PSG` = Paris Saint Germain. Словом внутри имени такое
    трогать нельзя — `Novi Sad` стал бы `Novi USA`. Читаются все разделы
    `_… целиком` в `data/aliases.json` (подчёркивание прячет раздел от
    пословного словаря): сборные — 6е A3, клубы-сокращения — 6е,
    номера #90/#401/#404 владельца 04.09."""
    if not ALIASES_FILE.exists():
        return {}
    raw = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for key, block in raw.items():
        if key.startswith("_") and "целиком" in key and isinstance(block, dict):
            out.update({k.upper(): v.upper() for k, v in block.items()})
    # страны справочника `data/countries.json` (книга 104): то же правило —
    # только имя целиком. Что уже записано в `aliases.json`, сильнее
    for key, country in _country_exonyms().items():
        out.setdefault(key, country)
    return out


# ── справочник стран (книги 102, 104, 105) ───────────────────────────────────
# Жалоба владельца 12.11: названия стран «ты уже давно должен был перевести
# и внести в базу-словарь». Книга 102 научила словарь странам, но справочник
# знал 81 страну из двухсот с лишним (не было Ирана, Мальты, Перу) и читал
# только латиницу: «Шотландия», «Σκωτία», «סקוטלנד» странами не считались.
# Правила справочника:
#   Т1. Страны лежат в `data/countries.json`: английское имя (как пишет
#       flashscore) → написания на языках сайтов, ЛЮБЫМИ буквами, как на
#       сайте. Старый раздел `_сборные целиком` в `aliases.json` читается
#       тоже и при споре сильнее.
#   Т2. Ключ написания считает программа — теми же чтениями букв, что и при
#       сравнении имён (`_letter_readings` + `_tidy`): кириллица в двух
#       чтениях, греческий, иврит, латиница без значков. Руками ключи не
#       пишутся.
#   Т3. Короткий ключ (меньше `_COUNTRY_KEY_MIN` букв) берётся, только если
#       он — само английское имя («Peru», «Mali») или стоит в списке
#       «короткие» файла («JAR» — ЮАР по-чешски). Иначе «Fas» (Марокко
#       по-турецки) совпал бы с клубом FAS. У иврита порог выше
#       (`_COUNTRY_KEY_MIN_HE`): гласных на письме нет, чтения гадательные.
#   Т4. Один ключ у двух стран — ключ не берётся вовсе (сторож
#       `test_strany_vse.py` требует, чтобы таких не было).
#   Т5. Одна страна — одно имя: «Czech Republic» и «Czechia» — это `CZECHIA`
#       (имя, которое уже стоит в `aliases.json`), «Bosnia and Herzegovina» —
#       `BOSNIA HERZEGOVINA`.
#   Т6. Имя со словарём подтверждённых имён (`_OVERRIDES`) здесь НЕ
#       сверяется: справочник — чистое знание о странах, ошибочная запись
#       словаря не должна сделать «Anglia» Шотландией (стена книги 103).
#   Т7 (книга 105). Местная буква пола после страны — «Suomi N W», «Polska
#       K W» (N, D, K, F, V — так женскую команду помечают финны, венгры,
#       итальянцы, поляки, немцы, голландцы) — читается как страна, только
#       когда пол уже назван («W» дала лига или само имя). «Suomi N» без
#       «W» — не страна: буква в конце может быть частью имени.
#   Т9 (книга 155). Имя ГРЕЧЕСКИМИ буквами — страна, только если совпало с
#       её греческим написанием из справочника (`_greek_stranger`): совпадение
#       транслита с написанием другого языка («Κολούμπια» = польское
#       «Kolumbia») знанием не считается. У страны без греческого написания
#       в справочнике правило молчит.

#: короче — только само английское имя или список «короткие» (Т3)
_COUNTRY_KEY_MIN = 4
_COUNTRY_KEY_MIN_HE = 5
#: местные буквы женской команды после названия страны (Т7); те же, что у
#: написаний flashscore (`canon._LOCAL_WOMEN`), кроме букв, которые
#: `_WOMEN_RE` читает и так (Ž, Ж, Γ)
_LOCAL_WOMEN_TAIL = re.compile(r"^(?P<country>.+?)\s+[NDKFV]$")
#: венгерское «Dél-» в начале названия страны («Dél-Korea», «Dél-Szudán»)
_HU_SOUTH = re.compile(r"^\s*D[ée]l[-\s]+(?=\w)", re.I)


#: книга 141: одиночная греческая заглавная с точкой — инициал, который у
#: полного имени может быть первой буквой двухбуквенного звука
#: (книга 146) — и только когда стоит ПОСЛЕ фамилии: в конце имени, перед
#: «/» пары или перед скобкой страны («Μεντβέντεφ Ν. (Κοσ)», «Αρεβάλο Μ./Πάβιτς
#: Μ.»). Буква в начале — не инициал человека: «Ν. Κορέα» — Южная Корея, и
#: чтение «D» сводило её с «DPR Korea»
_GREEK_INITIAL = re.compile(r"(?<=[^\W\d_]\s)([\u039d\u039c])\.(?=\s*(?:$|/|\())")
_GREEK_INITIAL_AS = {"\u039d": "\u039d\u03c4", "\u039c": "\u039c\u03c0"}   # Ν → Ντ, Μ → Μπ


# ── греческие сокращения сторон света (книга 154) ────────────────────────────
# Находка 16.11: «Ν. Κορέα» (Южная Корея, так пишут греческие сетки) читалась
# буквами «N KOREA», и инициал «N» закрывался словом «North»: Южная Корея
# сходилась с «North Korea» на 100, с «South Korea» — на 0. Правила:
#   Г1. Одна греческая заглавная с точкой В НАЧАЛЕ имени, за которой идёт
#       слово греческими буквами (не другой инициал), — сокращение слова из
#       `_GREEK_COMPASS`: «Ν.» — «Νότια» (Южная) или «Νέα» (Новая), «Β.» —
#       «Βόρεια» (Северная), «Α.» — «Ανατολική» (Восточная), «Δ.» — «Δυτική»
#       (Западная); у каждого слова три рода («Νότια Κορέα», «Νότιο Σουδάν»).
#   Г2. Каждое раскрытие проверяется ТОЧНЫМ знанием: справочник стран
#       (`_country_plain`) и подтверждённые имена (`_OVERRIDES`). Буквы тут
#       не гадают.
#   Г3. Раскрытие узнано — у имени остаются ТОЛЬКО узнанные чтения («Ν.
#       Κορέα» → `SOUTH KOREA`); голого «N KOREA», которое сошлось бы с
#       «North Korea», больше нет. Страна названа однозначно — её отдаёт и
#       `country_of` (а с ней `known_team` и показ на витрине).
#   Г4. Ни одно раскрытие не узнано (клуб «Ν. Ιωνία», игрок «Ν. Τζόκοβιτς»,
#       «Ν. Καρλάινα» эталона) — имя читается как раньше, буквами.
#   Г5. Буква ПОСЛЕ фамилии — инициал человека (`_GREEK_INITIAL`, книги 141
#       и 146), это правило его не трогает.
_GREEK_COMPASS = {
    "\u039d": ("Νότια", "Νότιο", "Νότιος", "Νέα", "Νέο", "Νέος"),
    "\u0392": ("Βόρεια", "Βόρειο", "Βόρειος"),
    "\u0391": ("Ανατολική", "Ανατολικό", "Ανατολικός"),
    "\u0394": ("Δυτική", "Δυτικό", "Δυτικός"),
}
#: Г1: буква с точкой в начале имени, дальше — не меньше двух греческих букв
_GREEK_COMPASS_RE = re.compile(r"^\s*([\u039d\u0392\u0391\u0394])\.\s*(?=[\u0386-\u03ce]{2})")


def _compass_spellings(name: str) -> tuple[str, ...]:
    """Г1: раскрытия греческого сокращения в начале имени («Ν. Κορέα» →
    «Νότια Κορέα», «Νότιο Κορέα», …, «Νέος Κορέα»). Сокращения нет — пусто."""
    m = _GREEK_COMPASS_RE.match(name or "")
    if not m:
        return ()
    rest = name[m.end():]
    return tuple(f"{word} {rest}" for word in _GREEK_COMPASS[m.group(1)])


def _compass_countries(name: str) -> tuple[str, ...]:
    """Г2: страны справочника среди раскрытий сокращения, без повторов."""
    out: list[str] = []
    for spelling in _compass_spellings(name):
        country = _country_plain(spelling)
        if country and country not in out:
            out.append(country)
    return tuple(out)


def _compass_known(name: str) -> tuple[str, ...]:
    """Г2–Г3: чтения имени с греческим сокращением, которые словарь знает
    твёрдо, — страны справочника и подтверждённые имена (по-английски).
    Ничего не узнано или сокращения нет — пусто (тогда имя читают буквы)."""
    out = list(_compass_countries(name))
    for spelling in _compass_spellings(name):
        bare = " ".join(_AGE_RE.sub(" ", _WOMEN_RE.sub(" ", spelling)).split())
        confirmed = _OVERRIDES.get(spelling.strip()) or _OVERRIDES.get(bare)
        if confirmed:
            english = to_english(confirmed) or confirmed
            if english not in out:
                out.append(english)
    return tuple(out)


@lru_cache(maxsize=4096)
def _letter_readings(name: str) -> tuple[str, ...]:
    """Чтения имени по одним буквам, ещё до `_tidy`: транслит, у иврита —
    все разумные огласовки, у кириллицы — болгарское и русское чтение.
    Словарь подтверждённых имён сюда не входит (его добавляет `readings`)."""
    # пометку пола снимаем ДО транслита: кириллическая «(Ж)» и греческая «Γ»
    # иначе доезжают до сравнения буквами «Zh»/«G», которых _tidy уже не
    # узнаёт, и «Австралия (Ж)» не сходилась с «Australia W» (06.09)
    cmp_name = re.sub(r"\s{2,}", " ", _WOMEN_RE.sub(" ", name)).strip() or name
    out = [to_english(cmp_name) or cmp_name]
    # книга 141: греческий инициал. Звуки «д» и «б» по-гречески пишутся двумя
    # буквами («Ντανιίλ» — Даниил, «Μπεν» — Бен), а эталон сокращает имя до
    # ПЕРВОЙ буквы: «Μεντβέντεφ Ν.», «Σέλτον Μ.». Латиницей это «N» и «M»
    # против «Daniil» и «Ben» — инициал не сходился, и игрок считался другим
    # человеком с той же фамилией. Даём второе чтение, где такой инициал
    # прочитан как звук: «Ν.» → «D», «Μ.» → «B»
    digraphs = _GREEK_INITIAL.sub(lambda m: _GREEK_INITIAL_AS[m.group(1)] + ".", cmp_name)
    if digraphs != cmp_name:
        out.append(to_english(digraphs) or digraphs)
    if _HEBREW_RE.search(cmp_name):
        # у иврита нет огласовок: одна буква читается двояко («פ» — и P, и
        # F). Даём сравнению все разумные чтения, иначе «סנטה פה» остаётся
        # «SNTA PA» и своё «Santa Fe» в эталоне не узнаёт (владелец 09.09)
        out.extend(hebrew_name_readings(cmp_name))
    if _CYRILLIC_RE.search(cmp_name):
        out.append(to_english(_bulgarian(cmp_name)) or cmp_name)
        out.append(to_english(_russian(cmp_name)) or cmp_name)
    return tuple(out)


def _plain_key(name: str) -> str:
    """Ключ имени для словарей «целиком»: латиница без значков после `_tidy`.
    У имени, где есть буквы другой письменности, такого ключа НЕТ: `_tidy`
    чужие буквы выбрасывает, и от «Аль-Васл (UAE)» оставалось «UAE», от
    «Скотт К. (Usa)» — «USA»: клуб и теннисист читались страной (найдено
    сверкой с живым словарём 12.11, книга 104). Такое имя читают буквы
    (`_letter_readings`)."""
    голое = "".join(c for c in unicodedata.normalize("NFKD", name or "")
                    if not unicodedata.combining(c))
    if any(c.isalpha() and not c.isascii() for c in голое):
        return ""
    return _tidy(голое, exonyms=False)


def _country_keys(name: str) -> list[str]:
    """Ключи написания для справочника стран (Т2), без повторов: латиница
    без значков (`_plain_key`) и все чтения букв — после `_tidy` без
    экзонимов."""
    # венгерское «Dél-» («Южный») без значка — испанский предлог «del», и
    # `_tidy` его выбрасывает: «Dél-Szudán» совпадал с «Szudán» (Судан).
    # Приклеиваем к слову: «Délszudán»
    name = _HU_SOUTH.sub("Dél", name or "")
    out: list[str] = []
    # латинице без значков хватает одного ключа — транслит дал бы его же
    # (и стоит впятеро дороже: словарь читает так 15 тысяч написаний сборных)
    plain = _plain_key(name)
    keys = [plain] if plain else [_tidy(text, exonyms=False)
                                  for text in _letter_readings(name)]
    for key in keys:
        # «D.R. Congo» после чистки — «D R CONGO»: даём и слитное «DR CONGO»
        for form in (key, _fold_singles(key)):
            if form and form not in out:
                out.append(form)
    return out


@lru_cache(maxsize=1)
def _country_file() -> dict[str, str]:
    """`data/countries.json` → {ключ написания: английское имя страны}, оба
    как после `_tidy`. Правила Т2–Т4."""
    if not COUNTRIES_FILE.exists():
        return {}
    raw = json.loads(COUNTRIES_FILE.read_text(encoding="utf-8"))
    short_ok = {str(x).upper() for x in raw.get("короткие") or []}
    out: dict[str, str] = {}
    clash: set[str] = set()
    for english, spellings in (raw.get("страны") or {}).items():
        country = _tidy(english, exonyms=False)
        if not country:
            continue
        for spelling in (english, *spellings):
            least = (_COUNTRY_KEY_MIN_HE if _HEBREW_RE.search(spelling)
                     else _COUNTRY_KEY_MIN)
            for key in _country_keys(spelling):
                if len(key.replace(" ", "")) < least and key != country \
                        and key not in short_ok:
                    continue                                       # Т3
                if out.setdefault(key, country) != country:
                    clash.add(key)                                 # Т4
    for key in clash:
        del out[key]
    return out


@lru_cache(maxsize=1)
def _country_exonyms() -> dict[str, str]:
    """Справочник сборных: написание страны на любом языке → её английское
    имя (оба — как после `_tidy`: заглавные, без диакритики). Разделы
    `_сборные…` файла `data/aliases.json` и `data/countries.json` (правила
    Т1–Т5 выше): клубные сокращения (`PSG`, раздел `_клубы целиком`)
    странами не считаются."""
    out: dict[str, str] = {}
    if ALIASES_FILE.exists():
        raw = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
        for key, block in raw.items():
            if key.startswith("_сборные") and isinstance(block, dict):
                out.update({k.upper(): v.upper() for k, v in block.items()})
    old_names = set(out.values())
    for key, country in _country_file().items():
        # Т5: имя страны из старого раздела остаётся именем — «Czechia» из
        # файла не становится написанием «Czech Republic» (вышел бы круг)
        if key not in old_names:
            out.setdefault(key, country)                           # Т1

    def one_name(country: str) -> str:                             # Т5
        seen = set()
        while country in out and out[country] != country and country not in seen:
            seen.add(country)
            country = out[country]
        return country

    return {key: one_name(country) for key, country in out.items()}


@lru_cache(maxsize=1)
def _country_names() -> frozenset[str]:
    """Английские имена стран справочника (`SCOTLAND`, `USA`)."""
    return frozenset(_country_exonyms().values())


@lru_cache(maxsize=1)
def _fresh_country_keys() -> frozenset[str]:
    """Ключи написаний стран, которые дал `data/countries.json` и которых не
    было в старых разделах `_… целиком` файла `aliases.json` (правило Т8 в
    `readings`: у таких написаний остаётся и чтение «как написано»)."""
    old: set[str] = set()
    if ALIASES_FILE.exists():
        raw = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
        for key, block in raw.items():
            if key.startswith("_") and "целиком" in key and isinstance(block, dict):
                old.update(k.upper() for k in block)
    return frozenset(k for k, country in _country_file().items()
                     if k not in old and k != country)


_GREEK_RE = re.compile(r"[\u0370-\u03ff\u1f00-\u1fff]")


@lru_cache(maxsize=1)
def _greek_country_keys() -> dict[str, frozenset[str]]:
    """Т9: страна → ключи её написаний ГРЕЧЕСКИМИ буквами из
    `data/countries.json` (страны без греческого написания тут нет)."""
    if not COUNTRIES_FILE.exists():
        return {}
    known = _country_exonyms()
    raw = json.loads(COUNTRIES_FILE.read_text(encoding="utf-8"))
    out: dict[str, set[str]] = {}
    for spellings in (raw.get("страны") or {}).values():
        for spelling in spellings:
            if _GREEK_RE.search(spelling):
                for key in _country_keys(spelling):
                    if key in known:
                        out.setdefault(known[key], set()).add(key)
    return {country: frozenset(keys) for country, keys in out.items()}


def _greek_stranger(name: str, key: str, country: str) -> bool:
    """Т9 (книга 155): имя греческими буквами совпало с написанием страны
    только в транслите, а по-гречески страну пишут иначе — это не она.
    Греческой письменностью пишет один язык, и греческие написания стран в
    справочнике есть (взяты у эталона): «Κολούμπια» (университет Columbia)
    читается «KOLUMBIA» — так Колумбию пишут поляки и венгры, а по-гречески
    она «Κολομβία». У страны без греческого написания правило молчит."""
    own = _greek_country_keys().get(country)
    return bool(own) and key not in own and bool(_GREEK_RE.search(name or ""))


def _light(name: str) -> str:
    """Имя для ТОЧНОГО сравнения: без пометок пола и возраста, без значков и
    знаков, заглавными. В отличие от `_tidy`, слова «FC», «SC», «Club» не
    выбрасывает: «Kuwait SC» — клуб, «Kuwait» — сборная."""
    bare = _AGE_RE.sub(" ", _WOMEN_RE.sub(" ", name or ""))
    plain = "".join(c for c in unicodedata.normalize("NFKD", bare)
                    if not unicodedata.combining(c))
    if any(c.isalpha() and not c.isascii() for c in plain):
        return ""                      # не латиница — английским именем не бывает
    return " ".join(_NON_WORD_RE.sub(" ", plain.upper()).split())


@lru_cache(maxsize=1)
def _country_english() -> frozenset[str]:
    """АНГЛИЙСКИЕ имена стран (вид `_light`): имена старого раздела
    (`CZECHIA`), имена `data/countries.json` («Czech Republic») и их
    написания, отличные лишь знаками и союзом («Trinidad & Tobago» при
    «Trinidad and Tobago», «D.R. Congo» при «DR Congo»)."""
    english: set[str] = set()
    if ALIASES_FILE.exists():
        raw = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
        for key, block in raw.items():
            if key.startswith("_сборные") and isinstance(block, dict):
                english.update(_light(v) for v in block.values())
    if COUNTRIES_FILE.exists():
        raw = json.loads(COUNTRIES_FILE.read_text(encoding="utf-8"))
        for main, spellings in (raw.get("страны") or {}).items():
            same = _fold_singles(_tidy(main, exonyms=False))
            english.update(
                _light(s) for s in (main, *spellings)
                if s.isascii() and _fold_singles(_tidy(s, exonyms=False)) == same)
    english.discard("")
    return frozenset(english)


def country_in_english(name: str) -> bool:
    """Имя ЦЕЛИКОМ — английское имя страны («Scotland W», «Czech Republic»),
    а не её местное написание и не клуб с её именем. Так flashscore зовёт
    сборные. Сюда НЕ попадают: «Franca» (бразильский баскетбол; «França» —
    Франция по-португальски), «Grecia» (Коста-Рика), «Kuwait SC», «Andorra
    CF», «Mexico FC» — сборными словарь их не считает
    (`dictionary._country_teams`, книга 104)."""
    return _light(name) in _country_english()


#: слова формы клуба: с ними имя — клуб, а не страна («Kuwait SC», «Andorra
#: CF», «Stade Tunisien»). Предлоги и союзы из `_NOISE_WORDS` сюда не входят —
#: они бывают в названии страны («Trinidad and Tobago», «El Salvador»)
_CLUB_WORDS = _NOISE_WORDS - {"DE", "DEL", "DI", "DA", "LE", "LA", "EL", "LOS",
                              "VAN", "OF", "THE", "AND", "I"}


@lru_cache(maxsize=1)
def _country_display() -> dict[str, str]:
    """Имя страны справочника → как показать человеку: английское имя из
    `data/countries.json` («CZECHIA» → «Czech Republic», «SALVADOR» → «El
    Salvador»). Страны только старого раздела здесь нет — её покажет
    `suggest_canonical` обычным путём."""
    if not COUNTRIES_FILE.exists():
        return {}
    known = _country_exonyms()
    raw = json.loads(COUNTRIES_FILE.read_text(encoding="utf-8"))
    out: dict[str, str] = {}
    for main in raw.get("страны") or {}:
        key = _tidy(main, exonyms=False)
        out.setdefault(known.get(key, key), main)
    return out


def _country_plain(name: str) -> str:
    """Страна по написанию как есть, без правила местной буквы пола."""
    if not country_in_english(name):
        # слово формы клуба в имени — это клуб («Kuwait SC»); английскому
        # имени страны слова не мешают («US Virgin Islands»: «US» — и форма
        # клуба у итальянцев). Латиницу читаем как есть, прочее — буквами
        # (значки снимаем ДО разбора на слова: «Skócia» иначе рассыпалась на
        # «SK» и «CIA», и Шотландия по-венгерски читалась клубом)
        голое = "".join(c for c in unicodedata.normalize("NFKD", name)
                        if not unicodedata.combining(c))
        texts = (голое,) if голое.isascii() else _letter_readings(name)
        for text in texts:
            if _CLUB_WORDS & set(_NON_WORD_RE.sub(" ", text.upper()).split()):
                return ""
    known = _country_exonyms()
    for key in _country_keys(name):
        country = known.get(key) or (key if key in _country_names() else "")
        if country and not _greek_stranger(name, key, country):       # Т9
            return country
    return ""


def only_marks_added(old: str, new: str) -> bool:
    """Книга 165: новое имя — это старое имя плюс пометка пола или возраста
    («Thailand» → «Thailand W», «Serbia» → «Serbia U19»). Имена без пометок
    сравниваются буква в букву, без регистра; у старого имени своих пометок
    нет."""
    old = " ".join((old or "").split())
    new = " ".join((new or "").split())
    if not old or not new or old.casefold() == new.casefold():
        return False
    bare = " ".join(_WOMEN_RE.sub(" ", _AGE_RE.sub(" ", new)).split())
    return bare.casefold() == old.casefold()


@lru_cache(maxsize=16384)
def country_of(name: str) -> str:
    """Имя ЦЕЛИКОМ — страна из справочника сборных: её английское имя
    заглавными («Scotia» → `SCOTLAND`, «Liettua W» → `LITHUANIA`, «Scotland
    U21» → `SCOTLAND`, «Шотландия» → `SCOTLAND`). Не страна — пустая строка.
    Пометки пола, возраста и состава на ответ не влияют — их отдаёт
    `category`. Книга 102, правило Э1; справочник — правила Т1–Т7 выше."""
    name = name or ""
    found = _country_plain(name)
    if not found:
        # Г3 (книга 154): «Ν. Κορέα» — страна, если раскрытие сокращения
        # называет её однозначно
        compass = _compass_countries(name)
        found = compass[0] if len(compass) == 1 else ""
    if found or "W" not in category(name).split():
        return found
    # Т7: «Suomi N W» — страна с местной буквой пола, пол уже назван
    bare = " ".join(_AGE_RE.sub(" ", _WOMEN_RE.sub(" ", name)).split())
    m = _LOCAL_WOMEN_TAIL.match(bare)
    return _country_plain(m["country"]) if m else ""


def _raw_key(name: str) -> str:
    """Написание «буква в букву» для быстрого поиска: без пометок пола и
    возраста, без значков над буквами и знаков, строчными."""
    bare = _AGE_RE.sub(" ", _WOMEN_RE.sub(" ", name or ""))
    plain = "".join(c for c in unicodedata.normalize("NFKD", bare)
                    if not unicodedata.combining(c))
    return " ".join("".join(c if c.isalnum() else " " for c in plain.casefold()).split())


@lru_cache(maxsize=1)
def _country_exact() -> dict[str, str]:
    """Написания справочника как есть → страна: всё, что в
    `data/countries.json` и старом разделе `aliases.json` записано и что
    `country_of` страной признаёт (короткие и спорные сюда не попадают)."""
    out: dict[str, str] = {}
    clash: set[str] = set()

    def put(spelling: str) -> None:
        country = country_of(spelling)
        key = _raw_key(spelling)
        if country and key and out.setdefault(key, country) != country:
            clash.add(key)

    if COUNTRIES_FILE.exists():
        raw = json.loads(COUNTRIES_FILE.read_text(encoding="utf-8"))
        for main, spellings in (raw.get("страны") or {}).items():
            for spelling in (main, *spellings):
                put(spelling)
    if ALIASES_FILE.exists():
        raw = json.loads(ALIASES_FILE.read_text(encoding="utf-8"))
        for key, block in raw.items():
            if key.startswith("_сборные") and isinstance(block, dict):
                for spelling in (*block, *block.values()):
                    put(spelling)
    for key in clash:
        del out[key]
    return out


@lru_cache(maxsize=32768)
def country_exact(name: str) -> str:
    """Страна, если имя — БУКВА В БУКВУ одно из написаний справочника (без
    пометок пола и возраста, значков и регистра): «Island» → `ICELAND`,
    «ISLÂNDIA» → `ICELAND`, «Конго U20» → `CONGO`. Строгая и быстрая родня
    `country_of` (та ещё читает имя буквами — транслитом): словарь зовёт её
    на каждую из 15 тысяч записей сборных (`dictionary.foreign_country`,
    правило С12), и прятать запись он вправе только по точному знанию."""
    return _country_exact().get(_raw_key(name), "")


def reload() -> None:
    """Перечитать `data/aliases.json` и `data/countries.json`. Нужно после
    правки файла в живом процессе — админка и обход держат словарь в памяти."""
    aliases.cache_clear()
    _strip_rules.cache_clear()
    _whole_exonyms.cache_clear()
    _country_file.cache_clear()
    _country_exonyms.cache_clear()
    _country_names.cache_clear()
    _fresh_country_keys.cache_clear()
    _country_english.cache_clear()
    _country_display.cache_clear()
    _greek_country_keys.cache_clear()
    _letter_readings.cache_clear()
    country_of.cache_clear()
    _country_exact.cache_clear()
    country_exact.cache_clear()
    readings.cache_clear()


#: Не имя команды, а заглушка «соперник ещё не известен». Телесетки ставят
#: такое за дни до жеребьёвки: `Francia - TBC` у movistarplus, `Winner QF1`
#: у английских каналов. Закреплять и переводить это нельзя — 10.09 канон
#: предложил владельцу закрепить «TBC W» = «Spain W», взяв единственный
#: испанский матч эталона в том же часе
_PLACEHOLDER_RE = re.compile(
    r"^(?:tbc|tbd|tba|n/?a|\?+|-+|"
    r"por determinar|a determinar|por confirmar|da definire|"
    r"(?:winner|loser|ganador|perdedor|vencedor|vincitore|perdente|"
    r"gagnant|perdant|sieger|verlierer|pobjednik|pobjeda|"
    r"победитель|проигравший)\b.*)$", re.I)


def is_country(name: str) -> bool:
    """Имя — это сборная страны, а не клуб.

    Нужно там, где вид спорта берут по одной знакомой стороне пары: клуб
    играет в одном виде, а сборная страны — во всех сразу («Japonsko - USA»
    может быть и волейболом, и баскетболом). Смотрим словарь сборных из
    `data/aliases.json` — и его ключи (местные написания), и значения
    (английские имена).
    """
    ключ = _plain_key(name)
    экзонимы = _whole_exonyms()
    return bool(ключ) and (ключ in экзонимы
                           or ключ in {v.upper() for v in экзонимы.values()})


#: Книга 187: словарь «соперник не объявлен» на языках сайтов — раздел
#: `rival_unknown` файла маркеров (описание правил — там же, в поле «_»)
RIVAL_UNKNOWN_FILE = ROOT / "data" / "markers.json"
RIVAL_UNKNOWN_KEY = "rival_unknown"


def _fold(text: str) -> str:
    """Для сравнения фраз словаря: строчные буквы без надстрочных знаков
    («À communiquer» = «a communiquer», «Adversário» = «adversario»), пробелы
    — по одному."""
    plain = "".join(ch for ch in unicodedata.normalize("NFKD", text or "")
                    if not unicodedata.combining(ch))
    return " ".join(plain.lower().split())


def _words_of(node) -> list[str]:
    """Все строки раздела словаря (списки и вложенные кучки по языкам);
    поле «_» — описание для человека, его не берём."""
    if isinstance(node, str):
        return [node]
    if isinstance(node, list):
        return [w for x in node for w in _words_of(x)]
    if isinstance(node, dict):
        return [w for k, v in node.items() if k != "_" for w in _words_of(v)]
    return []


@lru_cache(maxsize=2)
def _rival_unknown(path: Path | None = None) -> re.Pattern | None:
    """Шаблон «соперник не объявлен» из словаря (книга 187): сторона ЦЕЛИКОМ
    — фраза раздела «фразы», перед которой может стоять одно слово раздела
    «перед» («Teams TBA», «équipes à communiquer»). Словаря или раздела нет
    — None (работает только шаблон `_PLACEHOLDER_RE`)."""
    try:
        data = json.loads((path or RIVAL_UNKNOWN_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    node = data.get(RIVAL_UNKNOWN_KEY) if isinstance(data, dict) else None
    if not isinstance(node, dict):
        return None

    def body(words) -> str:
        folded = sorted({_fold(w) for w in words if _fold(w)}, key=len, reverse=True)
        return "|".join(re.escape(w).replace(r"\ ", r"\s+") for w in folded)

    phrases, lead = body(_words_of(node.get("фразы"))), body(_words_of(node.get("перед")))
    if not phrases:
        return None
    return re.compile(rf"^(?:(?:{lead})\s+)?(?:{phrases})$" if lead
                      else rf"^(?:{phrases})$")


def is_placeholder(name: str) -> bool:
    """Строка вместо имени: соперник ещё не определён. Такую сторону не
    переводим, не закрепляем в словаре и не спрашиваем у владельца.
    Правила:
      1. шаблон `_PLACEHOLDER_RE`: «TBC», «Winner QF1», «Победитель пары…»;
      2. (книга 187) фраза словаря «соперник не объявлен» на языках сайтов
         (`_rival_unknown`): «À communiquer», «Adversário a Designar».
    Пометки пола и возраста («TBC W», «TBD U19») перед сравнением снимаются.
    Ответ по имени запоминается (`_is_placeholder`): сверка пар зовёт
    правило сотни тысяч раз за сбор на одних и тех же именах."""
    return _is_placeholder(name or "")


@lru_cache(maxsize=65536)
def _is_placeholder(name: str) -> bool:
    bare = " ".join(_AGE_RE.sub(" ", _WOMEN_RE.sub(" ", name)).split())
    if _PLACEHOLDER_RE.match(bare):                                       # 1
        return True
    words = _rival_unknown()
    return bool(words and words.match(_fold(bare)))                       # 2


@lru_cache(maxsize=65536)
def _split_reserve(name: str) -> tuple[str, str]:
    """Имя без метки состава и сама метка: «B» — второй состав (правила
    В1–В9 книги 195, список у `_RESERVE_RE`; любители «(Am.)», «(Ερασ.)» —
    Л1 книги 204), «C» — третий (Т1–Т5 книги 198, там же), пусто — метки нет. Имя возвращается уже без пометок пола и
    возраста (В1): звать там, где они дальше всё равно снимаются."""
    text = " ".join(_AGE_RE.sub(" ", _WOMEN_RE.sub(" ", name or "")).split())  # В1
    text = _NUMERAL_IS_NAME.sub(                                             # В9
        lambda m: re.sub(r"\s+", _SHIELD, m.group(0)), text)
    bare, mark = text, ""
    for rule, gap, letter in _SQUAD_STEPS:                       # В2–В6, В8, Т1, Л1
        cut = rule.sub(gap, bare)
        if cut != bare:
            bare, mark = cut, mark or letter
    cut = _RESERVE_HEAD_RE.sub("", bare)                                     # В7
    if cut != bare:
        bare, mark = cut, mark or "B"
    return bare.replace(_SHIELD, " ").strip(), mark


def without_squad(name: str) -> str:
    """Имя без метки состава, пола и возраста: «Sevilla FC C» → «Sevilla
    FC» (для `dict_clean.py`, раздел «третий»)."""
    return _split_reserve(name or "")[0]


def category(name: str) -> str:
    """Пол, возраст и состав: `W`, `U19`, `B` (второй), `C` (третий).
    Правило проекта — терять их нельзя, а склеивать через них тем более."""
    return _category(name, bool(_WOMEN_RE.search(name)),
                     _split_reserve(name)[1])


def pair_category(*texts: str) -> str:
    """То же для нескольких имён разом (хозяева, гости, турнир). Буква пола
    ищется в конце КАЖДОГО имени (книга 086), поэтому склеивать имена в одну
    строку для `category` нельзя: в «Arsenal W Chelsea W» буква хозяев уже
    не последняя. Второй состав — так же, по каждому имени отдельно (книга
    195): в «Real Sociedad B Leganés» метка хозяев уже не в конце строки.
    Возраст — как у склеенной строки. Метки состава — все, что нашлись, по
    алфавиту (Т4 книги 198): «Getafe B — Betis C» → «B C»."""
    texts = [t or "" for t in texts]
    squads = {_split_reserve(t)[1] for t in texts} - {""}
    return _category(" ".join(texts), any(_WOMEN_RE.search(t) for t in texts),
                     " ".join(sorted(squads)))


#: голая буква в конце имени: её сайт мог поставить вместо целого слова
_RESERVE_LETTER_RE = re.compile(r"(?<=\w)\s+([BΒC])\s*$", re.I)


def reserve_initial(site: str, full: str) -> bool:
    """Правило Д2 книги 195 (`canon._reserve_same`): буква в конце имени у
    сайта — не второй состав, а первая буква следующего слова полного имени.
    «Werder B» у tvarenasport.ba — это «Werder Bremen» (как русское
    «Айнтрахт Б» — Брауншвейг). `full` — имя эталона БЕЗ метки состава.
    Сравнение — без регистра и надстрочных знаков; пол и возраст снимаются.
    Метки «II», «2» и буква в скобках сокращением не бывают — им «нет».
    Буква «C» — так же (Т5 книги 198): «Derby C» — Derby County, «Manchester
    C W» — Manchester City W; теннисное «Gauff C» — инициал эталонного
    «Gauff C.» (точка после буквы в счёт «слова» идёт)."""
    text = " ".join(_AGE_RE.sub(" ", _WOMEN_RE.sub(" ", site or "")).split())
    m = _RESERVE_LETTER_RE.search(text)
    if not m:
        return False
    base, letter = _fold(text[:m.start()]), _fold(m.group(1))
    whole = _fold(_AGE_RE.sub(" ", _WOMEN_RE.sub(" ", full or "")))
    # после основы — слово на эту букву, и длиннее одной буквы
    return (whole.startswith(base + " " + letter)
            and len(whole) > len(base) + 2
            and whole[len(base) + 2] != " ")


def _category(name: str, women: bool, squad: str) -> str:
    """`squad` — метка состава: «B», «C», у пары — «B C», или пусто."""
    parts = []
    m = _AGE_RE.search(name)
    if m:
        parts.append(f"U{m.group(1) or m.group(2)}")
    if women:
        parts.append("W")
    if squad:
        parts.append(squad)
    return " ".join(parts)


def _bulgarian(name: str) -> str:
    return _by_table(name, _BULGARIAN)


def _russian(name: str) -> str:
    return _by_table(name, _RUSSIAN)


def _by_table(name: str, table: dict) -> str:
    return "".join(
        table.get(c, table.get(c.lower(), c).upper() if c.isupper() else c)
        for c in name)


def _tidy(text: str, exonyms: bool = True) -> str:
    text = _NUM_PREFIX_RE.sub("", text)
    # метка второго состава — на любом языке (книга 195); имя при этом уже
    # без пометок пола и возраста, их же снимают две строки ниже
    text = _split_reserve(text.strip())[0]
    text = _WOMEN_RE.sub(" ", text)
    text = _AGE_RE.sub(" ", text)
    text = _NON_WORD_RE.sub(" ", text.upper())
    for rule in _strip_rules():                     # спонсоры и хвосты (A3)
        text = rule.sub(" ", text)
    text = _FOUNDED_RE.sub(" ", text)
    table = aliases()
    words = [table.get(w, w) for w in text.split() if w and w not in _NOISE_WORDS]
    # алиас мог развернуться в слово-форму — второй проход по тому же списку
    clean = " ".join(w for w in words if w not in _NOISE_WORDS).strip()
    # экзоним сборной меняет имя только целиком (`SAD` → `USA`)
    return _whole_exonyms().get(clean, clean) if exonyms else clean


@lru_cache(maxsize=4096)
def readings(name: str) -> tuple[str, ...]:
    """Все разумные чтения названия: у кириллицы три, у латиницы одно.
    Пустой кортеж не возвращаем — иначе сравнивать будет нечего.

    У подтверждённого имени канон идёт ПЕРВЫМ, но сырые чтения остаются:
    с 6е словарь массово учит написания локалей («Селта Виго» → Celta Vigo),
    и если оставить один канон, родня выученного имени теряет мостик —
    «Селта» давала бы 80 против «CELTA VIGO» вместо 100 против «SELTA VIGO»
    (поймано на сервере 03.09)."""
    variants = []
    confirmed = _OVERRIDES.get(name.strip())
    if not confirmed:
        # подтверждена может быть основа без категории: «צ'לסי W» ищем и как
        # «צ'לסי» — категорию сравнение всё равно берёт из исходного имени,
        # а иврит без этого не читается вовсе (6е, сервер 03.09)
        bare = " ".join(_AGE_RE.sub(" ", _WOMEN_RE.sub(" ", name)).split())
        if bare != name.strip():
            confirmed = _OVERRIDES.get(bare)
    if not confirmed:
        confirmed = pair_of_players(name)            # книга 226, П5
    if confirmed:
        variants.append(to_english(confirmed) or confirmed)
    # чтения по буквам — общие со справочником стран (`_letter_readings`)
    cmp_name = re.sub(r"\s{2,}", " ", _WOMEN_RE.sub(" ", name)).strip() or name
    # Г3 (книга 154): греческое сокращение стороны света, раскрытие которого
    # словарь знает («Ν. Κορέα» — South Korea), читается ТОЛЬКО так: голое
    # «N KOREA» инициалом сошлось бы с «North Korea»
    compass = _compass_known(name)
    if compass:
        variants.extend(compass)
    else:
        variants.extend(_letter_readings(name))
        if not _CYRILLIC_RE.search(cmp_name) and not _HEBREW_RE.search(cmp_name):
            variants.extend(polish_readings(cmp_name))
    out: list[str] = []
    raws: list[str] = []
    whole, fresh = _whole_exonyms(), _fresh_country_keys()
    countries = _country_names()
    for v in variants:
        raw = _tidy(v, exonyms=False)
        t = whole.get(raw, raw)                     # то же, что `_tidy(v)`
        if t != raw and t in countries and _greek_stranger(name, raw, t):
            t = raw                                 # Т9: «Κολούμπια» — не Колумбия
        if t and t not in out:
            out.append(t)
        # Т8 (книга 104): написание страны из нового справочника сводится к
        # английскому имени, но чтение «как написано» остаётся (в конце):
        # иначе соседнее НЕзнакомое написание теряет похожесть. Албанское
        # «Ceki» было похоже на итальянское «Repubblica Ceca» (пара 72), а
        # когда всё свелось к «CZECHIA», стало 54 — и строки ipko.tv «Ceki -
        # Spanje» эталон перестал подтверждать (проверка GitHub 13.11)
        if raw != t and raw in fresh and raw not in raws:
            raws.append(raw)
    out.extend(r for r in raws if r not in out)
    # точечная аббревиатура после чистки рассыпается на буквы («N.E.C» →
    # «N E C») и слитного написания эталона («NEC Nijmegen») не узнаёт —
    # добавляем чтение со склейкой таких букв (#2251, владелец 12.09)
    for t in list(out):
        folded = _fold_singles(t)
        if folded != t and folded not in out:
            out.append(folded)
    return tuple(out) or (_tidy(name) or name.upper(),)


def _fold_singles(text: str) -> str:
    """«N E C NIJMEGEN» → «NEC NIJMEGEN»: подряд идущие однобуквенные
    куски склеиваются в одно слово."""
    tokens = text.split()
    out: list[str] = []
    i = 0
    while i < len(tokens):
        j = i
        while j < len(tokens) and len(tokens[j]) == 1 and tokens[j].isalpha():
            j += 1
        if j - i >= 2:
            out.append("".join(tokens[i:j]))
            i = j
        else:
            out.append(tokens[i])
            i += 1
    return " ".join(out)


_CLUB_FORMS = {
    "FC", "SC", "AFC", "CF", "AC", "SS", "SSC", "US", "AS", "SL", "GD", "CD",
    "BC", "CA", "SV", "CFC", "VFL", "VFB", "SK", "FK", "OGC", "MFK", "TSG",
    "BSC", "CLUB", "CALCIO",
    # турецкие хвосты юрлица и слова «клуб»: `Antalyaspor A.Ş`,
    # `Muğlaspor Kulübü` — для сравнения и витрины они лишние (01.09)
    "A.Ş", "A.S.", "A.Ş.", "AŞ", "KULÜBÜ", "KULUBU", "SPOR KULÜBÜ",
}
# Пишутся заглавными и в обычном тексте — `Paok` вместо `PAOK` выглядит
# ошибкой. Список короткий и пополняется по мере появления клубов.
_ABBREVIATIONS = {
    "USA", "UAE",
    "AEK", "PAOK", "PSV", "GKS", "ADO", "AFS", "TSV", "CSKA", "PSG", "LASK",
    "MOL", "OFI", "APOEL", "AZ", "NEC", "RKC", "PEC", "SVB", "TSC",
}
_VOWELS = set("AEIOUY")
# Предлоги внутри имени пишутся со строчной: `Estrela da Amadora`
_LOWER_IN_NAME = {"DA", "DE", "DEL", "DI", "DOS", "DAS", "LA", "LE", "VAN", "VON"}


#: Римские цифры в именах вторых команд: `Korona II Kielce`, `Dinamo II`.
#: Без этого `capitalize()` делал из них `Ii` (01.09).
_ROMAN = {"II", "III", "IV", "VI", "VII", "VIII", "IX", "XI"}

#: Комбинируемая точка над буквой. Турецкая заглавная `İ` при `capitalize()`
#: разваливается на `i` + точку, и в витрине выходит `Emi̇nevi̇m` (01.09).
_COMBINING_DOT = "̇"


def suggest_canonical(name: str) -> str:
    """Как показать имя человеку — заготовка для очереди модерации.

    От `readings()` отличается тем, что бережёт важное человеку и неважное
    для сравнения: год в имени клуба (`Schalke 04`, `Hannover 96` — часть
    названия, а не мусор), предлоги (`Estrela da Amadora`) и диакритику
    (`Górnik Zabrze`). Кириллицу читаем по-болгарски: наши кириллические
    источники болгарские, украинская таблица дала бы `Botev Plovdyv`.
    """
    raw = _NUM_PREFIX_RE.sub("", (name or "").strip()).strip()
    if not raw:
        return ""
    # Имя, которое словарь знает ЦЕЛИКОМ: `Francia` → `France`, `España` →
    # `Spain`. Раньше экзоним работал только при сравнении с эталоном, а на
    # витрине владелец видел испанское написание — жалоба 10.09 по игре
    # #1961 «Francia W vs TBC W». Пол и возраст сохраняем: они не переводятся
    # диакритику снимаем: в словаре ключи ASCII (`ESPANA`, `MAGYARORSZAG`),
    # а `_tidy` режет чужие буквы в пробел — «España» давала «ESPA A»
    # страна на любом языке и любыми буквами — её английское имя, как у
    # flashscore («Шотландия (Ж)» → «Scotland W», «Suomi N W» → «Finland W»);
    # слова владельца 12.11: названия стран переводить всегда (книга 104)
    страна = _country_display().get(country_of(raw))
    if страна:
        cat = category(raw)
        return f"{страна} {cat}".strip() if cat else страна
    # имя не латиницей ключа не имеет (`_plain_key`): «Аль-Васл (UAE)» не
    # должно выйти на витрину «United Arab Emirates»
    ключ = _plain_key(raw)
    англ = _whole_exonyms().get(ключ)
    if англ and англ != ключ:
        cat = category(raw)
        показ = suggest_canonical(англ)
        return f"{показ} {cat}".strip() if cat else показ
    table = aliases()
    out: list[str] = []

    # Идём по словам ИСХОДНОГО имени: только так видно, как слово было
    # написано. После транслитерации регистр не восстановить — `Черно`
    # превращается в `CHerno`, и по нему уже не понять, был ли это капс.
    for source_word in raw.split():
        cyrillic = _CYRILLIC_RE.search(source_word)
        if cyrillic:
            word = to_english(_bulgarian(source_word))
        elif any(ord(c) > 0x2FF for c in source_word):
            # иврит, греческий, арабский… — до 15.09 такие слова доходили
            # до страниц как есть (а греческий ещё и капсом), хотя
            # `translit.to_english` умеет их все; латиницу с диакритикой
            # (Górnik, Beşiktaş) порог 0x2FF не задевает
            word = to_english(source_word)
        else:
            word = source_word
        upper = word.upper()
        if upper in _CLUB_FORMS:
            continue
        known = table.get(upper)
        if known:                       # `LIIDS` → `LEEDS`, `MADRYT` → `MADRID`
            word = upper = known

        # гласные ищем без диакритики, иначе `ŁÓDŹ` сойдёт за аббревиатуру
        plain = "".join(c for c in unicodedata.normalize("NFKD", upper)
                        if not unicodedata.combining(c))
        if upper in _ROMAN:
            out.append(upper)                       # Korona II, Dinamo II
        elif upper in _ABBREVIATIONS or not (_VOWELS & set(plain)):
            out.append(upper)                       # PAOK, PSV, GKS
        elif out and upper in _LOWER_IN_NAME:
            out.append(word.lower())                # Estrela da Amadora
        elif source_word.isupper() or cyrillic or known \
                or (word != source_word and word.islower()):
            # BRAGA → Braga, Черно → Cherno; транслит без словаря отдаёт
            # строчные («ολυμπιακος» → «olympiakos») — поднимаем первую
            out.append(word.capitalize())
        else:
            out.append(word)                        # Górnik, Widzew — как есть
    return " ".join(out).replace(_COMBINING_DOT, "").strip() or raw


#: Огрубление написания — только для сравнения, наружу оно не выходит.
#: Одна и та же команда в разных языках пишется то через "c", то через "k"
#: (Vallecano — Валекано), с удвоенной согласной и без (Vallecano — Valekano).
#: Без огрубления такая пара набирает 82 при пороге 85 и не склеивается.
#: "CH" не трогаем: Челси и Chelsea должны остаться разными от "K"-слов.
_ROUGH_DOUBLE = re.compile(r"([BCDFGKLMNPRSTVZ])\1")


def _rough(word: str) -> str:
    word = word.replace("CH", "\1")
    word = word.replace("C", "K").replace("Q", "K").replace("W", "V")
    word = word.replace("\1", "CH")
    return _ROUGH_DOUBLE.sub(r"\1", word)



#: Экзонимы городов: один и тот же клуб на разных языках называют разными
#: словами, которые НЕ похожи побуквенно, — `Bayern Munich` у англичан,
#: `Bayern Mnichov` у чехов (поймано владельцем 02.09: игра #279/#280 легла
#: двумя строками). Перед пословным сравнением такие слова приводим к
#: одному написанию. Ключи и значения — в верхнем регистре, как слова
#: приходят в `_words_score` после `readings()`.
#: польское письмо русских/украинских/сербских фамилий (teleman.pl):
#: «Daniił Miedwiediew» = Medvedev, «Andriej Rublow» = Rublev — сверка с
#: эталоном давала 28 из 85 (#4063, 29.09). Чтение добавляется ВАРИАНТОМ,
#: основное не трогаем; окончание -ow читаем и как -ov, и как -ev (ё → o)
_POLISH_RE = re.compile(r"(?i)[łżśćźó]|sz|cz|rz|ie|ow\b")
_POLISH_MAP = [("ł", "l"), ("ż", "zh"), ("ś", "s"), ("ć", "ch"), ("ź", "z"),
               ("ó", "o"), ("sz", "sh"), ("cz", "ch"), ("rz", "zh"),
               ("ie", "e"), ("w", "v")]


def polish_readings(name: str) -> list[str]:
    """Варианты чтения польской записи кириллической фамилии."""
    if not _POLISH_RE.search(name):
        return []
    base = name
    for a, b in _POLISH_MAP:
        base = re.sub(a, b, base, flags=re.I)
    out = [base]
    # -ov ↔ -ev: Рублёв у поляков Rublow, у flashscore Rublev
    alt = re.sub(r"(?i)ov\b", "ev", base)
    if alt != base:
        out.append(alt)
    return out


_EXONYMS = {
    # сокращения, которыми пишет сам эталон flashscore: «Ind. del Valle»,
    # «H. Beer Sheva», «Atl. Tucuman». Сетки каналов дают то же имя целиком
    # («INDEPENDIENTE DEL VALLE»), и без разворачивания одна игра ложилась
    # на витрину двумя-тремя строками (владелец 09.09, Инд. дель Валье —
    # Фламенго тремя записями). Точку `_tidy` уже снял, сюда слово приходит
    # голым и в верхнем регистре.
    "IND": "INDEPENDIENTE", "ATL": "ATLETICO", "DEP": "DEPORTIVO",
    "HAP": "HAPOEL", "MACC": "MACCABI", "UNIV": "UNIVERSIDAD",
    "ATH": "ATHLETIC", "SPT": "SPORTING", "NAC": "NACIONAL",
    "MNICHOV": "MUNICH", "MUNCHEN": "MUNICH", "MONACHIUM": "MUNICH",
    # "MONACO" НЕ маппим: приставки вроде AS выпадают при сравнении, и
    # `AS Monaco` приклеивался к `Bayern Monaco` со счётом 100 (проверка
    # на заведомо разных, 02.09)
    "TORINO": "TURIN", "TURIN": "TURIN",
    "MILANO": "MILAN", "MILAN": "MILAN",
    "KOLN": "COLOGNE", "KOELN": "COLOGNE", "COLONIA": "COLOGNE",
    "NAPOLI": "NAPLES",
    "ROMA": "ROME",
    "SEVILLA": "SEVILLE",
    "LISBOA": "LISBON", "LISBONA": "LISBON",
    "WARSZAWA": "WARSAW", "VARSOVIA": "WARSAW",
    "PRAHA": "PRAGUE", "PRAG": "PRAGUE",
    "WIEN": "VIENNA", "VIDEN": "VIENNA",
    "BUCURESTI": "BUCHAREST", "BUKAREST": "BUCHAREST",
    "MOSKVA": "MOSCOW", "MOSKAU": "MOSCOW",
    "KYIV": "KIEV", "KIJEV": "KIEV", "KIOW": "KIEV",
    "ATHINA": "ATHENS", "ATENY": "ATHENS", "ATENE": "ATHENS",
    "SOLUN": "SALONIKI", "THESSALONIKI": "SALONIKI",
    "BELEHRAD": "BELGRADE", "BEOGRAD": "BELGRADE",
    "ZAGREB": "ZAGREB",
    "GENEVE": "GENEVA", "GENF": "GENEVA",
    # огрехи транслитерации, вскрытые ночным аудитом базы 02.09 (пары
    # #259/260, #272/276, #281–283, #285 не клеились):
    "VENEZIA": "VENICE", "VENECIA": "VENICE", "VENETSIIA": "VENICE",
    "VENETSIYA": "VENICE",
    "MIUNKHEN": "MUNICH", "MYUNKHEN": "MUNICH",
    "ZALTSBURG": "SALZBURG",
    "REINDZHERS": "RANGERS", "REINDZHER": "RANGERS",
    "BARNLI": "BURNLEY",
    "MPAGERN": "BAYERN", "BAGERN": "BAYERN", "BAIERN": "BAYERN",
    "OSNAMBRIK": "OSNABRUCK",
    # «Northern Macedonia» (иврит «צפון» = Northern) против «North Macedonia»
    # эталона: 77 по буквам; обе стороны сводим к NORTH (01.10)
    "NORTHERN": "NORTH",
}


def _exo(word: str) -> str:
    return _EXONYMS.get(word, word)

def _initial_pair(x: str, y: str) -> bool:
    """Инициал равен слову на ту же букву: flashscore сокращает «Maccabi
    Herzliya» до «M. Herzliya», у тенниса пишет «Djokovic N.» (точку к
    этому месту уже съела нормализация чтений).

    Книга 155: инициалы «C» и «K» — одна буква. Имя, записанное другой
    письменностью, транслит читает по звуку: «Κρίστιαν» — «KRISTIAN»,
    «Карлос» — «KARLOS», а эталон сокращает английское «Christian», «Carlos»
    до «C.». Слово сравнивается огрублённым (`_rough`: C, Q → K, а «CH» —
    отдельный звук): «K.» не закрывает «CHARISON», иначе один инициал закрыл
    бы и имя, и фамилию. Прочие буквы — только точно: «Q.» не равно «CONNAH»
    («Connahs Q.» — это «Connah's Quay», замер по эталону 16.11)."""
    if len(y) == 1 and y.isalpha() and len(x) > 1:
        x, y = y, x
    if len(x) == 1 and x.isalpha() and len(y) > 1:
        return y.startswith(x) or (x in "CK" and _rough(y).startswith("K"))
    return False


def _own_initial_each(xs: list[str], ys: list[str]) -> bool:
    """Книга 155: один инициал закрывает ОДНО слово.

    Слово имени `xs`, у которого во втором имени нет своего целого слова
    (сходство ниже `SIMILAR_ENOUGH`, в том числе огрублённое), держится только
    на инициале — и каждому такому слову нужен СВОЙ инициал из `ys`. Иначе
    одна буква закрывала и имя, и фамилию чужого игрока: «Carlos Cabal/Andrey
    Rublev» сходилась с «Cerundolo C./Rublev A.» на 100 (буква «C» — и
    «Carlos», и «Cabal»), а с инициалом «C = K» так сошлась бы и пара «Karen
    Khachanov/Andrey Rublev». Слово со своим целым словом инициала не тратит:
    в «Kevin Krawietz» против «Krawietz K.» буква «K» достаётся «Kevin»."""
    initials = [y for y in ys if len(y) == 1 and y.isalpha()]
    if not initials:
        return True
    whole = [y for y in ys if not (len(y) == 1 and y.isalpha())]
    needy = [x for x in xs if not (len(x) == 1 and x.isalpha())
             and any(_initial_pair(x, i) for i in initials)
             and max((max(fuzz.ratio(x, y), fuzz.ratio(_rough(x), _rough(y)))
                      for y in whole), default=0) < SIMILAR_ENOUGH]

    def placed(n: int, free: tuple[int, ...]) -> bool:
        """Перебор: слову `needy[n]` — любой ещё свободный подходящий инициал."""
        if n == len(needy):
            return True
        return any(_initial_pair(needy[n], initials[i])
                   and placed(n + 1, tuple(j for j in free if j != i)) for i in free)

    return len(needy) <= len(initials) and placed(0, tuple(range(len(initials))))


def _pairwise(xs: list[str], ys: list[str], initials: bool) -> int:
    return int(min(max((100 if initials and _initial_pair(x, y)
                        else fuzz.ratio(x, y)) for y in ys) for x in xs))


def _words_score(a: str, b: str) -> int:
    """Похожесть двух названий пословно: каждому слову более КОРОТКОГО имени
    ищем лучшую пару во втором и берём худшее совпадение.

    Короткое имя целиком покрыто длинным — оценка высокая (`Brighton` против
    `Brighton Hove Albion`). Есть слово без пары — оценка падает (`United`
    против `Manchester City`).

    Инициал считается совпавшим со словом на ту же букву («M. Herzliya» =
    «Maccabi Herzliya», «Djokovic N.» = «Novak Djokovic»), но только когда
    ОСТАЛЬНЫЕ слова пары и без него сошлись почти точно — иначе
    «F.C. Kopenhagen» примазался бы к «Fenerbahce» одной буквой F
    (#2239, 12.09). И один инициал закрывает одно слово (`_own_initial_each`,
    книга 155)."""
    xs = [_exo(w) for w in a.split()]
    ys = [_exo(w) for w in b.split()]
    if not xs or not ys:
        return 0
    if len(xs) > len(ys):
        xs, ys = ys, xs
    direct = _pairwise(xs, ys, False)
    # инициальная ветка — только когда однобуквенный токен вообще есть:
    # иначе на каждой паре имён сравнение гонялось бы трижды, и полный
    # разбор обхода удлинялся вдвое (замер 12.09)
    if not any(len(w) == 1 and w.isalpha() for w in xs) \
            and not any(len(w) == 1 and w.isalpha() for w in ys):
        boosted = direct
    else:
        boosted = _pairwise(xs, ys, True)
    if boosted > direct:
        # из «остатка» убираем ОБЕ половинки каждой инициальной пары:
        # и букву, и закрытое ею слово — иначе слово оставалось без пары
        # и честная «M. Herzliya» не проходила собственную проверку
        used_x = {i for i, x in enumerate(xs)
                  for y in ys if _initial_pair(x, y)}
        used_y = {j for j, y in enumerate(ys)
                  for x in xs if _initial_pair(x, y)}
        rest_x = [x for i, x in enumerate(xs) if i not in used_x]
        rest_y = [y for j, y in enumerate(ys) if j not in used_y]
        if rest_x and rest_y \
                and _pairwise(rest_x, rest_y, False) >= SIMILAR_ENOUGH \
                and _own_initial_each(xs, ys):      # книга 155: инициал — на одно слово
            direct = boosted
    rough = int(min(max(fuzz.ratio(_rough(x), _rough(y)) for y in ys)
                    for x in xs))
    return max(direct, rough)


def _skeleton(text: str) -> str:
    """Слово без гласных: «SANTA FE» → «SNT F». Нужен ивриту — там гласные
    на письме не ставят вовсе, и чтение «SNTA FA» иначе проигрывает чужому
    «Santos» (владелец 09.09, игра #1302)."""
    return " ".join(w for w in (_VOWELS_RE.sub("", part)
                                for part in text.split()) if w)


def similarity(one: str, two: str) -> int:
    """Похожесть названий, 0–100. Берём лучшее совпадение среди чтений."""
    best = max(_words_score(x, y) for x in readings(one) for y in readings(two))
    if best >= SIMILAR_ENOUGH:
        return best
    # у иврита сверяем ещё и костяк согласных: гласные там не пишутся, и
    # побуквенное сравнение честную пару недооценивает
    if _HEBREW_RE.search(one) or _HEBREW_RE.search(two):
        bones = max(_words_score(_skeleton(x), _skeleton(y))
                    for x in readings(one) for y in readings(two))
        return max(best, bones)
    return best


def known_team(name: str) -> str:
    """Команда, которую словарь знает ТВЁРДО (книга 120, «стена словаря»):
    страна из справочника сборных (`country_of`) или подтверждённое имя
    (`set_overrides`), по-английски. Словарь имени не знает — пустая строка.
    Похожесть букв тут не участвует: только точное знание."""
    name = (name or "").strip()
    country = country_of(name)
    if country:
        return country
    confirmed = _OVERRIDES.get(name)
    if not confirmed:
        bare = " ".join(_AGE_RE.sub(" ", _WOMEN_RE.sub(" ", name)).split())
        confirmed = _OVERRIDES.get(bare) if bare != name else None
    if not confirmed:
        confirmed = pair_of_players(name, firm=True)   # книга 226, П5а
    if confirmed:
        return to_english(confirmed) or confirmed
    # Г3 (книга 154): греческое сокращение, раскрытие которого подтверждено
    # («Ν. Ιωνία» при подтверждённой «Νέα Ιωνία»), — если оно одно
    compass = _compass_known(name)
    return compass[0] if len(compass) == 1 else ""


def same_team(one: str, two: str, threshold: int = SIMILAR_ENOUGH) -> bool:
    """Одна ли это команда. Разная категория — сразу нет, как бы похоже ни
    было написано."""
    if category(one) != category(two):
        return False
    return similarity(one, two) >= threshold
