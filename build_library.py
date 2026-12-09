# -*- coding: utf-8 -*-
"""
Сборка офлайн-библиотеки знаний для питомца Architectus.

Что делает:
  1. находит свежий дамп Википедии (формат CirrusSearch: готовый чистый текст статей,
     известность статьи и «другие названия» — перенаправления);
  2. скачивает его (с докачкой, если связь оборвалась);
  3. собирает одну базу SQLite  library/library_<язык>.db  с быстрым поиском по названиям;
  4. кладёт рядом файл LIBRARY_NOTICE.txt с указанием источника и лицензии.

Запуск (из папки, где лежит main.py):
    python build_library.py                      -> спросит, какую версию собрать
    python build_library.py --mode light         -> «лёгкая» (самые известные статьи)
    python build_library.py --mode full          -> «полная» (вся Википедия выбранного языка)
    python build_library.py --lang uk            -> украинская (по умолчанию ru)
    python build_library.py --file дамп.json.gz  -> взять уже скачанный дамп
    python build_library.py --limit-docs 20000   -> быстрая проверка на малой части (минуты)

Нужен только Python 3.9+ (без pip install). Интернет нужен ТОЛЬКО для этого скрипта.
"""
import argparse
import array
import gzip
import importlib.util
import json
import os
import re
import shutil
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib

HERE = os.path.dirname(os.path.abspath(__file__))
DUMPS_BASE = "https://dumps.wikimedia.org/other/cirrussearch/"
USER_AGENT = "ArchitectusPetLibraryBuilder/1.0 (offline knowledge base for a desktop pet; personal build script)"

# сколько статей в «лёгкой» версии и сколько символов текста хранить у статьи
LIGHT_TOP = 150000
TEXT_CAP = {"light": 30000, "full": 60000}

# признаки «страницы значений» (там нет самой статьи, только список)
DISAMB_CATS = {"ru": ("значений", "многозначн"), "uk": ("неоднозначн", "значень"),
               "en": ("disambiguation",)}
DISAMB_TEXT = {"ru": ("может означать", "могут означать", "многозначный термин"),
               "uk": ("може означати", "можуть означати"),
               "en": ("may refer to", "can refer to", "may also refer to")}
# годы и века обязательно кладём даже в «лёгкую» версию: «1942 год», «XX век»
FORCE_TITLE = re.compile(r"^(?:\d{1,4}(?: год)?(?: до н\. ?э\.)?|\d{1,4} year|[IVXL]+ век)$")


