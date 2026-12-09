# -*- coding: utf-8 -*-
"""Проверка библиотеки без питомца: что находится на фразы и что пишет журнал.
Запуск из папки с main.py:   python check_library.py
Свои фразы:                  python check_library.py "Вторая мировая война" "Эйнштейн"
(Для события в начале ставится «§», как делает сам питомец.)"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.stdout.reconfigure(encoding="utf-8")

from petapp import library                       # noqa: E402
from petapp.config import BASE_DIR              # noqa: E402
from petapp import transparency as tr            # noqa: E402

lang = "ru"
lib = library.get_library(BASE_DIR, lang, "")
path = os.path.join(library.default_dir(BASE_DIR), library.db_name(lang))
print("Файл библиотеки:", path, "— есть" if os.path.exists(path) else "— НЕТ ФАЙЛА")
if lib is None:
    sys.exit("Библиотека не открылась (нет файла или он другой версии).")
print("В базе:", lib.meta.get("count"), "статей, дамп", lib.meta.get("dump_date"))

phrases = sys.argv[1:] or ["Вторая мировая война", "§Вторая мировая война", "§вторую мировую войну",
                           "Эйнштейн", "Джейсон Стэтхэм", "Москва", "1942 год", "§1942 год"]
for q in phrases:
    print("\n=== запрос:", repr(q))
    plain = q.lstrip("§")
    for fuzzy in (False, True):
        cands = lib.candidates(plain, fuzzy=fuzzy)
        print(f"  кандидатов ({'на слух' if fuzzy else 'обычный'} поиск): {len(cands)};",
              "первые:", [c[1] for c in cands[:5]])
    t = time.perf_counter()
    res = tr.lib_lookup(q, lib)
    ms = (time.perf_counter() - t) * 1000
    print(f"  ИТОГ ({ms:.0f} мс):", res[0] if res else "ничего не подошло")

log = os.path.join(BASE_DIR, "prozrachnost_log.txt")
print("\n--- последние строки журнала питомца (prozrachnost_log.txt) ---")
if os.path.exists(log):
    with open(log, encoding="utf-8", errors="replace") as f:
        print("".join(f.readlines()[-25:]))
else:
    print("журнала нет")
