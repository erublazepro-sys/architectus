import ast
import collections
import difflib
import glob
import html as _html
import importlib.util
import json
import math
import os
import queue
import re
import threading
import time
import urllib.request
from PyQt6.QtCore import QObject, pyqtSignal
from array import array
from .config import APP_CONTACT, APP_NAME, APP_VERSION, BASE_DIR, IS_WINDOWS, REPO_URL
from .i18n import T
from .library import get_library
from .typofix import _COMMON
from .song import _rms16
from .weather import _ssl_ctx


# ----------------------------------------------------------------------------
# Питомец
# ----------------------------------------------------------------------------
# ----------------------------------------------------------------------------
# Режим прозрачности: питомец садится (папка prozrachnost), слушает микрофон и звук
# компьютера (собеседника в звонке) и показывает вокруг себя летающие белые стикеры
# (до 5 штук) с подсказками. ЛКМ по стикеру — небольшое окно с подробностями,
# закрывается только крестиком. ПКМ по стикеру — закрепить (красный, не вытесняется
# новыми, но летает так же), повторный ПКМ — открепить.
# Подсказки: ловит в речи ключевые слова и ищет их в Википедии.
# Нужны библиотеки:  pip install faster-whisper PyAudioWPatch
# Речь распознаётся локально (faster-whisper + модель Whisper из папки whisper рядом
# с main.py), звук никуда не отправляется. Звук и текст на диск не пишутся.
# ----------------------------------------------------------------------------
TRANSP_STATE = "prozrachnost"
PEREVOD_STATE = "perevod"   # режим переводчика: стоит в своей анимации, рядом окошко с переводом

# Языки, доступные в переключателях сверху окна переводчика:
# (код для перевода, короткая подпись, полное имя, код для распознавания речи)
TRANSLATE_LANGS = [
    ("ru", "RU", "Русский", "ru-RU"),
    ("en", "EN", "English", "en-US"),
    ("uk", "UK", "Українська", "uk-UA"),
]
TRANSLATE_LANG_BY_CODE = {code: (short, name, speech) for code, short, name, speech in TRANSLATE_LANGS}


_TRANSP_STOP = set("""
а без более бы был была были было быть в вам вас весь во вот все всё всего всех вы где да даже для
до его ее её если есть еще ещё же за здесь и из или им их к как ко когда кто ли либо мне может мы на
надо наш не него нее неё нет ни них но ну о об однако он она они оно от очень по под при с со так
также такой там те тем то того тоже той только том ты у уже хотя чего чей чем что чтобы чье чья эта
эти это этот я короче вообще типа просто значит кстати например сейчас сегодня завтра вчера потом
тогда тут вроде блин давай давайте ладно хорошо нормально конечно спасибо пожалуйста привет пока
здравствуйте слушай слушайте смотри смотрите понимаешь знаешь кажется наверное может быть именно
человек люди время раз года году лет день дела дело штука вещь вещи вопрос ответ проблема момент
сторона место слово слова часть случай образом компания компанию компании история историю
информация информацию ситуация ситуацию работа работу работе проект проекта проекты деньги денег
неделю неделе минуту минуты секунду телефон телефона сообщение сообщения интернет интернете какой какая какие какое который которая которые
которое потому поэтому почему зачем сколько много мало больше меньше лучше хуже самое самый
the and for with that this you are was were have has not but what when where which who how
""".split())

# окончания, по которым слово скорее глагол / прилагательное / наречие, а не предмет
_TRANSP_BAD_ENDINGS = (
    "ться", "тся", "ся", "ть", "ешь", "ете", "ишь", "ите", "ала", "ила", "ела", "ыла", "али", "или",
    "ели", "ыли", "ало", "ило", "ело", "ают", "яют", "ует", "ают", "ят", "ут", "ет", "ит",
    "ый", "ий", "ой", "ая", "яя", "ое", "ее", "ые", "ие", "ого", "его", "ому", "ему", "ыми",
    "ими", "ную", "ную", "ски", "ично", "ально", "енно", "ьно", "очно",
)

_TRANSP_WORD_RE = re.compile(r"[A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9][A-Za-zА-Яа-яЁёІіЇїЄєҐґ0-9\-]*")


def _transp_log(msg):
    try:
        with open(os.path.join(BASE_DIR, "prozrachnost_log.txt"), "a", encoding="utf-8") as f:
            f.write(time.strftime("%H:%M:%S ") + msg + "\n")
    except OSError:
        pass


# --- Ловля имён, названий, событий, учреждений, аббревиатур и терминов ---
# Распознавание речи (Google) пишет имена и названия с большой буквы, но с большой буквы
# у него и первое слово каждой фразы («Сделай», «Включи») — его проверяем отдельно.
_TRANSP_CONNECT = {"на", "и", "де", "да", "ди", "дель", "фон", "ван", "дер", "ле", "ла", "аль",
                   "ибн", "бен", "of", "the", "de", "da", "von", "van", "der", "del", "la", "le", "and"}
# слова-«якоря» событий и учреждений: «Вторая мировая война», «Московский университет»,
# «Министерство иностранных дел», «Олимпийские игры», «Нобелевская премия»
_TRANSP_ANCHORS = (
    "войн", "революци", "битв", "сражени", "восстани", "переворот", "блокад", "оккупаци",
    "чемпионат", "олимпиад", "кубок", "кубк", "турнир", "фестивал", "преми", "выбор", "саммит",
    "катастроф", "авари", "землетрясени", "теракт", "пандеми", "эпидеми", "кризис", "реформ",
    "университет", "институт", "академи", "министерств", "банк", "театр", "музей", "корпораци",
    "парти", "собор", "храм", "монастыр", "дворец", "дворц", "библиотек", "больниц", "лице",
    "завод", "комбинат", "договор", "пакт", "конференци", "импери", "королевств", "республик",
    "союз", "федераци", "организаци", "агентств", "служб", "комитет", "парламент", "дум",
    "конгресс", "сенат", "суд", "консерватори", "галере", "стадион", "аэропорт", "вокзал",
    "игры", "игр", "канал", "орден", "движени", "миссия", "миссии", "программ", "операци",
)
_TRANSP_ADJ_RE = re.compile(r"(ая|яя|ий|ый|ой|ое|ее|ые|ие|ого|его|ому|ему|ую|юю|ых|их|ом|ем|ым|им|ской|ского|"
                            r"ских|ским|ском|\d+-?[а-я]*)$")
# окончания глаголов/наречий: так заканчиваются «Сделай», «Включи», «Согласно», «Открываю»
_TRANSP_VERBISH = ("ть", "ться", "тся", "ся", "сь", "ла", "ло", "ли", "л", "ем", "им", "ешь", "ишь",
                   "ет", "ит", "ут", "ют", "ат", "ят", "ите", "йте", "ай", "ей", "уй", "ой", "ю",
                   "чи", "ди", "ри", "ни", "ви", "би", "пи", "ши", "жи", "ки", "зи", "но", "ко", "то")
# слово-термин (существительное «по делу»): браузер, пневматика, демократия, алгоритм …
_TRANSP_TERM_RE = re.compile(
    r"(ци[яиюейя]|сия|сии|зия|зии|ость|ости|изм|изма|изму|измом|ист|иста|исты|тор|тора|торы|"
    r"логи[яиюей]|графи[яиюей]|номи[яиюей]|метр|метра|скоп|ика|ики|ику|ер|ера|еры|ор|ора|оры|"
    r"ант|анта|ент|ента|аж|ажа|ура|уры|уре|ид|ида|ат|ата|ин|ина|оид|ия|ии|ию)$")
_TRANSP_GENERIC = set("""
человек люди мужчина женщина ребёнок дети друг подруга мама папа брат сестра работа дом квартира
машина деньги ребята компьютер интернет программа система вопрос ответ проблема минута секунда
неделя месяц пример момент вариант способ результат процесс уровень порядок интерес характер
семейство подсемейство объект объекта причина причине использование использования написано
сценарист продюсер режиссёр режиссёром актёр актриса певец певица премьера премьеры столица
столицы площадь площади начало конец середина половина информатор номер номера галочка галочку
парочка парочку голос голоса окно окошко кнопка кнопку файл файлы папка папку экран экрана
""".split())


_TRANSP_EN_STOP = set("""
i you he she it we they me him her us them my your his its our their this that these those a an the
and or but if so to of in on at by for with from up out about into over after is are was were be been
have has had do does did will would can could should may might must not no yes ok okay hello hi bye
what when where which who why how all any some just very really also too here there now then well
""".split())


# TODO_CLAUDE: этапы 1-3 ГОТОВЫ (отбор; частота; точность Википедии и пауза на каждый запрос).
#   ДАЛЬШЕ: ждать проверки автором на живой речи, править замечания; по команде «финал»
#   выдать полный код и удалить все TODO_CLAUDE.

# части речи, разделённые знаками препинания: имена через запятую не склеиваем
_TRANSP_SPLIT_RE = re.compile(r"([.!?…]+(?=\s|$)|[,;:()\[\]«»\"“”]|\s[—–-]\s)")
_TRANSP_MONTHS = ("января", "февраля", "марта", "апреля", "мая", "июня", "июля", "августа",
                  "сентября", "октября", "ноября", "декабря")
_TRANSP_NOT_NAMES = set("""
январь февраль март апрель май июнь июль август сентябрь октябрь ноябрь декабрь
понедельник вторник среда четверг пятница суббота воскресенье бог господи боже
фильм фильма фильмы сериал сериала актёр актер актриса режиссёр режиссер персонаж герой
фирма бренд продукт компания событие события новость новости видео ролик канал
""".split()) | set(_TRANSP_MONTHS)
# прилагательные, которые не делают из «кризиса» или «банка» конкретное событие/учреждение
_TRANSP_WEAK_ADJ = re.compile(
    r"(нов|стар|больш|маленьк|сам|эт|так|как|наш|ваш|мо|тво|сво|ваш|хорош|плох|перв|последн|"
    r"следующ|прошл|друг|кажд|люб|весь|вс|очередн|местн|крупн|главн|важн|сильн|настоящ|целы|одн)"
    r"(ый|ий|ой|ая|яя|ое|ее|ые|ие|ого|его|ому|ему|ую|юю|ых|их|ым|им|ом|ем|й|я|е|и)?")
# якорь + только падежное окончание: «суд» не ловит «судьбу», «дум» — «думаю»
_TRANSP_ANCHOR_RE = re.compile(
    "(?:" + "|".join(sorted(set(_TRANSP_ANCHORS), key=len, reverse=True)) + ")"
    r"(?:а|у|ы|и|е|ом|ой|ам|ами|ах|ов|ь|я|ю|ей|ем|ях|ями|й|ия|ии|ию|ией|ий|иям|иями|иях|"
    r"о|во|ва|ву|ве|вом)?")