def load_shared():
    path = os.path.join(HERE, "petapp", "library.py")
    if not os.path.exists(path):
        sys.exit("Не найден файл petapp\\library.py. Положи build_library.py рядом с main.py, "
                 "а library.py — в папку petapp.")
    spec = importlib.util.spec_from_file_location("architectus_library", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


LIB = load_shared()


# ----------------------------------------------------------------------------- сеть
def open_url(url, headers=None, method="GET", timeout=60):
    req = urllib.request.Request(url, method=method,
                                 headers={"User-Agent": USER_AGENT, **(headers or {})})
    return urllib.request.urlopen(req, timeout=timeout)


def find_dump(lang):
    """Ищет самый свежий файл <lang>wiki-ДАТА-cirrussearch-content.json.gz. Возвращает (url, дата)."""
    print("Ищу свежий дамп на dumps.wikimedia.org ...")
    with open_url(DUMPS_BASE) as r:
        listing = r.read().decode("utf-8", "replace")
    folders = ["current"] + sorted(set(re.findall(r'href="(\d{8})/"', listing)), reverse=True)[:5]
    rx = re.compile(r'href="(' + re.escape(lang) + r'wiki-(\d{8})-cirrussearch-content\.json\.gz)"')
    for folder in folders:
        try:
            with open_url(f"{DUMPS_BASE}{folder}/") as r:
                page = r.read().decode("utf-8", "replace")
        except urllib.error.URLError:
            continue
        m = rx.search(page)
        if m:
            return f"{DUMPS_BASE}{folder}/{m.group(1)}", m.group(2)
    sys.exit("Не нашёл дамп для языка «%s». Проверь интернет или скачай файл вручную со страницы\n%s\n"
             "и запусти скрипт с параметром --file" % (lang, DUMPS_BASE))


def remote_size(url):
    try:
        with open_url(url, method="HEAD") as r:
            return int(r.headers.get("Content-Length", "0"))
    except (urllib.error.URLError, ValueError):
        return 0


def human(n):
    for unit in ("Б", "КБ", "МБ", "ГБ"):
        if n < 1024 or unit == "ГБ":
            return f"{n:.1f} {unit}" if unit != "Б" else f"{n} Б"
        n /= 1024


def download(url, dest, total):
    part = dest + ".part"
    for attempt in range(1, 31):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if total and have >= total:
            break
        try:
            headers = {"Range": f"bytes={have}-"} if have else {}
            with open_url(url, headers) as r:
                if have and r.status != 206:
                    have = 0                       # сервер не умеет докачку — качаем заново
                with open(part, "ab" if have else "wb") as f:
                    last = time.time()
                    while True:
                        chunk = r.read(1 << 20)
                        if not chunk:
                            break
                        f.write(chunk)
                        have += len(chunk)
                        if time.time() - last > 2:
                            last = time.time()
                            pct = f" ({have * 100 // total}%)" if total else ""
                            print(f"\r  скачано {human(have)}{pct}      ", end="", flush=True)
            print()
            break
        except (urllib.error.URLError, OSError, TimeoutError) as exc:
            print(f"\n  сбой связи ({exc}); пробую докачать, попытка {attempt}/30 ...")
            time.sleep(min(30, 3 * attempt))
    else:
        sys.exit("Не удалось докачать файл. Запусти скрипт ещё раз — он продолжит с того же места.")
    os.replace(part, dest)


# ----------------------------------------------------------------------------- разбор дампа
def iter_docs(path, limit=0):
    """Выдаёт (id статьи, словарь полей). Дамп — это пары строк: служебная {"index":...} и сама статья."""
    opener = gzip.open if path.endswith(".gz") else open
    aid = None
    n = 0
    with opener(path, "rb") as f:
        for line in f:
            if not line.strip():
                continue
            if line.startswith(b'{"index"'):
                try:
                    aid = int(json.loads(line)["index"]["_id"])
                except (ValueError, KeyError):
                    aid = None
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            if aid is not None:
                yield aid, d
                n += 1
                if limit and n >= limit:
                    return


def is_article(d):
    return d.get("namespace", 0) == 0 and (d.get("content_model") or "wikitext") == "wikitext" \
        and bool(d.get("title")) and bool(d.get("text"))


def popularity(d):
    return float(d.get("popularity_score") or 0.0) + 1e-11 * float(d.get("incoming_links") or 0)


def is_disambig(d, lang):
    cats = " ".join(d.get("category") or []).lower()
    if any(m in cats for m in DISAMB_CATS.get(lang, ())):
        return True
    head = (d.get("opening_text") or d.get("text") or "")[:250].lower()
    return any(m in head for m in DISAMB_TEXT.get(lang, ()))


def make_short(opening, text):
    """Короткая строка для стикера: «британский актёр…» из «Имя Фамилия (…) — британский актёр, …»."""
    p = ((opening or text or "").strip().split("\n") or [""])[0]
    p = re.sub(r"\s*\([^()]*\)", "", p)
    m = re.search(r"\s[—–-]\s(.+)", p)
    rest = (m.group(1) if m else p).strip()
    cut = re.search(r"[.!?](?:\s|$)", rest)
    if cut:
        rest = rest[:cut.start()]
    if len(rest) > 90:
        rest = rest[:90].rsplit(" ", 1)[0].rstrip(",;: ") + "…"
    return rest


def alias_list(d, title):
    out = []
    for r in d.get("redirect") or []:
        t = r.get("title") if isinstance(r, dict) else r
        ns = r.get("namespace", 0) if isinstance(r, dict) else 0
        if ns == 0 and isinstance(t, str) and t != title and 0 < len(t) <= 80 and t not in out:
            out.append(t)
        if len(out) >= 25:
            break
    return out


# ----------------------------------------------------------------------------- сборка
def pick_threshold(path, top, limit):
    """Первый проход: смотрим только известность статей и выбираем top самых известных."""
    print(f"Проход 1 из 2: выбираю {top} самых известных статей ...")
    pops, ids, forced = array.array("d"), array.array("q"), set()
    t0 = time.time()
    for n, (aid, d) in enumerate(iter_docs(path, limit), 1):
        if is_article(d):
            pops.append(popularity(d))
            ids.append(aid)
            if FORCE_TITLE.match(d["title"]):
                forced.add(aid)
        if n % 100000 == 0:
            print(f"  просмотрено {n} статей, {int(time.time() - t0)} с")
    order = sorted(range(len(pops)), key=pops.__getitem__, reverse=True)[:top]
    keep = {ids[i] for i in order} | forced
    print(f"  выбрано {len(keep)} статей из {len(ids)}")
    return keep


def build(path, out_db, lang, mode, keep, limit, dump_date, dump_file):
    cap = TEXT_CAP[mode]
    tmp = out_db + ".building"
    for p in (tmp, tmp + "-journal"):
        if os.path.exists(p):
            os.remove(p)
    con = sqlite3.connect(tmp)
    try:
        con.execute("CREATE VIRTUAL TABLE fts USING fts5(snd, tokenize='trigram')")
    except sqlite3.OperationalError:
        con.close()
        sys.exit("В твоём Python старая версия SQLite без нужного поиска (нужна 3.34+).\n"
                 "Поставь свежий Python 3.10 или новее с python.org и запусти скрипт ещё раз.")
    con.executescript("""
        PRAGMA journal_mode=OFF; PRAGMA synchronous=OFF;
        CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT);
        CREATE TABLE articles(id INTEGER PRIMARY KEY, title TEXT, aliases TEXT, short TEXT,
                              text BLOB, url TEXT, pop REAL);
        CREATE TABLE names(name TEXT, id INTEGER);
    """)
    print("Проход %s: записываю статьи в базу ..." % ("2 из 2" if keep is not None else "1 из 1"))
    t0 = time.time()
    count = 0
    base_url = f"https://{lang}.wikipedia.org/wiki/"
    batch_a, batch_n, batch_f = [], [], []

    def flush():
        con.executemany("INSERT INTO articles VALUES (?,?,?,?,?,?,?)", batch_a)
        con.executemany("INSERT INTO names VALUES (?,?)", batch_n)
        con.executemany("INSERT INTO fts(rowid, snd) VALUES (?,?)", batch_f)
        con.commit()
        batch_a.clear()
        batch_n.clear()
        batch_f.clear()

    for aid, d in iter_docs(path, limit):
        if not is_article(d) or (keep is not None and aid not in keep):
            continue
        title = d["title"]
        text = d["text"].strip()
        forced = bool(FORCE_TITLE.match(title))
        if (len(text) < 150 and not forced) or is_disambig(d, lang):
            continue
        aliases = alias_list(d, title)
        short = make_short(d.get("opening_text"), text)
        blob = zlib.compress(text[:cap].encode("utf-8"), 6)
        url = base_url + urllib.parse.quote(title.replace(" ", "_"), safe="_(),:")
        batch_a.append((aid, title, "\n".join(aliases), short, blob, url, popularity(d)))
        seen = set()
        for nm in [title] + aliases:
            for variant in (LIB.norm_name(nm), LIB.norm_name(LIB.strip_parens(nm))):
                if variant and variant not in seen:
                    seen.add(variant)
                    batch_n.append((variant, aid))
        batch_f.append((aid, LIB.search_text([title] + aliases)))
        count += 1
        if count % 5000 == 0:
            flush()
        if count % 50000 == 0:
            print(f"  записано {count} статей, {int(time.time() - t0)} с")
    flush()
    print("Строю индекс (это быстро) ...")
    con.execute("CREATE INDEX names_name ON names(name)")
    meta = {"schema": str(LIB.SCHEMA_VERSION), "lang": lang, "mode": mode, "count": str(count),
            "dump_date": dump_date, "dump_file": dump_file,
            "built_at": time.strftime("%Y-%m-%d %H:%M"),
            "source": f"https://{lang}.wikipedia.org/ (CirrusSearch dump)",
            "license": "CC BY-SA 4.0 (and GFDL), https://creativecommons.org/licenses/by-sa/4.0/"}
    con.executemany("INSERT INTO meta VALUES (?,?)", list(meta.items()))
    con.commit()
    con.execute("PRAGMA optimize")
    con.close()
    try:
        os.replace(tmp, out_db)
    except PermissionError:
        sys.exit("Не могу заменить старую библиотеку: она открыта. Закрой питомца и запусти скрипт ещё раз.\n"
                 f"(новая база готова: {tmp})")
    return count, meta


def write_notice(folder, lang, meta):
    text = f"""ИСТОЧНИК И ЛИЦЕНЗИЯ ДАННЫХ БИБЛИОТЕКИ / DATA SOURCE AND LICENSE
=================================================================

Файл library_{lang}.db содержит тексты статей Википедии ({lang}.wikipedia.org),
выгруженные из дампа {meta['dump_file']} (дата дампа: {meta['dump_date']}).
Тексты авторов Википедии распространяются по лицензии
Creative Commons Attribution-ShareAlike 4.0 International (CC BY-SA 4.0),
https://creativecommons.org/licenses/by-sa/4.0/deed.ru
(а также по GNU Free Documentation License, где это указано у статьи).

Внесённые изменения: из статей убрана разметка, текст преобразован в простой текст,
длинные статьи сокращены, добавлено краткое описание (первая строка статьи).
Авторы каждой статьи указаны в истории её правок на сайте Википедии; ссылка на статью
хранится в базе и показывается в карточке («Открыть в Википедии»); страница истории —
та же ссылка с добавлением ?action=history.

Эти тексты остаются под CC BY-SA 4.0 и НЕ покрываются лицензией программы (GPL v3).
Содержимое базы можно использовать на условиях CC BY-SA 4.0: с указанием авторства,
ссылкой на лицензию, указанием изменений и под той же лицензией.

The file library_{lang}.db contains text from {lang}.wikipedia.org (dump {meta['dump_file']},
{meta['dump_date']}), licensed under CC BY-SA 4.0 by Wikipedia contributors. Changes: markup
removed, plain text, long articles shortened, a short description added. Authors are
credited via the article link / page history. These texts are NOT covered by the program's GPL v3 license.

Собрано: {meta['built_at']}
"""
    with open(os.path.join(folder, "LIBRARY_NOTICE.txt"), "w", encoding="utf-8") as f:
        f.write(text)


def self_test(out_db):
    """Берёт из готовой базы несколько самых известных статей и проверяет, что поиск их находит."""
    lib = LIB.Library(out_db)
    titles = [r[0] for r in lib._con.execute("SELECT title FROM articles ORDER BY pop DESC LIMIT 5")]
    ok = sum(1 for t in titles if any(c[1] == t for c in lib.candidates(t)))
    lib.close()
    print(f"Проверка поиска: нашлось {ok} из {len(titles)} пробных статей.")


def main():
    ap = argparse.ArgumentParser(description="Сборка офлайн-библиотеки знаний для питомца")
    ap.add_argument("--lang", default="ru", choices=("ru", "uk", "en"))
    ap.add_argument("--mode", choices=("light", "full"))
    ap.add_argument("--top", type=int, default=LIGHT_TOP, help="сколько статей в лёгкой версии")
    ap.add_argument("--file", help="уже скачанный дамп (.json.gz)")
    ap.add_argument("--dir", default=os.path.join(HERE, LIB.LIB_FOLDER), help="куда класть базу")
    ap.add_argument("--keep", action="store_true", help="не удалять скачанный дамп после сборки")
    ap.add_argument("--yes", action="store_true", help="не задавать вопросов")
    ap.add_argument("--limit-docs", type=int, default=0, help="для проверки: обработать только первые N статей")
    args = ap.parse_args()

    mode = args.mode
    if not mode:
        print("Какую библиотеку собрать?\n"
              "  1 — лёгкая: самые известные статьи (%d шт.), быстрее и меньше места\n"
              "  2 — полная: вся Википедия выбранного языка (много места и времени)" % args.top)
        mode = "full" if input("Введи 1 или 2 и нажми Enter [1]: ").strip() == "2" else "light"
    os.makedirs(args.dir, exist_ok=True)
    out_db = os.path.join(args.dir, LIB.db_name(args.lang))

    if args.file:
        dump_path = os.path.abspath(args.file)
        m = re.search(r"(\d{8})", os.path.basename(dump_path))
        dump_date = m.group(1) if m else "?"
        downloaded = False
    else:
        url, dump_date = find_dump(args.lang)
        dump_path = os.path.join(args.dir, os.path.basename(url))
        size = remote_size(url)
        print(f"Найден дамп от {dump_date}: {os.path.basename(url)}, размер {human(size) if size else 'неизвестен'}")
        free = shutil.disk_usage(args.dir).free
        print(f"Свободно на диске: {human(free)}")
        have = os.path.getsize(dump_path) if os.path.exists(dump_path) else 0
        if size and free + have < size * 1.5 and not args.yes:
            if input("Места может не хватить (нужно примерно размер дампа + запас). Продолжить? [y/N]: ").lower() != "y":
                return
        elif not args.yes and not os.path.exists(dump_path):
            if input("Скачать? [Y/n]: ").strip().lower() == "n":
                return
        if not (os.path.exists(dump_path) and size and os.path.getsize(dump_path) == size):
            download(url, dump_path, size)
        downloaded = True

    t0 = time.time()
    keep = pick_threshold(dump_path, args.top, args.limit_docs) if mode == "light" else None
    count, meta = build(dump_path, out_db, args.lang, mode, keep, args.limit_docs, dump_date,
                        os.path.basename(dump_path))
    write_notice(args.dir, args.lang, meta)
    print(f"\nГОТОВО: {count} статей, файл {out_db}, размер {human(os.path.getsize(out_db))}, "
          f"заняло {int((time.time() - t0) // 60)} мин.")
    self_test(out_db)
    if downloaded and not args.keep and not args.limit_docs:
        try:
            os.remove(dump_path)
            print("Скачанный дамп удалён (он больше не нужен). Чтобы оставить его, добавь параметр --keep.")
        except OSError:
            pass
    print("Теперь запусти питомца как обычно.")


if __name__ == "__main__":
    main()
