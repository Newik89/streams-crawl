# -*- coding: utf-8 -*-
r"""Книга 230 (слово владельца 24.12.2026: «почему не решить проблему сейчас
и остальные тоже вопросы»): разогрев, который не принёс ключ.

Было: страница ключа tv.dir.bg (`/init`) не ответила — и все 42 запроса
телегида уходили на сайт без ключа и ложились «HTTP 419»; по отчёту не
видно, что сломан разогрев, а повторно его никто не пробовал.

Что проверяем (правила — `app/fetch.py`, Р1–Р3 у `WARMUP_FAILED`):
  Р1. ключа нет после первой попытки — одна повторная; удалась — запросы
      идут с ключом, как обычно;
  Р2. ключа нет и после повторной — запросы с меткой `{WARMKEY}` на сайт
      не уходят, в ошибке написано «разогрев не удался: ключ не найден» и
      причина; разогрев до конца обхода больше не повторяется;
  Р3. хост без шаблона ключа и запрос без метки идут как раньше.
В сеть не ходит: `requests` подменён. Запуск: python scripts/test_razogrev_povtor.py
"""
from __future__ import annotations

import sys
import tempfile
import types
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.stdout.reconfigure(encoding="utf-8")

from app import fetch  # noqa: E402

зелёных = красных = 0


def проверка(имя: str, вышло, ждём=True) -> None:
    global зелёных, красных
    if вышло == ждём:
        зелёных += 1
        print(f"  ✔ {имя}")
    else:
        красных += 1
        print(f"  ✘ {имя}: вышло {вышло!r}, ждём {ждём!r}")


class _Ответ:
    def __init__(self, text: str, код: int = 200):
        self.status_code = код
        self.headers = {"content-type": "application/json; charset=utf-8"}
        self.text = text
        self.content = text.encode("utf-8")
        self.url = ""


КЛЮЧ = _Ответ('{"csrfToken":"KLYUCH40"}')
ДАННЫЕ = '{"status":true,"html":"<div class=\\"panel\\"></div>"}'
журнал: list = []
#: что страница разогрева отвечает по очереди; "сеть" — запрос падает
ответы_разогрева: list = []


class _Сессия:
    def __init__(self):
        журнал.append("сессия")

    def get(self, url, **kw):
        журнал.append(("get", url))
        if url.endswith("/init") or url.endswith("/warm"):
            ответ = ответы_разогрева.pop(0)
            if ответ == "сеть":
                raise TimeoutError("нет ответа")
            return ответ
        return _Ответ(ДАННЫЕ)

    def post(self, url, data=None, **kw):
        журнал.append(("post", url, dict(data or {})))
        # сайт без ключа отвечает отказом — как живой tv.dir.bg
        return _Ответ(ДАННЫЕ) if (data or {}).get("_token") == "KLYUCH40" else _Ответ("expired", 419)


def _без_сессии(*a, **kw):
    raise AssertionError("запрос ушёл мимо сессии")


подмена = types.ModuleType("requests")
подмена.Session = _Сессия
подмена.get = подмена.post = _без_сессии
sys.modules["requests"] = подмена
fetch.CACHE = Path(tempfile.mkdtemp(prefix="razogrev-"))
fetch.DELAY = 0
fetch.DOMAIN_DELAY = {}

INIT = "https://tv.dir.bg/init"
ПОЛЯ = {"_token": "{WARMKEY}"}


def адрес(канал: int) -> str:
    return f"https://tv.dir.bg/load/programs?channel={канал}&day=2026-12-25"


def обход(*разогрев):
    """Новый обход: два запроса телегида при заданных ответах разогрева."""
    журнал.clear()
    ответы_разогрева[:] = list(разогрев)
    грузчик = fetch.Fetcher(offline=False, use_cache=False)
    страницы = [грузчик.get(адрес(n), post=dict(ПОЛЯ), warmup=INIT) for n in (95, 57)]
    return грузчик, страницы


def разогревов() -> int:
    return len([z for z in журнал if z[0] == "get" and z[1] == INIT])


def посты() -> list:
    return [z[2] for z in журнал if z[0] == "post"]


print("Р1. Первая попытка разогрева не удалась — одна повторная")
for имя, первый in (("HTTP 503", _Ответ("busy", 503)), ("сеть упала", "сеть"),
                    ("ответ 200 без ключа", _Ответ("{}"))):
    _, стр = обход(первый, КЛЮЧ)
    проверка(f"{имя} → повтор дал ключ: оба запроса получены, ушли с ключом, разогревов два",
             ([p.ok for p in стр], посты(), разогревов()),
             ([True, True], [{"_token": "KLYUCH40"}] * 2, 2))
_, стр = обход(КЛЮЧ)
проверка("разогрев удался сразу — повторной попытки нет, всё как раньше",
         ([p.ok for p in стр], разогревов()), ([True, True], 1))

print("Р2. Ключа нет и после повторной — понятная ошибка, на сайт без ключа не идём")
_, стр = обход(_Ответ("busy", 503), _Ответ("busy", 503))
проверка("ошибка называет разогрев и причину, а не «HTTP 419»",
         [p.error for p in стр],
         ["разогрев не удался: ключ не найден (страница разогрева ответила HTTP 503; попыток 2)"] * 2)
проверка("запросы телегида на сайт не ушли; разогрев пробовали ровно два раза за обход",
         (посты(), разогревов()), ([], 2))
_, стр = обход("сеть", "сеть")
проверка("сеть упала дважды — причина в ошибке",
         стр[0].error, "разогрев не удался: ключ не найден (страница разогрева не открылась, TimeoutError; попыток 2)")
_, стр = обход(_Ответ("{}"), _Ответ("<html></html>"))
проверка("страница открылась, но ключа в ней нет — причина в ошибке",
         стр[1].error, "разогрев не удался: ключ не найден (в ответе страницы разогрева ключа нет; попыток 2)")
проверка("ошибка начинается с `fetch.WARMUP_FAILED`", стр[0].error.startswith(fetch.WARMUP_FAILED))

print("Р3. Остальное — как раньше")
грузчик, _ = обход(_Ответ("busy", 503), _Ответ("busy", 503))
журнал.clear()
без_метки = грузчик.get("https://tv.dir.bg/prosto", warmup=INIT)
проверка("запрос без метки ключа на том же хосте уходит на сайт",
         (без_метки.ok, журнал), (True, [("get", "https://tv.dir.bg/prosto")]))
журнал.clear()
ответы_разогрева[:] = ["сеть"]
грузчик = fetch.Fetcher(offline=False, use_cache=False)
куки = грузчик.get("https://kuki.example/data", warmup="https://kuki.example/warm")
проверка("хост без шаблона ключа: разогрев один раз, неудача запросу не мешает",
         (куки.ok, [z for z in журнал if z != "сессия"]),
         (True, [("get", "https://kuki.example/warm"), ("get", "https://kuki.example/data")]))
проверка("правила записаны числом попыток 2", fetch.WARMUP_TRIES, 2)

print(f"\nитог: {зелёных} зелёных, {красных} красных")
sys.exit(1 if красных else 0)