_TRANSP_GENITIVE = {"иностранных", "внутренних", "дел", "наук", "искусств", "обороны",
                    "финансов", "здравоохранения", "образования", "мира", "европы"}
_TRANSP_DATE_EVENT_RE = re.compile(
    r"\b((?:теракт|событи|путч|революци|восстани|трагеди)[а-яё]*\s+\d{1,2}(?:-го)?\s+(?:"
    + "|".join(_TRANSP_MONTHS) + r"))\b", re.IGNORECASE)
_TRANSP_YEAR_RE = re.compile(r"\b((?:1[0-9]|20)\d\d)(?:-?й)?\s+(?:год|года|году|годом|годе|г)\b\.?", re.IGNORECASE)
_TRANSP_DAY_RE = re.compile(r"\b([Дд](?:ень|ня|не|нём)\s+(?:Победы|Независимости|Конституции|"
                            r"Победи|Незалежності|святого\s+Валентина))\b")
# бренды, которые часто звучат по-русски и могут прийти со строчной буквы
_TRANSP_BRANDS = re.compile(
    r"(айфон|айпад|андроид|самсунг|сяоми|хуавей|гугл|эппл|майкрософт|яндекс|ютуб|телеграм|"
    r"инстаграм|тикток|фейсбук|нетфликс|плейстейшн|нинтендо|тесл|тойот|мерседес|фольксваген|"
    r"адидас|макдональдс|нвидиа)(а|у|ы|е|ом|ой|ов)?", re.IGNORECASE)


def _transp_is_first_junk(word, next_word=""):
    """Первое слово предложения с большой буквы: имя это или просто начало фразы."""
    lw = word.lower()
    if _TRANSP_BRANDS.fullmatch(word):
        return False
    if re.fullmatch(r"[A-Za-z][A-Za-z0-9\-+#.]*", word):
        return lw in _TRANSP_EN_STOP or lw in _TRANSP_STOP
    if lw in _TRANSP_STOP or lw in _TRANSP_GENERIC or lw in _TRANSP_NOT_NAMES:
        return True
    if next_word[:1].isupper() and not lw.endswith(("ть", "ться", "йте", "ите", "ешь", "али", "или", "ели", "яли")):
        return False            # «Джим Керри», «Роман Абрамович» — это имя
    if lw in _COMMON.get("ru", ()):
        return True
    if len(lw) >= 7 and lw.endswith(("ть", "ться", "ла", "ло", "ли", "ем", "ешь", "ет", "ют", "ут",
                                     "ите", "но", "ется", "ал", "ил")):
        return True             # «Согласно», «Посмотрите» — точно не имя
    return lw.endswith(_TRANSP_VERBISH)


def _transp_segments(text):
    """[(слова, начало_предложения)] — куски фразы между знаками препинания."""
    start = True
    for i, part in enumerate(_TRANSP_SPLIT_RE.split(text)):
        if i % 2:
            start = start or part[0] in ".!?…"
            continue
        words = _TRANSP_WORD_RE.findall(part)
        if words:
            yield words, start
            start = False


def _transp_events(words):
    """События и учреждения по слову-якорю. Возвращает [(a, b)] — границы в списке слов."""
    spans = []
    for i, w in enumerate(words):
        if not _TRANSP_ANCHOR_RE.fullmatch(w.lower()):
            continue
        a = i
        while a > 0 and i - a < 3:
            prev = words[a - 1]
            low = prev.lower()
            if low in _TRANSP_STOP or low in _TRANSP_NOT_NAMES or _TRANSP_WEAK_ADJ.fullmatch(low) \
                    and not (low.startswith("перв") and words[a].lower().startswith("миров")):
                break
            if not (_TRANSP_ADJ_RE.search(low) or prev[:1].isupper() and a - 1 > 0):
                break
            a -= 1
        b = i + 1
        if b < len(words) and words[b].lower() in ("имени", "им"):
            b += 1
        while b < len(words) and b - i <= 3 and (words[b][:1].isupper()
                                                  or words[b].lower() in _TRANSP_GENITIVE):
            b += 1
        if b + 1 < len(words) and words[b].lower() == "по" and words[b + 1].lower().endswith(("у", "ю")):
            b += 2              # «чемпионат мира по футболу»
        # год: «Олимпиада 1980 года», «чемпионат мира 2018»
        j = b + 1 if b < len(words) and words[b].lower() in ("в", "на") else b
        if j < len(words) and re.fullmatch(r"(1[0-9]|20)\d\d", words[j]):
            b = j + 1
        if b - a >= 2:          # одно слово «война» само по себе — не событие
            spans.append((a, b))
    return spans



_RU_ORD_STEMS = (("перв", 1), ("втор", 2), ("трет", 3), ("четверт", 4), ("пят", 5), ("шест", 6),
                 ("седьм", 7), ("восьм", 8), ("девят", 9), ("десят", 10), ("одиннадцат", 11),
                 ("двенадцат", 12), ("тринадцат", 13), ("четырнадцат", 14), ("пятнадцат", 15),
                 ("шестнадцат", 16), ("семнадцат", 17), ("восемнадцат", 18), ("девятнадцат", 19),
                 ("двадцат", 20), ("тридцат", 30), ("сороков", 40), ("пятидесят", 50),
                 ("шестидесят", 60), ("семидесят", 70), ("восьмидесят", 80), ("девяност", 90))
_RU_ORD_END = r"(?:ый|ой|ий|ом|ого|ому|ым|ая|ое|ую|ою|ья|ье|ьем|ьего|ьему)"
_RU_YEAR_WORD = ("год", "года", "году", "годом", "годе")


def _ru_ordinal(word):
    """«третьем» -> 3, «сороковом» -> 40, «двадцатом» -> 20; не порядковое — None."""
    for stem, val in _RU_ORD_STEMS:
        if re.fullmatch(stem + _RU_ORD_END, word):
            return val
    return None


def _ru_year_words(text):
    """«в тысяча девятьсот сорок третьем году» -> «в 1943 году» (Whisper часто пишет год словами)."""
    hund = {"двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500, "шестьсот": 600,
            "семьсот": 700, "восемьсот": 800, "девятьсот": 900}
    tens = {"двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
            "семьдесят": 70, "восемьдесят": 80, "девяносто": 90}
    toks = list(re.finditer(r"[А-Яа-яЁё]+", text))
    words = [m.group(0).lower().replace("ё", "е") for m in toks]
    out, last, i = [], 0, 0
    while i < len(words):
        if words[i] not in ("тысяча", "тысячи"):
            i += 1
            continue
        first, mult = i, 1
        if i > 0 and words[i - 1] in ("две", "два"):
            first, mult = i - 1, 2
        elif i > 0 and words[i - 1] == "одна":
            first = i - 1
        total, j = 1000 * mult, i + 1
        if j < len(words) and words[j] in hund:
            total += hund[words[j]]
            j += 1
        done = False
        if j < len(words) and words[j] in tens:
            total += tens[words[j]]
            j += 1
            if j < len(words) and _ru_ordinal(words[j]) in range(1, 10):
                total += _ru_ordinal(words[j])
                j += 1
                done = True
        elif j < len(words) and _ru_ordinal(words[j]):
            total += _ru_ordinal(words[j])
            j += 1
            done = True
        if done and j < len(words) and words[j] in _RU_YEAR_WORD and 1000 <= total <= 2099:
            out.append(text[last:toks[first].start()])
            out.append(str(total) + " ")
            last = toks[j].start()
            i = j
            continue
        i += 1
    out.append(text[last:])
    return "".join(out)


def transp_keywords(text, limit=5):
    """Из распознанной фразы достаёт то, что стоит поискать (самое вероятное — первым):
    события и учреждения (в том числе с датами), имена актёров и персонажей, названия в
    кавычках, бренды, продукты, компании, аббревиатуры и, если больше ничего нет, термин.
    Возвращает список строк; события помечены — у них первым символом «§»."""
    text = _ru_year_words(text or "")
    found = []                  # (важность, порядок, запрос)

    def add(rank, q, mark=""):
        q = q.strip(" -")
        if len(q) >= 2 and not q.isdigit():
            found.append((rank, len(found), mark + q))

    for rx in (_TRANSP_DATE_EVENT_RE, _TRANSP_DAY_RE):
        for m in rx.finditer(text):
            add(0, m.group(1), "§")
    # названия в кавычках: фильмы, игры, продукты
    for m in re.finditer(r"[«“\"]([^«»“”\"]{2,60})[»”\"]", text):
        q = m.group(1).strip()
        if q[:1].isupper() and len(q.split()) <= 6 and q.lower() not in _TRANSP_STOP:
            add(1, q)

    plain = []                  # слова вне имён — кандидаты в термины
    for words, sent_start in _transp_segments(text):
        used = set()
        for a, b in _transp_events(words):
            add(0, " ".join(words[a:b]), "§")
            used.update(range(a, b))

        run = []

        def flush():
            while run and (run[0].lower() in _TRANSP_NOT_NAMES or run[0].lower() in _TRANSP_GENERIC
                           or run[0].lower() in _TRANSP_CONNECT):
                run.pop(0)      # «Актёр Джим Керри» -> «Джим Керри»
            if run:
                q = " ".join(run[:4])
                add(2 if len(run) > 1 else 3, q)
            run.clear()

        for idx, w in enumerate(words):
            if idx in used:
                flush()
                continue
            low = w.lower()
            latin = bool(re.match(r"[A-Za-z]", w))
            nxt = words[idx + 1] if idx + 1 < len(words) else ""
            cap = len(w) > 1 and (w[:1].isupper() or latin and not w.islower()
                                  or bool(_TRANSP_BRANDS.fullmatch(w))) \
                and (low not in _TRANSP_STOP or w == "Том" and nxt[:1].isupper()) \
                and not (latin and low in _TRANSP_EN_STOP)
            if cap and idx == 0 and sent_start and _transp_is_first_junk(w, nxt):
                cap = False
            if cap:
                if w.isupper() and len(w) <= 6 and not run and not nxt[:1].isupper():
                    add(2, w)   # аббревиатура: ВВП, НАТО, NASA
                else:
                    run.append(w)
            elif run and low in _TRANSP_CONNECT and nxt[:1].isupper() and low != "и":
                run.append(w)   # «Леонардо да Винчи»
            elif run and w.isdigit() and len(w) <= 4 and re.match(r"[A-Za-z]", run[-1]) \
                    or run and w.isdigit() and _TRANSP_BRANDS.fullmatch(run[-1]):
                run.append(w)   # «iPhone 15», «PlayStation 5»
            elif latin and len(w) >= 3 and low not in _TRANSP_STOP and low not in _TRANSP_EN_STOP \
                    and re.search(r"[а-яё]", text, re.IGNORECASE):
                flush()
                add(3, w)       # латиница в русской речи — бренд или программа
            else:
                flush()
                plain.append(low)
        flush()

    # год сам по себе: «1942 год», «в 1942 году», просто «1942» — статья «1942 год»
    if len(found) < 3:
        ym = _TRANSP_YEAR_RE.search(text) or re.fullmatch(r"\W*((?:1[0-9]|20)\d\d)\W*", text)
        if ym:
            add(3, f"{ym.group(1)} год")

    # термины — только если ничего лучше в фразе не нашлось
    if not found:
        common = _COMMON.get("ru", ())
        for lw in plain:
            if len(lw) >= 8 and lw not in common and lw not in _TRANSP_STOP \
                    and lw not in _TRANSP_GENERIC and lw not in _TRANSP_NOT_NAMES \
                    and _TRANSP_TERM_RE.search(lw) and not lw.endswith(_TRANSP_BAD_ENDINGS) \
                    and not lw.endswith(_TRANSP_VERBISH[:12]):
                add(4, lw)
                break

    out, seen = [], []
    for _, _, q in sorted(found):
        key = q.lstrip("§").lower()
        if any(f" {key} " in f" {s} " for s in seen):
            continue            # уже есть целиком или внутри более длинного запроса
        seen.append(key)
        out.append(q)
    return out[:limit]


