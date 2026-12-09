# ----------------------------------------------------------------------------
# Своя офлайн-библиотека знаний (замена поиску в Википедии по интернету).
# Это только «читатель» базы library_ru.db (SQLite), которую собирает build_library.py.
# Ничего не качает, интернет не нужен. Только стандартная библиотека Python:
# этот файл подключается и питомцем, и скриптом сборки, поэтому PyQt здесь не нужен.
# ----------------------------------------------------------------------------
import os
import pathlib
import re
import sqlite3
import threading
import zlib

LIB_FOLDER = "library"            # папка рядом с main.py
SCHEMA_VERSION = 1


def db_name(lang):
    return f"library_{lang}.db"


def norm_name(s):
    """Название для поиска: строчные, «ё» -> «е», лишние пробелы убраны."""
    return re.sub(r"\s+", " ", (s or "").lower().replace("ё", "е")).strip()


def strip_parens(s):
    return re.sub(r"\s*\([^)]*\)", "", s).strip()


def norm_sound(w):
    """Как слово звучит: Стейтем / Стэтхэм сближаются. Те же правила, что и в
    transparency._transp_norm_sound (если меняешь тут — поменяй и там)."""
    w = w.lower().replace("ё", "е").replace("й", "и").replace("э", "е").replace("ы", "и")
    w = w.replace("ь", "").replace("ъ", "")
    return re.sub(r"(.)\1+", r"\1", w)


def words_of(s):
    return re.findall(r"[a-zа-яіїєґ0-9]+", norm_name(s))


def _stem(snd):
    return snd[:max(3, min(len(snd) - 2, 6))]


def _trigrams(snd):
    return sorted({snd[i:i + 3] for i in range(len(snd) - 2)})


def search_text(names):
    """Текст для быстрого поиска: названия без скобок, в «звуковой» записи, по строке на название."""
    out = []
    for n in names:
        base = strip_parens(n)
        ws = words_of(base)
        if ws:
            out.append(" ".join(norm_sound(w) for w in ws))
    return "\n".join(dict.fromkeys(out))


def default_dir(base_dir, cfg_dir=""):
    d = (cfg_dir or "").strip()
    if d:
        return d if os.path.isabs(d) else os.path.join(base_dir, d)
    return os.path.join(base_dir, LIB_FOLDER)


class Library:
    def __init__(self, path):
        self.path = path
        self._lock = threading.Lock()
        # адрес файла в виде URI (так работают и пути с пробелами, и русские буквы в имени папки)
        uri = pathlib.Path(os.path.abspath(path)).as_uri() + "?mode=ro"
        self._con = sqlite3.connect(uri, uri=True, check_same_thread=False)
        self._con.row_factory = None
        row = self._con.execute("SELECT value FROM meta WHERE key='schema'").fetchone()
        if not row or int(row[0]) != SCHEMA_VERSION:
            raise RuntimeError("библиотека другой версии — пересобери её скриптом build_library.py")
        self.meta = dict(self._con.execute("SELECT key, value FROM meta").fetchall())

    def close(self):
        try:
            self._con.close()
        except sqlite3.Error:
            pass

    def _rows(self, ids):
        if not ids:
            return []
        marks = ",".join("?" * len(ids))
        got = {r[0]: r for r in self._con.execute(
            f"SELECT id, title, aliases, pop FROM articles WHERE id IN ({marks})", ids)}
        return [got[i] for i in ids if i in got]

    def candidates(self, query, fuzzy=False, limit=80):
        """Список (id, заголовок, [другие названия], известность) — кого проверять по _transp_title_score.
        fuzzy=False: точное название и совпадение по основам слов (быстро).
        fuzzy=True: ещё и «на слух» (Стейтем ≈ Стэтхэм) — запускается, только если обычный поиск пуст."""
        q = norm_name(query.lstrip("§"))
        words = words_of(q)
        ids = []

        def add(rows):
            for (i,) in rows:
                if i not in ids:
                    ids.append(i)
        with self._lock:
            try:
                if not fuzzy:
                    keys = {q, strip_parens(q)}
                    for k in keys:
                        add(self._con.execute("SELECT DISTINCT id FROM names WHERE name=? LIMIT 50", (k,)))
                    stems = [_stem(norm_sound(w)) for w in words if len(norm_sound(w)) >= 3][:4]
                    if stems:
                        match = " AND ".join(f'"{s}"' for s in stems)
                        add(self._con.execute(
                            "SELECT f.rowid FROM fts f JOIN articles a ON a.id = f.rowid "
                            "WHERE fts MATCH ? ORDER BY a.pop DESC LIMIT ?", (match, limit)))
                else:
                    groups = []
                    for w in words:
                        s = norm_sound(w)
                        if len(s) >= 4 and not s.isdigit():
                            groups.append("(" + " OR ".join(f'"{t}"' for t in _trigrams(s)) + ")")
                    if groups:
                        add(self._con.execute(
                            "SELECT rowid FROM fts WHERE fts MATCH ? ORDER BY rank LIMIT ?",
                            (" AND ".join(groups[:3]), limit * 2)))
            except sqlite3.OperationalError:
                return []
            rows = self._rows(ids[:limit * 2])
        return [(i, t, [a for a in (al or "").split("\n") if a], p) for i, t, al, p in rows]

    def article(self, aid):
        """(заголовок, кратко, подробно, ссылка) — ровно то, что возвращает transp_lookup."""
        with self._lock:
            row = self._con.execute(
                "SELECT title, short, text, url FROM articles WHERE id=?", (aid,)).fetchone()
        if not row:
            return None
        title, short, blob, url = row
        text = zlib.decompress(blob).decode("utf-8", "replace") if blob else ""
        return title, short or "", text, url or ""


_CACHE = {}
_CACHE_LOCK = threading.Lock()


def get_library(base_dir, lang="ru", cfg_dir=""):
    """Открытая библиотека для языка или None (файла нет / он повреждён)."""
    path = os.path.join(default_dir(base_dir, cfg_dir), db_name(lang))
    with _CACHE_LOCK:
        hit = _CACHE.get(path)
        try:
            stamp = os.path.getmtime(path)
        except OSError:
            if hit:
                hit[1].close()
                _CACHE.pop(path, None)
            return None
        if hit and hit[0] == stamp:
            return hit[1]
        if hit:
            hit[1].close()
            _CACHE.pop(path, None)
        try:
            lib = Library(path)
        except (sqlite3.Error, RuntimeError, OSError):
            return None
        _CACHE[path] = (stamp, lib)
        return lib


def library_info(base_dir, lang="ru", cfg_dir=""):
    """Для меню: (число статей, дата дампа) или None, если библиотеки нет."""
    lib = get_library(base_dir, lang, cfg_dir)
    if lib is None:
        return None
    return lib.meta.get("count", "?"), lib.meta.get("dump_date", "?")
