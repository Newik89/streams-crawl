# -*- coding: utf-8 -*-
"""Канон имён по эталону flashscore (задание владельца 02.09).

Порядок, который назвал владелец:
  1. сырое имя сначала читается своим словарём (транслит + библиотека);
  2. новое имя ищется в эталоне flashscore (он в ежедневном обходе);
  3. найденное английское написание закрепляется в библиотеке НАВСЕГДА —
     в следующий раз flashscore для этого имени уже не нужен;
  4. сомнительное совпадение не пишется молча, а ложится в очередь
     «Названия» админки на подтверждение владельцем.

Эталон приезжает в `games.json` (ключ «эталон», кладёт `parse_live.py`):
весь мировой футбол дня с flashscore.mobi — имена, лига, fs_id, время Киева.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timedelta

from rapidfuzz import fuzz

from . import dictionary, etalon_live, etalon_status, names, site_lang, tennis_pair

#: с этого сходства пишем в библиотеку молча (порог склейки проекта)
SURE = names.SIMILAR_ENOUGH


def _learnable(mine: str, canon: str) -> bool:
    """Можно ли закрепить алиас mine → canon НАВСЕГДА. Пол/возраст/состав
    обязаны совпадать («Германия» с женского ЧМ становилась алиасом
    «Germany W», и мужская сборная шла по витрине с W), и пометка «3x3»
    тоже: «Nemačka» → «Germany 3x3» приклеивал турнир 3x3 к обычной
    сборной (оба случая — 06.09). Пол игре даёт лига через with_category,
    так что честное имя приходит сюда уже со своей категорией."""
    if names.is_placeholder(mine) or names.is_placeholder(canon):
        return False          # «TBC», «Winner QF1» — не имя команды (10.09)
    # в написании целая пара через тире — студия с двумя матчами: «Villarreal
    # - Paris-SG et FK Bodø/Glimt» легло алиасом Villarreal (02.11, книга 094);
    # `_one_team` ниже ловит только «x»/«vs»
    if names.looks_like_pair(mine) and not names.looks_like_pair(canon):
        return False
    # в написании — весь матч или «Лига: клуб», а не клуб: «Eurocup: Tortona
    # - Le Mans» лежало алиасом Le Mans, «Premier League: Hull City» — Hull
    # (08.10: 125 + 636 таких записей в словаре, сторож test_sport_words
    # покраснел). Чистка `dict_clean.py --only матчи` их снимает, но учить
    # заново нельзя: `_one_team` раньше звала только чистка, не учёба
    if not _one_team(mine, canon) or (":" in mine and ":" not in canon):
        return False
    # написание — название ДРУГОЙ страны: «Scotia» (Шотландия) алиасом
    # Хорватии не станет, даже когда правило программы свело игру с матчем
    # эталона, а сайт ошибся в сопернике (книга 103, #9937)
    if _other_country(mine, canon):
        return False
    return (names.category(mine) == names.category(canon)
            and ("3x3" in mine.lower()) == ("3x3" in canon.lower()))


def _other_country(mine: str, canon: str) -> bool:
    """Написание — страна, имя эталона — тоже страна, и это РАЗНЫЕ страны
    (`names.country_of`, справочник стран)."""
    mine_country, canon_country = names.country_of(mine), names.country_of(canon)
    return bool(mine_country and canon_country and mine_country != canon_country)
#: единственный кандидат в окне времени — достаточно и такого сходства,
#: чтобы спросить владельца (греческое `Φόλκερκ` против `Falkirk` даёт ~62)
LONE = 60
#: тот же одиночный кандидат для иврита: гласных на письме нет, транслит
#: честным парам даёт 33–80, до LONE многие не дотягиваются (6е, 03.09)
LONE_HE = 45
#: мост «та же лига + то же время»: с какими очками и отрывом лидер по
#: буквам закрепляется сам, без очереди на подтверждение (владелец 09.09 —
#: «иврит так и не переводится нормально»). Ниже — по-прежнему в очередь.
BRIDGE_SURE = 70
BRIDGE_GAP = 20
#: тот же мост, когда одна команда пары узнана уверенно, а вторая не читается
#: вовсе: `פורטונה סיטארד` = Sittard даёт 92, а `איאקס` = Ajax только 44, и
#: пара по худшей стороне не проходит нигде. Владелец 10.09: «нужно, чтобы
#: через алгоритм проходило всё, даже новый язык». Тогда решает не худшая
#: сторона, а лучшая — плюс отрыв от второго кандидата ТОЙ ЖЕ лиги
BRIDGE_BEST = 75
BRIDGE_FLOOR = 40
#: «твёрдо» для правила `_firm_side_bridge`: сторона узнана не похоже, а
#: наверняка — само имя эталона или словарный алиас (100), с запасом на
#: регистр и точки (95). `BRIDGE_BEST` (75) тут мало: на 75–90 буквы ещё
#: путают соседей, а правило закрепляет ВТОРУЮ сторону, не читая её вовсе
#: (слово владельца 20.10)
FIRM_SIDE = 95
#: окно поиска: сетки ставят блок раньше матча, а mobi живёт в UTC+2
WINDOW = timedelta(hours=3)


#: пометки эфира и стадии, а не названия лиг: выученный с такого ярлыка
#: алиас цепляет лигу первого попавшегося матча ко всем чужим играм
#: (кейс #89 от 04.09 — «Прямая трансляция» приклеила Genoa - Como
#: к «BRAZIL: Serie A Betano»)
_NOT_LEAGUE_RE = re.compile(
    r"(?<!\w)(?:прямая\s+трансляция(\s+из\s+\S+)?|live|"
    r"\d+\s*тур|тур\s*\d+|1/\d+\s+финала|финал|полуфинал|"
    r"перенес\w+\s+матч(\s+\d+\s+тура)?|женщины|мужчины|"
    # «женский футбол» на любом языке — это ВИД соревнования, а не
    # лига: раньше ивритское «כדורגל נשים» стало алиасом ENGLAND: WSL,
    # и немецкий матч Leverkusen W — Bayern W уехал в английскую лигу
    # (разбор владельца 10.09). Пол команды всё равно ставится —
    # его даёт `leagues.category`, отсюда суффикс W
    r"женск\w*\s+(футбол|баскетбол|гандбол)\w*|"
    r"כדורגל\s+נשים|כדורסל\s+נשים|"
    r"pi[\u0142l]ka\s+no[\u017cz]na\s+kobiet|"
    r"f[\u00fau]tbol\s+femenino|futebol\s+feminino|"
    r"calcio\s+femminile|frauenfu[\u00dfs]ball|"
    r"football\s+f[\u00e9e]minin|"
    r"women.?s\s+(football|soccer|basketball)|"
    r"сезона?\s+\d+([/-]\d+)?)(?!\w)",
    re.IGNORECASE)


#: родовые слова лиг, которые носят десятки стран: голый ярлык «Superliga»
#: успел стать алиасом Румынии, Дании и Косова разом, и Viborg - Lyngby
#: показывался с «KOSOVO: Superliga» (кейс #374, 04.09). Ярлык, состоящий
#: только из таких слов, не учим — лигу назовёт полное написание со страной
_GENERIC_LEAGUE_WORDS = frozenset(
    "liga league lig ligue superliga superligaen super premier premijer "
    "prva serie seria championship division divizia fudbal football "
    "лига суперлига премьер чемпионат высшая первая дивизион футбол "
    "a b c i ii 1 2 3".split())


def league_worthy(label: str) -> bool:
    """Стоит ли учить алиас лиги с этого ярлыка: после вычета пометок
    эфира и стадии должно остаться хоть одно настоящее слово, и не все
    слова — родовые («Superliga» без страны лигу не называет)."""
    rest = _NOT_LEAGUE_RE.sub(" ", label)
    words = [w.lower() for w in re.findall(r"[^\W_]+", rest)]
    if not any(len(w) >= 3 and not w.isdigit() for w in words):
        return False
    return not all(w in _GENERIC_LEAGUE_WORDS for w in words)


def _parse(iso: str) -> datetime | None:
    try:
        return datetime.fromisoformat(iso)
    except (TypeError, ValueError):
        return None


#: письменность языка локали: сравнивать греческое имя с венгерским
#: написанием незачем, а десятикратный перебор пар заметно тормозит импорт
_SCRIPT_OF_LANG = {"el": "el", "bg": "cyr", "ru": "cyr", "uk": "cyr"}

#: ивритские названия израильских турниров (sport1.maariv, sport5). Локали he
#: у flashscore нет, и буквы мостом не работают — израильскую игру узнаём по
#: лиге, а к эталону ведёт время (задание владельца 03.09)
_IL_NAMES = ("ליגת העל", "ליגה לאומית", "הליגה הלאומית", "ליגה א",
             "ליגת ווינר", "גביע ווינר", "גביע וינר", "גביע המדינה",
             "גביע הטוטו")
#: книга 190 (#12880, владелец 04.12): название ищется ЦЕЛЫМ СЛОВОМ — сразу
#: за ним не идёт буква иврита. Раньше «ליגה א» (Лига Алеф) находилась внутри
#: «ליגה איטלקית שנייה» (вторая итальянская лига) и «ליגה אוסטרלית»
#: (австралийская): чужую игру считали израильской, к матчам других стран
#: эталона не подпускали — она стояла на витрине второй строкой рядом с
#: настоящим матчем, с именами, прочитанными по буквам («Vitsnza»)
_IL_HE = re.compile("(?:" + "|".join(re.escape(n) for n in _IL_NAMES)
                    + ")(?![\u05D0-\u05EA])")

#: лига есть не у каждой строки — израильскую пару выдают и сами клубы: Хапоэль,
#: Маккаби, Бейтар, Ирони, Бней носят только израильские команды
_IL_CLUBS = re.compile('הפועל|מכבי|בית"ר|ביתר|עירוני|בני ')


def looks_israeli(game: dict) -> bool:
    """Игра с ивритской письменностью — израильская? Смотрим лигу (maariv,
    sport5) или клубные слова в самой паре."""
    league = (game.get("league") or "").strip()
    if league.upper().startswith("ISRAEL") or _IL_HE.search(league):
        return True
    return bool(_IL_CLUBS.search(f"{game.get('home') or ''} "
                                 f"{game.get('away') or ''}"))


def il_pick(game: dict, candidates: list[dict],
            same_league: bool = False) -> tuple[dict | None, str]:
    """Мост «лига + время»: выбрать израильской игре матч среди израильских
    записей эталона в окне. Один кандидат — это он и есть, буквы не
    спрашиваем (`sure`). Несколько (туры Лиги Леумит играют в один час) —
    буквы решают только между ними: заметно лучший — на подтверждение
    владельцу (`ask`), решить нельзя — (None, "").

    `same_league` — кандидаты уже отобраны по ТОЧНО той же лиге, что у игры
    (лигу перевёл словарь). Тогда явный лидер по буквам закрепляется сам, без
    очереди: у иврита буквы с латиницей полностью не совпадут, и ждать
    ручного подтверждения — значит держать ивритские имена на витрине
    неделями (жалоба владельца 09.09). Порог тут выше обычного —
    `BRIDGE_SURE` очков и отрыв `BRIDGE_GAP` от второго."""
    def alone(pick: dict) -> tuple[dict | None, str]:
        """Единственный кандидат. Отобранным по ТОЧНОЙ лиге (`same_league`)
        буквы обязаны не спорить: в «WORLD: Club Friendly» в один час стоит
        десяток чужих матчей, и одиночка легко оказывается не тем —
        `Partizan - Besiktas` цеплялся к `Trapani - Manresa` (10.09).
        Израильскому мосту раньше хватало своей лиги и часа, но у футбольной
        строки maariv стоял баскетбол, и единственным кандидатом оказывался
        чужой матч Кубка: «הפועל ר"ג — מכבי נתניה» закрепился за Maccabi
        Rishon — Ironi Eilat, и словарь выучил мусор (#2431, #2510, 14.09).
        Теперь и тут буквы пары не должны спорить (`BRIDGE_FLOOR`) — либо
        одна команда узнана твёрдо (`BRIDGE_BEST`)."""
        if same_league:
            # одна сторона узнана твёрдо (`BRIDGE_BEST`), пол/возраст те же:
            # клуб не играет два матча в один час, вторая сторона просто не
            # читается — «הפועל חולון — שולה באסקט» = Hapoel Holon — Cholet
            # (#4306, 01.10). Так вторая сторона и выучивается сама
            if _one_side_enough(game, pick):
                return pick, "sure"
            return (pick, "sure") if _pair_score(game, pick) >= LONE_HE \
                else (None, "")
        if _pair_score(game, pick) >= BRIDGE_FLOOR \
                or _best_side(game, pick) >= BRIDGE_BEST:
            return pick, "sure"
        return None, ""

    if len(candidates) == 1:
        return alone(candidates[0])
    league = (game.get("league") or "").strip()
    exact = [r for r in candidates if r.get("league") == league]
    if len(exact) == 1:
        return alone(exact[0])
    # одна сторона совпала ИДЕАЛЬНО (100 — имя эталона или словарный
    # алиас) и только у этого кандидата — это он: «מ.ס. אשדוד» = SC Ashdod
    # давал side 100 при паре 40 (вторая команда в сокращениях с обеих
    # сторон), и матч №2240 оставался ивритом (владелец 12.09). Буквы пары
    # при этом не должны спорить (`BRIDGE_FLOOR`)
    sided = [(r, _best_side(game, r)) for r in candidates]
    perfect = [r for r, s in sided if s >= 100]
    if len(perfect) == 1 \
            and all(s <= BRIDGE_BEST for r, s in sided if r is not perfect[0]) \
            and (_pair_score(game, perfect[0]) >= BRIDGE_FLOOR
                 # сторона на 100 и только у него: вторая не читается, но
                 # команда в один час два матча не играет (01.10)
                 or (same_league and _one_side_enough(game, perfect[0]))):
        return perfect[0], "sure"
    # одна сторона узнана твёрдо (не обязательно на 100) ровно у одного
    # кандидата той же лиги — это он: «הפועל חולון» = Hapoel Holon на 92,
    # а «שולה באסקט» (Cholet) не читается вовсе (#4306, 01.10)
    if same_league:
        strong = [r for r in candidates if _one_side_enough(game, r)]
        if len(strong) == 1:
            return strong[0], "sure"
    scored = sorted(((_pair_score(game, r), r) for r in candidates),
                    key=lambda x: -x[0])
    # порог LONE и маржа: честные пары после словаря _HE_WORDS набирают
    # 80+, а шум транслита к чужому матчу — до 50 (Araba против Ахи
    # Нацерет дал 46, когда настоящего матча в эталоне не было)
    # порог входа: если кандидаты уже отобраны по той же лиге и тому же
    # часу, довольно того, что буквы не спорят (`BRIDGE_FLOOR`) —
    # дальше решают отрыв от второго и твёрдо узнанная сторона.
    # Без отбора по лиге спрос прежний, `LONE`
    floor = BRIDGE_FLOOR if same_league else LONE
    if len(scored) >= 2 and scored[0][0] >= floor \
            and scored[0][0] - scored[1][0] >= 15:
        gap = scored[0][0] - scored[1][0]
        strong = (same_league and gap >= BRIDGE_GAP
                  and (scored[0][0] >= BRIDGE_SURE
                       # одна сторона узнана твёрдо — вторая просто не читается
                       or (scored[0][0] >= BRIDGE_FLOOR
                           and _best_side(game, scored[0][1]) >= BRIDGE_BEST)))
        return scored[0][1], "sure" if strong else "ask"
    return None, ""


def _script(text: str) -> str:
    for ch in text:
        o = ord(ch)
        if 0x0370 <= o <= 0x03FF:
            return "el"
        if 0x0400 <= o <= 0x04FF:
            return "cyr"
        if 0x0590 <= o <= 0x05FF:
            return "he"
    return "lat"


_TIER_RE = re.compile(
    r"\s+-\s+(League [A-D]|Group [A-Z0-9]+|Division \d|Play ?Offs?|"
    r"League phase|Qualification|Promotion.*|Relegation.*)$", re.I)


def _players(game: dict, ref: dict) -> bool:
    """Теннис или пара игроков: одна сторона матч тут НЕ решает — игрок в
    один день стоит и в одиночке, и в паре («Etcheverry» на 100 совпал с
    «Darderi/Etcheverry», регресс 01.10)."""
    return ((game.get("sport") or "") == "T" or "/" in (ref.get("home") or "")
            or "/" in (ref.get("away") or ""))


def _one_side_enough(game: dict, ref: dict) -> bool:
    """Твёрдо узнанная одна сторона решает матч: пол/возраст те же, и это не
    теннис (`_players`)."""
    if _players(game, ref):
        return False
    return _best_side(game, ref) >= BRIDGE_BEST and _same_category(game, ref)


def _game_league(game: dict, league_names: dict[str, str] | None) -> str:
    """Лига игры так, как её знает эталон: перевод словаря лиг, иначе
    `league_canon`, иначе сырое название (у части сайтов оно уже канон)."""
    raw = (game.get("league") or "").strip()
    return ((league_names or {}).get(raw) or game.get("league_canon")
            or raw).strip()


#: пометки решений программы (`game["канон_как"]`): пара «уверенная», но
#: решили не буквы, а правило. Ключ без подчёркивания — уезжает в JSON-логи
HOW_BRIDGE = "программа: мост по лиге"
HOW_LEADER = "программа: явный лидер"
HOW_AGED = "программа: одинокий возрастной кандидат"
HOW_FIRM = "программа: вторая сторона твёрдо, лига и время сошлись"
HOW_LETTERS = "программа: буквы против подписи лиги"
#: книга 141: теннис — одна сторона узнана твёрдо, матч в окне эфира у неё один
HOW_TENNIS = "программа: теннис — игрок узнан, матч в это время у него один"
#: книга 192: одна сторона узнана твёрдо, матч в окне эфира у неё один, вид
#: спорта и страна лиги те же — подпись лиги при этом может не сойтись
HOW_MINUTE = "программа: одна сторона твёрдо, та же минута и страна лиги"
#: книга 223: лиги у строки сайта нет вовсе — вместо страны лиги твёрдая
#: сторона обязана совпасть с именем эталона дословно, а начало — минута в
#: минуту (`_firm_side_minute`, правило М11)
HOW_NO_LEAGUE = "программа: лиги у сайта нет — одна сторона дословно, начало минута в минуту"
#: книга 193: сайт назвал соперником клуб с ПОХОЖИМ именем («Celta Vigo»
#: вместо Celtic) — игра та же, что у эталона; словарь такое имя НЕ учит
HOW_MIXUP = "программа: сайт спутал соперника с похожим по имени клубом"
#: книга 199: пара на письме без гласных, в окне эфира у эталона один матч её
#: лиги, и буквы обеих сторон на него похожи (`_lone_in_air`)
HOW_AIR = "программа: один матч лиги в окне эфира, обе стороны похожи"
#: книга 199, пороги похожести сторон ПО МЕСТАМ (`_side_scores`): слабая
#: сторона и сильная. Замер 06.12 на 40 сборах, словарь выключен: у своего
#: матча арабской пары слабая сторона 60+ у 12 из 17 (и сильная у этих 12 —
#: 75+); у ЧУЖОГО матча той же лиги в окне эфира слабая сторона не выше 50
#: (иврит: 60–69 у 4 из 349); когда матча сайта у эталона нет вовсе, а в окне
#: эфира стоит один чужой матч лиги — слабая сторона 19–50 (пять случаев из
#: пяти). Одного «матч в лиге один» мало: без букв он ошибается чаще, чем
#: угадывает
AIR_WEAK = 60
AIR_STRONG = 70
#: книга 193: с такого сходства слабая сторона считается «спутанной» с
#: соперником из эталона («Celta Vigo» и «Celtic» — 72). Ниже — имена разные
#: («Real Sociedad» и «Real Madrid» — 36, «Manchester City» и «Manchester
#: Utd» — 40): правило молчит, игра остаётся как на сайте
MIXUP_LIKE = 60
#: с такого сходства сторона теннисной пары узнана твёрдо. Ниже `FIRM_SIDE`
#: (95): греческая запись фамилии расходится с эталоном на букву («Τιαφό» и
#: «Τιαφόε» — 90), а от чужого игрока защищают правила Т5 и Т6, не буквы
TENNIS_SIDE = 90
#: окно эфира тенниса: матч начинается не раньше 15 минут до показа и не позже
#: часа после него — те же числа, что `reference.LIVE_SHOW_BEFORE/AFTER`
#: книга 146: вторая сторона, записанная ЛАТИНИЦЕЙ, обязана быть похожа на
#: сторону эталона хотя бы так: латинские написания игроков устойчивы, и
#: непохожее имя — другой человек («Carlos Alcaraz — Novak Djokovic» при
#: эталонном «Alcaraz C. — Tiafoe F.» — запись старого матча). У греческой,
#: кириллической и ивритской записи порога нет: там переводы расходятся
TENNIS_WEAK_LATIN = 60
TENNIS_BEFORE = timedelta(minutes=60)
TENNIS_AFTER = timedelta(minutes=15)


def _spellings(ref: dict, game: dict) -> tuple[list[str], list[str]]:
    """Все написания хозяев и гостей записи эталона для сравнения с игрой:
    английское и местные той же письменности, что у игры (`_sides`)."""
    local = _sides(ref, _script(f"{game.get('home') or ''} {game.get('away') or ''}"))
    return ([ref.get("home") or ""] + [h for h, _a in local],
            [ref.get("away") or ""] + [a for _h, a in local])


def _like(name: str, spellings: list[str]) -> int:
    return max((names.similarity(name, x) for x in spellings if x), default=0)


def tennis_one_side(game: dict, near: list, start: datetime) -> tuple[dict, bool] | None:
    """Книга 141: теннисный матч с игроками, который буквы не узнали.

    Сайт пишет игроков по-своему (cosmotetv.gr, греческий: «Κάρλος Αλκαράθ -
    Φράνσις Τιαφό»), эталон — по-своему («Αλκαράζ Γκαρφία Κ.», «Τιαφόε Φ.»):
    переводов одной фамилии несколько, и пара целиком буквами не сходится
    (замер по всем сайтам сбора 15.11: 6 из 20 теннисных матчей с игроками).
    На витрине такой матч стоял второй строкой рядом со своим же матчем
    эталона. В теннисе есть то, чего нет у команд: игрок не играет два матча
    сразу. Правила — берём запись эталона, только если ВСЁ сразу:

      Т1. игра — теннис, названы обе стороны, и это не трансляция турнира
          без игроков: ни одна сторона не служебная (`broadcast.SESSION`) и
          «пара» — не название турнира (`broadcast.is_title`). Иначе словарь
          выучил бы слово «tournament» именем игрока (книга 146);
      Т2. форма та же: одиночка с одиночкой, пара с парой — у обеих сторон
          (регресс 01.10: «Etcheverry» на 100 совпал с «Darderi/Etcheverry»);
      Т3. матч эталона начинается в окне эфира показа (`TENNIS_AFTER` до —
          `TENNIS_BEFORE` после);
      Т4. одна сторона игры узнана твёрдо (`TENNIS_SIDE`) — своя со своей, в
          любом порядке сторон, по всем написаниям эталона;
      Т5. вторая сторона не спорит: она НЕ узнаётся твёрдо как сторона
          другого теннисного матча эталона рядом (`near`, ±`WINDOW`). Иначе
          это показ другого матча — запись вчерашнего — в час, когда играет
          тот же игрок;
      Т6. твёрдая сторона узнаётся ТОЛЬКО в одном матче рядом (`near`,
          ±`WINDOW`, не только в окне эфира): фамилия без инициала подходит
          и брату, и однофамильцу («Cerundolo» — Франсиско в 17:10 и Хуан
          Мануэль в 15:00) — два кандидата значит «не знаем», решают
          остальные правила сверки (книга 146);
      Т7. вторая сторона, записанная латиницей, похожа на сторону эталона
          не меньше `TENNIS_WEAK_LATIN` (книга 146).

    Возвращает (запись эталона, стороны игры записаны наоборот) или None."""
    from . import broadcast
    home, away = (game.get("home") or "").strip(), (game.get("away") or "").strip()
    if (game.get("sport") or "") != "T" or not home or not away \
            or names.is_placeholder(home) or names.is_placeholder(away) \
            or broadcast.SESSION in (home, away) or broadcast.is_title("T", home, away):   # Т1
        return None
    duo = "/" in home
    if duo != ("/" in away):
        return None
    found = []
    for ref, kick in near:
        if ("/" in (ref.get("home") or "")) != duo \
                or ("/" in (ref.get("away") or "")) != duo:                     # Т2
            continue
        homes, aways = _spellings(ref, game)
        # (сходство твёрдой стороны, слабая сторона игры, её пара в эталоне, наоборот)
        straight = max((_like(home, homes), away, aways, False), (_like(away, aways), home, homes, False),
                       key=lambda x: x[0])
        turned = max((_like(home, aways), away, homes, True), (_like(away, homes), home, aways, True),
                     key=lambda x: x[0])
        firm, weak, theirs, flipped = max(straight, turned, key=lambda x: x[0])
        if firm >= TENNIS_SIDE:                                                 # Т4
            found.append((ref, kick, weak, theirs, flipped))
    if len(found) != 1:                                                         # Т6
        return None
    pick, kick, weak, theirs, flipped = found[0]
    if not -TENNIS_AFTER <= kick - start <= TENNIS_BEFORE:                      # Т3
        return None
    if _script(weak) == "lat" and _like(weak, theirs) < TENNIS_WEAK_LATIN:      # Т7
        return None
    for ref, _kick in near:                                                     # Т5
        if ref is pick:
            continue
        homes, aways = _spellings(ref, game)
        if max(_like(weak, homes), _like(weak, aways)) >= TENNIS_SIDE:
            return None
    return pick, flipped


def _firm_side_bridge(game: dict, near: list,
                      league_names: dict[str, str] | None) -> dict | None:
    """Правило (д) самопроверки №13 (слово владельца 20.10): одна команда
    узнана ТВЁРДО, лига и время те же — значит, и вторая команда та, что у
    эталона, как бы её ни написал сайт. Кандидат берётся, только если
    ВСЁ сразу:

      1. у игры есть лига (без лиги правило молчит — условие владельца);
      2. у кандидата одна сторона ≥ `FIRM_SIDE` (`_best_side`);
      3. лига кандидата той же основы (`_league_core`), что лига игры
         (`_game_league`);
      4. таких кандидатов (твёрдая сторона + та же лига) в окне ОДИН:
         клуб в один час два матча не играет, а два — значит не знаем;
      5. это не теннис и не пара игроков (`_players`);
      6. пол и возраст те же (`_same_category`).

    Возвращает кандидата или None. Решение — программы: пара получает
    пометку `HOW_FIRM`, и `apply` учит слабую сторону через очередь
    «Названия» с ответом «ответила программа» — владелец видит и правит."""
    league = _game_league(game, league_names)
    if not league:
        return None
    core = _league_core(league)
    firm = [r for r, _ in near
            if _league_core(r.get("league")) == core
            and _best_side(game, r) >= FIRM_SIDE]
    if len(firm) != 1:
        return None
    pick = firm[0]
    if _players(game, pick) or not _same_category(game, pick):
        return None
    return pick


#: книга 192, правило М7: второй и третий состав в конце имени команды
#: эталона («Betis C», «Ajax II», «Real Madrid 3»). `names._RESERVE_RE` знает
#: только «B», «II», «2» — здесь список шире: правило закрепляет слабую
#: сторону, не читая её, и чужой состав того же клуба обязан молчать
_SECOND_TEAM_RE = re.compile(r"(?<=\w)\s+(?:B|C|D|II|III|2|3)\s*$")


def _side_scores(game: dict, ref: dict) -> tuple[int, int]:
    """Сходство сторон ПО МЕСТАМ — (хозяева, гости): лучшее из английского
    имени эталона и всех его местных написаний (`local_pairs`)."""
    locals_ = local_pairs(ref)
    homes = [ref.get("home") or ""] + [h for _lang, h, _a in locals_]
    aways = [ref.get("away") or ""] + [a for _lang, _h, a in locals_]
    return (max((names.similarity(game["home"], x) for x in homes if x), default=0),
            max((names.similarity(game["away"], x) for x in aways if x), default=0))


def _no_league(game: dict, league_names: dict[str, str] | None,
               label_countries: dict[str, str] | None = None) -> bool:
    """Книга 223, М11: лиги у игры нет вовсе — поле лиги пустое, и страну
    по нему взять неоткуда. Подпись, которой словарь не знает, сюда не
    относится."""
    if (game.get("league") or "").strip():
        return False
    return not _league_country(_game_league(game, league_names))


def _exact_side(game: dict, ref: dict, key: str) -> bool:
    """Книга 223, М11: сторона игры `key` («home» или «away») записана теми
    же буквами, что имя этой стороны у эталона — английское или любое
    местное (`local_pairs`). Регистр и лишние пробелы не в счёт; похожесть
    не годится."""
    def flat(text: str) -> str:
        return " ".join((text or "").casefold().split())
    i = 1 if key == "home" else 2
    theirs = {flat(ref.get(key) or "")} | {flat(p[i]) for p in local_pairs(ref)}
    mine = flat(game.get(key) or "")
    return bool(mine) and mine in theirs


def _firm_side_minute(game: dict, near: list, start: datetime,
                      league_names: dict[str, str] | None,
                      label_countries: dict[str, str] | None = None) -> dict | None:
    """Книга 192 (жалоба #12928, слово владельца 04.12: «если будет баскетбол
    и будут такие команды, то это другие варианты названий команд, синонимы
    нужно запомнить»): сайт назвал клуб именем спонсора («Monbus» вместо
    Obradoiro CAB), а подпись лиги словарь перевёл в лигу другого вида
    спорта («Španjolska liga» → футбольная LaLiga) — правило (д)
    (`_firm_side_bridge`) молчит, потому что требует ту же лигу.

    Здесь вместо лиги — МИНУТА и СТРАНА. Кандидат берётся, только если ВСЁ
    сразу:

      М1. у игры названы обе стороны, ни одна не заглушка («TBA»);
      М2. страна лиги игры известна словарю: по переводу подписи
          (`_game_league` → `_league_country`), а когда подпись общая для
          нескольких лиг и перевода у неё нет («Španjolska liga» — и футбол,
          и баскетбол) — по стране подписи (`label_countries`, её отдаёт
          `dictionary.league_label_countries`: все лиги подписи одной
          страны); страна не известна — правило молчит, кроме случая М11;
      М3. у матча эталона (того же вида спорта — `near` уже по виду) одна
          сторона ПО МЕСТАМ узнана твёрдо (`FIRM_SIDE`, английское и местные
          написания), и матч начинается в окне эфира показа: от
          `TENNIS_AFTER` (15 мин) до показа до `TENNIS_BEFORE` (60 мин)
          после него;
      М4. таких матчей в окне эфира ровно ОДИН: два — значит не знаем;
      М5. это не теннис и не пара игроков (`_players`);
      М6. пол и возраст те же (`_same_category`);
      М7. страна лиги матча эталона та же, что у игры;
      М8. твёрдая сторона эталона — не второй состав («B», «C», «II»), когда
          у сайта такой пометки нет: в один час играют и клуб, и его дубль;
      М9. словарь не спорит (`dictionary_disputes`): слабую сторону он
          твёрдо знает ДРУГОЙ командой — пара не наша;
      М10. слабая сторона игры не узнана твёрдо в ДРУГОМ матче эталона того
          же окна (±`WINDOW`): сайт показывает тот матч, а не этот;
      М11. книга 223 (жалоба владельца 21.12, #14366 и #14367: cosmotetv.gr
          подписал матч «Μπάσκετ: Μπελεντίγιεσι - Αναντολού Εφές» — лиги нет,
          только слово вида спорта, и строка стояла второй игрой рядом с
          «Cayirova — Anadolu Efes»). Лиги у игры НЕТ ВОВСЕ (поле пустое) —
          страну взять неоткуда, и вместо М2 и М7 требуется строже: твёрдая
          сторона совпала с именем эталона ДОСЛОВНО (`_exact_side`: те же
          буквы, а не похожесть — замер 21.12 на 40 сборах: по похожести
          передача «УЕФА Лига Европа / … - обзори» сошлась с клубом «CE
          Europa»), и матч
          эталона начинается минута в минуту с показом. Прочие условия те
          же. Подпись лиги, которой словарь не знает, — НЕ этот случай:
          там правило молчит, как раньше.

    Возвращает матч эталона или None. Решение — программы: пометка
    `HOW_MINUTE` (по М11 — `HOW_NO_LEAGUE`, её ставит `_minute_pass` по
    `_no_league`), слабую сторону `apply` учит через очередь «Названия» с
    ответом «ответила программа»; подпись лиги сайта при этом НЕ учится."""
    home, away = game.get("home") or "", game.get("away") or ""
    if not home or not away or names.is_placeholder(home) \
            or names.is_placeholder(away):
        return None                                           # М1
    country = _league_country(_game_league(game, league_names)) \
        or (label_countries or {}).get((game.get("league") or "").strip(), "")
    if not country and not _no_league(game, league_names, label_countries):
        return None                                           # М2
    firm = []
    for r, s in near:
        # окно эфира — те же числа, что у теннисного правила (книга 141) и
        # `reference.LIVE_SHOW_BEFORE/AFTER` (модуль reference сам зовёт canon)
        if not (start - TENNIS_AFTER <= s <= start + TENNIS_BEFORE):
            continue
        h, a = _side_scores(game, r)
        if max(h, a) >= FIRM_SIDE:
            firm.append((r, h, a, s))                         # М3
    if len(firm) != 1:
        return None                                           # М4
    pick, h, a, pick_start = firm[0]
    if _players(game, pick) or not _same_category(game, pick):
        return None                                           # М5, М6
    if not country:
        if pick_start != start or not _exact_side(game, pick,
                                                  "home" if h >= a else "away"):
            return None                                       # М11
    elif _league_country(pick.get("league") or "") != country:
        return None                                           # М7
    firm_key, weak_key = ("home", "away") if h >= a else ("away", "home")
    if _SECOND_TEAM_RE.search(pick.get(firm_key) or "") \
            and not _SECOND_TEAM_RE.search(game[firm_key]):
        return None                                           # М8
    if dictionary_disputes(game, pick):
        return None                                           # М9
    for r, _ in near:
        if r is pick:
            continue
        if any(x and names.similarity(game[weak_key], x) >= FIRM_SIDE
               for x in (r.get("home") or "", r.get("away") or "")):
            return None                                       # М10
    return pick


def _rival_mixup(game: dict, near: list, start: datetime,
                 league_names: dict[str, str] | None) -> dict | None:
    """Книга 193 (жалоба владельца 06.12, #13010 и #13065: «одна и та же
    игра»): tv24.co.uk подписал матч Лиги Европы «Omonia Nicosia v Celta
    Vigo», а у эталона в этот час Omonia — Celtic (Celta Vigo в ту же минуту
    играет с Marseille). Сайт спутал соперника с клубом, чьё имя похоже.
    Мост по лиге пару находил, но её снимала стена словаря (книга 120, Н2:
    «Celta Vigo» словарь твёрдо знает другой командой), и игра стояла на
    витрине второй строкой.

    Клуб не играет два матча сразу — значит, пары, как её написал сайт, нет.
    Матч эталона берётся, только если ВСЁ сразу:

      С1. у игры названы обе стороны, ни одна не заглушка («TBA»);
      С2. это не две сборные: их ведёт книга 103 (`_rival_slip`) — по слову
          владельца 12.11 строка остаётся как на сайте, с пометкой;
      С3. у игры есть лига, и лига матча эталона той же основы
          (`_game_league`, `_league_core`) — как у правила (д);
      С4. матч эталона начинается в окне эфира показа: от `TENNIS_AFTER`
          (15 мин) до показа до `TENNIS_BEFORE` (60 мин) после него;
      С5. одна сторона ПО МЕСТАМ узнана твёрдо (`FIRM_SIDE`, английское и
          местные написания эталона);
      С6. вторая сторона по местам ПОХОЖА на соперника из эталона — не
          меньше `MIXUP_LIKE`: имя спутано, а не чужое;
      С7. такой матч в окне эфира ровно ОДИН. Второе прочтение — «сайт
          ошибся в другой стороне» (Marseille — Celta Vigo: «Omonia
          Nicosia» на «Marseille» не похожа) — условие С6 не проходит;
          проходят оба — не знаем, игра остаётся как на сайте;
      С8. это не теннис и не пара игроков (`_players`), пол и возраст те же
          (`_same_category`);
      С9. твёрдая сторона эталона — не второй состав («B», «C», «II»),
          когда у сайта такой пометки нет (как М8 книги 192).

    Возвращает матч эталона или None. Решение — программы: пометка
    `HOW_MIXUP`. Слабую сторону словарь НЕ учит (`_learn_side`): это имя
    другой команды, а не новое написание этой."""
    home, away = game.get("home") or "", game.get("away") or ""
    if not home or not away or names.is_placeholder(home) \
            or names.is_placeholder(away):
        return None                                           # С1
    if _country_pair(game) is not None:
        return None                                           # С2
    league = _game_league(game, league_names)
    if not league:
        return None                                           # С3
    core = _league_core(league)
    found = []
    for r, s in near:
        if not (start - TENNIS_AFTER <= s <= start + TENNIS_BEFORE):
            continue                                          # С4
        if _league_core(r.get("league")) != core:
            continue                                          # С3
        h, a = _side_scores(game, r)
        if max(h, a) >= FIRM_SIDE and min(h, a) >= MIXUP_LIKE:
            found.append((r, h, a))                           # С5, С6
    if len(found) != 1:
        return None                                           # С7
    pick, h, a = found[0]
    if _players(game, pick) or not _same_category(game, pick):
        return None                                           # С8
    firm_key = "home" if h >= a else "away"
    if _SECOND_TEAM_RE.search(pick.get(firm_key) or "") \
            and not _SECOND_TEAM_RE.search(game[firm_key]):
        return None                                           # С9
    return pick


def unvowelled_pair(game: dict) -> bool:
    """Обе стороны игры записаны письмом без гласных (арабское, иврит —
    `_NO_VOWELS_RE`): буквы такой пары с латиницей эталона сходятся плохо."""
    return bool(_NO_VOWELS_RE.search(game.get("home") or "")
                and _NO_VOWELS_RE.search(game.get("away") or ""))


def air_league_matches(game: dict, near: list, start: datetime,
                       league_names: dict[str, str] | None) -> list[dict]:
    """Матчи эталона ЛИГИ ИГРЫ в окне эфира показа: лига — по словарю
    (`_game_league`), сравнение — по основе названия (`_league_core`), окно
    эфира — от `TENNIS_AFTER` (15 мин) до показа до `TENNIS_BEFORE` (60 мин)
    после него. Лиги нет или словарь её не перевёл — список пуст. Зовут
    правило книги 199 (`_lone_in_air`) и самопроверка сбора (проверка 16)."""
    league = _game_league(game, league_names)
    if not league:
        return []
    core = _league_core(league)
    return [r for r, s in near
            if start - TENNIS_AFTER <= s <= start + TENNIS_BEFORE
            and _league_core(r.get("league")) == core]


def _lone_in_air(game: dict, near: list, start: datetime,
                 league_names: dict[str, str] | None) -> dict | None:
    """Книга 199 (жалоба #12845, слово владельца 03.12: «проверит, что это за
    игра, почему она без перевода и не снята с эталона»): yallakora.com
    показал «طلائع الجيش — الاتحاد السكندري» (Кубок лиги Египта, 03.12 20:00).
    Эталон матч знает минута в минуту — «El Gaish — Al Ittihad», но обоих
    арабских написаний в словаре нет, а буквами арабское письмо (без
    гласных) твёрдо не читается. Мост «лига + время» смотрит окно ±3 часа:
    там у Кубка лиги два матча, отрыва между ними не хватило — игра осталась
    как на сайте, без перевода и без метки эталона.

    Здесь окно уже — окно ЭФИРА показа. Матч эталона берётся, только если
    ВСЁ сразу:

      О1. у игры названы обе стороны, ни одна не заглушка («TBA»);
      О2. обе стороны записаны письмом без гласных (`unvowelled_pair`:
          арабское, иврит). Латиница, греческое и кириллица читаются по
          буквам — там слабое сходство значит «другая команда»;
      О3. у игры есть лига, словарь её перевёл, и это не две сборные (их
          ведёт книга 103, `_rival_slip`);
      О4. в окне эфира показа (−15…+60 мин) у эталона ровно ОДИН матч этой
          лиги (`air_league_matches`); два — не знаем;
      О5. это не теннис и не пара игроков (`_players`), пол и возраст те же
          (`_same_category`);
      О6. буквы ПО МЕСТАМ похожи у ОБЕИХ сторон: слабая сторона не ниже
          `AIR_WEAK`, сильная — не ниже `AIR_STRONG` (английское имя и все
          местные написания эталона, `_side_scores`). Без этого условия
          «один матч лиги в окне эфира» чаще чужой, чем свой (замер у
          `AIR_WEAK`): сайт показывает матч, которого у эталона нет;
      О7. если стороны переставить, обе так не сходятся: порядок сторон
          ясен. Иначе словарь выучил бы имена наоборот;
      О8. словарь не спорит (`dictionary_disputes`);
      О9. ни одна сторона игры не узнана твёрдо (`FIRM_SIDE`) в ДРУГОМ матче
          эталона того же окна (±`WINDOW`): сайт показывает тот матч.

    Возвращает матч эталона или None. Решение — программы: пометка
    `HOW_AIR`, обе стороны `apply` учит через очередь «Названия» с ответом
    «ответила программа» — владелец видит их и может поправить."""
    home, away = game.get("home") or "", game.get("away") or ""
    if not home or not away or names.is_placeholder(home) \
            or names.is_placeholder(away):
        return None                                           # О1
    if not unvowelled_pair(game):
        return None                                           # О2
    if _country_pair(game) is not None:
        return None                                           # О3
    found = air_league_matches(game, near, start, league_names)
    if len(found) != 1:
        return None                                           # О3, О4
    pick = found[0]
    if _players(game, pick) or not _same_category(game, pick):
        return None                                           # О5
    h, a = _side_scores(game, pick)
    if min(h, a) < AIR_WEAK or max(h, a) < AIR_STRONG:
        return None                                           # О6
    if min(_side_scores(dict(game, home=away, away=home), pick)) >= AIR_WEAK:
        return None                                           # О7
    if dictionary_disputes(game, pick):
        return None                                           # О8
    for r, _ in near:
        if r is pick:
            continue
        if any(x and names.similarity(mine, x) >= FIRM_SIDE
               for mine in (home, away)
               for x in (r.get("home") or "", r.get("away") or "")):
            return None                                       # О9
    return pick


def _minute_pass(out: dict, by_sport: dict[str, list],
                 league_names: dict[str, str] | None,
                 label_countries: dict[str, str] | None = None) -> None:
    """Книга 192: последний ход сверки. Игры, которые все прежние правила
    оставили «мимо» или «с сомнением», спрашивают `_firm_side_minute`;
    нашлась пара — игра переходит в «уверенные» с пометкой `HOW_MINUTE`.
    Прежние решения («уверенные») не трогаются: правило только добирает.

    Книга 193: `_firm_side_minute` промолчало — спрашиваем `_rival_mixup`
    («сайт спутал соперника с похожим по имени клубом», `HOW_MIXUP`).

    Книга 199: промолчали оба — спрашиваем `_lone_in_air` («один матч лиги в
    окне эфира, обе стороны похожи», `HOW_AIR`)."""
    for key in ("missed", "ask"):
        left = []
        for item in out[key]:
            game = item if key == "missed" else item[0]
            start = _parse(game.get("start_kyiv") or "")
            near = [(r, s) for r, s in by_sport.get(game.get("sport") or "", [])
                    if start is not None and abs(start - s) <= WINDOW]
            pick = _firm_side_minute(game, near, start, league_names,
                                     label_countries) if near else None
            how = HOW_NO_LEAGUE if _no_league(game, league_names,
                                              label_countries) else HOW_MINUTE
            if pick is None and near:
                pick, how = _rival_mixup(game, near, start, league_names), HOW_MIXUP
            if pick is None and near:
                pick, how = _lone_in_air(game, near, start, league_names), HOW_AIR
            if pick is None or foreign_league(game, pick):
                left.append(item)
                continue
            game.pop(RIVAL_DOUBT, None)
            game["канон_как"] = how
            out["sure"].append((game, pick, SURE))
        out[key] = left


#: пометка правила (е) у игры: с кем на самом деле играет сборная в эту
#: минуту по эталону («England - Croatia»). Игра остаётся как на сайте —
#: витрина красит её розовым и ставит знак вопроса (решение владельца 12.11)
RIVAL_DOUBT = "спор_соперник"
#: книга 120, правило Н1: пометка «сайт записал пару наоборот — стороны
#: переставлены по эталону»
REVERSED = "пара_наоборот"
#: окно правила (е): сетки сборных время держат точно
RIVAL_WINDOW = timedelta(minutes=15)


def _country_pair(game: dict) -> frozenset[str] | None:
    """Обе стороны — сборные из справочника стран, разные: множество двух
    стран (`names.country_of`); иначе None."""
    pair = frozenset((names.country_of(game.get("home") or ""),
                      names.country_of(game.get("away") or "")))
    return pair if "" not in pair and len(pair) == 2 else None


def _rival_slip(game: dict, near: list, start: datetime) -> dict | None:
    """Правило (е), книга 103 (владелец 12.11, #9937): сайт канала подписал
    матч «Anglia - Scotia», а у эталона в ту же минуту — England - Croatia
    (Шотландия играет на день позже). Сборная не играет два матча сразу —
    значит, сайт назвал не того соперника. Решение владельца 12.11: игру
    НЕ склеивать с матчем эталона, оставить как на сайте канала и пометить
    на витрине (`RIVAL_DOUBT`): сайт ближе к дате может исправиться сам.
    Здесь — только поиск матча, с которым строка спорит. Он находится,
    только если ВСЁ сразу:

      1. обе стороны игры — сборные из справочника стран
         (`names.country_of`), разные;
      2. кандидат начинается в ту же минуту (± `RIVAL_WINDOW`), и одна из
         его сторон — одна из этих двух стран;
      3. пол и возраст те же (`_same_category`);
      4. такой кандидат ОДИН на обе названные страны: играют в эту минуту
         обе (каждая со своим соперником) — не знаем, какой матч показывают;
      5. это не теннис и не пара игроков (`_players`).

    Возвращает матч эталона или None. Неверное имя соперника словарь не
    учит никаким правилом (`_learnable`: написание одной страны алиасом
    другой не становится)."""
    mine = _country_pair(game)
    if mine is None:
        return None
    hits = []
    for r, s in near:
        if abs(start - s) > RIVAL_WINDOW:
            continue
        theirs = {names.country_of(r.get("home") or ""),
                  names.country_of(r.get("away") or "")} - {""}
        # пол и возраст — до подсчёта: «England U20 - Czech Republic U20» в
        # 21:30 взрослому матчу 21:45 не соперник (проба на копии базы 12.11)
        if mine & theirs and _same_category(game, r) and not _players(game, r):
            hits.append(r)
    return hits[0] if len(hits) == 1 else None


def _league_core(label: str) -> str:
    """Лига без стадии и дивизиона: «EUROPE: UEFA Nations League - League C»
    → «EUROPE: UEFA Nations League». Родовой ярлык сайта («ליגת האומות»)
    словарь привязывает к одному дивизиону (последнему выученному), и мост
    искал Швейцарию — Сев. Македонию только в League C, а матч стоял в
    League B (#4320, 01.10). Сравниваем основы — дивизион решают буквы."""
    # режем только дивизион/группу/стадию: у тенниса «ATP - SINGLES: Tokyo»
    # и «ATP - DOUBLES: Tokyo» общей основой «ATP» слились, и одиночка
    # Этчеверри прицепилась к его же парному матчу (регресс 01.10)
    return _TIER_RE.sub("", (label or "").strip()).strip()


def _league_marks(game: dict) -> list[str]:
    """Пол и возраст из названия турнира — как на сайте и как его перевёл
    словарь (`league_canon`, ставит `align`). У израильского и болгарского
    сайтов возраст виден только в турнире и только на своём языке («עד גיל
    21», «за младежи»): буквы его не читают, а словарь лигу уже знает —
    `EUROPE: Euro U21 - Qualification`. Без этого «נורווגיה — ישראל» жила
    двойней рядом с «Norway U21 — Israel U21», а «България — Шотландия» шла
    взрослыми сборными без метки эталона (#4313, #4216, 03.10). «Вторая
    команда» (B) из турнира не берётся — см. `_pair_score`; третья (C) —
    тоже: «Serie C», «Group C» (Т4 книги 198)."""
    marks = names.pair_category(game.get("league"), game.get("league_canon"))
    return [m for m in marks.split() if m not in SQUAD_MARKS]


#: метки состава в категории: второй и третий (книги 195 и 198)
SQUAD_MARKS = ("B", "C")


def _bridge_category(game: dict, in_league: str) -> str:
    """Категория пары для моста «та же лига + то же время»: пол и возраст —
    из имён и из названия турнира, состав — только из имён (Т4 книги 198).
    Раньше буква в конце турнира читалась как состав («ITALY: Serie B»,
    «… - Group B»), и мост для таких турниров не срабатывал вовсе: у пары
    эталона метки состава нет."""
    pair = names.pair_category(game.get('home'), game.get('away'))
    whole = names.pair_category(game.get('home'), game.get('away'), in_league)
    return " ".join(m for m in whole.split()
                    if m not in SQUAD_MARKS or m in pair.split())


def _same_category(game: dict, ref: dict) -> bool:
    """Пол и возраст пары совпадают с кандидатом (та же стена, что в
    `_pair_score`, но без счёта по буквам)."""
    моя, его = _categories(game, ref)
    return моя == его


def _categories(game: dict, ref: dict) -> tuple[list[str], list[str]]:
    """Категории пары сайта и записи эталона — (моя, его), обе по алфавиту.
    Пол и возраст сайта берутся и из турнира (`_league_marks`), состав
    («B» — второй, «C» — третий) — только из имён. Если метка состава есть
    лишь у одной из двух пар, но это одна и та же игра (`_reserve_same`),
    она снимается с обеих. Второй и третий составы — разные команды: «Real
    Madrid B» с «Real Madrid C» не сводится (книга 198)."""
    моя = set(names.pair_category(game.get('home'), game.get('away')).split())
    моя.update(_league_marks(game))
    его = set(names.pair_category(ref.get('home'), ref.get('away')).split())
    for mark in SQUAD_MARKS:
        if (mark in моя) != (mark in его) and _reserve_same(game, ref, mark):
            моя.discard(mark)
            его.discard(mark)
    return sorted(моя), sorted(его)


def _reserve_same(game: dict, ref: dict, mark: str = "B") -> bool:
    """Книга 195, доводка 06.12 (сравнение старого и нового кода на четырёх
    сборах: 4 потери). Метку второго состава сайт и эталон пишут по-разному;
    «B» только у одной из пар ещё не значит «разные команды»:

      Д1. метка только у ЭТАЛОНА, а турнир сайта в переводе словаря лиг —
          тот же турнир, что у записи эталона (`_league_core`): основа и
          дубль в одном турнире не играют, значит сайт метку просто не
          написал. alkass.net «/Al rayan — Al bidaa», Jetour League = QATAR:
          QSL 2, эталон «Al Rayyan 2 — Al Bidda»; movistarplus.es «Barcelona
          Atlètic — Terrassa», Segunda Federación, эталон «Barcelona B —
          Terrassa» (сайт зовёт дубль собственным именем). Турнир сайта
          словарю не известен или другой — стена стоит;
      Д2. метка только у САЙТА, и она — голая буква, с которой у эталона
          начинается следующее слово имени (`names.reserve_initial`):
          tvarenasport.ba «Werder B — B. Monchengladbach», эталон «Werder
          Bremen — B. Monchengladbach». Проверяется каждая сторона сайта с
          меткой — против той же стороны эталона, а не сошлось — против
          другой (стороны бывают перевёрнуты). «II», «2», буква в скобках
          сокращением не бывают;
      Д4. метка только у САЙТА, и ту же метку у этой стороны пишет зеркало
          эталона на каком-нибудь языке — английское имя её потеряло
          (книга 204): запись «Austria Vienna — Wacker Innsbruck», AUSTRIA:
          2. Liga, по-русски «Аустрия II», по-венгерски «Austria Wien
          (Am.)», по-гречески «Αούστρια Βιέννης (Ερασ.)» — это любители, и
          сайт с «Аустрия II» показывает тот же матч. У основы («Austria
          Vienna» в Bundesliga) зеркала метки не пишут — стена стоит.
          Стороны сверяются так же, как в Д2;
      Д3. всё остальное — разные команды (ответ «нет»).

    `mark` — о какой метке речь: «B» или «C» (книга 198: третий состав
    сверяется теми же тремя правилами; Д2 для «C» — «Derby C» = Derby
    County, «Manchester C W» = Manchester City W)."""
    sides = (game.get("home") or "", game.get("away") or "")
    mine = [mark in names.category(s).split() for s in sides]
    his = [mark in names.category(ref.get(k) or "").split() for k in ("home", "away")]
    if any(his) and not any(mine):                                        # Д1
        league = _league_core(game.get("league_canon") or game.get("league") or "")
        return bool(league) and league == _league_core(ref.get("league") or "")
    if any(mine) and not any(his):                                    # Д2, Д4
        locals_ = local_pairs(ref)
        homes = [ref.get("home") or ""] + [h for _lang, h, _a in locals_]
        aways = [ref.get("away") or ""] + [a for _lang, _h, a in locals_]
        for order in ((homes, aways), (aways, homes)):
            if all(not marked or any(names.reserve_initial(side, full)          # Д2
                                     or mark in names.category(full).split()  # Д4
                                     for full in spellings)
                   for side, marked, spellings in zip(sides, mine, order)):
                return True
    return False                                                          # Д3


#: как flashscore на своём языке помечает женскую команду, которую по-
#: английски он пишет с «W»: «Italia D», «Polska K», «Polen F», «Polen V»,
#: «Lengyelország N». Кириллица «(Ж)» в скобках — пометка `names._WOMEN_RE`.
#: Буквы опасны в общем словаре («Real Madrid C»), поэтому переводятся
#: ТОЛЬКО у написаний flashscore и ТОЛЬКО когда английское имя женское
#: (13.10: «Italia W - Bielorussia W» с Rai 2 не узнавало итальянское
#: «Italia D - Bielorussia D», и эфир снимался как запись; так же терялись
#: польские, немецкие, французские… написания).
#: Греческая «Γ», хорватская/чешская/словацкая «Ž», украинская «Ж» — те же
#: буквы, что `names._WOMEN_RE` считает полом в конце имени, но у МУЖСКОЙ
#: записи flashscore они значат другое: «Ατλέτικο Μαδρίτης Γ» = Atl. Madrid
#: C, третья команда (93 ложные W у мужских в эталоне 26.10, книга 086) —
#: у мужской записи букву меняем на английскую («C») или снимаем
_LOCAL_WOMEN = {"it": "D", "sv": "D", "pl": "K", "tr": "K", "da": "K",
                "ro": "F", "de": "F", "pt": "F", "fr": "F", "es": "F",
                "nl": "V", "hu": "N",
                "el": "Γ", "hr": "Ž", "cs": "Ž", "sk": "Ž", "uk": "Ж"}
#: эти буквы `names._WOMEN_RE` читает полом и без перевода (книга 086)
_LOCAL_SAME_AS_OURS = {"el", "hr", "cs", "sk", "uk"}
#: французский возраст «Biélorussie -17» — у нас «U17»
_LOCAL_AGE = re.compile(r"(?<!\w)-(\d{2})(?=\s|$)")


def local_name(local: str, english: str, lang: str) -> str:
    """Местное написание flashscore с пометками пола и возраста, как пишем
    мы: «Italia D» → «Italia W», «Bielorussia U19 D» → «Bielorussia U19 W»,
    «Biélorussie -17» → «Biélorussie U17». Мужское английское — без
    перемен: буква в конце тогда часть имени; а греческая «Γ», «Ž», «Ж»
    (их `names` читает полом) у мужской записи меняются на последнюю букву
    английского имени или снимаются: «Ατλέτικο Μαδρίτης Γ» при «Atl.
    Madrid C» → «Ατλέτικο Μαδρίτης C» (книга 086)."""
    name = " ".join((local or "").split())
    letter = _LOCAL_WOMEN.get(lang)
    if letter and re.search(rf"(?<=\s){letter}$", name):
        if "W" in names.category(english or "").split():
            name = name[:-1] + "W"
        elif lang in _LOCAL_SAME_AS_OURS:
            last = ((english or "").split() or [""])[-1]
            name = name[:-1] + last if len(last) == 1 else name[:-1].rstrip()
    return _LOCAL_AGE.sub(lambda m: f"U{m.group(1)}", name)


def local_pairs(ref: dict) -> list[tuple[str, str, str]]:
    """Все местные написания пары эталона — (язык, хозяева, гости), уже с
    нашими пометками пола и возраста (`local_name`)."""
    out = []
    en_home, en_away = ref.get("home") or "", ref.get("away") or ""
    for lang, pair in (ref.get("names") or {}).items():
        if isinstance(pair, (list, tuple)) and len(pair) == 2 \
                and pair[0] and pair[1]:
            out.append((lang, local_name(str(pair[0]), en_home, lang),
                        local_name(str(pair[1]), en_away, lang)))
    return out


def _sides(ref: dict, script: str = "lat") -> list[tuple[str, str]]:
    """Написания пары в эталоне той же письменности, что и у игры: для
    греческой строки Cosmote — греческое написание flashscore (`names`:
    {"el": [home, away], ...}), для кириллицы — болгарское/русское/украинское,
    для латиницы — венгерское, румынское, турецкое, польское, чешское.
    Сравнивать по-своему честнее, чем с английским через транслит — там и
    ловились 45 % игр без канона (03.09)."""
    return [(home, away) for lang, home, away in local_pairs(ref)
            if _SCRIPT_OF_LANG.get(lang, "lat") == script]


def _best_side(game: dict, ref: dict) -> int:
    """Насколько хорошо узнана ЛУЧШАЯ из двух команд. `_pair_score` берёт
    худшую — и честная пара, где одна команда не читается (иврит, греческий),
    проваливается целиком. Для моста по лиге важно другое: одна сторона
    опознана твёрдо, значит матч тот самый."""
    best = max(names.similarity(game["home"], ref.get("home") or ""),
               names.similarity(game["away"], ref.get("away") or ""))
    for h, a in _sides(ref, _script(f"{game['home']} {game['away']}")):
        best = max(best, names.similarity(game["home"], h),
                   names.similarity(game["away"], a))
    return best


#: «отличающее слово» (книга 087): слово имени сайта от `ODD_WORD_MIN` букв,
#: не похожее (`ODD_WORD_SAME`, начало слова) ни на одно слово ни одного
#: написания команды эталона. 70, а не 80: греческое «Πειραιώς» читается
#: «PIREOS», а у эталона «PIRAEUS» — 77; чужие клубы дают 20–45 («CURUG» и
#: «SPLIT», «MINSK» и «MOSCOW», «MADRID» и «MALLORCA»)
ODD_WORD_MIN = 4
ODD_WORD_SAME = 70
#: иврит и арабский пишутся без гласных — их слова с латиницей эталона
#: дословно не сходятся, и «отличающим» стало бы каждое: не проверяем
_NO_VOWELS_RE = re.compile(r"[֐-׿؀-ۿ]")


def firm_side(game: dict, ref: dict) -> tuple[str, list[str]]:
    """Лучше узнанная сторона игры: (имя у сайта, все написания этой команды
    в эталоне — английское и местные)."""
    locals_ = local_pairs(ref)
    homes = [ref.get("home") or ""] + [h for _lang, h, _a in locals_]
    aways = [ref.get("away") or ""] + [a for _lang, _h, a in locals_]
    home = max((names.similarity(game["home"], x) for x in homes if x), default=0)
    away = max((names.similarity(game["away"], x) for x in aways if x), default=0)
    return (game["home"], homes) if home >= away else (game["away"], aways)


def _same_word(mine: str, theirs: str) -> bool:
    if mine == theirs or fuzz.ratio(mine, theirs) >= ODD_WORD_SAME:
        return True
    # сокращение: «ATL» у эталона — это «ATLETICO» у сайта, и наоборот
    short, long_ = sorted((mine, theirs), key=len)
    return len(short) >= 3 and long_.startswith(short)


def odd_word(site: str, spellings: list[str]) -> str:
    """Слово команды сайта, которого нет ни в одном написании команды эталона
    (книга 087, #8126): сериал «Oni žive za fudbal ep. 252 - Hajduk Čurug»
    узнал «Hajduk Čurug» как хорватское «Hajduk» на 100 — а «Čurug» нет ни в
    «Hajduk Split», ни в «Hajduk», ни в «Χάιντουκ Σπλιτ»: это другой клуб.
    Слово отличает, только если оно такое во ВСЕХ чтениях имени сайта
    (кириллицу `names.readings` читает трояко). Пусто — не отличает.

    Правила (проверка GitHub 27.10 поймала три настоящих матча):
      1. смотрим только слова ПОСЛЕ первого общего: перед именем сайты пишут
         рубрику, турнир и спонсора («BKT EuroCup Basketbol Karşılaşması
         Bahçeşehir Koleji» у TRT, «Albi Mall Superliga Llapi» у ipko);
      2. клуб другой, только если СВОЁ слово после общего есть и у эталона:
         «Hajduk Čurug» против «Hajduk Split», «Μάντσεστερ Γιουνάιτεντ»
         против «Manchester Basketball». Эталон пишет просто «PAOK», а сайт
         добавил город («PAOK Thessaloni») — это уточнение, не другой клуб;
      3. ни одно слово не общее — судить не по чему, пусто."""
    if not site or _NO_VOWELS_RE.search(site):
        return ""
    readings = [r.split() for r in names.readings(site)]
    mine = {w for words in readings for w in words}
    their_readings = [r.split() for s in spellings if s for r in names.readings(s)]
    theirs = {w for words in their_readings for w in words}
    if not theirs or not any(_after_common(words, mine) for words in their_readings):
        return ""                                               # правило 2
    found = ""
    for words in readings:
        odd = _after_common(words, theirs)
        if not odd:
            return ""
        found = found or odd[0]
    return found


def _after_common(words: list[str], other: set[str]) -> list[str]:
    """Слова имени ПОСЛЕ первого слова, похожего на одно из `other`, сами ни
    на одно из `other` не похожие (от `ODD_WORD_MIN` букв, не числа).
    Общего слова нет — пусто (`odd_word`, правила 1 и 3)."""
    known = [any(_same_word(w, t) for t in other) for w in words]
    if True not in known:
        return []
    start = known.index(True) + 1
    return [w for w, ok in zip(words[start:], known[start:])
            if not ok and len(w) >= ODD_WORD_MIN and not w.isdigit()]


def flag_disputed(game: dict, ref: dict) -> bool:
    """Книга 144: с меткой эталона у игры спорят буквы — пара игры не похожа
    на запись эталона ни целиком (`BRIDGE_FLOOR`), ни лучшей стороной
    (`BRIDGE_BEST`). Смотрим В ОБОИХ порядках сторон: сайт, который пишет
    пару наоборот («Baylor - Texas» при эталонном «Texas - Baylor» —
    американская запись «гости — хозяева»), показывает тот же матч (правило
    Н1 книги 120). До правки сравнение шло только по местам, и у #10267
    метка снималась и ставилась заново при каждой заливке — 18 раз за два
    дня (журнал сервера 15.11)."""
    turned = dict(game, home=game.get("away") or "", away=game.get("home") or "")
    return not any(_pair_score(g, ref) >= BRIDGE_FLOOR or _best_side(g, ref) >= BRIDGE_BEST
                   for g in (game, turned))


def _flip_reversed(game: dict, near: list) -> dict | None:
    """Книга 120, правило Н1: сайт записал пару НАОБОРОТ.

    Случай #10237 (14.11): movistarplus.es подписал матч «Inglaterra -
    España», у эталона — «Spain - England». Сверка сравнивает стороны по
    местам (первую с первой, вторую со второй), поэтому свой матч набрал 33,
    а чужой «Finland - San Marino» по похожести букв — 85 и стал «явным
    лидером»: 34 строки каналов уехали к чужой игре. Правила:
      1. зовём, только когда по местам ни одна пара эталона не сошлась;
      2. переставляем стороны игры и ищем пары эталона, сошедшиеся твёрдо
         (`SURE`);
      3. такая пара ровно одна — это тот же матч: стороны игры ПЕРЕСТАВЛЯЕМ
         по эталону (дальше всё — словарь, витрина — идёт по местам) и
         ставим пометку `REVERSED`;
      4. ни одной или несколько — игру не трогаем.
    Заглушку («TBC») не переставляем. Возвращает найденную пару эталона."""
    home, away = game.get("home") or "", game.get("away") or ""
    if not home or not away or names.is_placeholder(home) or names.is_placeholder(away):
        return None
    turned = dict(game, home=away, away=home)
    hits = [r for r, _ in near if _pair_score(turned, r) >= SURE]
    if len(hits) != 1:
        return None
    game["home"], game["away"] = away, home
    game[REVERSED] = True
    return hits[0]


def dictionary_disputes(game: dict, ref: dict) -> str:
    """Книга 120, правило Н2 — «стена словаря»: буквы не могут назначить
    команде, которую словарь знает твёрдо, ДРУГУЮ команду.

    «Inglaterra» словарь знает как England; пара эталона «Finland - San
    Marino» похожа буквами, но England — не Finland. Правила:
      1. сторона игры известна словарю (`names.known_team`: страна из
         справочника или подтверждённое имя);
      2. её имя по словарю НЕ сходится со стороной эталона на том же месте
         (`names.same_team`, английское имя и местные написания эталона);
      3. тогда пара спорит со словарём — решением программы (мост, явный
         лидер, твёрдая сторона, возрастной кандидат) её принимать нельзя.
    Словарь стороны не знает — стена молчит: для неё и нужны эти решения.
    Возвращает причину словами или пустую строку."""
    for side in ("home", "away"):
        mine = game.get(side) or ""
        known = names.known_team(mine)
        if not known:
            continue
        theirs = [ref.get(side) or ""]
        theirs += [pair[0 if side == "home" else 1] for pair in _sides(ref, "lat")]
        if any(t and names.similarity(known, t) >= SURE for t in theirs):
            continue
        return (f"словарь знает «{mine}» как {known}, а у эталона на этом месте "
                f"«{ref.get(side)}»")
    return ""


def _clear_leader(game: dict, best: dict, best_score: int,
                  near: list) -> bool:
    """Лидер без лиги, но без сомнений: одна сторона узнана твёрдо
    (`BRIDGE_BEST`), буквы в целом не спорят (`BRIDGE_FLOOR`), и следующий
    кандидат в окне отстаёт не меньше чем на `BRIDGE_GAP`. Когда сторона
    совпала ИДЕАЛЬНО (100 — само имя эталона либо словарный алиас),
    достаточно половины отрыва: `סווי ריאנג` = Svay Rieng давал паре 60 и
    отрыв 16 — матч Мачиды оставался ивритом (#2228, владелец 12.09).

    Книга 155: не теннис и не пара игроков (`_players`) — как у соседних
    правил одной стороны (`_one_side_enough`, `_firm_side_bridge`): игрок в
    один день стоит и в одиночке, и в паре, и одиночный «Κρίστιαν Χάρισον —
    Κέβιν Κράβιτς» сводился с парным «Harrison C./Skupski N. — Krawietz
    K./Puetz T.» того же часа. Теннис по одной стороне сводит только своё
    правило — `tennis_one_side` (книга 141)."""
    if _players(game, best):
        return False
    side = _best_side(game, best)
    if best_score < BRIDGE_FLOOR or side < BRIDGE_BEST:
        return False
    второй = max((_pair_score(game, r) for r, _ in near if r is not best),
                 default=0)
    нужен = BRIDGE_GAP // 2 if side >= 100 else BRIDGE_GAP
    return best_score - второй >= нужен


def _pair_score(game: dict, ref: dict) -> int:
    """Похожесть пары с записью эталона: сперва английское написание, и
    только если его не хватило — местные той же письменности."""
    # категории не смешиваем: взрослая пара НЕ равна юношеской или женской
    # той же вывески — «Bayern - Bodo/Glimt» цеплял юношескую метку
    # «Bayern U19 - Bodo/Glimt U19» и уезжал на её время (кейс #918, 05.09)
    # Пол и возраст берём и из названия турнира — у части сайтов они видны
    # только там. А «вторая команда» (B/II/2) читается ТОЛЬКО по именам:
    # болгарское «Шампионска лига на Азия 2» — второй по силе турнир, а не
    # дубль клуба, и матч Arkadag — Al-Muharraq не лёг на эталон, хотя обе
    # команды совпали на 100 (#2061, разбор владельца 10.09)
    моя, его = _categories(game, ref)
    # В теннисе буква пола в имени ничего не значит: эталон пишет игроков с
    # инициалом («Zheng W.», «Osuigwe W.» — это не «женская», а имя), пол
    # задаёт турнир. Стена по категории тут только мешала: «Kraus W» с
    # sportklub.hr не сходилась с «Kraus S.», а эталонная «Zheng W.» — ни с
    # одним сайтом (#4597, владелец 04.10). Возраст сравниваем как раньше
    if (game.get("sport") or "") == "T":
        моя = [m for m in моя if m != "W"]
        его = [m for m in его if m != "W"]
    if моя != его:
        return 0
    # Соперник ещё не назван («España — TBC» у movistarplus за день до
    # жеребьёвки): судим по известной стороне. Владелец 10.09: «эталон уже
    # знает вторую команду, игра должна была исправиться сама»
    пусто_дома = names.is_placeholder(game.get("home") or "")
    пусто_в_гостях = names.is_placeholder(game.get("away") or "")
    if пусто_дома != пусто_в_гостях:
        known = game["away"] if пусто_дома else game["home"]
        best = max(names.similarity(known, ref.get("home") or ""),
                   names.similarity(known, ref.get("away") or ""))
        for h, a in _sides(ref, _script(known)):
            best = max(best, names.similarity(known, h),
                       names.similarity(known, a))
        return best
    score = min(names.similarity(game["home"], ref.get("home") or ""),
                names.similarity(game["away"], ref.get("away") or ""))
    if score >= SURE:
        return score
    for h, a in _sides(ref, _script(f"{game['home']} {game['away']}")):
        score = max(score, min(names.similarity(game["home"], h),
                               names.similarity(game["away"], a)))
        if score >= SURE:
            break
    return score


def fill_placeholder(game: dict, ref: dict) -> bool:
    """Заменить «TBC» именами пары из эталона. Заглушку в словарь не пишем —
    настоящий соперник просто встаёт на её место в самой игре, и следующая
    склейка сводит две строки канала (студия и матч) в одну."""
    пусто_дома = names.is_placeholder(game.get("home") or "")
    пусто_в_гостях = names.is_placeholder(game.get("away") or "")
    if пусто_дома == пусто_в_гостях:
        return False
    known = game["away"] if пусто_дома else game["home"]
    дома, в_гостях = ref.get("home") or "", ref.get("away") or ""
    # известная сторона могла стоять у эталона второй — тогда и пару меняем
    if names.similarity(known, в_гостях) > names.similarity(known, дома):
        дома, в_гостях = в_гостях, дома
    game["home"], game["away"] = дома, в_гостях
    return True


def learn_by_id(conn: sqlite3.Connection, reference: list[dict]) -> tuple[int, int]:
    """Этап 6е, A2: местные написания эталона → английские, по `fs_id`,
    без порогов — это один и тот же матч на одном и том же сайте.
    Возвращает (команд, лиг) — сколько НОВЫХ алиасов легло в библиотеку;
    уже известные пропускаются, чтобы не гонять тысячи записей каждый день."""
    known_teams = {(r["alias"], r["lang"]) for r in conn.execute(
        "SELECT alias, lang FROM team_aliases")}
    known_leagues = {(r["alias"], r["lang"]) for r in conn.execute(
        "SELECT alias, lang FROM league_aliases")}
    teams = leagues = 0
    for r in reference:
        en_home = (r.get("home") or "").strip()
        en_away = (r.get("away") or "").strip()
        en_league = (r.get("league") or "").strip()
        for lang, pair in (r.get("names") or {}).items():
            if not (isinstance(pair, (list, tuple)) and len(pair) == 2):
                continue
            for local, en in ((str(pair[0]).strip(), en_home),
                              (str(pair[1]).strip(), en_away)):
                # книга 227: незнакомая пометка итога за кодом страны («…
                # (Esp) ABANDONED») — не угадываем и не учим: строка в книгу
                # знаний (`app/etalon_status.py`, С4)
                tail = local and en and (etalon_status.unknown_tail(local)
                                         or etalon_status.unknown_tail(en))
                if tail:
                    dictionary.note_error(conn, local, dictionary.ETALON_STATUS,
                                          lang=lang, truth=en, note=tail)
                    continue
                if not local or not en or local == en \
                        or (local, lang) in known_teams:
                    continue
                # зеркало изредка отдаёт пару в обратном порядке: «Congo U20»
                # лежало алиасом Gabon U20, а «Gabon U20» — Congo U20, на шести
                # языках (найдено сверкой с живым словарём 12.11, книга 104).
                # Написание одной страны алиасом другой не становится — та же
                # стена, что у сверки (`_learnable`)
                if _other_country(local, en):
                    continue
                dictionary.remember_team(conn, local, en, lang=lang)
                # книга 226: из пары эталона — ещё и игроки по одному
                dictionary.remember_players(conn, local, en, lang=lang, trusted=True)
                known_teams.add((local, lang))
                teams += 1
        for lang, league in (r.get("leagues") or {}).items():
            league = (league or "").strip()
            if not league or not en_league or league == en_league \
                    or (league, lang) in known_leagues:
                continue
            dictionary.remember_league(conn, league, en_league,
                                       sport=r.get("sport"), lang=lang)
            known_leagues.add((league, lang))
            leagues += 1
    conn.commit()
    return teams, leagues


def align(games: list[dict], reference: list[dict],
          league_names: dict[str, str] | None = None,
          label_countries: dict[str, str] | None = None) -> dict:
    """Сопоставляет игры с эталоном. Возвращает
    {"sure": [(game, ref, score)], "ask": [...], "missed": [game, ...]}.

    `league_names` — словарь лиг из библиотеки (алиас → канон): у ивритских
    игр лига записана ивритом («הליגה ההולנדית»), и без перевода мост
    «лига + время» её с эталонной `NETHERLANDS: Eredivisie` не сведёт.

    Пара «уверенная» со счётом букв ниже `SURE` — решение ПРОГРАММЫ, не
    букв. Такая игра получает пометку `game["канон_как"]` (причина), и
    `apply` учит её слабую сторону через очередь «Названия» с ответом
    «ответила программа». Решения программы:

      1. мост «та же лига + то же время» (`il_pick`) — `HOW_BRIDGE`;
      2. одинокий возрастной кандидат — `HOW_AGED`;
      3. явный лидер без лиги (`_clear_leader`) — `HOW_LEADER`;
      4. вторая сторона твёрдо, лига и время сошлись
         (`_firm_side_bridge`; и там, где мост дал бы «с сомнением» или
         «мимо») — `HOW_FIRM`;
      5. теннис: один игрок узнан твёрдо, матч в окне эфира у него один,
         второй игрок не спорит (`tennis_one_side`, книга 141) —
         `HOW_TENNIS`. Стороны, записанные наоборот, переставляются по
         эталону, как в правиле Н1;
      6. последним ходом, только для игр «мимо» и «с сомнением»: одна
         сторона твёрдо, матч в окне эфира у неё один, вид спорта и страна
         лиги те же (`_firm_side_minute`, книга 192) — `HOW_MINUTE`;
      7. там же, если правило 6 промолчало: сайт спутал соперника с похожим
         по имени клубом (`_rival_mixup`, книга 193) — `HOW_MIXUP`; слабую
         сторону словарь при этом не учит;
      8. там же, если промолчали правила 6 и 7: пара на письме без гласных
         (арабское, иврит), в окне эфира у эталона один матч её лиги, буквы
         обеих сторон на него похожи (`_lone_in_air`, книга 199) —
         `HOW_AIR`.

    Пары ≥ `SURE` — решение букв, пометки нет.

    `label_countries` — страна подписи лиги (`dictionary.
    league_label_countries`), нужна только правилу 6; её передают заливка
    (`games_import.py`) и сведение (`canon_backfill.py`)."""
    by_sport: dict[str, list] = {}
    for r in reference:
        start = _parse(r.get("start_kyiv") or "")
        if start and r.get("home") and r.get("away"):
            # старый эталон без поля sport — футбольный
            by_sport.setdefault(r.get("sport", "F"), []).append((r, start))

    out = {"sure": [], "ask": [], "missed": []}
    for game in games:
        # пометка прошлого прогона (та же игра сопоставляется не раз —
        # `canon_backfill`) не должна пережить новое решение
        game.pop("канон_как", None)
        game.pop(RIVAL_DOUBT, None)
        ref = by_sport.get(game.get("sport") or "", [])
        if not ref:
            continue                      # вида спорта нет в эталоне
        start = _parse(game.get("start_kyiv") or "")
        if start is None:
            continue
        # турнир в переводе словаря — для пола и возраста (`_league_marks`)
        canon_league = (league_names or {}).get(
            (game.get("league") or "").strip(), "")
        if canon_league and not game.get("league_canon"):
            game["league_canon"] = canon_league
        near = [(r, s) for r, s in ref if abs(start - s) <= WINDOW]
        best, best_score = None, -1
        for r, _ in near:
            score = _pair_score(game, r)
            if score > best_score:
                best, best_score = r, score
        if best_score < SURE:
            # Н1 (книга 120): по местам не сошлось — не записал ли сайт пару
            # наоборот; если да, стороны игры уже переставлены по эталону
            turned = _flip_reversed(game, near)
            if turned is not None:
                best, best_score = turned, _pair_score(game, turned)
        # книга 141: теннис — буквы пару не узнали, а один из игроков узнан
        # твёрдо и матч в это время у него один. Раньше прочих решений
        # программы: условия строже, чем у моста по лиге и «явного лидера»
        if best_score < SURE and (game.get("sport") or "") == "T":
            tennis = tennis_one_side(game, near, start)
            if tennis is not None:
                pick, flipped = tennis
                if flipped:
                    game["home"], game["away"] = game["away"], game["home"]
                    game[REVERSED] = True
                _sure(out, game, pick, SURE, HOW_TENNIS)
                continue
        lone = LONE
        if (best_score < SURE
                and _script(f"{game['home']} {game['away']}") == "he"):
            lone = LONE_HE
            # Мост «лига + время» (6е): игра израильская — пару ей ищем
            # ТОЛЬКО среди израильских матчей эталона, к иностранным буквы
            # иврита не подпускаем. Эталон матч не знает — игра уходит в
            # missed, а не к ложному соседу по времени.
            # израильский клуб в ЕВРОКУБКЕ — не израильская игра: «הפועל חולון
            # — שולה באסקט» (Лига чемпионов по баскетболу) уходила в
            # израильский мост, там кандидатов нет — и в missed, не дойдя до
            # общего моста по лиге (#4306, 01.10). Лигу переводит словарь:
            # перевелась и не израильская — идём общим путём
            known = (league_names or {}).get(
                (game.get("league") or "").strip(), "")
            foreign = bool(known) and not known.upper().startswith("ISRAEL")
            if looks_israeli(game) and not foreign:
                il = [r for r, _ in near
                      if (r.get("league") or "").upper().startswith("ISRAEL")]
                if il:
                    pick, verdict = il_pick(game, il)
                    firm = None if verdict == "sure" \
                        else _firm_side_bridge(game, near, league_names)
                    if verdict == "sure":
                        _sure(out, game, pick, SURE, HOW_BRIDGE)
                    elif firm is not None:
                        _sure(out, game, firm, SURE, HOW_FIRM)
                    elif verdict == "ask":
                        _ask(out, game, pick, LONE_HE)
                    else:
                        out["missed"].append(game)
                    continue
                league = (game.get("league") or "").strip()
                if league.upper().startswith("ISRAEL") or _IL_HE.search(league):
                    # лига прямо израильская, но эталон матча не знает
                    out["missed"].append(game)
                    continue
                # израильские тут только клубы (евроматч Маккаби, женские
                # лиги) — обычный путь по буквам
            # Тот же мост «лига + время» для НЕизраильских ивритских игр:
            # sport5 показывает Бундеслигу и Кубок Либертадорес ивритом, а
            # лига у игры уже каноническая (её перевёл словарь лиг). Пару
            # ищем среди матчей эталона ТОЙ ЖЕ лиги в окне: единственный —
            # это он, несколько — буквы решают между ними (дочистка 06.09).
        # Мост «та же лига + то же время» — для ЛЮБОГО языка (владелец 10.09:
        # «нужно, чтоб всё проходило через алгоритм, даже если появляется
        # новый язык»). Раньше сюда пускали только иврит, и греческие,
        # литовские, испанские, чешские имена оставались на витрине как на
        # сайте: `זוולה — פיינורד` = Zwolle — Feyenoord набирает 66 из 85 и
        # своего матча в эталоне не получал, хотя тот стоял в той же лиге и в
        # ту же минуту.
        if best_score < SURE:
            in_league = (game.get("league") or "").strip()
            in_league = (league_names or {}).get(in_league, in_league)
            if in_league:
                cat = _bridge_category(game, in_league)
                core = _league_core(in_league)
                same = [r for r, _ in near
                        if _league_core(r.get("league")) == core
                        and names.pair_category(r.get('home'),
                                                r.get('away')) == cat]
                if same:
                    pick, verdict = il_pick(game, same, same_league=True)
                    # израильскому мосту единственного кандидата хватает, а
                    # тут лиги континентальные: у Копа Судамерикана в окне
                    # может стоять единственный, но ЧУЖОЙ матч («Санта Фе -
                    # Васко» клеился к Santos - Atletico-MG, 06.09) — буквы
                    # обязаны хотя бы не спорить
                    if pick is not None and _pair_score(game, pick) < BRIDGE_FLOOR \
                            and not _one_side_enough(game, pick):
                        pick, verdict = None, ""
                    # мост не решил («с сомнением» или «мимо»), а одна сторона
                    # узнана твёрдо и такой кандидат в лиге один — правило (д)
                    firm = None if verdict == "sure" \
                        else _firm_side_bridge(game, near, league_names)
                    if verdict == "sure":
                        _sure(out, game, pick, SURE, HOW_BRIDGE)
                    elif firm is not None:
                        _sure(out, game, firm, SURE, HOW_FIRM)
                    elif verdict == "ask":
                        _ask(out, game, pick, LONE_HE)
                    else:
                        out["missed"].append(game)
                    continue
        # Одинокий ВОЗРАСТНОЙ кандидат (владелец 22.09, #3037): сетка пишет
        # «Srbija - Bugarska» без возраста, а эталон в ту же минуту знает
        # единственный «Serbia U19 - Bulgaria U19» — арена возраст просто
        # не пишет. Принимаем канон эталона ЦЕЛИКОМ (имена с возрастом,
        # лига): потерянный возраст хуже лишнего (правило проекта, как с W).
        # Строгости, чтобы не повторить чужую граблю «сомнительное берёт
        # только время»: у нашей игры возраста нет, у кандидата он у ОБЕИХ
        # команд, имена без возраста сходятся на SURE, окно узкое (сетки
        # сборных время держат точно), кандидат такой в окне один.
        if best_score < SURE and not names._AGE_RE.search(
                f"{game.get('home') or ''} {game.get('away') or ''}"):
            aged = []
            for r, s in near:
                if abs(start - s) > timedelta(minutes=30):
                    continue
                home_ref = (r.get("home") or "").strip()
                away_ref = (r.get("away") or "").strip()
                bare_home = " ".join(names._AGE_RE.sub(" ", home_ref).split())
                bare_away = " ".join(names._AGE_RE.sub(" ", away_ref).split())
                if bare_home == home_ref or bare_away == away_ref:
                    continue          # возраст не у обеих — не наш случай
                if _pair_score(game, dict(r, home=bare_home,
                                          away=bare_away)) >= SURE:
                    aged.append(r)
            if len(aged) == 1:
                _sure(out, game, aged[0], SURE, HOW_AGED)
                continue
        if best is None:
            out["missed"].append(game)
        elif best_score >= SURE:
            _sure(out, game, best, best_score)
        elif (pair := _country_pair(game)) and not any(
                _country_pair(r) == pair for r, _ in near):
            # книга 103: сайт назвал две сборные, а матча между ними у эталона
            # в окне нет. Обе стороны читаются твёрдо — «слабой» стороны, на
            # которую рассчитаны правила ниже («явный лидер», «с сомнением»),
            # тут нет: игра остаётся как на сайте («мимо»). Если одна из
            # сборных в эту минуту играет у эталона с другим соперником
            # (правило (е)) — игра получает пометку для витрины
            slip = _rival_slip(game, near, start)
            if slip is not None:
                game[RIVAL_DOUBT] = f"{slip.get('home')} - {slip.get('away')}"
            out["missed"].append(game)
        elif _clear_leader(game, best, best_score, near):
            # Лиги нет, но одна команда узнана твёрдо, а соперники в окне
            # далеко позади: `לברקוזן W` = Bayer Leverkusen W (83), вторая
            # сторона на иврите читается хуже (66), а другого такого матча в
            # этот час нет. Раньше тут выручал мост по лиге, но ивритское
            # «женский футбол» лигой больше не считается — и #1793 остался
            # без перевода (разбор владельца 11.09)
            _sure(out, game, best, SURE, HOW_LEADER)
        elif (firm := _firm_side_bridge(game, near, league_names)) is not None:
            # лига есть, но мост её кандидатов не отобрал (категория по
            # ярлыку лиги) — одна сторона твёрдо, кандидат в лиге один
            _sure(out, game, firm, SURE, HOW_FIRM)
        elif best_score >= (lone if len(near) == 1 else SURE - 15):
            _ask(out, game, best, best_score)
        else:
            out["missed"].append(game)
    # книга 192: последний ход — «одна сторона твёрдо, та же минута и страна»
    _minute_pass(out, by_sport, league_names, label_countries)
    return out


def _sure(out: dict, game: dict, ref: dict, score: int, how: str = "") -> None:
    """Уверенная пара — только если лига эталона той же страны, что и
    лига игры по словарю (`foreign_league`). Уверенная пара пишет НАВСЕГДА:
    алиасы команд и лиги в словарь, метку `fs:`, время. Буквам иврита
    этого мало: «בולאזאק — רואן» (французский баскетбол, записан футболом)
    при единственном кандидате в окне становилась уверенной парой с чешским
    футболом «Velke Hamry — Brozany» (одна сторона 85, `_clear_leader`), и
    словарь выучил бы «רואן» = «Brozany» (разбор 06.10). Лига другой страны —
    другая игра: в «мимо».

    `how` — причина, если решили не буквы, а правило программы (`HOW_*`):
    ложится в `game["канон_как"]`, если там ещё пусто (см. `align`).

    Н2 (книга 120): решение программы (`how`), которое спорит со словарём
    (`dictionary_disputes`), не принимается — игра остаётся как на сайте."""
    if how and how != HOW_LETTERS and dictionary_disputes(game, ref):
        out["missed"].append(game)
        return
    if foreign_league(game, ref):
        # книга 095 (#9362): сайт подписал St. Gallen — Lugano «Чемпионат
        # Дании. Superliga», словарь честно перевёл в DENMARK, и верный матч
        # эталона (SWITZERLAND: Super League) уходил в «мимо» по правилу
        # 06.10. То правило — для букв, которые сомневаются (85/72 у
        # иврита); когда ОБЕ команды сошлись твёрдо (`FIRM_SIDE`) и решали
        # буквы, а не мост, подпись сайта — ошибка сайта, матч тот самый:
        # лига у игры — по эталону (`reference_league`), ярлык не учится
        if not how and label_wrong(game, ref):
            game["канон_как"] = HOW_LETTERS
            out["sure"].append((game, ref, score))
        else:
            out["missed"].append(game)
    else:
        if how and not game.get("канон_как"):
            game["канон_как"] = how
        out["sure"].append((game, ref, score))


def _ask(out: dict, game: dict, ref: dict, score: int) -> None:
    """Пара «с сомнением» — только когда эталон похож на НАШУ игру под
    другим написанием. Другая игра того же часа (`other_game`) идёт в
    «мимо», а не в «с сомнением»: «с сомнением» прятало игру от сверки
    задним числом — `canon_backfill` ищет вид спорта по эталону только у
    «мимо». Баскетбольная «נאנסי — פריז» (лига FRANCE: LNB, а записана
    футболом) держалась за испанский футбол «San Ignacio — Pasaia» и не
    доходила до своего «Nancy — Paris» (100 в баскетболе; прогон 24.09,
    разбор 06.10)."""
    if other_game(game, ref):
        out["missed"].append(game)
    else:
        out["ask"].append((game, ref, score))


_SEPS = (" - ", " – ", " — ")

#: заголовок сетки несёт лигу перед двоеточием и тур после запятой:
#: «ליגה צרפתית: פריז - שטרסבורג, מחזור 5», «Super League 7. Runde,
#: Grasshopper – FC Zürich». Без чистки в словарь ложились «ארצו, מחזור 3»
#: и «ליגה לאומית בכדורגל: הפועל עכו» (пакет C, 14.09). В голове дефиса нет:
#: «Arsenal - Chelsea: live» — это уже пара, её не режем
_TITLE_HEAD = re.compile(r"^[^:\-–—]{2,80}:\s+")
_ROUND_WORDS = r"(?:\d|מחזור|שלב|סיבוב|גמר|round|runde|jornada|giornata|kolo)"
_ROUND_HEAD = re.compile(rf"^[^,\-–—]*{_ROUND_WORDS}[^,\-–—]*,\s+", re.I)
_TITLE_TAIL = re.compile(rf"\s*,\s*[^,]*{_ROUND_WORDS}[^,]*$", re.I)
#: весь матч в одном написании: «EVERTON X WOLVERHAMPTON» (sporttv.pt).
#: Дефис сюда не входит — он бывает в имени клуба: «Ζλάτε Μόραφτσε -
#: Βράμπλε» = Z. Moravce-Vrable. Одиночная «v» — «vs» только перед именем
#: соперника: слово от 3 знаков («Everton v Wolves») или короткое, за
#: которым есть ещё слово («Rangers v St Mirren»). Голландская пометка
#: женской сборной тоже « V » («Marokko V WO» = Morocco W WO, 08.10), но
#: за ней либо конец, либо одинокий короткий ярлык эталона («WO»)
_VERSUS = re.compile(r"\s(?:x|vs\.?)\s|\sv\s+(?=\S{3}|\S{1,2}\s+\S)", re.I)


def bare_title(title: str) -> str:
    """Заголовок без лиги впереди и тура в конце."""
    title = _ROUND_HEAD.sub("", _TITLE_HEAD.sub("", (title or "").strip()))
    return _TITLE_TAIL.sub("", title).strip()


def _one_team(mine: str, canon: str) -> bool:
    """В написании один клуб, а не весь матч: «EVERTON X WOLVERHAMPTON»
    ложилось алиасом Everton (пакет C, 14.09)."""
    return not (_VERSUS.search(mine) and not _VERSUS.search(canon))


# ── Книга 203: пара в кавычках — кавычка стоит на границе имени (К6) ─────────
#
# trt.net.tr берёт в кавычки всю пару: «FA Cup 2. Tur Futbol Karşılaşması
# "Salisbury - Blackpool"», «TFF 1.LİG " Fatih Karagümrük A.Ş - Van Spor
# Futbol Kulubü "». Тире пары режет заголовок внутри кавычек: у хозяев
# остаётся открывающая кавычка без пары, у гостей — закрывающая. Делителей
# заголовка перед именем нет, и в словарь ложилось «Tur Futbol Karşılaşması
# Salisbury» (предел книги 197). Правило:
#   К6. у хозяев непарная кавычка (всего кавычек в стороне нечётное число)
#       стоит ПЕРЕД словом, у гостей — ПОСЛЕ слова: имя хозяев — всё после
#       неё, имя гостей — всё до неё. Нужны обе сразу.
# Не трогаем: кавычки парами в каждой стороне («"Спартак" - "Динамо"
# (Москва)», «Nantero "92" - …»); кавычку внутри слова — ивритское сокращение
# («מכבי פ"ת», «הפועל ת"א»); закрывающую у хозяев и открывающую у гостей
# («Trabzonspor" - Vilniaus "Rytas» — опечатка сайта, границ имён не даёт).
_QUOTES = "«»“”„\""


def _quote_cut(side: str, home: bool) -> int:
    """К6: место непарной кавычки-границы в стороне заголовка, иначе −1.
    `home` — ищем открывающую (последнюю, перед словом), иначе закрывающую
    (первую, после слова)."""
    marks = [i for i, ch in enumerate(side) if ch in _QUOTES]
    if len(marks) % 2 == 0:
        return -1
    i = marks[-1] if home else marks[0]
    near = side[i - 1:i] if home else side[i + 1:i + 2]     # сосед со стороны заголовка
    name = side[i + 1:] if home else side[:i]
    if (near and (near.isalnum() or near == "_")) or not name.strip():
        return -1
    return i


def quoted_sides(h: str, a: str) -> tuple[str, str]:
    """Стороны пары, взятой в кавычки целиком (К6), — без заголовка вокруг;
    кавычки не те — стороны как были."""
    i, j = _quote_cut(h, True), _quote_cut(a, False)
    return (h[i + 1:], a[:j]) if i >= 0 and j >= 0 else (h, a)


def _entry_pairs(game: dict):
    """Написания пары в сырых строках сайтов — (сайт, хозяева, гости): именно
    они придут и завтра, поэтому алиасы вяжем и к ним, а не только к
    склеенному имени игры."""
    for e in game.get("entries", []):
        title = bare_title(e.get("raw_title") or "")
        for sep in _SEPS:
            if sep in title:
                h, _, a = title.partition(sep)
                h, a = quoted_sides(h, a)                                   # К6
                if 0 < len(h.strip()) <= 60 and 0 < len(a.strip()) <= 60:
                    yield e.get("source") or "", h.strip(" «»\"'."), a.strip(" «»\"'.")
                break


def _entry_sides(game: dict):
    """То же без сайта — (хозяева, гости)."""
    for _source, h, a in _entry_pairs(game):
        yield h, a


# ── Книга 197: кусок заголовка в написании стороны ──────────────────────────
#
# `_entry_sides` режет сырой заголовок по тире пары, и вместе с именем в
# сторону попадает то, что стояло в заголовке до хозяев и после гостей:
# «Ποδόσφαιρο | Superbet League 2 | Νίκη Βόλου – Μαρκό | 14η Αγωνιστική»
# (ert.gr) давало «написания» «Ποδόσφαιρο | Superbet League 2 | Νίκη Βόλου» и
# «Μαρκό | 14η Αγωνιστική». Похожесть считает по словам, лишние слова ей не
# мешают — куски ложились в словарь команд навсегда и с каждым туром новые
# (замер 06.12: около 1300 записей, 20 сайтов). Правила:
#   К1. сторона режется на куски делителями заголовка: черта « | », а также
#       точка, запятая, точка с запятой перед пробелом. Кавычки на краю слова
#       — не часть имени и не делитель («14 тур. «Лацио»). Перед скобкой
#       делителя нет: страна и пометка в скобках остаются при имени («Eto N.
#       (Япо)»);
#   К2. точка — часть имени, а не делитель, в трёх случаях:
#       (а) перед ней сокращение с точкой внутри: «F.C. Südtirol», «א.ס.
#           אשקלון», «U.N.A.M. U21»;
#       (б) само имя команды (у эталона или у игры) пишется с точкой: «St.
#           Pauli», «Sepsi Sf. Gheorghe», «Oktay R. K.» — тогда точки в этой
#           стороне не режут вовсе;
#       (в) она отрезала бы одно короткое слово (до `ABBR_MAX` букв): «B.
#           Dortmund», «Din. Moskova», «1. FC Köln», «Olymp. Marseille»;
#   К3. имя хозяев стоит в КОНЦЕ своей стороны, имя гостей — в НАЧАЛЕ своей:
#       берётся самый короткий набор кусков с этого края, который читается
#       как команда эталона (`_reads_as` — та же проверка, что была);
#   К4. ни один набор не читается — из этой стороны ничего не учим;
#   К5. найденное написание намного длиннее имени команды (на `LONG_WORDS`
#       слов и `LONG_CHARS` знаков против самого длинного из имён эталона и
#       игры) — заголовок слитно («TRENDYOL 1.LİG FUTBOL KARŞILAŞMASI 17.HAFTA
#       BURSASPOR»), в словарь не идёт.
# Пределы: короткое слово вида спорта или лиги с точкой прямо перед именем
# («НБА. Бостон», «Tenis. Sparta») и заголовок слитно короче порога К5 («Tur
# Futbol Karşılaşması Salisbury») остаются, как были. Пару, взятую в кавычки
# целиком, заголовок не портит — её стороны чистит К6 книги 203 (выше).
_CHUNK_SEP = re.compile(r"(\s+\|\s*|\s*\|\s+|(?<=\S)[.,;]\s+(?!\())")
_EDGE_QUOTES = re.compile("(?<!\\S)[«»“”„\"]+|[«»“”„\"]+(?!\\S)|[«»“”„\"]+(?=[.,;]\\s)")
#: имя пишется с точкой: «St. Pauli», «Eto N.», «B. Monchengladbach»
_DOTTED = re.compile(r"\w\.(?:\s|$)|\.\w")
#: сокращение — слово перед точкой не длиннее этого («Olymp. Marseille»)
ABBR_MAX = 5
LONG_WORDS, LONG_CHARS = 3, 18


def _chunks(side: str, dots: bool = True) -> list[tuple[str, str]]:
    """Сторона заголовка по кускам (К1): пары «кусок, делитель после него».
    `dots=False` — точки в этой стороне не режут (К2б). Точка после
    сокращения с точкой внутри не режет никогда (К2а)."""
    text = " ".join(_EDGE_QUOTES.sub("", side or "").split())
    parts = _CHUNK_SEP.split(text) + [""]
    out: list[tuple[str, str]] = []
    glued = ""
    for chunk, sep in zip(parts[0::2], parts[1::2]):
        word = chunk.split()[-1] if chunk.split() else ""
        chunk = glued + chunk
        if sep.strip() == "." and (not dots or "." in word):
            glued = chunk + sep
            continue
        glued = ""
        if chunk.strip():
            out.append((chunk.strip(), sep))
    if glued.strip(" ."):                # точка-не-делитель осталась последней
        out.append((glued.strip(), ""))
    return out


def _reads_as(side: str, ref_name: str, game_name: str) -> bool:
    """Написание читается как команда эталона. Ивритскую строку с английским
    эталоном буквами не сверить — сверяем с ивритским же именем игры."""
    return (names.similarity(side, ref_name) >= SURE
            or (_script(side) == "he" and names.similarity(side, game_name) >= SURE))


def _abbr_cut(rest: list[tuple[str, str]]) -> bool:
    """К2в, хозяева: отрезалось бы одно короткое слово с точкой — сокращение
    в имени («B. Dortmund», «1. FC Köln»)."""
    if len(rest) != 1:
        return False
    text, sep = rest[0]
    return sep.strip() == "." and " " not in text and len(text) <= ABBR_MAX


def _abbr_head(part: list[tuple[str, str]], ref_name: str, game_name: str) -> bool:
    """К2в, гости: набор кончается точкой после слова в одну-две буквы —
    сокращение внутри имени; либо весь набор — одно короткое слово с точкой, и
    это не само имя команды, а его начало («Din. Moskova», «Olymp.
    Marseille»). Само имя —
    когда слов в имени команды не больше одного и слово читается как она
    («Марко. Прямая трансляция» = Marko)."""
    if part[-1][1].strip() != ".":
        return False
    if len(part[-1][0].split()[-1]) <= 2:
        return True                       # «Krásno n. Kysucou», «Asteras T. F»
    if len(part) != 1:
        return False
    text = part[0][0]
    if " " in text or len(text) > ABBR_MAX:
        return False
    words = min((len(n.split()) for n in (ref_name, game_name) if n), default=0)
    return not (words <= 1 and _reads_as(text, ref_name, game_name))


def _sized_runs(chunks: list[tuple[str, str]], last: bool, ref_name: str, game_name: str):
    """К3 с размером: «сколько кусков в наборе, сам набор»."""
    for size in range(1, len(chunks) + 1):
        part = chunks[len(chunks) - size:] if last else chunks[:size]
        rest = chunks[:len(chunks) - size] if last else chunks[size:]
        if (last and _abbr_cut(rest)) or (not last and rest and _abbr_head(part, ref_name, game_name)):
            continue                                                        # К2в
        run = ("".join(text + sep for text, sep in part[:-1]) + part[-1][0]).strip(" «»\"'.")
        if run and _reads_as(run, ref_name, game_name):
            yield size, run


def _name_runs(chunks: list[tuple[str, str]], last: bool, ref_name: str, game_name: str):
    """К3: наборы кусков с нужного края, которые читаются как команда, — от
    самого короткого. Ни одного (К4) — пусто."""
    for _, run in _sized_runs(chunks, last, ref_name, game_name):
        yield run


def _headline(side: str, ref_name: str, game_name: str) -> bool:
    """К5: написание намного длиннее имени команды — заголовок слитно."""
    words = max(len(ref_name.split()), len(game_name.split()))
    chars = max(len(ref_name), len(game_name))
    return len(side.split()) >= words + LONG_WORDS and len(side) >= chars + LONG_CHARS


def _title_run(side: str, last: bool, ref_name: str, game_name: str) -> str:
    """К1–К4: самый короткий набор кусков стороны с нужного края, который
    читается как команда; ничего не читается — пусто."""
    dots = not (_DOTTED.search(ref_name or "") or _DOTTED.search(game_name or ""))   # К2б
    return next(_name_runs(_chunks(side, dots), last, ref_name, game_name), "")


def title_name(side: str, last: bool, ref_name: str, game_name: str) -> str:
    """Имя команды из стороны сырого заголовка, правила К1–К5 книги 197.
    `last` — имя стоит в конце стороны (хозяева) или в начале (гости).
    Пусто — учить из этой стороны нечего."""
    run = _title_run(side, last, ref_name, game_name)
    return "" if run and _headline(run, ref_name, game_name) else run                 # К5


# ── Книга 207: кусок заголовка без делителя ──────────────────────────────────
#
# Находка 07.12: ipko.tv пишет «Futboll: Liga e Kampioneve Liverpoool - Porto»,
# trtspor.com.tr — «KADINLAR CUMHURBAŞKANLIĞI KUPASI BASKETBOL KARŞILAŞMASI
# FENERBAHÇE TARFİN-GALATASARAY…»: лига и слова заголовка стоят перед
# хозяевами БЕЗ делителя, и в словарь команд ложилось «Liga e Kampioneve
# Liverpoool», «Europa League Anderlecht», «…Basketbol Karşılaşması Fenerbahçe
# Tarfin» (предел книги 197). Пару ИГРЫ разбор от таких слов уже чистит
# общими правилами (книги 136, 157, 164) — учёба словаря из сырого заголовка
# ими не пользовалась. Правила (`learn_sides`, после К1–К4):
#   К7. сторона чистится теми же общими правилами разбора и в том же порядке:
#       (а) книга 157, `pipeline.tidy_sides`: пометка эфира в стороне
#           («Παναθηναϊκός (Ζ)») и слова стадии и тура на внешнем краю
#           («Ferencvárosi TC mérkőzés»);
#       (б) книга 164, `pipeline.league_off_sides`: подпись лиги от двух слов
#           на внешнем краю — из словаря лиг либо лига матча эталона («Europa
#           League Anderlecht», «La Liga Elche»). Полю лиги самой игры не
#           верим: сайт пишет в него и не лигу («Telekom Baskets»);
#       (в) книга 136, `pipeline.trim_by_book`: слова книги знаний (лишнее
#           перед хозяевами и после гостей), ставшие правилом;
#   К8. слово «матч» (раздел `match_word` файла `data/markers.json`) —
#       граница имени: у хозяев имя — всё ПОСЛЕ последнего такого слова, у
#       гостей — всё ДО первого («…Basketbol Karşılaşması Fenerbahçe Tarfin»
#       → «Fenerbahçe Tarfin»). Ищется на всех языках раздела, не только на
#       языке сайта: сайт показывает и чужие каналы (у албанского ipko.tv —
#       турецкий TRT Spor с турецкими заголовками, запись #317028);
#   К9. срез принят, только когда остаток читается как команда (`_reads_as`)
#       и среди срезанных слов нет слова из имени этой команды — ни у эталона
#       на всех его языках, ни у игры (`pipeline._in_name`, правило О10 книги
#       133). Иначе сторона остаётся, как была: «Liga de Quito» лигой не
#       режется, «Real Madrid» остаётся целым;
#   К10. К5 считается после среза: имя, с которого срезан заголовок, учится.
#       Но сторона, которая ДО среза была «заголовком слитно» (К5), учится,
#       только когда остаток — РОВНО имя команды (`pipeline._exactly`, правило
#       О9 книги 133: слов столько же, сколько в одном из её написаний, и
#       каждое сходится со своим). Срез бывает неполным: книга знаний знает
#       одно слово «Superliga», и от «Superliga e Turqise Corum» оставалось
#       «e Turqise Corum» — короче порога К5, но не имя.
# Сведение игр правила не трогают — `learn_sides` читает только учёба словаря
# (`apply`). Пределы: одиночное слово лиги перед именем («NBA Boston»; в
# словаре лиг есть лиги-города) и подпись лиги, которой нет ни в словаре, ни
# у игры, ни в книге знаний («Kupa e Skocise Hibernian»), остаются.
_MATCH_WORDS: dict = {}


def _fold(word: str) -> str:
    """Слово для сравнения без регистра; турецкие «I/ı/İ» — одна буква."""
    return (word or "").casefold().replace("ı", "i").replace("̇", "")


def match_words() -> dict[str, frozenset]:
    """К8: слова «матч» → языки (раздел `match_word` словаря меток; ключ
    кучки — языки через пробел). Файла или раздела нет — пусто."""
    if not _MATCH_WORDS:
        import json
        from pathlib import Path
        file = Path(__file__).resolve().parent.parent / "data" / "markers.json"
        try:
            section = json.loads(file.read_text(encoding="utf-8")).get("match_word") or {}
        except (OSError, ValueError):
            section = {}
        for key, words in section.items():
            if key.startswith("_") or not isinstance(words, list):
                continue
            for word in words:
                w = _fold(word)
                _MATCH_WORDS[w] = _MATCH_WORDS.get(w, frozenset()) | frozenset(key.split())
        _MATCH_WORDS.setdefault("", frozenset())            # прочитано, даже если пусто
    return _MATCH_WORDS


def match_cut(side: str, last: bool, langs=None) -> str:
    """К8: сторона без слов заголовка по слову «матч». `last` — хозяева (имя
    после последнего слова), иначе гости (имя до первого). `langs` — языки
    сайта; None — сайт неизвестен, годятся слова всех языков. Слова нет или
    от стороны ничего не осталось бы — сторона как была."""
    table = match_words()
    words = side.split()
    hits = []
    for i, word in enumerate(words):
        own = table.get(_fold(word.strip(" \t,.:;-–—|/«»\"'„“”()")))
        if own and (langs is None or own & langs):
            hits.append(i)
    if not hits:
        return side
    rest = words[hits[-1] + 1:] if last else words[:hits[0]]
    return " ".join(rest) if rest else side


class TitleKnow:
    """Знания для К7 — собираются один раз на сбор (`title_know`):
    `leagues` — подписи лиг {подпись в нижнем регистре: что угодно}, `book` —
    книга знаний {класс: {слова: языки}} (вид `pipeline.known_trims`),
    `markers` — слова меток (`live.load`)."""

    def __init__(self, leagues=None, book=None, markers=None):
        self.leagues = leagues or {}
        self.book = book or {}
        self.markers = markers


def title_know(conn: sqlite3.Connection) -> TitleKnow:
    """Знания К7 из базы: словарь лиг (каноны, их часть после двоеточия и все
    написания) и строки книги знаний, ставшие правилом (`pipeline.book_rule`)."""
    from . import live, pipeline
    leagues: dict[str, bool] = {}
    for r in conn.execute("SELECT alias AS name FROM league_aliases "
                          "UNION SELECT canonical_name FROM leagues"):
        name = pipeline._league_key(r["name"])
        if name:
            leagues[name] = True
            if ":" in name:
                leagues[name.split(":", 1)[1].strip()] = True
    book: dict = {pipeline.KNOWN_HOME: {}, pipeline.KNOWN_AWAY: {}}
    for r in conn.execute("SELECT alias, lang, class, answered_by, seen_with "
                          "FROM dictionary_errors WHERE class IN (?, ?)",
                          (pipeline.KNOWN_HOME, pipeline.KNOWN_AWAY)):
        row = dict(r)
        words = " ".join(str(row.get("alias") or "").casefold().split())
        if words and pipeline.book_rule(row):
            langs = frozenset(str(row.get("lang") or "").split())
            book[row["class"]][words] = book[row["class"]].get(words, frozenset()) | langs
    return TitleKnow(leagues, book, live.load())


def _team_spellings(ref: dict, game: dict, key: str, with_game: bool = True) -> list[str]:
    """К9: все написания команды стороны `key` — английское и местные имена
    эталона и (`with_game`) имя игры, без пометок пола и возраста."""
    from .reference import _strip_marks
    i = 1 if key == "home" else 2
    found = [ref.get(key) or ""] + [pair[i] for pair in local_pairs(ref)]
    if with_game:
        found.append(game.get(key) or "")
    return [name for name in (_strip_marks(x) for x in found) if name]


def reader_clean(home: str, away: str, know: TitleKnow, langs=None,
                 own_leagues=()) -> tuple[str, str]:
    """К7–К8: стороны, очищенные общими правилами разбора, — без проверки
    К9 (её делает `_edge_clean`). `own_leagues` — лига матча эталона."""
    from . import pipeline
    markers = know.markers.for_langs(langs) if know.markers is not None else None
    # правила идут по кругу, пока что-то срезается (не больше `CLEAN_ROUNDS`
    # кругов): за словом «матч» стоит тур («…KARŞILAŞMASI 9.HAFTA BOLUSPOR»),
    # за туром — лига
    start = home
    for _ in range(CLEAN_ROUNDS):
        before = (home, away)
        pair = pipeline.tidy_sides(home, away, markers)                      # К7а
        if pair is not None:
            home, away = pair
        for own in own_leagues:                                              # К7б
            home, away = pipeline.league_off_sides(home, away, know.leagues, own or "")
        if not own_leagues:
            home, away = pipeline.league_off_sides(home, away, know.leagues)
        by_book = pipeline.trim_by_book(home, away, know.book, langs)        # К7в
        if by_book is not None:
            home, away = by_book[0], by_book[1]
        home, away = match_cut(home, True), match_cut(away, False)           # К8
        if (home, away) == before:
            break
    # у хозяев срезан заголовок, а перед именем осталось его окончание до
    # двоеточия («Premier League (T26/27): Fulham» → «(T26/27): Fulham»):
    # двоеточие после срезанного заголовка — делитель, имя стоит за ним
    if home != start and ": " in home and home.rsplit(": ", 1)[1].strip():
        home = home.rsplit(": ", 1)[1].strip()
    return _close_bracket(home), _close_bracket(away)


#: К7: сколько раз подряд правила разбора проходят по стороне
CLEAN_ROUNDS = 3


def _close_bracket(side: str) -> str:
    """Срез пометки эфира снимает с края и скобку («Атлетико (Мадрид). Прямая
    трансляция» → «Атлетико (Мадрид»): скобка, открытая в имени, закрывается."""
    return side + ")" if side.count("(") == side.count(")") + 1 else side


def _cut_words(was: str, now: str, last: bool):
    """Что срезано со стороны: у хозяев — начало, у гостей — конец. None —
    новое написание не край прежнего (такой срез не берём)."""
    if not now or now == was:
        return None
    if last:
        return was[:len(was) - len(now)] if was.endswith(now) else None
    return was[len(now):] if was.startswith(now) else None


def _edge_clean(home: str, away: str, ref: dict, game: dict, know: TitleKnow,
                langs=None, with_game: bool = True) -> tuple[str, str]:
    """К7–К9 для пары написаний (пустая сторона остаётся пустой): чистка
    правилами разбора (`reader_clean`) и проверка каждого среза (К9).
    `with_game` — имя игры тоже написание команды (для сторон заголовка);
    когда чистится само имя игры, оно в счёт не идёт."""
    from . import pipeline
    if not home and not away:
        return home, away
    # своя лига — только у матча эталона: в поле лиги игры сайт пишет и не
    # лигу («Telekom Baskets» у magentatv.de — имя команды «Telekom Baskets
    # Bonn» срезалось бы до «Bonn»)
    own = [x for x in ((ref.get("league") or "").split(":", 1)[-1].strip(),) if x]
    # сторона, из которой учить нечего, в чистке стоит именем эталона
    pair = (home or ref.get("home") or "?", away or ref.get("away") or "?")
    clean = reader_clean(pair[0], pair[1], know, langs, own)
    out = []
    for run, was, now, last, key in ((home, pair[0], clean[0], True, "home"),
                                     (away, pair[1], clean[1], False, "away")):
        cut = _cut_words(was, now, last) if run else None
        game_name = (game.get(key) or "") if with_game else ""
        # срез спереди оставил имя со строчной буквы («Superliga e Turqise
        # Basaksehir» → «e Turqise Basaksehir») — лига срезана не целиком,
        # такому срезу не верим
        torn = last and now.strip()[:1].islower() and not was.strip()[:1].islower()
        if cut and cut.strip() and not torn and _reads_as(now, ref.get(key) or "", game_name) \
                and not pipeline._in_name(cut, _team_spellings(ref, game, key, with_game)):   # К9
            run = now.strip(" «»\"'.")
        out.append(run)
    return out[0], out[1]


def learn_sides(h: str, a: str, ref: dict, game: dict, source: str = "",
                know: TitleKnow | None = None) -> tuple[str, str]:
    """Имена хозяев и гостей из сторон сырого заголовка: К1–К4 книги 197,
    затем К7–К9 книги 207, затем К5. `source` — сайт строки (язык слов),
    `know` — знания К7 (`title_know`); без них — только К1–К5, как было.
    Пусто на месте стороны — учить из неё нечего."""
    from . import pipeline
    runs = [_title_run(side, last, ref.get(key) or "", game.get(key) or "")
            for side, last, key in ((h, True, "home"), (a, False, "away"))]
    if know is not None:
        clean = _edge_clean(runs[0], runs[1], ref, game, know,
                            site_lang.of(source) if source else None)
        for i, key in enumerate(("home", "away")):
            if clean[i] != runs[i] and (
                    not _headline(runs[i], ref.get(key) or "", game.get(key) or "")
                    or pipeline._exactly(clean[i], _team_spellings(ref, game, key))):   # К10
                runs[i] = clean[i]
    return tuple("" if run and _headline(run, ref.get(key) or "", game.get(key) or "") else run   # К5
                 for run, key in zip(runs, ("home", "away")))


def game_sides(game: dict, ref: dict, know: TitleKnow | None = None) -> tuple[str, str]:
    """Имена самой игры для учёбы словаря — без слов заголовка на внешних
    краях (К7–К9): пара игры, которую разбор не дочистил («Kadınlar
    Cumhurbaşkanlığı Kupası Basketbol Karşılaşması Fenerbahçe Tarfin W»),
    учится чистым именем. Срез не принят — имя как было."""
    home, away = (game.get("home") or "").strip(), (game.get("away") or "").strip()
    if know is None or not home or not away:
        return home, away
    return _edge_clean(home, away, ref, game, know, site_lang.of_game(game), with_game=False)


# ── Книга 202: чистка кусков — заменять, а не удалять; сокращение — не делитель ──
#
# Первая чистка по `title_piece` (книга 197) сняла бы 1064 записи. Проверка
# на базе сервера 06.12 показала два промаха: у 240 записей чистого написания
# той же команды в словаре нет («Рубин (Казань). Прямая трансляция» — чистого
# «Рубин (Казань)» нет: удаление потеряло бы знание), а часть записей — не
# куски вовсе, а настоящие имена с сокращением внутри («Hrádek n. Nisou»,
# «Spišská N. Ves», «Cal St. Bakersfield», «Λίνκολν, Μο.»). Правила чистки:
#   П1. значок разметки («&amp;») — не делитель: «Brighton &amp;amp; Hove
#       Albion» не кусок;
#   П2. отрезанное само читается как эта команда — значит, делитель стоит
#       внутри имени: «Hrádek n. | Nisou», «FC St. | Johnstone», «Λίνκολν, | Μο.»;
#   П3. точка после короткого слова (до `ABBR_MAX` букв, без цифр) — может
#       быть сокращением в имени. Перед именем («Cal St. Bakersfield», «CS Rm.
#       Vâlcea») она делитель, только когда отрезанное наверняка заголовок: в
#       нём есть ещё один твёрдый делитель («Футбол. Чемпионат Испании. 16-й
#       тур. Бетис») или это подпись лиги из словаря лиг («Serie A. Lecce»).
#       После имени («ФК Минск. Прямая трансляция») — когда в отрезанном есть
#       слово длиннее сокращения («Polonia Środa Wlkp. II K» — нет);
#   П4. чистое написание (`title_clean`) — самый короткий край, который
#       читается как команда; верить ему можно, когда край такой один (у
#       «Баскетбол. Чемпионат Германии. Брауншвейг» за Basketball Braunschweig
#       их два), в нём самом не осталось делителей, пары и разметки, слов вне
#       скобок не больше, чем в имени команды («9. Hafta Boluspor» → «Hafta
#       Boluspor» — лишнее слово), и его можно учить (`_learnable`).
# Сомнение — запись не кусок: лишняя строка в словаре лучше потерянного имени.
_ENTITY = re.compile(r"&#?\w+;")
_CLEAN_BAD = re.compile(r"[|,;:]|\.\s|&#?\w+;")


def _sure_sep(text: str, sep: str) -> bool:
    """Делитель наверняка заголовочный: черта, запятая, точка с запятой — или
    точка НЕ после сокращения (слово перед ней длиннее `ABBR_MAX`, с цифрой
    или кончается скобкой; цифра в куске из двух слов и больше — «16-й тур»)."""
    if sep.strip() != ".":
        return bool(sep.strip())
    words = text.split()
    tail = (words[-1] if words else "").strip("«»\"'“”„")
    # «SPG Wallern/St. Marienkirchen»: сокращение — последний кусок слова
    word = (re.findall(r"[^\W\d_]+|\d+", tail) or [""])[-1]
    return (len(word) > ABBR_MAX or tail.endswith(")") or word.isdigit()
            or (len(words) >= 2 and any(c.isdigit() for c in text)))


def _piece_run(alias: str, canon_name: str, leagues=frozenset()) -> tuple[str, bool]:
    """Самый короткий край записи-куска, который читается как команда, и
    «край один» (с двух сторон вышли разные — какому верить, неясно); запись
    не кусок — («», нет). Правила К1–К5 книги 197 и П1–П3 книги 202."""
    if _ENTITY.search(alias or ""):                                         # П1
        return "", False
    dots = not _DOTTED.search(canon_name or "")
    chunks = _chunks(alias, dots)
    if len(chunks) < 2:
        return "", False
    whole = "".join(text + sep for text, sep in chunks).strip(" «»\"'.")
    firm = "|" in alias or "," in alias or ";" in alias
    found: list[str] = []
    for last in (True, False):
        for size, run in _sized_runs(chunks, last, canon_name, canon_name):
            if len(run) >= len(whole) or names.category(run) != names.category(alias):
                continue
            if not (firm or len(re.findall(r"\w+", whole.replace(run, "", 1))) >= 2):
                continue
            rest = chunks[:len(chunks) - size] if last else chunks[size:]
            if not rest:
                continue
            cut = "".join(text + sep for text, sep in rest).strip(" «»\"'.|,;")
            if cut and _reads_as(cut, canon_name, canon_name):               # П2
                continue
            if last:                                                        # П3
                text, sep = rest[-1]
                if not _sure_sep(text, sep) and not any(_sure_sep(t, s) for t, s in rest[:-1]) \
                        and text.strip(" «»\"'“”„").casefold() not in leagues:
                    continue
            else:
                text, sep = chunks[size - 1]
                if not _sure_sep(text, sep) and not any(len(w) > ABBR_MAX for w in re.findall(r"[^\W\d]+", cut)):
                    continue
            found.append(run)
            break
    return (min(found, key=len), len(set(found)) == 1) if found else ("", False)


def edge_piece(alias: str, canon_name: str, know: TitleKnow | None) -> str:
    """Книга 207 для чистки словаря: запись — кусок заголовка БЕЗ делителя
    («Europa League Anderlecht», «…Basketbol Karşılaşması Fenerbahçe Tarfin
    W», «Újpest FC mérkőzés»). Те же правила К7–К9, что у учёбы; эталона у
    записи нет — команду знаем только по её канону. Запись примеряется и
    стороной хозяев (слова заголовка перед именем), и стороной гостей (после
    имени); срез берётся, когда остаток читается как эта команда, той же
    категории (женская, возраст), и среди срезанных слов нет слова из её
    канона. Возвращает чистое написание или «» — не кусок."""
    if know is None or not alias or not canon_name or _ENTITY.search(alias):
        return ""
    from . import pipeline
    from .reference import _strip_marks
    spellings = [name for name in (_strip_marks(canon_name),) if name]
    side = " ".join(alias.split())
    for last in (True, False):
        pair = (side, canon_name) if last else (canon_name, side)
        now = reader_clean(pair[0], pair[1], know)[0 if last else 1]
        cut = _cut_words(side, now, last)
        if cut and cut.strip() and names.category(now) == names.category(alias) \
                and _reads_as(now, canon_name, canon_name) \
                and not pipeline._in_name(cut, spellings):
            return now.strip(" «»\"'.")
    return ""


def title_piece(alias: str, canon_name: str, leagues=frozenset(),
                know: TitleKnow | None = None) -> bool:
    """Запись словаря — кусок заголовка (для чистки `dict_clean.py`, раздел
    «куски»): в написании есть делитель заголовка, и более короткий его край
    уже читается как эта команда — той же категории (женская, возраст), что
    и всё написание. Осторожнее учёбы: точка считается делителем, только
    когда отрезает два слова и больше, а после сокращения — только когда
    отрезанное наверняка заголовок (П3; `leagues` — подписи лиг из словаря,
    в нижнем регистре); длинное без делителей (К5) чистка не трогает — там
    бывают полные официальные имена. Книга 207: со знаниями разбора (`know`,
    `title_know`) куском считается и запись без делителя (`edge_piece`)."""
    return bool(_piece_run(alias, canon_name, leagues)[0]) or bool(edge_piece(alias, canon_name, know))


def title_clean(alias: str, canon_name: str, leagues=frozenset(),
                know: TitleKnow | None = None) -> tuple[str, bool]:
    """Чистое написание из записи-куска и можно ли ему верить (П4): «Рубин
    (Казань). Прямая трансляция» → («Рубин (Казань)», да); «Nogomet, Liga
    prvaka: Liverpool» → («Liga prvaka: Liverpool», нет). Не кусок — («», нет).
    Книга 207: у куска без делителя чистое написание даёт `edge_piece`."""
    run, single = _piece_run(alias, canon_name, leagues)
    if not run:
        run, single = edge_piece(alias, canon_name, know), True
    bare = re.sub(r"\([^()]*\)", " ", run)                 # страна и город в скобках — не в счёт
    sure = bool(run) and single and not _CLEAN_BAD.search(run) and not names.looks_like_pair(run) \
        and "(" not in bare and ")" not in bare \
        and len(bare.split()) <= len((canon_name or "").split()) \
        and _learnable(run, canon_name) and not _headline(run, canon_name, canon_name)
    return run, sure


# ── Очередь «Названия»: спрашивать ли владельца ─────────────────────────────

#: в очередь идёт пара «с сомнением», только если ВТОРАЯ команда совпала с
#: эталоном уверенно — тогда игра та же, и сомнение лишь в написании первой.
#: Иначе это соседняя игра того же часа, а не другое написание нашей (#2100,
#: 06.10: «Igokea — Bilbao» легла на «Slavia Prague ERA NBK — Alba Berlin»).
#: Замер 06.10 — пары «с сомнением» в 24 прогонах 20.09–06.10 против копии
#: серверной базы: у ЛОЖНЫХ пар вторая сторона набирает 40–63 («Igokea —
#: Bilbao» 44/60, «Zwitserland — Slowenien» ⇒ «Netherlands — Serbia»
#: 63/57, «Бамберг — Людвигсбург» ⇒ «Wurzburg — Oldenburg» 40/60), а
#: ивритский костяк согласных даёт ложным и 80–85 («נאנסי — פריז» ⇒ «San
#: Ignacio — Pasaia» 80/80; на 85 буквы бессильны вовсе). Верные пары, где
#: сомнительны ОБЕ стороны (новый язык сборных: «Greqi — Holande» = Greece
#: — Netherlands 72/55, «BIELORRÚSSIA — SÃO MARINO» = Belarus — San Marino
#: 70/66), лежат в той же полосе: буквами их от соседа по времени не
#: отличить. Поэтому порог — уверенное совпадение проекта, `SURE`; цена —
#: такие пары в очередь больше не идут (на витрину это не влияет: пара
#: «с сомнением» ничего у игры не ставит). Тот же порог не даёт паре, где
#: ни одна команда не совпала уверенно, и статуса «с сомнением» (`other_game`)
QUEUE_OTHER_SIDE = SURE
#: подсказка, похожая на имя меньше этого, — не подсказка. В истории
#: очереди (330 записей «команда» с 02.09) ни одна подтверждённая пара не
#: была ниже 50 («Meksyk U20 W» → «Mexico U20 W» 50, «Γουλβς» → «Wolves»
#: 54, «Queens Park Rangers» → «QPR» 57), а у трети ложных (8 из 24 —
#: все отсеянные и открытые на 06.10 оказались ложными) сходство 0–47:
#: «Denizli» → «Karsiyaka» 12, «Igokea» → «Slavia Prague ERA NBK» 44
QUEUE_HINT_MIN = 50


def _side_score(name: str, ref: dict, side: str) -> int:
    """Насколько имя похоже на команду эталона на той же стороне пары
    (`side` — «home» или «away»): английское написание flashscore или
    местное той же письменности (`_sides`), что лучше."""
    index = 0 if side == "home" else 1
    best = names.similarity(name, ref.get(side) or "")
    for pair in _sides(ref, _script(name)):
        best = max(best, names.similarity(name, pair[index]))
    return best


def _league_country(label: str) -> str:
    """Страна лиги в написании flashscore — часть до двоеточия:
    «FRANCE: LNB» → «FRANCE», «EUROPE: Champions League» → «EUROPE».
    Без двоеточия (лига словарю не знакома) — пусто."""
    head, colon, _ = (label or "").partition(":")
    return head.strip().upper() if colon else ""


def foreign_league(game: dict, ref: dict) -> bool:
    """Лига игры известна словарю (`league_canon`, ставит `align`), и её
    страна не та, что у лиги эталона: «בולאזאק — רואן» из французской
    баскетбольной лиги (FRANCE: LNB) — не чешский футбол «Velke Hamry —
    Brozany» (CZECH REPUBLIC: 3. CFL), как бы ни сошлись буквы иврита
    (85 и 72, разбор 06.10). Страна неизвестна с любой стороны — не судим.

    Теннис не судим вовсе: у его турнира до двоеточия не страна, а тур и
    разряд («WTA - SINGLES: Beijing (China), hard»), и ярлык сайта «WTA
    1000 Peking» словарь ведёт к парному разряду — одиночки Пекина с
    честными 100 по буквам уходили бы в «мимо» (регресс 06.10, 14 пар)."""
    if (game.get("sport") or "") == "T":
        return False
    mine = _league_country(game.get("league_canon") or "")
    theirs = _league_country(ref.get("league") or "")
    return bool(mine and theirs) and mine != theirs


def countries_differ(label_canon: str, ref_league: str) -> bool:
    """Страна лиги по словарю (`label_canon`, «DENMARK: Superliga») и страна
    лиги эталона известны и разные. Пусто с любой стороны — не судим."""
    mine, theirs = _league_country(label_canon), _league_country(ref_league)
    return bool(mine and theirs) and mine != theirs


def label_wrong(game: dict, ref: dict) -> bool:
    """Подпись лиги у сайта — ошибка сайта, а не другая игра (книга 095):
    обе команды сошлись с эталоном твёрдо — пара не ниже `FIRM_SIDE` (худшая
    из сторон, со стеной по полу и возрасту), и страна лиги по словарю не та,
    что у эталона. Одна сторона твёрдо, другая слабее — как раньше, «мимо»
    (06.10: «בולאזאק — רואן» 85/72 к чешскому футболу)."""
    return foreign_league(game, ref) and _pair_score(game, ref) >= FIRM_SIDE


def reference_league(game: dict, ref: dict) -> str:
    """Лига игры после сверки: по эталону, когда подпись сайта признана
    ошибкой (`HOW_LETTERS`), иначе как была."""
    if game.get("канон_как") == HOW_LETTERS and (ref.get("league") or "").strip():
        return ref["league"].strip()
    return (game.get("league") or "").strip()


def other_game(game: dict, ref: dict) -> str:
    """Запись эталона — ДРУГАЯ игра, а не другое написание нашей? Пусто —
    нет, иначе причина. Одна проверка на двоих: сопоставитель (`align`) по
    ней не даёт паре статуса «с сомнением», очередь (`queue_decision`) —
    вопроса владельцу.

      * лига другой страны (`foreign_league`);
      * ни одна команда пары не совпала уверенно (`QUEUE_OTHER_SIDE`):
        «Igokea — Bilbao» ⇒ «Slavia Prague ERA NBK — Alba Berlin», 44/60.
        Сторону-заглушку («TBC») не считаем: судит известная сторона,
        в любой позиции эталона — как в `_pair_score`."""
    if foreign_league(game, ref):
        return "лига другой страны — другая игра"
    sides = [s for s in ("home", "away")
             if not names.is_placeholder(game.get(s) or "")]
    best = 0
    for side in sides:
        name = (game.get(side) or "").strip()
        if len(sides) == 1:
            best = max(_side_score(name, ref, "home"),
                       _side_score(name, ref, "away"))
        elif name:
            best = max(best, _side_score(name, ref, side))
    if best < QUEUE_OTHER_SIDE:
        return "ни одна команда не совпала уверенно — другая игра"
    return ""


def known_team(conn: sqlite3.Connection, name: str, sport: str = "") -> bool:
    """Имя уже есть в библиотеке: это канон команды или её алиас (любого
    языка). Вид спорта команды узнаём по её играм в базе: вид известен и
    не тот — имя чужое (баскетбольный «Bilbao» футбольному не помощник).
    Игр у команды нет или вид игры неизвестен — имя считаем известным."""
    name = (name or "").strip()
    if not name:
        return False
    ids = [r[0] for r in conn.execute(
        "SELECT id FROM teams WHERE canonical_name = ? "
        "UNION SELECT team_id FROM team_aliases WHERE alias = ?",
        (name, name))]
    if not ids:
        return False
    if not sport:
        return True
    marks = ",".join("?" * len(ids))
    sports = {r[0] for r in conn.execute(
        f"SELECT DISTINCT sport FROM events WHERE team_home_id IN ({marks}) "
        f"OR team_away_id IN ({marks})", ids + ids)}
    return not sports or sport in sports


def _flagged(conn: sqlite3.Connection, game: dict) -> bool:
    """У события этой игры в базе уже стоит метка эталона `fs:` — игра
    прежде сопоставлена уверенно. Событие ищем по номеру (сверка задним
    числом даёт `id`) или по паре имён в окне `WINDOW` (заливка обхода;
    порядок команд любой — склейка проверяет и обратный)."""
    if game.get("id"):
        row = conn.execute("SELECT flags FROM events WHERE id = ?",
                           (game["id"],)).fetchone()
        return bool(row) and str(row[0] or "").startswith("fs:")
    start = _parse(game.get("start_kyiv") or "")
    if start is None:
        return False
    home = (game.get("home") or "").strip()
    away = (game.get("away") or "").strip()
    for r in conn.execute(
            "SELECT start_kyiv FROM events WHERE flags LIKE 'fs:%' AND ("
            "(team_home_auto = ? AND team_away_auto = ?) OR "
            "(team_home_auto = ? AND team_away_auto = ?))",
            (home, away, away, home)):
        when = _parse((r[0] or "").replace(" ", "T"))
        if when is not None and abs(when - start) <= WINDOW:
            return True
    return False


def _sure_times(sure: list) -> dict[tuple[str, str], list[datetime]]:
    """Пара имён → время игр, уверенно сопоставленных в этом прогоне."""
    out: dict[tuple[str, str], list[datetime]] = {}
    for game, _, _ in sure:
        start = _parse(game.get("start_kyiv") or "")
        if start is not None:
            key = ((game.get("home") or "").strip(),
                   (game.get("away") or "").strip())
            out.setdefault(key, []).append(start)
    return out


def _in_sure(game: dict, sure_times: dict) -> bool:
    """Та же пара в том же окне уже легла в «уверенные» этого прогона."""
    start = _parse(game.get("start_kyiv") or "")
    key = ((game.get("home") or "").strip(), (game.get("away") or "").strip())
    return start is not None and any(
        abs(start - t) <= WINDOW for t in sure_times.get(key, []))


def queue_decision(conn: sqlite3.Connection, game: dict, ref: dict,
                   side: str, sure_times: dict | None = None
                   ) -> tuple[bool, str]:
    """Ставить ли команду `side` («home»/«away») пары «с сомнением»
    (`align` → «ask») в очередь «Названия» с подсказкой — именем эталона.
    Это ЕДИНСТВЕННОЕ место, где решается вопрос владельцу по команде.
    Возвращает (ставить ли, почему нет). Правила по порядку, решает первое
    сработавшее:

      1. Имени нет или это заглушка («TBC», «Winner QF1») — не команда.
      2. Имя и так совпало с эталоном (сходство ≥ SURE) — спрашивать нечего.
      3. Имя уже в библиотеке — канон команды или её алиас того же вида
         спорта (`known_team`): словарь его знает, а подсказка досталась от
         чужой игры (#2100 «Igokea» → «Slavia Prague ERA NBK», 06.10).
      4. Игра уже уверенно сопоставлена с эталоном: у её события в базе
         метка `fs:` или та же пара в этом прогоне легла в «уверенные» —
         пара «с сомнением» тут лишний сосед по времени.
      5. Вторая команда пары не совпала уверенно (ниже `QUEUE_OTHER_SIDE`)
         или это заглушка — это ДРУГАЯ игра, а не другое написание нашей.
      6. Подсказка похожа на имя меньше `QUEUE_HINT_MIN` — не подсказка.
      7. Лига игры известна словарю, а страна у неё не та, что у лиги
         эталона (`foreign_league`) — другая игра, как бы ни сошлись буквы
         («רואן» → «Brozany»: французский баскетбол против чешского
         футбола, 06.10).

    Ни одно не сработало — спрашиваем: это новое написание реальной
    команды («Queens Park Rangers» → «QPR», когда «West Ham» узнан)."""
    other = "away" if side == "home" else "home"
    mine = (game.get(side) or "").strip()
    hint = (ref.get(side) or "").strip()
    if not mine or not hint or names.is_placeholder(mine):
        return False, "не имя команды"
    if names.similarity(mine, hint) >= SURE:
        return False, "совпало с эталоном"
    if known_team(conn, mine, game.get("sport") or ""):
        return False, "имя уже в библиотеке"
    if _flagged(conn, game) or _in_sure(game, sure_times or {}):
        return False, "игра уже сопоставлена с эталоном"
    second = (game.get(other) or "").strip()
    if not second or names.is_placeholder(second) \
            or _side_score(second, ref, other) < QUEUE_OTHER_SIDE:
        return False, "вторая команда не совпала — другая игра"
    if _side_score(mine, ref, side) < QUEUE_HINT_MIN:
        return False, "подсказка не похожа на имя"
    if foreign_league(game, ref):
        return False, "лига другой страны — другая игра"
    return True, ""


def alias_lang(source: str, text: str) -> str | None:
    """Книга 240 (слово владельца 29.12.2026: «почему язык не указан, если мы
    ведём словарь?» — «да, писать»): язык написания, которое программа
    запоминает с сайта сама. Правила по порядку:
      Я1. сайт без языка в `site_lang.SITE_LANGS` (или сайт неизвестен) —
          языка нет (None);
      Я2. написание не латиницей: язык — тот ЕДИНСТВЕННЫЙ язык сайта, что
          пишется этой письменностью («Τσέλσι» у ert.gr → el); у сайта таких
          нет, а письменность знает один язык (иврит, греческий, арабский) —
          он; иначе языка нет (русская строка на литовском tv3.lt: кириллица —
          семь языков, какой из них — неизвестно);
      Я3. написание латиницей, у сайта ровно один язык, и он латинский —
          этот язык («Bayern Monachium» у teleman.pl → pl);
      Я4. иначе языка нет: у сайта несколько языков (сербохорватские,
          sports.kz) или сайт пишет не латиницей, а имя латинское (sport5:
          «Real Madrid» — не иврит).
    Язык здесь — «на сайте какого языка так пишут»: по нему словарь выбирает
    хозяина спорного написания (`dictionary.TeamNames`, правило С1)."""
    own = site_lang.SITE_LANGS.get(site_lang._bare(source))
    if not own:                                                          # Я1
        return None
    script = [langs for letters, langs in site_lang._SCRIPTS
              if letters.search(text or "")]
    if script:                                                           # Я2
        if len(script) > 1:
            return None
        hit = [x for x in own if x in script[0]]
        if len(hit) == 1:
            return hit[0]
        return script[0][0] if not hit and len(script[0]) == 1 else None
    if len(own) == 1 and not any(own[0] in langs                        # Я3
                                 for _letters, langs in site_lang._SCRIPTS):
        return own[0]
    return None                                                          # Я4


def game_lang(game: dict, text: str) -> str | None:
    """Книга 240, Я5: язык написания ИГРЫ (склеенное имя, подпись лиги) —
    когда ВСЕ сайты игры дают один и тот же язык (`alias_lang`). Хоть один
    сайт без языка или языки разные — языка нет: чьё это написание,
    неизвестно. Записей нет — языка нет."""
    found = {alias_lang(e.get("source") or "", text)
             for e in (game or {}).get("entries") or []}
    return next(iter(found)) if len(found) == 1 else None


#: ответ `_fresh_lang`: написание с этим языком у хозяина уже лежит
KNOWN = "уже лежит"


def _fresh_lang(conn: sqlite3.Connection, table: str, owners: str, key: str,
                alias: str, canon: str, lang: str | None) -> str | None:
    """Книга 240, Я6: язык пишется только НОВОМУ написанию. По порядку:
      а) языка нет — None: учим без языка, как раньше;
      б) написание С ЭТИМ языком у этого хозяина уже лежит — `KNOWN`: учить
         нечего (иначе каждая следующая заливка дописывала бы рядом копию
         без языка);
      в) написание у этого хозяина лежит иначе (без языка или с другим
         языком) — None: как раньше. Прежние записи не трогаем; написание,
         встреченное на сайтах двух языков, получает запись без языка —
         «на любом языке»;
      г) написание с этим языком держит ДРУГОЙ хозяин — None: иначе база
         молча отбросила бы запись (`UNIQUE(alias, lang)`), и спорное имя не
         выучилось бы;
      д) иначе — язык."""
    if not lang:                                                          # а
        return None
    rows = conn.execute(
        f"SELECT a.lang, o.canonical_name FROM {table} a "
        f"JOIN {owners} o ON o.id = a.{key} WHERE a.alias = ?", (alias,)).fetchall()
    if any(r[0] == lang and r[1] == canon for r in rows):                 # б
        return KNOWN
    if any(r[1] == canon or r[0] == lang for r in rows):                  # в, г
        return None
    return lang                                                           # д


def _program_learns(conn: sqlite3.Connection, mine: str, canon: str,
                    why: str, lang: str | None = None) -> bool:
    """Закрепить алиас mine → canon как ОТВЕТ ПРОГРАММЫ, а не молча: строка
    в очереди «Названия» сразу закрывается с пометкой
    «ответила программа: <why>» — владелец видит её во вкладке «Ответила
    программа» и может поправить. Правила по порядку:

      1. владелец уже отвечал по этому имени (строка done/skipped) или
         отложил его (later, кнопка «Не знаю») — его слово главнее: не
         учим и не трогаем;
      2. алиас уже лежит в словаре за этим каноном — учить нечего;
      3. имя ждёт ответа в очереди (open) — закрываем эту строку;
      4. иначе заводим строку (`dictionary.enqueue`) и закрываем её.

    Закрывает `dictionary.resolve` — он же и зовёт `remember_team`.
    Возвращает, закреплено ли имя."""
    if conn.execute("SELECT 1 FROM moderation WHERE kind = 'team' "
                    "AND raw_value = ? AND status IN ('done', 'skipped', 'later')",
                    (mine,)).fetchone():
        return False
    if conn.execute("SELECT 1 FROM team_aliases a JOIN teams t "
                    "ON t.id = a.team_id WHERE a.alias = ? "
                    "AND t.canonical_name = ?", (mine, canon)).fetchone():
        return False
    dictionary.enqueue(conn, "team", mine, suggestion=canon)
    row = conn.execute("SELECT id FROM moderation WHERE kind = 'team' "
                       "AND raw_value = ? AND status = 'open' "
                       "ORDER BY id DESC LIMIT 1", (mine,)).fetchone()
    if row is None:
        return False
    причина = why.removeprefix("программа: ").strip() or why
    dictionary.resolve(conn, row[0], canon,
                       answered_by=f"{dictionary.PROGRAM_MARK}: {причина}",
                       lang=lang)                                 # книга 240
    return True


def _learn_side(conn: sqlite3.Connection, mine: str, canon: str,
                how: str, lang: str | None = None) -> bool:
    """Одна сторона уверенной пары → словарь. Сторона, узнанная буквами
    (≥ `SURE`), или пара, решённая буквами (`how` пусто), — молча, как
    раньше. Слабая сторона пары, которую решила программа (`how` —
    `game["канон_как"]`), — через очередь (`_program_learns`).
    `_learnable` обязателен в обоих случаях.

    Книга 193: у пары `HOW_MIXUP` слабая сторона — имя ДРУГОЙ команды
    («Celta Vigo» при эталонном Celtic), её не учим ни молча, ни очередью."""
    if not (mine and canon and _learnable(mine, canon)):
        return False
    if how == HOW_MIXUP and names.similarity(mine, canon) < SURE:
        return False
    # книга 226: сторона — теннисная пара: игроки учатся ещё и по одному
    # (только узнанные буквами или исключением — `dictionary.remember_players`)
    dictionary.remember_players(conn, mine, canon)
    # книга 240: язык сайта — только новому написанию (`_fresh_lang`, Я6)
    lang = _fresh_lang(conn, "team_aliases", "teams", "team_id", mine, canon, lang)
    if lang == KNOWN:
        return True
    if how and names.similarity(mine, canon) < SURE:
        return _program_learns(conn, mine, canon, how, lang)
    dictionary.remember_team(conn, mine, canon, lang=lang)
    return True


def apply(conn: sqlite3.Connection, aligned: dict) -> tuple[int, int]:
    """Уверенные — в библиотеку, сомнительные — в очередь. Возвращает
    (сколько имён закреплено, сколько легло в очередь).

    У пары, которую решила программа (`game["канон_как"]`, см. `align`),
    слабая сторона учится ответом «ответила программа» (`_learn_side`)."""
    fixed = queued = 0
    know = title_know(conn)                 # книга 207: знания разбора для учёбы
    for game, ref, _ in aligned["sure"]:
        fill_placeholder(game, ref)
        how = game.get("канон_как") or ""
        # книга 207: имя игры учится без слов заголовка на краях (`game_sides`)
        mine_home, mine_away = game_sides(game, ref, know)
        for mine, canon in ((mine_home, ref["home"]),
                            (mine_away, ref["away"])):
            mine, canon = (mine or "").strip(), (canon or "").strip()
            if _learn_side(conn, mine, canon, how, game_lang(game, mine)):   # Я5
                fixed += 1
        for source, h, a in _entry_pairs(game):
            # книга 197: из стороны заголовка берётся только имя, без кусков
            # заголовка вокруг него (правила К1–К5); книга 207: и без слов
            # заголовка, прилипших к имени без делителя (К7–К9, `learn_sides`)
            h, a = learn_sides(h, a, ref, game, source, know)
            if h and h != game["home"] and _learnable(h, ref["home"]):
                if _learn_side(conn, h, ref["home"], how, alias_lang(source, h)):
                    fixed += 1
            if a and a != game["away"] and _learnable(a, ref["away"]):
                if _learn_side(conn, a, ref["away"], how, alias_lang(source, a)):
                    fixed += 1
        league, canon_league = (game.get("league") or "").strip(), \
            (ref.get("league") or "").strip()
        # подпись сайта признана ошибкой (`HOW_LETTERS`, книга 095) — она уже
        # алиас ДРУГОЙ лиги, к лиге эталона её не вяжем
        # книга 192: `HOW_MINUTE` сводит пару как раз там, где подпись лиги с
        # лигой эталона не сошлась («Španjolska liga» — и футбол, и
        # баскетбол) — такую подпись к лиге эталона тоже не вяжем
        if how in (HOW_LETTERS, HOW_MINUTE):
            league = ""
        if league and canon_league and league != canon_league \
                and league_worthy(league) \
                and not conn.execute(
                    "SELECT 1 FROM leagues WHERE canonical_name = ?",
                    (league,)).fetchone():
            # ярлык, сам являющийся каноном другой лиги, к чужой не вяжем:
            # «BRAZIL: Serie A Betano» успел стать алиасом LaLiga, Португалии
            # и Сербии разом (кейс #688, 04.09)
            # книга 240: язык сайта — новой подписи лиги
            lang = _fresh_lang(conn, "league_aliases", "leagues", "league_id",
                               league, canon_league, game_lang(game, league))
            if lang != KNOWN:
                dictionary.remember_league(conn, league, canon_league, lang=lang)
    # пары «с сомнением» — владельцу, но только настоящие вопросы:
    # решает `queue_decision`, правила — там
    sure_times = _sure_times(aligned["sure"])
    for game, ref, _ in aligned["ask"]:
        for side in ("home", "away"):
            ask, _why = queue_decision(conn, game, ref, side, sure_times)
            if ask and dictionary.enqueue(conn, "team", game[side].strip(),
                                          suggestion=ref[side].strip()):
                queued += 1
    note_disputed(conn, aligned)
    note_pair_separators(conn, aligned)
    conn.commit()
    return fixed, queued


def book_lang(langs: frozenset[str] | None) -> str | None:
    """Язык сайта для строки книги ошибок: коды через пробел без
    английского (он у всех сайтов); английский сайт — «en»; неизвестно — None."""
    if not langs:
        return None
    own = sorted(x for x in langs if x != "en")
    return " ".join(own) if own else "en"


def note_pair_separators(conn: sqlite3.Connection, aligned: dict) -> int:
    """Книга 226, П6 (`app/tennis_pair.py`): в стороне теннисного матча два
    игрока словаря стоят через знак, которого нет в списке разделителей пары
    («Harrison C. & Skupski N.»), — строка в книгу знаний классом
    «разделитель пары»: сторона (`alias`), сайт, сам знак (`note`), пара
    игроков (`truth`). Пару из такой стороны НЕ собираем: знак вносят в
    список (`data/markers.json` → `pair_separators`) после просмотра.
    Возвращает, сколько строк книги новых."""
    if not conn.execute("SELECT 1 FROM sqlite_master "
                        "WHERE name = 'dictionary_errors'").fetchone():
        return 0                  # база старше карточки, init_db ещё не было
    new = 0
    games = [g for g, _ref, _ in aligned.get("sure", [])] \
        + [g for g, _ref, _ in aligned.get("ask", [])] + list(aligned.get("missed", []))
    for game in games:
        if (game.get("sport") or "") != "T":
            continue
        for side in (game.get("home") or "", game.get("away") or ""):
            found = tennis_pair.unknown_separator(side, names.pair_player)
            if not found:
                continue
            sites = sorted({(e.get("source") or "").strip().lower()
                            for e in game.get("entries") or []} - {""})
            if dictionary.note_error(
                    conn, side.strip(), dictionary.PAIR_SEPARATOR,
                    lang=book_lang(site_lang.of_game(game)),
                    source_domain=", ".join(sites[:3]) or None,
                    truth=found[1], note=found[0]):
                new += 1
    return new


def note_disputed(conn: sqlite3.Connection, aligned: dict) -> int:
    """С2 карточки словаря 09.11: спорное написание (одно написание у
    нескольких клубов, словарь его не отдаёт) — строка в книгу ошибок классом
    «двусмысленно»: сырая строка (`alias`) → сайт и язык → куда могло повести
    (`led_to`, команды спора) → что оказалось правдой (`truth` — эталон
    уверенной пары; у «с сомнением» и «мимо» пусто). Спор — по плоскому
    словарю (язык сайта и вид спорта спор в работе не решают — замер окна 49
    на копии живой базы: «Спартак» с русского сайта язык уводил в Spartak
    Varna, «Βαρέζε» в баскетболе — в футбольный Varese FC); книга копит
    каждое спорное имя с сайтом, языком и правдой эталона — по ней язык
    можно будет включать там, где правда повторяется. Пишет разбор, а не
    словарь: чтение словаря базу не меняет. Одна строка на (написание,
    язык, класс) — повторная встреча лишь обновляет время (С9). Возвращает,
    сколько строк книги новых."""
    if not conn.execute("SELECT 1 FROM sqlite_master "
                        "WHERE name = 'dictionary_errors'").fetchone():
        return 0                  # база старше карточки, init_db ещё не было
    book = dictionary.team_names(conn)
    new = 0
    sides: list[tuple[dict, str, str]] = []
    for game, ref, _ in aligned.get("sure", []):
        sides += [(game, game.get("home") or "", ref.get("home") or ""),
                  (game, game.get("away") or "", ref.get("away") or "")]
    for game, _ref, _ in aligned.get("ask", []):
        sides += [(game, game.get("home") or "", ""), (game, game.get("away") or "", "")]
    for game in aligned.get("missed", []):
        sides += [(game, game.get("home") or "", ""), (game, game.get("away") or "", "")]
    for game, mine, truth in sides:
        mine = mine.strip()
        if not mine:
            continue
        rivals = book.disputed(mine)
        if not rivals:
            continue
        langs = site_lang.of_game(game)
        sites = sorted({(e.get("source") or "").strip().lower()
                        for e in game.get("entries") or []} - {""})
        if dictionary.note_error(
                conn, mine, "двусмысленно", lang=book_lang(langs),
                source_domain=", ".join(sites[:3]) or None,
                led_to=" | ".join(rivals[:5]), truth=truth.strip() or None,
                note=f"вид спорта {game.get('sport') or '?'}"):
            new += 1
    return new


def retime(aligned: dict) -> int:
    """Подтянуть время к эталону (решение владельца 31.08: «время важно,
    сверять по flashscore»). Случай Cosmote 03.09: их гид ставил Эспаньол —
    Севилью на 19:00 при настоящих 22:00, и игра висела дублем — окно
    склейки её не догоняло. Правим только ОДИНОЧНЫЕ игры (1–2 САЙТА):
    когда время подтверждают три сайта и больше, а эталон спорит — верим
    большинству и не трогаем. Считаются сайты, а не строки: 12.10 у
    Lokomotiv — Krasnodar было 4 строки, но два сайта, и две из строк —
    один канал «Матч ТВ» под двумя именами на ntvplus; «большинство» за
    18:30 вышло мнимым, время не подтянулось к 19:30, и игра легла дублем."""
    from datetime import timedelta as _td
    from zoneinfo import ZoneInfo as _Z
    fixed = 0
    for game, ref, _ in aligned["sure"]:
        sites = {(e.get("source") or "").strip().lower()
                 for e in game.get("entries") or []}
        if len(sites - {""}) > 2:
            continue
        if not etalon_live.knows_start(ref):
            # книга 186, Ж5: идущий матч, начало которого эталон не знает
            # (в записи — время разбора), время игре не диктует
            continue
        ours, its = _parse(game.get("start_kyiv") or ""), \
            _parse(ref.get("start_kyiv") or "")
        if ours is None or its is None:
            continue
        if _td(minutes=40) < abs(ours - its) <= WINDOW:
            game["start_kyiv"] = its.strftime("%Y-%m-%dT%H:%M")
            game["start_utc"] = its.replace(tzinfo=_Z("Europe/Kyiv")) \
                .astimezone(_Z("UTC")).strftime("%Y-%m-%dT%H:%M")
            fixed += 1
    return fixed


def stamp(conn: sqlite3.Connection, aligned: dict) -> int:
    """Пишет fs_id матча в events.flags — ПОСЛЕ заливки игр, когда события
    уже в базе. Пригодится межпрогонной сверке и сверке времени."""
    stamped = 0
    for game, ref, _ in aligned["sure"]:
        if ref.get("fs_id"):
            # время в базе — через пробел, в файле — через «T»: сравниваем
            # в общем виде, иначе метка не ставилась ни одной игре (12.10)
            stamped += conn.execute(
                "UPDATE events SET flags = ? WHERE team_home_auto = ? "
                "AND team_away_auto = ? AND replace(start_kyiv, 'T', ' ') = ?",
                (f"fs:{ref['fs_id']}", game["home"], game["away"],
                 (game["start_kyiv"] or "").replace("T", " ")[:16])).rowcount
    conn.commit()
    return stamped