def _transp_stem(word):
    w = word.lower().split()[0] if word.strip() else ""
    return w[:max(3, min(6, len(w) - 2))]


def _http_user_agent():
    """Википедия просит в User-Agent название программы, версию и контакт автора
    (задай ARCHITECTUS_CONTACT или впиши APP_CONTACT / REPO_URL вверху файла).
    Заголовок должен быть латиницей, поэтому неподходящий контакт заменяется заглушкой."""
    contact = (APP_CONTACT or "").strip() or (REPO_URL or "").strip()
    try:
        contact.encode("ascii")
    except UnicodeEncodeError:
        contact = ""
    return f"{APP_NAME}/{APP_VERSION} ({contact or 'contact-not-set'})"


_TRANSP_WIKI_LOCK = threading.Lock()
_TRANSP_WIKI_LAST = [0.0]      # когда закончился прошлый запрос к Википедии


def _transp_http_json(url, timeout=6.0):
    req = urllib.request.Request(url, headers={
        "User-Agent": _http_user_agent(),
        "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout, context=_ssl_ctx()) as resp:
        return json.loads(resp.read().decode("utf-8", "replace"))


def gtranslate(text, sl, tl, timeout=8.0):
    """Переводит text с языка sl на tl бесплатным способом Google Translate
    (обычный HTTP-запрос, без ключа и без библиотек — как поиск в Википедии выше)."""
    text = (text or "").strip()
    if not text:
        return ""
    if sl == tl:
        return text
    url = ("https://translate.googleapis.com/translate_a/single?client=gtx&dt=t"
           f"&sl={urllib.parse.quote(sl)}&tl={urllib.parse.quote(tl)}"
           f"&q={urllib.parse.quote(text)}")
    data = _transp_http_json(url, timeout=timeout)
    try:
        return "".join(part[0] for part in data[0] if part and part[0])
    except (IndexError, TypeError, KeyError) as exc:
        raise RuntimeError(f"пустой ответ переводчика: {exc!r}") from exc


# --- Локальное распознавание речи для режима прозрачности (faster-whisper) ---
# Модель Whisper лежит в папке whisper рядом с main.py (см. описание в начале файла).
# Ни звук, ни текст никуда не отправляются.
_WHISPER = {"model": None, "path": None}
_WHISPER_LOCK = threading.Lock()
# фразы, которые Whisper «выдумывает» на тишине и шуме — такие результаты выбрасываем
_WHISPER_JUNK = ("субтитр", "продолжение следует", "спасибо за просмотр", "редактор субтитров",
                 "подписывайтесь на канал", "дякую за перегляд", "thanks for watching",
                 "subtitles by", "amara.org", "dimatorzok", "корректор а", "приятного просмотра",
                 "ставьте лайк", "не забудьте подписаться", "всем пока", "спасибо, что смотрели",
                 "спасибо что смотрели", "до новых встреч", "дякуємо за перегляд",
                 "thank you for watching", "субтитри")
# слово, в котором Whisper уверен меньше этого, из текста выбрасываем (оно и даёт «слова, которых
# не говорили»); если уверенность по всей фразе ниже второго числа — фразу не берём вообще
_WHISPER_MIN_WORD_PROB = 0.45
# имена и названия (слова с большой буквы) — редкие слова, Whisper в них честно сомневается,
# поэтому для них порог намного мягче, иначе «Джейсон Стейтем» теряет фамилию
_WHISPER_MIN_NAME_PROB = 0.2
_WHISPER_MIN_PHRASE_PROB = 0.4


def _whisper_model_dir(cfg):
    """Папка с моделью faster-whisper (там лежит model.bin): transparency_whisper_model из конфига,
    а если пусто — папка whisper рядом с main.py (или её подпапка). Нет модели — пустая строка."""
    chosen = str((cfg or {}).get("transparency_whisper_model", "") or "").strip()
    if chosen:
        path = chosen if os.path.isabs(chosen) else os.path.join(BASE_DIR, chosen)
        return path if os.path.isfile(os.path.join(path, "model.bin")) else ""
    root = os.path.join(BASE_DIR, "whisper")
    if os.path.isfile(os.path.join(root, "model.bin")):
        return root
    found = sorted(glob.glob(os.path.join(root, "*", "model.bin")))
    return os.path.dirname(found[0]) if found else ""


def _whisper_load(model_dir):
    """Загружает модель один раз и держит в памяти (загрузка занимает несколько секунд)."""
    with _WHISPER_LOCK:
        if _WHISPER["model"] is not None and _WHISPER["path"] == model_dir:
            return _WHISPER["model"]
        from faster_whisper import WhisperModel
        # не занимаем все ядра, иначе во время распознавания дёргается и питомец, и весь компьютер
        threads = max(2, min(4, (os.cpu_count() or 4) // 3))
        _WHISPER["model"] = WhisperModel(model_dir, device="cpu", compute_type="int8",
                                         cpu_threads=threads)
        _WHISPER["path"] = model_dir
        try:
            mb = os.path.getsize(os.path.join(model_dir, "model.bin")) // (1024 * 1024)
            _transp_log(f"модель Whisper: {os.path.basename(model_dir)} ({mb} МБ)")
        except OSError:
            pass
        return _WHISPER["model"]


def _pcm16_to_16k(data, rate):
    """Моно int16 с любой частотой -> float32 16 кГц (так Whisper принимает звук)."""
    import numpy as np
    x = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768.0
    if rate != 16000 and x.size > 1:
        if rate > 16000:
            # настоящий фильтр низких частот (обрезаем всё выше ~7 кГц), иначе при понижении
            # частоты появляется «звон» и модель хуже понимает слова
            cutoff = 7000.0 / rate
            taps = 101
            t = np.arange(taps) - (taps - 1) / 2.0
            h = np.sinc(2.0 * cutoff * t) * np.hamming(taps)
            h = (h / h.sum()).astype(np.float32)
            x = np.convolve(x, h, mode="same").astype(np.float32)
        n = max(1, int(x.size * 16000.0 / rate))
        x = np.interp(np.linspace(0, x.size - 1, n), np.arange(x.size), x).astype(np.float32)
    # тихий микрофон -> подтягиваем громкость (не больше чем в 8 раз), чтобы речь была отчётливой
    if x.size:
        peak = float(np.abs(x).max())
        if 0.002 < peak < 0.5:
            x = np.clip(x * min(8.0, 0.5 / peak), -1.0, 1.0).astype(np.float32)
    return x


def whisper_recognize(model, data, rate, lang, raw_out=None):
    """Текст сказанной фразы (пустая строка — речи не нашли). Если передать список raw_out,
    в него добавится текст без вырезания неуверенных слов — он нужен для расчётов: в примере
    нельзя терять ни одной цифры, иначе ответ будет неверным."""
    audio = _pcm16_to_16k(data, rate)
    if audio.size < 16000 * 0.4:
        return ""
    segments, _info = model.transcribe(
        audio, language=lang or None, beam_size=3, vad_filter=True,
        vad_parameters={"threshold": 0.55, "min_speech_duration_ms": 250,
                        "min_silence_duration_ms": 400, "speech_pad_ms": 200},
        condition_on_previous_text=False, temperature=0.0,
        word_timestamps=True, without_timestamps=False,
        no_speech_threshold=0.6, log_prob_threshold=-1.0, compression_ratio_threshold=2.4)
    parts = []
    raw_parts = []
    probs = []
    for seg in segments:
        if seg.no_speech_prob > 0.6 and seg.avg_logprob < -0.8:
            continue            # это тишина или шум, а не речь
        if seg.avg_logprob < -1.3:
            continue            # модель сама не уверена — не гадаем
        if getattr(seg, "compression_ratio", 0.0) > 2.4:
            continue            # зацикленный повтор одного и того же — признак «выдумки»
        raw_parts.append(seg.text.strip())
        words = getattr(seg, "words", None)
        if words:
            kept = []
            for w in words:
                p = float(getattr(w, "probability", 1.0) or 0.0)
                probs.append(p)
                is_cap = w.word.strip()[:1].isupper()
                if p >= (_WHISPER_MIN_NAME_PROB if is_cap else _WHISPER_MIN_WORD_PROB):
                    kept.append(w.word)     # слово у Whisper идёт уже с пробелом впереди
            seg_text = "".join(kept).strip()
        else:
            seg_text = seg.text.strip()
        if seg_text:
            parts.append(seg_text)
    text = " ".join(p for p in parts if p).strip()
    if raw_out is not None:
        raw_text = " ".join(p for p in raw_parts if p).strip()
        if any(j in raw_text.lower() for j in _WHISPER_JUNK):
            raw_text = ""
        raw_out.append(raw_text)
    if len(probs) >= 4 and sum(probs) / len(probs) < _WHISPER_MIN_PHRASE_PROB:
        return ""               # длинная фраза в целом неуверенная — скорее всего шум, а не речь
    low = text.lower()
    if any(j in low for j in _WHISPER_JUNK):
        return ""
    toks = re.findall(r"[a-zа-яіїєґ0-9]+", low.replace("ё", "е"))
    if len(re.findall(r"[a-zа-яіїєґ]", low)) < 2:
        return ""
    if len(toks) >= 4 and len(set(toks)) * 3 <= len(toks):
        return ""               # «да да да да да» — типичный повтор из шума
    return text


_TRANSP_WORKS = re.compile(r"фильм|альбом|песня|песни|сингл|сериал|телесериал|мультфильм|роман|"
                           r"повесть|рассказ|группа|игра|телепередача|шоу|журнал|газета|книга|"
                           r"значения|film|album|song|single|series|band|novel|game")


def _transp_words(s):
    return [w for w in re.findall(r"[a-zа-яіїєґ0-9]+", s.lower().replace("ё", "е"))
            if w not in _TRANSP_CONNECT]


def _transp_same_word(q, t):
    """Одно ли это слово с точностью до окончания: «Москве» = «Москва», но «том» ≠ «Томск».
    Числа и латиница должны совпадать точно."""
    if q == t:
        return True
    if q.isdigit() or t.isdigit() or re.search(r"[a-z]", q + t):
        return False
    if min(len(q), len(t)) < 3:
        return False
    stem = q[:max(3, min(len(q) - 2, 6))]
    return t.startswith(stem) and abs(len(q) - len(t)) <= (1 if len(q) <= 3 else 3)


def _transp_norm_sound(w):
    w = w.lower().replace("ё", "е").replace("й", "и").replace("э", "е").replace("ы", "и")
    w = w.replace("ь", "").replace("ъ", "")
    return re.sub(r"(.)\1+", r"\1", w)


def _transp_similar(q, t):
    """Одно и то же имя, написанное по-разному (Стейтем / Стэтхэм, Шварценегер / Шварценеггер)."""
    if len(q) < 5 or len(t) < 5 or re.search(r"[^а-яё]", q + t):
        return False
    a, b = _transp_norm_sound(q), _transp_norm_sound(t)
    return a[0] == b[0] and difflib.SequenceMatcher(None, a, b).ratio() >= 0.8


def _transp_title_score(query, title, event=False):
    """Насколько название статьи похоже на сказанное: 0 — не то, чем больше, тем точнее."""
    t = title.lower().replace("ё", "е")
    paren = " ".join(re.findall(r"\(([^)]*)\)", t))
    twords = _transp_words(re.sub(r"\s*\([^)]*\)", "", t))
    qwords = _transp_words(query)
    if len(qwords) > 1 and ":" in t:
        head = _transp_words(t.split(":")[0])   # «Эйс Вентура: …» — подзаголовок не в счёт
        if len(head) >= 2:
            twords = head
    qwords = [w for w in qwords if len(w) >= 2 or w.isdigit()] or qwords
    if not qwords or not twords:
        return 0.0
    q0 = query.strip()
    if q0.isupper() and 2 <= len(q0) <= 6 and len(qwords) == 1:
        # аббревиатура: ВВП -> «Валовой внутренний продукт», НАТО -> «НАТО»
        if twords == qwords:
            return 3.0
        initials = "".join(w[0] for w in twords)
        return 2.0 if qwords[0] == initials else 0.0
    hits = [w for w in qwords if any(_transp_same_word(w, x) for x in twords)]
    if not event and len(qwords) >= 2 and hits and any(c.isupper() for c in query):
        # в имени из нескольких слов одно слово может быть записано по-другому
        for w in qwords:
            if w not in hits and any(_transp_similar(w, x) for x in twords):
                hits.append(w)
    # годы и числа из запроса обязаны быть в названии (или в скобках): 1980 ≠ 1984
    if any(w.isdigit() and w not in twords and w not in paren for w in qwords):
        return 0.0
    exact = sum(1 for w in qwords if w in twords)
    covered = len(hits) / len(qwords)
    extra = max(0, len(twords) - len(hits))
    is_name = any(c.isupper() for c in query)          # в том числе «iPhone»
    if event:
        # событие: большинство слов (в «Олимпиада 1980» хватает слова и года)
        if len(hits) < max(1, len(qwords) // 2 + 1):
            return 0.0
    else:
        if covered < 1.0:
            return 0.0
        if len(qwords) == 1:
            if len(twords) > (3 if is_name else 2):
                return 0.0
            if not _transp_same_word(qwords[0], twords[0]):
                return 0.0
            if paren and _TRANSP_WORKS.search(paren) and not is_name:
                return 0.0      # обычное слово, а статья про фильм/песню — мимо
        elif len(twords) > len(qwords) + 2:
            return 0.0
    score = 1.0 + covered + exact / len(qwords) - 0.2 * extra
    if paren:
        score -= 0.1            # при равенстве — основная статья, без уточнения в скобках
    return max(0.1, score)


def _transp_wiki_json(url, timeout=6.0):
    """Запрос к Википедии: строго по одному и не чаще раза в секунду — КАЖДЫЙ запрос."""
    with _TRANSP_WIKI_LOCK:
        pause = _TRANSP_WIKI_LAST[0] + 1.0 - time.monotonic()
        if pause > 0:
            time.sleep(pause)
        try:
            return _transp_http_json(url, timeout=timeout)
        finally:
            _TRANSP_WIKI_LAST[0] = time.monotonic()


def transp_lookup(query, lang="ru"):
    """Ищет query в Википедии. Возвращает (заголовок, кратко, подробно, ссылка) или None.
    Запрос, начинающийся с «§», — событие или учреждение (сверка мягче)."""
    event = query.startswith("§")
    query = query.lstrip("§")
    base = f"https://{lang}.wikipedia.org"
    def _scored(q_text):
        d = _transp_wiki_json(
            f"{base}/w/api.php?action=query&list=search&srsearch={urllib.parse.quote(q_text)}"
            f"&srlimit=8&srprop=&srinfo=suggestion&format=json&utf8=1&maxlag=5")
        if d.get("error"):
            raise RuntimeError(f"Википедия: {d['error'].get('code')}")   # не кэшируем сбой
        found = (d.get("query") or {}).get("search") or []
        out = []
        for pos, h in enumerate(found):
            t = h.get("title", "")
            sc = _transp_title_score(q_text, t, event)
            if sc > 0:
                out.append((-sc, pos, t))
        sug = ((d.get("query") or {}).get("searchinfo") or {}).get("suggestion")
        return out, sug

    scored, suggestion = _scored(query)
    if not scored and suggestion and suggestion.lower() != query.lower():
        scored, _ = _scored(suggestion)     # Википедия сама подсказала, как это пишется
    s = title = None
    for _, _, cand in sorted(scored)[:3]:
        got = _transp_wiki_json(f"{base}/api/rest_v1/page/summary/"
                                + urllib.parse.quote(cand.replace(" ", "_"), safe=""))
        if got.get("type") == "disambiguation":
            continue            # страница значений — пробуем следующую подходящую
        if len((got.get("extract") or "").strip()) >= 40:
            s, title = got, cand
            break
    if not s:
        return None
    extract = s["extract"].strip()
    short = (s.get("description") or "").strip()
    url = ((s.get("content_urls") or {}).get("desktop") or {}).get("page") \
        or f"{base}/wiki/" + urllib.parse.quote(title.replace(" ", "_"))
    full = extract
    try:
        # вся статья целиком (обычным текстом), чтобы читать прямо в окошке
        data = _transp_wiki_json(
            f"{base}/w/api.php?action=query&prop=extracts&explaintext=1&exsectionformat=wiki"
            f"&redirects=1&format=json&utf8=1&titles=" + urllib.parse.quote(title), timeout=8.0)
        for page in ((data.get("query") or {}).get("pages") or {}).values():
            txt = (page.get("extract") or "").strip()
            if len(txt) > len(full):
                full = txt
    except Exception as exc:  # noqa: BLE001
        _transp_log(f"полный текст «{title}»: {exc}")
    return s.get("title") or title, short, full[:60000], url


def _lib_common_prefix(a, b):
    n = 0
    for x, y in zip(a, b):
        if x != y:
            break
        n += 1
    return n


def _lib_single_ok(q, title):
    """Для запроса из ОДНОГО слова: подходит ли название статьи. Строже обычной сверки, чтобы
    «Мишу» не давало «Мишари», а «Второе» — «Второе минское соглашение».
    Годится: название из одного слова с тем же началом («Москве» -> «Москва») или
    «Фамилия, Имя» («Эйнштейн» -> «Эйнштейн, Альберт»)."""
    q = _transp_words(q)
    if len(q) != 1:
        return True
    qw = q[0]
    if qw.isdigit():
        return True
    t = title.lower().replace("ё", "е")
    head = re.sub(r"\s*\([^)]*\)", "", t)
    if "," in head:
        words = _transp_words(head.split(",")[0])
    else:
        words = _transp_words(head)
    if len(words) != 1:
        return False
    tw = words[0]
    if qw == tw:
        return True
    if re.search(r"[a-z]", qw + tw):
        return False
    cp = _lib_common_prefix(qw, tw)
    need = max(4, min(len(qw), len(tw)) - 2)
    # отличаться может только окончание: у сказанного слова не больше 2 лишних букв, у названия — не больше 3
    # («Австрии» -> «Австрия» подходит, «Австрии» -> «Австралия» нет)
    return cp >= need and len(qw) - cp <= 2 and len(tw) - cp <= 3


def lib_lookup(query, lib):
    """То же, что transp_lookup, но по своей офлайн-библиотеке (library_<язык>.db): без интернета.
    Возвращает (заголовок, кратко, подробно, ссылка) или None. «§» в начале — событие, как раньше."""
    event = query.startswith("§")
    q = query.lstrip("§")
    qw = _transp_words(q)
    if len(qw) == 1 and not qw[0].isdigit() and len(qw[0]) < 4 and not q.strip().isupper():
        return None             # «Ха», «Ой», «Як», «Ура», «Ага» — слишком короткие, дают случайные статьи
    single = (not event) and len(qw) == 1
    scored = []
    for fuzzy in (False, True):         # сначала быстрый точный поиск, потом «на слух» (Стейтем ≈ Стэтхэм)
        for aid, title, aliases, pop in lib.candidates(q, fuzzy=fuzzy):
            best = 0.0
            if not single or _lib_single_ok(q, title):
                best = _transp_title_score(q, title, event)
            for al in aliases:          # другие названия статьи (перенаправления) — чуть менее надёжны
                if single and not _lib_single_ok(q, al):
                    continue
                best = max(best, _transp_title_score(q, al, event) - 0.05)
            if best > 0:
                scored.append((-round(best, 2), -pop, aid))
        if scored:
            break
    for _, _, aid in sorted(scored)[:3]:
        art = lib.article(aid)
        if art and len(art[2].strip()) >= 40:
            return art
    return None



# ----------------------------------------------------------------------------
# Подсветка в окне подробностей: даты — фиолетовым «неоном», имена людей — оранжевым.
# Окно текста в Qt не умеет настоящее свечение (размытие), поэтому это яркий цветной
# жирный текст на мягкой цветной подложке (как маркер).
# ----------------------------------------------------------------------------
# Схема: красный — заголовки; синий — когда (даты, годы, века); зелёный жирным — кто (люди);
# золотистый — сколько (числа с единицами: %, млн, км…); курсив — «названия в кавычках»;
# жирным — первое предложение статьи (что это такое). Без заливок: только цвет текста.
NEON_DATE_COLOR = "#0a3cff"        # насыщенный синий; по этому цвету окно находит даты, чтобы мигать ими
_NEON_DATE_STYLE = f"color:{NEON_DATE_COLOR}; font-weight:bold"
_NEON_NAME_STYLE = "color:#0f7a4f; font-weight:bold"
_NEON_NUM_STYLE = "color:#a0620a"
_NEON_QUOTE_STYLE = "font-style:italic"
_NEON_LEAD_STYLE = "color:#14172b; font-weight:bold"
_NEON_STYLES = {"d": _NEON_DATE_STYLE, "n": _NEON_NAME_STYLE, "x": _NEON_NUM_STYLE,
                "q": _NEON_QUOTE_STYLE}
_NEON_NUM_RE = re.compile(
    r"(?<![\w.])\d+(?:[ \u00a0]\d{3})*(?:[.,]\d+)?[ \u00a0]?"
    r"(?:%|°[CС]?|(?:тыс|млн|млрд|трлн)\.?(?!\w)|"
    r"(?:км/ч|км²|м²|км|кг|тонн\w*|га|градус\w*|процент\w*|человек|жител\w+|рубл\w+|долл\w+|евро|"
    r"метр\w*|километр\w*|лет)(?!\w))")
_NEON_QUOTE_RE = re.compile(r"«[^«»]{2,80}»")

_NEON_MONTHS_GEN = ("января|февраля|марта|апреля|мая|июня|июля|августа|сентября|октября|"
                    "ноября|декабря")
_NEON_MONTH_ANY = (r"(?:январ[ьяе]|феврал[ьяе]|март[ае]?|апрел[ьяе]|ма[йяе]|июн[ьяе]|июл[ьяе]|"
                   r"август[ае]?|сентябр[ьяе]|октябр[ьяе]|ноябр[ьяе]|декабр[ьяе])")
_NEON_YEAR = r"(?:1\d|20)\d\d"
_NEON_DATE_RES = [
    # «14 марта 1879», «14 марта 1879 года», «9 мая»
    re.compile(r"\b\d{1,2}(?:-го)?\s+(?:" + _NEON_MONTHS_GEN + r")(?:\s+\d{3,4}(?:\s*(?:года|году|г\.|год)(?!\w))?)?",
               re.IGNORECASE),
    # «в марте 1945», «март 1945 года»
    re.compile(r"\b" + _NEON_MONTH_ANY + r"\s+\d{3,4}(?:\s*(?:года|году|г\.|год)(?!\w))?", re.IGNORECASE),
    # «1879—1955», «1939–1945 годов»
    re.compile(r"\b" + _NEON_YEAR + r"\s*[—–-]\s*(?:" + _NEON_YEAR + r"|\d\d)(?:\s*(?:годов|годы|гг?\.)(?!\w))?"),
    # «1943 год», «в 1943 году», «988 год», «1945 г.»
    re.compile(r"\b\d{3,4}(?:-?й)?\s*(?:годов|года|году|годом|годе|год|гг?\.)(?!\w)"),
    # «XIX век», «в XX веке», «V—IV века до н. э.», «19 век»
    re.compile(r"\b[IVX]{1,6}(?:\s*[—–-]\s*[IVX]{1,6})?\s+(?:веков|веках|веке|веку|века|век)(?!\w)"),
    re.compile(r"\b\d{1,2}(?:-?(?:й|го|м|е))?\s+(?:веков|веке|веку|века|век)(?!\w)"),
    # просто год после предлога: «в 1879», «до 1991», «с 2005»
    re.compile(r"\b(?:в|во|с|со|до|после|к|около|от|по|на|и|или)\s+(" + _NEON_YEAR + r")\b(?!\s*(?:человек|тыс|км|кг|руб|долл|%))", re.IGNORECASE),
    # год в скобках: «(1879)»
    re.compile(r"(?<=\()(" + _NEON_YEAR + r")(?=\))"),
]

_NEON_NAMES_RU = """
александр алексей андрей антон аркадий арсений артем артур борис вадим валентин валерий василий
виктор виталий владимир владислав вячеслав геннадий георгий глеб григорий даниил денис дмитрий
евгений егор иван игорь илья кирилл константин леонид максим михаил никита николай олег павел
петр роман руслан сергей станислав степан тимофей федор филипп юрий ярослав лев марк матвей семен
эдуард анатолий афанасий вениамин давид захар лука макар назар ян
александра алина алиса анастасия анна валентина валерия вера виктория галина дарья евгения
екатерина елена елизавета зинаида инна ирина кристина ксения лариса лидия любовь людмила
маргарита марина мария надежда наталья нина оксана ольга полина раиса светлана софия софья
тамара татьяна ульяна юлия яна мила милла
арнольд альберт айзек исаак джейсон джордж джон джеймс джозеф дэвид майкл мэттью мэтью ричард
роберт томас том стивен стив билл генри чарльз уильям вильям фридрих карл людвиг вольфганг
иоганн адольф наполеон лионель криштиану диего пабло хуан пьер жан жак франсуа луи шарль
леонардо микеланджело никола нил илон джефф тим кристофер николас дональд джо барак
анджелина скарлетт мэрилин мерил кейт эмма дженнифер натали ангела маргарет элизабет адам
олександр володимир микола петро андрій сергій дмитро василь богдан тарас михайло олексій
катерина наталія олена тетяна світлана
""".split()


def _neon_forms():
    forms = set()
    for n in _NEON_NAMES_RU:
        forms.add(n)
        base = n[:-1]
        if n.endswith(("й", "ь")):
            forms.update(base + e for e in ("я", "ю", "ем", "е", "и", "ей"))
        elif n.endswith("а"):
            forms.update(base + e for e in ("ы", "е", "у", "ой", "и", "ою", "ей"))
        elif n.endswith("я"):
            forms.update(base + e for e in ("и", "е", "ю", "ей", "ей"))
        else:
            forms.update(n + e for e in ("а", "у", "ом", "е", "ем", "ы"))
    return forms


_NEON_FORMS = _neon_forms()
_NEON_WORD = r"[А-ЯЁІЇЄҐ][а-яёіїєґ]+(?:-[А-ЯЁІЇЄҐа-яёіїєґ]+)?"
_NEON_RUN_RE = re.compile(_NEON_WORD + r"(?:[  ]+" + _NEON_WORD + r"){0,2}")
_NEON_COMMA_RE = re.compile(r"(" + _NEON_WORD + r"),[  ]+(" + _NEON_WORD + r")")
_NEON_INITIALS_RE = re.compile(r"(?:[А-ЯЁ]\.[  ]?){1,2}" + _NEON_WORD)
_NEON_PATRONYMIC = re.compile(r"[а-яё]+(?:ович|евич|ьич|овна|евна|ична|инична|оглы|кызы)(?:а|у|ем|ом|е|ы|и|ой|ою)?$")


def _neon_is_given(word):
    return word.lower().replace("ё", "е") in _NEON_FORMS


def _neon_is_patron(word):
    return bool(_NEON_PATRONYMIC.match(word.lower().replace("ё", "е")))


def _neon_spans(text, known=None):
    """[(начало, конец, 'd' или 'n')] — где в строке даты и имена людей (даты главнее).
    known — общий набор фамилий статьи: найденная в одном абзаце подсвечивается и в следующих."""
    spans = []
    if known is None:
        known = set()

    def free(a, b):
        return all(b <= x or a >= y for x, y, _ in spans)

    for rx in _NEON_DATE_RES:
        for m in rx.finditer(text):
            a, b = m.span(1) if rx.groups else m.span()
            if free(a, b):
                spans.append((a, b, "d"))
    surnames = []
    for m in _NEON_COMMA_RE.finditer(text):         # «Эйнштейн, Альберт»
        if _neon_is_given(m.group(2)) and free(m.start(), m.end()):
            spans.append((m.start(), m.end(), "n"))
            surnames.append(m.group(1))
    for m in _NEON_INITIALS_RE.finditer(text):      # «А. С. Пушкин»
        if free(m.start(), m.end()):
            spans.append((m.start(), m.end(), "n"))
            surnames.append(m.group(0).split()[-1].split(".")[-1])
    for m in _NEON_RUN_RE.finditer(text):           # «Джейсон Стейтем», «Пушкин Александр Сергеевич»
        words = list(re.finditer(_NEON_WORD, m.group(0)))
        i = 0
        while i < len(words):
            w = words[i].group(0)
            if _neon_is_given(w) and i + 1 < len(words):
                j = i + 1
                if j + 1 < len(words) and _neon_is_patron(words[j].group(0)):
                    j += 1
                a, b = m.start() + words[i].start(), m.start() + words[j].end()
                if free(a, b):
                    spans.append((a, b, "n"))
                    surnames.append(words[j].group(0))
                i = j + 1
            elif any(_neon_is_patron(x.group(0)) for x in words) and len(words) >= 2:
                a, b = m.start() + words[0].start(), m.start() + words[-1].end()
                if free(a, b):
                    spans.append((a, b, "n"))
                    surnames.extend(x.group(0) for x in words if not _neon_is_patron(x.group(0)))
                break
            else:
                i += 1
    # фамилия дальше по тексту отдельным словом («Эйнштейн родился…» после «Альберт Эйнштейн»)
    known.update(w for w in surnames if len(w) >= 4)
    stems = {w.lower().replace("ё", "е")[:max(4, len(w) - 2)] for w in known}
    if stems:
        for m in re.finditer(_NEON_WORD, text):
            lw = m.group(0).lower().replace("ё", "е")
            if len(lw) >= 4 and any(lw.startswith(st) and len(lw) - len(st) <= 3 for st in stems) \
                    and free(m.start(), m.end()):
                spans.append((m.start(), m.end(), "n"))
    for m in _NEON_NUM_RE.finditer(text):           # «30 %», «1,5 млн», «12 км»
        if free(m.start(), m.end()):
            spans.append((m.start(), m.end(), "x"))
    for m in _NEON_QUOTE_RE.finditer(text):         # «Интерстеллар» — курсивом, если внутри нет другой подсветки
        if free(m.start(), m.end()):
            spans.append((m.start(), m.end(), "q"))
    return sorted(spans)


_LEAD_ABBR = {"род", "ум", "г", "гг", "в", "вв", "н", "э", "им", "т", "д", "п", "ул", "см", "др", "пр",
              "св", "напр", "англ", "нем", "фр", "лат", "греч", "итал", "исп", "рус", "укр", "тыс",
              "млн", "млрд", "руб", "долл", "ок", "стр"}


def _transp_lead_split(line):
    """Первое предложение абзаца: (начало, остальное) или None. Точки в «род.», «г.», в скобках не в счёт."""
    for m in re.finditer(r"([А-Яа-яЁёA-Za-z]+)([.!?])(?=[ \u00a0]+[А-ЯЁA-Z«\"(])", line):
        if m.group(2) == "." and (len(m.group(1)) <= 2 or m.group(1).lower() in _LEAD_ABBR):
            continue
        pos = m.end()
        if pos < 15 or line[:pos].count("(") != line[:pos].count(")"):
            continue
        return line[:pos], line[pos:]
    return None


def _transp_mark(line, known=None):
    """Строка статьи -> безопасный HTML с подсвеченными датами и именами."""
    spans = _neon_spans(line, known)
    if not spans:
        return _html.escape(line)
    out, pos = [], 0
    for a, b, kind in spans:
        out.append(_html.escape(line[pos:a]))
        style = _NEON_STYLES[kind]
        out.append(f'<span style="{style}">{_html.escape(line[a:b])}</span>')
        pos = b
    out.append(_html.escape(line[pos:]))
    return "".join(out)


# разделы в конце статьи, которые в окошке не нужны
_TRANSP_SKIP_SECTIONS = ("примечания", "ссылки", "литература", "см. также", "источники",
                         "notes", "references", "external links", "see also", "further reading",
                         "bibliography", "примітки", "посилання", "література", "див. також")


def transp_article_html(text, rich=True):
    """Обычный текст статьи (заголовки вида == Раздел ==) -> аккуратный HTML."""
    out = []
    skip_level = None
    known_names = set()         # фамилии, уже найденные в этой статье
    lead_done = not rich        # первое предложение первого абзаца выделяем жирным один раз
    mark = (lambda t: _transp_mark(t, known_names)) if rich else _html.escape
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        m = re.fullmatch(r"(={2,6})\s*(.*?)\s*\1", line)
        if m:
            level = len(m.group(1))
            name = m.group(2)
            if skip_level is not None and level > skip_level:
                continue
            skip_level = None
            if name.lower() in _TRANSP_SKIP_SECTIONS:
                skip_level = level
                continue
            tag = "h3" if level == 2 else "h4"
            out.append(f'<{tag} style="color:#e8132e">{_html.escape(name)}</{tag}>')
            continue
        if skip_level is not None:
            continue
        if not lead_done:
            lead_done = True
            parts = _transp_lead_split(line) if len(line) >= 60 else None
            if parts:
                out.append(f'<p><span style="{_NEON_LEAD_STYLE}">{mark(parts[0])}</span>{mark(parts[1])}</p>')
                continue
        out.append(f"<p>{mark(line)}</p>")
    # заголовки, после которых ничего нет, убираем
    clean = []
    for item in out:
        if clean and clean[-1].startswith("<h") and item.startswith("<h") \
                and int(item[2]) <= int(clean[-1][2]):
            clean.pop()
        clean.append(item)
    if clean and clean[-1].startswith("<h"):
        clean.pop()
    return "".join(clean)


# ----------------------------------------------------------------------------
# Расчёты: если в разговоре прозвучало выражение (7/8, 2 + 2, сто двадцать пять умножить на три,
# 20 процентов от 150) или уравнение с иксом (x + 2 = 5), питомец сразу выдаёт отдельный
# стикер «выражение = результат». Считается на компьютере, без интернета и без ИИ.
# ----------------------------------------------------------------------------
_RU_HUND = {"сто": 100, "двести": 200, "триста": 300, "четыреста": 400, "пятьсот": 500,
            "шестьсот": 600, "семьсот": 700, "восемьсот": 800, "девятьсот": 900}
_RU_TENS = {"двадцать": 20, "тридцать": 30, "сорок": 40, "пятьдесят": 50, "шестьдесят": 60,
            "семьдесят": 70, "восемьдесят": 80, "девяносто": 90}
_RU_TEENS = {"десять": 10, "одиннадцать": 11, "двенадцать": 12, "тринадцать": 13,
             "четырнадцать": 14, "пятнадцать": 15, "шестнадцать": 16, "семнадцать": 17,
             "восемнадцать": 18, "девятнадцать": 19}
_RU_UNITS = {"один": 1, "одна": 1, "одно": 1, "одну": 1, "два": 2, "две": 2, "три": 3,
             "четыре": 4, "пять": 5, "шесть": 6, "семь": 7, "восемь": 8, "девять": 9}
_RU_THOUSANDS = {"тысяча": 1000, "тысячи": 1000, "тысяч": 1000, "тысячу": 1000,
                 "миллион": 10 ** 6, "миллиона": 10 ** 6, "миллионов": 10 ** 6,
                 "миллиард": 10 ** 9, "миллиарда": 10 ** 9, "миллиардов": 10 ** 9}
# те же числа в других падежах: «разделить на двух», «из пяти вычесть три»
_RU_UNITS.update({"двух": 2, "трех": 3, "четырех": 4, "пяти": 5, "шести": 6, "семи": 7,
                  "восьми": 8, "девяти": 9})
_RU_TENS.update({"двадцати": 20, "тридцати": 30, "сорока": 40, "пятидесяти": 50,
                 "шестидесяти": 60, "семидесяти": 70, "восьмидесяти": 80, "девяноста": 90})
_RU_TEENS.update({"десяти": 10})
_RU_HUND.update({"ста": 100})
_MATH_PHRASES = (
    # «раздели 100 на 4», «умножь 5 на 3»: действие стоит перед числами
    (r"\b(?:раздели|подели|разделить|поделить)\s+(\d+(?:[.,]\d+)?)\s+на\s+", r"\1 / "),
    (r"\b(?:умножь|помножь|умножить|помножить)\s+(\d+(?:[.,]\d+)?)\s+на\s+", r"\1 * "),
    (r"\bумножить на\b|\bумноженное на\b|\bпомножить на\b|\bумножить\b", " * "),
    (r"\bразделить на\b|\bподелить на\b|\bделить на\b|\bделенное на\b", " / "),
    (r"\bв степени\b|\bв степень\b", " ** "),
    (r"\bв квадрате\b", " ** 2 "),
    (r"\bв кубе\b", " ** 3 "),
    (r"\bумножь на\b|\bпомножь на\b|\bумножь\b", " * "),
    (r"\bподели на\b|\bраздели на\b|\bразделить\b|\bподелить\b", " / "),
    (r"\b(?:квадратный )?корень(?: квадратный)? из\b|\bкорень\b", " √ "),
    (r"\bплюс\b|\bприбавить\b|\bприбавь\b|\bдобавить\b|\bсложить с\b", " + "),
    (r"\bминус\b|\bотнять\b|\bотними\b|\bвычесть\b|\bвычти\b", " - "),
    (r"\bравно\b|\bравняется\b|\bбудет\b", " = "),
    (r"\bикс\b", " x "),
    # украинский и английский (Google обычно и так присылает цифры)
    (r"\bпомножити на\b|\bпомножене на\b|\bmultiplied by\b|\btimes\b", " * "),
    (r"\bподілити на\b|\bподілене на\b|\bdivided by\b", " / "),
    (r"\bв квадраті\b|\bsquared\b", " ** 2 "),
    (r"\bв кубі\b|\bcubed\b", " ** 3 "),
    (r"\bto the power of\b|\bв степені\b", " ** "),
    (r"\bplus\b", " + "),
    (r"\bminus\b|\bмінус\b", " - "),
    (r"\bдорівнює\b|\bequals\b|\bis equal to\b", " = "),
    (r"\bікс\b", " x "),
)
_MATH_NUM = re.compile(r"\d+(?:\.\d+)?")


def _ru_words_to_digits(text):
    """«сто двадцать пять» -> «125», «две тысячи пять» -> «2005» (числительные в тексте)."""
    def kind(w):
        if w in _RU_HUND:
            return "h", _RU_HUND[w]
        if w in _RU_TENS:
            return "t", _RU_TENS[w]
        if w in _RU_TEENS:
            return "e", _RU_TEENS[w]
        if w in _RU_UNITS:
            return "u", _RU_UNITS[w]
        if w in ("ноль", "нуль"):
            return "z", 0
        return None, 0

    words = re.findall(r"\w+|\W+", text)
    allowed = {None: "hteuz", "h": "teu", "t": "u"}   # что может идти следом
    out, i = [], 0
    while i < len(words):
        k, _ = kind(words[i])
        if k is None and words[i] not in _RU_THOUSANDS:
            out.append(words[i])
            i += 1
            continue
        total = cur = 0
        prev = None
        j, end = i, i
        while j < len(words):
            w = words[j]
            kk, val = kind(w)
            if kk is not None and kk in allowed.get(prev, ""):
                cur += val
                prev = kk
                end = j + 1
                j += 1
            elif w in _RU_THOUSANDS and (cur or prev is None) and prev != "z":
                total += (cur or 1) * _RU_THOUSANDS[w]
                cur = 0
                prev = None
                end = j + 1
                j += 1
            elif w.isspace() and j + 1 < len(words):
                j += 1
            else:
                break
        if end == i:             # ничего не собралось — идём дальше
            out.append(words[i])
            i += 1
            continue
        out.append(str(total + cur))
        i = end
    return "".join(out)


def _math_fmt(v):
    if isinstance(v, complex):
        raise ValueError("complex")
    if abs(v) >= 1e15:
        return "%.6g" % v
    if abs(v - round(v)) < 1e-9:
        return str(int(round(v)))
    if abs(v) < 1e-4:
        return "%.3g" % v
    s = ("%.6f" % v).rstrip("0").rstrip(".")
    return s if s not in ("", "-0") else "0"


def _math_eval(expr, xv=None):
    """Считает арифметику без eval: только числа, + - * / **, скобки и x."""
    def ev(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)) \
                and not isinstance(n.value, bool):
            return n.value
        if isinstance(n, ast.Name) and n.id == "x" and xv is not None:
            return xv
        if isinstance(n, ast.UnaryOp) and isinstance(n.op, (ast.UAdd, ast.USub)):
            v = ev(n.operand)
            return v if isinstance(n.op, ast.UAdd) else -v
        if isinstance(n, ast.BinOp):
            a, b = ev(n.left), ev(n.right)
            if isinstance(n.op, ast.Add):
                return a + b
            if isinstance(n.op, ast.Sub):
                return a - b
            if isinstance(n.op, ast.Mult):
                return a * b
            if isinstance(n.op, ast.Div):
                return a / b
            if isinstance(n.op, ast.Pow):
                if abs(b) > 12 or abs(a) > 1e6:
                    raise ValueError("слишком большая степень")
                return a ** b
        if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "sqrt" \
                and len(n.args) == 1 and not n.keywords:
            v = ev(n.args[0])
            if v < 0:
                raise ValueError("корень из отрицательного")
            return math.sqrt(v)
        raise ValueError("не арифметика")
    r = ev(ast.parse(expr, mode="eval").body)
    if isinstance(r, complex):
        raise ValueError("complex")
    return r


def _math_show(toks):
    out = ""
    for k in toks:
        if k in ("+", "-", "*", "="):
            out += " " + ("×" if k == "*" else k) + " "
        elif k == "**":
            out += "^"
        else:
            out += k
    return re.sub(r"\s+", " ", out).strip()


def _sqrt_expr(expr):
    """«√ 16» -> «sqrt(16)», «√ (3 + 1)» -> «sqrt((3 + 1))» (для вычисления)."""
    return re.sub(r"√\s*(\d+(?:\.\d+)?|\([^()]*\))", lambda m: "sqrt(" + m.group(1) + ")", expr)


def _math_run(run):
    """Один кусок из чисел и знаков -> (заголовок, подробности) или None."""
    toks = ["x" if k == "х" else k for k in run]
    isnum = lambda k: bool(_MATH_NUM.fullmatch(k))  # noqa: E731
    if "=" not in toks:       # «5 х 3» без равно — это умножение, а не икс
        toks = ["*" if (k == "x" and 0 < i < len(toks) - 1 and isnum(toks[i - 1])
                        and isnum(toks[i + 1])) else k for i, k in enumerate(toks)]
    while toks and toks[0] in ("+", "*", "/", "**", "=", ")"):
        toks.pop(0)
    while toks and toks[-1] in ("+", "-", "*", "/", "**", "=", "("):
        toks.pop()
    has_sqrt = "√" in toks
    if sum(1 for k in toks if isnum(k) or k == "x") < (1 if has_sqrt else 2):
        return None
    if not has_sqrt and not any(k in ("+", "-", "*", "/", "**") for k in toks):
        return None
    if re.fullmatch(r"\d{1,2} / \d{1,2} / \d{2,4}", " ".join(toks)):
        return None          # дата, а не деление
    eqs = toks.count("=")
    try:
        if eqs == 1 and "x" not in toks:
            # «два плюс два равно четыре», «сколько будет 2 + 2»: отвечаем на сторону с действием
            pos = toks.index("=")
            ops = ("+", "-", "*", "/", "**", "√")
            side = next((sd for sd in (toks[:pos], toks[pos + 1:]) if any(k in ops for k in sd)), None)
            if side is None:
                return None
            toks, eqs = side, 0
        if eqs == 0:
            if "x" in toks:
                return None
            res = _math_eval(_sqrt_expr(" ".join(toks)))
            title = f"{_math_show(toks)} = {_math_fmt(res)}"
            return title, title
        if eqs > 1 or "x" not in toks:
            return None
        pos = toks.index("=")
        left, right = " ".join(toks[:pos]), " ".join(toks[pos + 1:])
        if not left or not right:
            return None

        def f(xv):
            return _math_eval(_sqrt_expr(left), xv) - _math_eval(_sqrt_expr(right), xv)
        f0, f1, f2 = f(0.0), f(1.0), f(2.0)
        a = (f2 - 2 * f1 + f0) / 2          # f(x) = a x² + b x + c
        b = f1 - f0 - a
        c = f0
        if abs(a) < 1e-9:
            if abs(b) < 1e-9:
                return None
            ans = "x = " + _math_fmt(-c / b)
        else:
            d = b * b - 4 * a * c
            if d < -1e-9:
                ans = T("нет вещественных корней")
            elif abs(d) <= 1e-9:
                ans = "x = " + _math_fmt(-b / (2 * a))
            else:
                r1 = (-b + math.sqrt(d)) / (2 * a)
                r2 = (-b - math.sqrt(d)) / (2 * a)
                ans = f"x = {_math_fmt(r1)} {T('или')} x = {_math_fmt(r2)}"
        title = f"{_math_show(toks)} → {ans}"
        return title, title
    except (ValueError, ZeroDivisionError, OverflowError, SyntaxError, RecursionError):
        return None


def transp_math(text):
    """Находит в услышанной фразе расчёты. Возвращает список (заголовок, подробности)."""
    t = _ru_words_to_digits(text.lower().replace("ё", "е"))
    results = []
    pct = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|процент\w*|відсот\w*|percent)\s+(?:от|від|of)\s+(\d+(?:[.,]\d+)?)")
    for m in pct.finditer(t):
        a, b = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
        title = f"{_math_fmt(a)}% {T('от')} {_math_fmt(b)} = {_math_fmt(a * b / 100)}"
        results.append((title, title))
    t = pct.sub(" ", t)
    for pat, rep in _MATH_PHRASES:
        t = re.sub(pat, rep, t)
    t = t.replace("×", " * ").replace("÷", " / ").replace("·", " * ").replace("^", " ** ")
    t = re.sub(r"\b\d{1,3}(?:[ \u00a0\u202f]\d{3})+\b", lambda m: re.sub(r"\D", "", m.group(0)), t)
    t = re.sub(r"(?<=\d),(?=\d)", ".", t)
    t = re.sub(r"(?<=\d)-(?=\d)", " ~ ", t)        # «5-6 раз», «2024-2025» — это не вычитание
    toks = re.findall(r"\d+(?:\.\d+)?|\*\*|[-+*/()=]|\w+|[^\s\w]", t)
    run = []
    for tok in toks + [None]:
        if tok is not None and (_MATH_NUM.fullmatch(tok) or tok in ("+", "-", "*", "/", "**", "(", ")",
                                                                    "=", "x", "х", "√")):
            run.append(tok)
            continue
        if run:
            res = _math_run(run)
            if res:
                results.append(res)
            run = []
    return results


class _TranspSignal(QObject):
    # заголовок, кратко, подробно, ссылка ("calc" — расчёт, иначе ссылка на статью Википедии)
    card = pyqtSignal(str, str, str, str)
    notice = pyqtSignal(str)


class _PhraseCutter:
    """Режет поток звука на фразы по паузам (простейший детектор речи)."""

    def __init__(self, rate, threshold, on_phrase, pause=0.8, max_len=12.0, min_loud=0.5):
        self.pause, self.max_len, self.min_loud = pause, max_len, min_loud
        self.rate = rate
        self.threshold = threshold
        self.on_phrase = on_phrase
        self.pre = collections.deque(maxlen=4)   # ~0.4 c до начала речи
        self.buf = []
        self.loud_time = 0.0
        self.total = 0.0
        self.quiet = 0.0

    def feed(self, mono, seconds):
        loud = _rms16(mono) >= self.threshold
        if not self.buf:
            if loud:
                self.buf = list(self.pre) + [mono]
                self.loud_time = seconds
                self.total = seconds
                self.quiet = 0.0
            else:
                self.pre.append(mono)
            return
        self.buf.append(mono)
        self.total += seconds
        if loud:
            self.loud_time += seconds
            self.quiet = 0.0
        else:
            self.quiet += seconds
        if self.quiet >= self.pause or self.total >= self.max_len:
            if self.loud_time >= self.min_loud:
                self.on_phrase(b"".join(self.buf), self.rate)
            self.buf = []
            self.pre.clear()


class TranspListener:
    """Слушает микрофон и звук системы, распознаёт речь прямо на компьютере (faster-whisper),
    вылавливает в ней ключевые слова и ищет их в Википедии.
    Всё в фоновых потоках, наружу — только сигналы _TranspSignal."""

    def __init__(self, cfg, signal, own_busy):
        self.cfg = cfg
        self.sig = signal
        self.own_busy = own_busy
        self.active = False
        self._gen = 0
        self._phrases = queue.Queue(maxsize=12)
        self._queries = queue.Queue(maxsize=20)
        self._seen = {}            # основа слова -> когда искали
        self._math_seen = {}       # расчёт -> когда показывали (чтобы не повторять)
        self._pa = None
        self._streams = []
        self._workers_started = False
        self._pa_lock = threading.Lock()      # открытие/закрытие звука — по одному
        self._state_lock = threading.Lock()   # кому сейчас принадлежат потоки звука
        self._shown = {}           # статья -> когда показывали
        self._cache = {}           # запрос -> ответ Википедии (повторно не спрашиваем)

    # ---- управление
    def start(self):
        if self.active:
            return
        # Только проверяем, что библиотеки установлены. Сам импорт долгий (секунды) —
        # раньше он шёл прямо здесь и замораживал питомца при включении режима.
        for module, package in (("faster_whisper", "faster-whisper"),
                                ("pyaudiowpatch", "PyAudioWPatch")):
            if importlib.util.find_spec(module) is None:
                self.sig.notice.emit(T("Режиму прозрачности нужна библиотека:\n")
                                     + "pip install " + package)
                return
        if not _whisper_model_dir(self.cfg):
            _transp_log("модель распознавания речи не найдена (папка whisper рядом с main.py)")
            self.sig.notice.emit(T(
                "Режиму прозрачности нужна модель распознавания речи.\n"
                "Положи папку модели Whisper в папку whisper\n"
                "рядом с main.py (инструкция — в начале main.py)"))
            return
        self.active = True
        self._gen += 1
        _transp_log("файл transparency.py: версия 2026-12-09-g (яркие даты, умная цветовая схема, красные заголовки)")
        self._seen.clear()
        self._shown = {}
        if not self._workers_started:
            self._workers_started = True
            threading.Thread(target=self._recognize_loop, daemon=True).start()
            threading.Thread(target=self._search_loop, daemon=True).start()
        threading.Thread(target=self._boot, args=(self._gen,), daemon=True).start()

    def _boot(self, gen):
        """Фоновый запуск: сначала звук (слушать начинаем сразу), потом модель речи."""
        try:
            self._open_streams(gen)
        except Exception as exc:  # noqa: BLE001
            _transp_log(f"звук не открылся: {exc!r}")
            if gen == self._gen and self.active:
                self.sig.notice.emit(T("Не получилось открыть ни микрофон,\nни звук компьютера"))
        if gen == self._gen and self.active:
            self._preload_model(gen)

    def _preload_model(self, gen):
        """Модель грузится заранее (несколько секунд), чтобы первая фраза не ждала."""
        try:
            _whisper_load(_whisper_model_dir(self.cfg))
        except Exception as exc:  # noqa: BLE001
            _transp_log(f"модель распознавания речи не загрузилась: {exc!r}")
            if gen == self._gen and self.active:
                self.sig.notice.emit(T(
                    "Модель распознавания речи не загрузилась\n(подробности — в prozrachnost_log.txt)"))

    def stop(self):
        self.active = False
        self._gen += 1
        self._close()
        for qu in (self._phrases, self._queries):
            try:
                while True:
                    qu.get_nowait()
            except queue.Empty:
                pass

    def _close(self):
        """Закрытие звука может ждать Windows — делаем это в фоне, чтобы окно не замирало."""
        with self._state_lock:
            streams, pa = self._streams, self._pa
            self._streams, self._pa = [], None
        if streams or pa is not None:
            threading.Thread(target=self._shutdown_audio, args=(streams, pa), daemon=True).start()

    def _shutdown_audio(self, streams, pa):
        with self._pa_lock:
            for st in streams:
                try:
                    st.stop_stream()
                    st.close()
                except Exception:  # noqa: BLE001
                    pass
            if pa is not None:
                try:
                    pa.terminate()
                except Exception:  # noqa: BLE001
                    pass

    # ---- захват звука
    def _make_callback(self, channels, cutter, gen, is_loopback):
        def cb(in_data, frame_count, time_info, status):
            import pyaudiowpatch as pyaudio
            if gen != self._gen or not self.active:
                return (None, pyaudio.paComplete)
            try:
                if is_loopback and self.own_busy():
                    mono = bytes(len(in_data) // max(1, channels))   # свои звуки питомца не слушаем
                elif channels > 1:
                    a = array("h")
                    a.frombytes(in_data)
                    mono = a[0::channels].tobytes()
                else:
                    mono = in_data
                cutter.feed(mono, frame_count / float(cutter.rate))
            except Exception:  # noqa: BLE001
                pass
            return (None, pyaudio.paContinue)
        return cb

    def _push_phrase(self, src):
        def push(data, rate):
            try:
                self._phrases.put_nowait((src, data, rate))
            except queue.Full:
                pass   # не успеваем распознавать — старое важнее не задерживать
        return push

    def _open_streams(self, gen):
        import pyaudiowpatch as pyaudio
        with self._pa_lock:
            if gen != self._gen:
                return
            pa = pyaudio.PyAudio()
            streams = []
            opened = self._open_inputs(pyaudio, pa, streams, gen)
        with self._state_lock:
            stale = gen != self._gen
            if not stale:
                self._pa, self._streams = pa, streams
        if stale:                       # режим успели выключить, пока открывали
            self._shutdown_audio(streams, pa)
            return
        if opened:
            self.sig.notice.emit(T("Режим прозрачности: слушаю\n") + " + ".join(opened))
        else:
            self.sig.notice.emit(T("Не получилось открыть ни микрофон,\nни звук компьютера"))

    def _open_inputs(self, pyaudio, pa, streams, gen):
        opened = []
        # микрофон (ты)
        if self.cfg.get("transparency_mic", True):
            try:
                dev = pa.get_default_input_device_info()
                rate = int(dev["defaultSampleRate"])
                cut = _PhraseCutter(rate, float(self.cfg.get("transparency_mic_rms", 300)),
                                    self._push_phrase("mic"),
                                   pause=0.6, max_len=8.0, min_loud=0.4)
                st = pa.open(format=pyaudio.paInt16, channels=1, rate=rate, input=True,
                             input_device_index=dev["index"], frames_per_buffer=max(256, rate // 10),
                             stream_callback=self._make_callback(1, cut, gen, False))
                streams.append(st)
                opened.append(T("микрофон"))
                _transp_log(f"микрофон: {dev['name']} ({rate} Гц)")
            except Exception as exc:  # noqa: BLE001
                _transp_log(f"микрофон не открылся: {exc}")
        # звук компьютера (собеседник в звонке, видео)
        if self.cfg.get("transparency_system", True) and IS_WINDOWS:
            try:
                host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                spk = pa.get_device_info_by_index(host["defaultOutputDevice"])
                if not spk.get("isLoopbackDevice"):
                    for lb in pa.get_loopback_device_info_generator():
                        if spk["name"] in lb["name"]:
                            spk = lb
                            break
                    else:
                        raise RuntimeError("нет loopback-устройства")
                rate = int(spk["defaultSampleRate"])
                ch = max(1, int(spk["maxInputChannels"]))
                cut = _PhraseCutter(rate, float(self.cfg.get("transparency_system_rms", 120)),
                                    self._push_phrase("sys"),
                                   pause=0.6, max_len=8.0, min_loud=0.4)
                st = pa.open(format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                             input_device_index=spk["index"], frames_per_buffer=max(256, rate // 10),
                             stream_callback=self._make_callback(ch, cut, gen, True))
                streams.append(st)
                opened.append(T("звук компьютера"))
                _transp_log(f"звук системы: {spk['name']} ({rate} Гц, каналов {ch})")
            except Exception as exc:  # noqa: BLE001
                _transp_log(f"звук системы не открылся: {exc}")
        return opened

    # ---- распознавание речи (локально, faster-whisper)
    def _recognize_loop(self):
        model = None
        while True:
            src, data, rate = self._phrases.get()
            if not self.active:
                continue
            try:
                if model is None:
                    model = _whisper_load(_whisper_model_dir(self.cfg))
                lang = str(self.cfg.get("transparency_lang", "ru-RU")).split("-")[0].lower()
                raw = []
                t_rec = time.monotonic()
                text = whisper_recognize(model, data, rate, lang, raw)
                t_rec = time.monotonic() - t_rec
                _transp_log(f"замер: распознавание {t_rec:.1f} с, звук {len(data) / 2.0 / rate:.1f} с, "
                            f"очередь {self._phrases.qsize()}")
                math_text = raw[0] if raw else text
            except Exception as exc:  # noqa: BLE001
                _transp_log(f"распознавание: {exc!r}")
                time.sleep(1.0)
                continue
            if not self.active or not (text or math_text):
                continue
            # расчёты (7/8, 2 + 2, x + 2 = 5) — отдельным стикером сразу с результатом
            calcs = transp_math(math_text)
            for m_title, m_detail in calcs:
                m_now = time.monotonic()
                if m_now - self._math_seen.get(m_title, -1e9) < 15:
                    continue
                self._math_seen[m_title] = m_now
                self.sig.card.emit(m_title, T("Расчёт"), m_detail, "calc")
            if calcs or not text:
                continue            # пример посчитали сами — Википедия для него не нужна
            for kw in transp_keywords(text):
                stem = " ".join(_transp_stem(w) for w in kw.lstrip("§").split())
                now = time.monotonic()
                if now - self._seen.get(stem, -1e9) < self._repeat_seconds():  # недавно было
                    continue
                try:
                    self._queries.put_nowait(kw)
                except queue.Full:
                    break
                self._seen[stem] = now    # только то, что действительно встало в очередь

    def _repeat_seconds(self):
        return max(30.0, float(self.cfg.get("transparency_repeat_seconds", 120)))

    def _lookup(self, kw, lang):
        """Сначала своя библиотека (мгновенно, без интернета). Википедия по сети — только если
        библиотеки для этого языка нет или в настройках включён запасной вариант."""
        lib = None
        if bool(self.cfg.get("library_enabled", True)):
            lib = get_library(BASE_DIR, lang, str(self.cfg.get("library_dir", "")))
        if lib is not None:
            try:
                res = lib_lookup(kw, lib)
            except Exception as exc:  # noqa: BLE001
                _transp_log(f"библиотека «{kw}»: {exc}")
                res = None
            if res or not bool(self.cfg.get("library_wiki_fallback", False)):
                return res
        return transp_lookup(kw, lang)

    # ---- поиск в интернете (режим "слова + Википедия")
    def _search_loop(self):
        lang = str(self.cfg.get("transparency_wiki", "ru"))
        while True:
            kw = self._queries.get()
            if not self.active:
                continue
            key = (lang, kw.lower(), bool(self.cfg.get("library_wiki_fallback", False)))
            res = self._cache.get(key)
            if key not in self._cache:
                for attempt in range(2):
                    try:
                        t_look = time.monotonic()
                        res = self._lookup(kw, lang)
                        _transp_log(f"замер: поиск «{kw}» {(time.monotonic() - t_look) * 1000:.0f} мс")
                        if len(self._cache) >= 300:
                            self._cache.pop(next(iter(self._cache)))
                        self._cache[key] = res
                        break
                    except urllib.error.HTTPError as exc:
                        _transp_log(f"поиск «{kw}»: {exc}")
                        if exc.code in (429, 503):    # попросили притормозить
                            wait = str((exc.headers or {}).get("Retry-After", ""))
                            time.sleep(min(300.0, float(wait)) if wait.isdigit() else 5.0)
                            if attempt == 0:
                                continue
                        break
                    except Exception as exc:  # noqa: BLE001
                        _transp_log(f"поиск «{kw}»: {exc}")
                        break
            now = time.monotonic()
            if not res:
                # не нашли (или сбой сети) — через 10 секунд это слово можно сказать снова,
                # а не ждать две минуты
                stem = " ".join(_transp_stem(w) for w in kw.lstrip("§").split())
                self._seen[stem] = now - self._repeat_seconds() + 10.0
                _transp_log(f"«{kw}» — подходящей статьи не нашлось")
            if res and self.active and now - self._shown.get(res[0], -1e9) >= self._repeat_seconds():
                self._shown[res[0]] = now
                _transp_log(f"«{kw}» -> {res[0]}")
                self.sig.card.emit(*res)
