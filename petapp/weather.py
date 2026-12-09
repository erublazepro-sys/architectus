from . import i18n
import json
import math
import os
import time
import urllib.request
from PyQt6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PyQt6.QtCore import QObject, QPointF, QRectF, QTimer, Qt, pyqtSignal
from PyQt6.QtWidgets import QWidget
from .config import APP_CONTACT, BASE_DIR


# ----------------------------------------------------------------------------
# Выбор города (ПКМ -> ⚙ -> «📍 Мой город»): от него зависит погода.
# ----------------------------------------------------------------------------
ALARM_LOG = os.path.join(BASE_DIR, "trevoga_log.txt")
_ALARM_UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) DesktopPet/1.0"
ALARM_DEFAULT_CITY = "kyiv"

# Регионы Украины: ключ -> (часть названия по-украински для поиска в ответе системы,
#                           название ru, uk, en, [города])
# Город: (ключ, ru, uk, en[, своя основа для поиска района/громады])
ALARM_REGIONS = [
    ("kyiv_city", "м. київ", ("Киев", "Київ", "Kyiv"), [("kyiv", "Киев", "Київ", "Kyiv")]),
    ("kyiv_obl", "київська", ("Киевская область", "Київська область", "Kyiv region"), [
        ("bila_tserkva", "Белая Церковь", "Біла Церква", "Bila Tserkva", "білоцерківськ"),
        ("brovary", "Бровары", "Бровари", "Brovary"),
        ("boryspil", "Борисполь", "Бориспіль", "Boryspil"),
        ("irpin", "Ирпень", "Ірпінь", "Irpin"),
        ("bucha", "Буча", "Буча", "Bucha"),
        ("vyshhorod", "Вышгород", "Вишгород", "Vyshhorod"),
        ("fastiv", "Фастов", "Фастів", "Fastiv"),
    ]),
    ("vinnytsia", "вінницька", ("Винницкая область", "Вінницька область", "Vinnytsia region"), [
        ("vinnytsia", "Винница", "Вінниця", "Vinnytsia"),
        ("mohyliv", "Могилёв-Подольский", "Могилів-Подільський", "Mohyliv-Podilskyi"),
    ]),
    ("volyn", "волинська", ("Волынская область", "Волинська область", "Volyn region"), [
        ("lutsk", "Луцк", "Луцьк", "Lutsk"),
        ("kovel", "Ковель", "Ковель", "Kovel"),
    ]),
    ("dnipro", "дніпропетровська", ("Днепропетровская область", "Дніпропетровська область", "Dnipropetrovsk region"), [
        ("dnipro", "Днепр", "Дніпро", "Dnipro"),
        ("kryvyi_rih", "Кривой Рог", "Кривий Ріг", "Kryvyi Rih", "криворізьк"),
        ("kamianske", "Каменское", "Кам'янське", "Kamianske"),
        ("nikopol", "Никополь", "Нікополь", "Nikopol"),
        ("pavlohrad", "Павлоград", "Павлоград", "Pavlohrad"),
    ]),
    ("donetsk", "донецька", ("Донецкая область", "Донецька область", "Donetsk region"), [
        ("kramatorsk", "Краматорск", "Краматорськ", "Kramatorsk"),
        ("sloviansk", "Славянск", "Слов'янськ", "Sloviansk"),
        ("mariupol", "Мариуполь", "Маріуполь", "Mariupol"),
    ]),
    ("zhytomyr", "житомирська", ("Житомирская область", "Житомирська область", "Zhytomyr region"), [
        ("zhytomyr", "Житомир", "Житомир", "Zhytomyr"),
        ("berdychiv", "Бердичев", "Бердичів", "Berdychiv"),
        ("korosten", "Коростень", "Коростень", "Korosten"),
    ]),
    ("zakarpattia", "закарпатська", ("Закарпатская область", "Закарпатська область", "Zakarpattia region"), [
        ("uzhhorod", "Ужгород", "Ужгород", "Uzhhorod"),
        ("mukachevo", "Мукачево", "Мукачево", "Mukachevo"),
    ]),
    ("zaporizhzhia", "запорізька", ("Запорожская область", "Запорізька область", "Zaporizhzhia region"), [
        ("zaporizhzhia", "Запорожье", "Запоріжжя", "Zaporizhzhia", "запорізьк"),
        ("melitopol", "Мелитополь", "Мелітополь", "Melitopol"),
        ("berdiansk", "Бердянск", "Бердянськ", "Berdiansk"),
        ("enerhodar", "Энергодар", "Енергодар", "Enerhodar"),
    ]),
    ("ivano_frankivsk", "івано-франківська", ("Ивано-Франковская область", "Івано-Франківська область", "Ivano-Frankivsk region"), [
        ("ivano_frankivsk", "Ивано-Франковск", "Івано-Франківськ", "Ivano-Frankivsk"),
        ("kalush", "Калуш", "Калуш", "Kalush"),
        ("kolomyia", "Коломыя", "Коломия", "Kolomyia"),
    ]),
    ("kirovohrad", "кіровоградська", ("Кировоградская область", "Кіровоградська область", "Kirovohrad region"), [
        ("kropyvnytskyi", "Кропивницкий", "Кропивницький", "Kropyvnytskyi", "кропивницьк"),
        ("oleksandriia", "Александрия", "Олександрія", "Oleksandriia"),
    ]),
    ("luhansk", "луганська", ("Луганская область", "Луганська область", "Luhansk region"), [
        ("luhansk", "Луганск", "Луганськ", "Luhansk"),
        ("sievierodonetsk", "Северодонецк", "Сєвєродонецьк", "Sievierodonetsk"),
    ]),
    ("lviv", "львівська", ("Львовская область", "Львівська область", "Lviv region"), [
        ("lviv", "Львов", "Львів", "Lviv"),
        ("drohobych", "Дрогобыч", "Дрогобич", "Drohobych"),
        ("stryi", "Стрый", "Стрий", "Stryi"),
        ("chervonohrad", "Червоноград", "Червоноград", "Chervonohrad"),
    ]),
    ("mykolaiv", "миколаївська", ("Николаевская область", "Миколаївська область", "Mykolaiv region"), [
        ("mykolaiv", "Николаев", "Миколаїв", "Mykolaiv"),
        ("voznesensk", "Вознесенск", "Вознесенськ", "Voznesensk"),
        ("pervomaisk", "Первомайск", "Первомайськ", "Pervomaisk"),
    ]),
    ("odesa", "одеська", ("Одесская область", "Одеська область", "Odesa region"), [
        ("odesa", "Одесса", "Одеса", "Odesa"),
        ("izmail", "Измаил", "Ізмаїл", "Izmail"),
        ("chornomorsk", "Черноморск", "Чорноморськ", "Chornomorsk"),
        ("bilhorod_dnistrovskyi", "Белгород-Днестровский", "Білгород-Дністровський", "Bilhorod-Dnistrovskyi"),
    ]),
    ("poltava", "полтавська", ("Полтавская область", "Полтавська область", "Poltava region"), [
        ("poltava", "Полтава", "Полтава", "Poltava"),
        ("kremenchuk", "Кременчуг", "Кременчук", "Kremenchuk"),
        ("lubny", "Лубны", "Лубни", "Lubny"),
        ("myrhorod", "Миргород", "Миргород", "Myrhorod"),
    ]),
    ("rivne", "рівненська", ("Ровенская область", "Рівненська область", "Rivne region"), [
        ("rivne", "Ровно", "Рівне", "Rivne"),
        ("dubno", "Дубно", "Дубно", "Dubno"),
    ]),
    ("sumy", "сумська", ("Сумская область", "Сумська область", "Sumy region"), [
        ("sumy", "Сумы", "Суми", "Sumy"),
        ("konotop", "Конотоп", "Конотоп", "Konotop"),
        ("shostka", "Шостка", "Шостка", "Shostka"),
        ("okhtyrka", "Ахтырка", "Охтирка", "Okhtyrka"),
    ]),
    ("ternopil", "тернопільська", ("Тернопольская область", "Тернопільська область", "Ternopil region"), [
        ("ternopil", "Тернополь", "Тернопіль", "Ternopil"),
        ("chortkiv", "Чортков", "Чортків", "Chortkiv"),
        ("kremenets", "Кременец", "Кременець", "Kremenets"),
    ]),
    ("kharkiv", "харківська", ("Харьковская область", "Харківська область", "Kharkiv region"), [
        ("kharkiv", "Харьков", "Харків", "Kharkiv"),
        ("izium", "Изюм", "Ізюм", "Izium"),
        ("kupiansk", "Купянск", "Куп'янськ", "Kupiansk"),
        ("lozova", "Лозовая", "Лозова", "Lozova"),
        ("chuhuiv", "Чугуев", "Чугуїв", "Chuhuiv"),
    ]),
    ("kherson", "херсонська", ("Херсонская область", "Херсонська область", "Kherson region"), [
        ("kherson", "Херсон", "Херсон", "Kherson"),
        ("skadovsk", "Скадовск", "Скадовськ", "Skadovsk"),
    ]),
    ("khmelnytskyi", "хмельницька", ("Хмельницкая область", "Хмельницька область", "Khmelnytskyi region"), [
        ("khmelnytskyi", "Хмельницкий", "Хмельницький", "Khmelnytskyi", "хмельницьк"),
        ("kamianets", "Каменец-Подольский", "Кам'янець-Подільський", "Kamianets-Podilskyi"),
        ("shepetivka", "Шепетовка", "Шепетівка", "Shepetivka"),
    ]),
    ("cherkasy", "черкаська", ("Черкасская область", "Черкаська область", "Cherkasy region"), [
        ("cherkasy", "Черкассы", "Черкаси", "Cherkasy"),
        ("uman", "Умань", "Умань", "Uman"),
        ("smila", "Смела", "Сміла", "Smila"),
        ("zolotonosha", "Золотоноша", "Золотоноша", "Zolotonosha"),
    ]),
    ("chernivtsi", "чернівецька", ("Черновицкая область", "Чернівецька область", "Chernivtsi region"), [
        ("chernivtsi", "Черновцы", "Чернівці", "Chernivtsi", "чернівецьк"),
    ]),
    ("chernihiv", "чернігівська", ("Черниговская область", "Чернігівська область", "Chernihiv region"), [
        ("chernihiv", "Чернигов", "Чернігів", "Chernihiv"),
        ("nizhyn", "Нежин", "Ніжин", "Nizhyn"),
        ("pryluky", "Прилуки", "Прилуки", "Pryluky"),
    ]),
    ("crimea", "крим", ("Крым", "Крим", "Crimea"), [
        ("simferopol", "Симферополь", "Сімферополь", "Simferopol"),
        ("kerch", "Керчь", "Керч", "Kerch"),
        ("yalta", "Ялта", "Ялта", "Yalta"),
    ]),
    ("sevastopol", "севастопол", ("Севастополь", "Севастополь", "Sevastopol"), [
        ("sevastopol", "Севастополь", "Севастополь", "Sevastopol"),
    ]),
]

_ALARM_LANG_IDX = {"ru": 0, "uk": 1, "en": 2}


def _alarm_stem(uk_name):
    """Основа названия города для поиска его района/громады («Суми» -> «сум»)."""
    low = uk_name.lower().replace("’", "'")
    if "'" in low:          # кам'янське и т.п. — слишком много вариантов написания
        return ""
    if low[-1] in "аяіиоеєюуь":
        low = low[:-1]
    return low if len(low) >= 4 else ""


def alarm_city_info(city_key):
    """Что нужно знать про выбранное место: (регион, имена ru/uk/en, основа города или '').
    Ключ — «kyiv», «kharkiv» ... (город) или «obl:kharkiv» (вся область)."""
    key = str(city_key or ALARM_DEFAULT_CITY)
    whole = key.startswith("obl:")
    rk = key[4:] if whole else key
    for region, _stem, names, cities in ALARM_REGIONS:
        if whole and region == rk:
            return region, names, ""
        if not whole:
            for c in cities:
                if c[0] == rk:
                    stem = c[4] if len(c) > 4 else _alarm_stem(c[2])
                    if region in ("kyiv_city", "sevastopol"):
                        stem = ""
                    return region, c[1:4], stem
    return alarm_city_info(ALARM_DEFAULT_CITY) if key != ALARM_DEFAULT_CITY else ("kyiv_city", ("Киев", "Київ", "Kyiv"), "")


def alarm_city_name(city_key, lang=None):
    names = alarm_city_info(city_key)[1]
    return names[_ALARM_LANG_IDX.get(lang or i18n.UI_LANG, 0)]


def _alarm_log(msg):
    try:
        with open(ALARM_LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + str(msg) + "\n")
    except OSError:
        pass


_SSL_CTX = None


def _ssl_ctx():
    """Контекст HTTPS с набором корневых сертификатов. На части компьютеров с Windows Python не находит
    нужный сертификат («certificate verify failed: unable to get local issuer certificate»);
    тогда помогает набор из пакета certifi (pip install certifi) или сертификаты самой Windows."""
    global _SSL_CTX
    if _SSL_CTX is not None:
        return _SSL_CTX
    import ssl
    ctx = None
    try:
        import certifi
        ctx = ssl.create_default_context(cafile=certifi.where())
    except Exception:  # noqa: BLE001
        ctx = ssl.create_default_context()
    if hasattr(ssl, "enum_certificates"):                  # Windows: добавить и сертификаты системы
        for store in ("ROOT", "CA"):
            try:
                for cert, enc, _trust in ssl.enum_certificates(store):
                    if enc == "x509_asn":
                        try:
                            ctx.load_verify_locations(cadata=ssl.DER_cert_to_PEM_cert(cert))
                        except Exception:  # noqa: BLE001
                            pass
            except Exception:  # noqa: BLE001
                pass
    _SSL_CTX = ctx
    return ctx


# ======================================================================
#  ПОГОДА ПРИ ЗАПУСКЕ: анимированная картинка над головой + температура
# ======================================================================
WEATHER_COORDS = {
    'kyiv': (50.4501, 30.5234),
    'bila_tserkva': (49.8097, 30.1125),
    'brovary': (50.5111, 30.7903),
    'boryspil': (50.3527, 30.9550),
    'irpin': (50.5218, 30.2506),
    'bucha': (50.5435, 30.2125),
    'vyshhorod': (50.5847, 30.4908),
    'fastiv': (50.0772, 29.9175),
    'vinnytsia': (49.2331, 28.4682),
    'mohyliv': (48.4511, 27.7978),
    'lutsk': (50.7472, 25.3254),
    'kovel': (51.2158, 24.7089),
    'dnipro': (48.4647, 35.0462),
    'kryvyi_rih': (47.9105, 33.3918),
    'kamianske': (48.5110, 34.6021),
    'nikopol': (47.5667, 34.3947),
    'pavlohrad': (48.5200, 35.8700),
    'kramatorsk': (48.7389, 37.5844),
    'sloviansk': (48.8667, 37.6167),
    'mariupol': (47.0971, 37.5434),
    'zhytomyr': (50.2547, 28.6587),
    'berdychiv': (49.8942, 28.6019),
    'korosten': (50.9500, 28.6333),
    'uzhhorod': (48.6208, 22.2879),
    'mukachevo': (48.4394, 22.7178),
    'zaporizhzhia': (47.8388, 35.1396),
    'melitopol': (46.8489, 35.3650),
    'berdiansk': (46.7553, 36.7885),
    'enerhodar': (47.4989, 34.6575),
    'ivano_frankivsk': (48.9226, 24.7111),
    'kalush': (49.0500, 24.3667),
    'kolomyia': (48.5300, 25.0400),
    'kropyvnytskyi': (48.5079, 32.2623),
    'oleksandriia': (48.6700, 33.1167),
    'luhansk': (48.5740, 39.3078),
    'sievierodonetsk': (48.9481, 38.4914),
    'lviv': (49.8397, 24.0297),
    'drohobych': (49.3500, 23.5000),
    'stryi': (49.2600, 23.8500),
    'chervonohrad': (50.3833, 24.2333),
    'mykolaiv': (46.9750, 31.9946),
    'voznesensk': (47.5667, 31.3333),
    'pervomaisk': (48.0444, 30.8500),
    'odesa': (46.4825, 30.7233),
    'izmail': (45.3500, 28.8333),
    'chornomorsk': (46.3000, 30.6500),
    'bilhorod_dnistrovskyi': (46.1833, 30.3500),
    'poltava': (49.5883, 34.5514),
    'kremenchuk': (49.0658, 33.4204),
    'lubny': (50.0186, 33.0006),
    'myrhorod': (49.9667, 33.6000),
    'rivne': (50.6199, 26.2516),
    'dubno': (50.4167, 25.7500),
    'sumy': (50.9077, 34.7981),
    'konotop': (51.2400, 33.2000),
    'shostka': (51.8667, 33.4833),
    'okhtyrka': (50.3100, 34.8900),
    'ternopil': (49.5535, 25.5948),
    'chortkiv': (49.0167, 25.8000),
    'kremenets': (50.1000, 25.7167),
    'kharkiv': (49.9935, 36.2304),
    'izium': (49.2100, 37.2500),
    'kupiansk': (49.7167, 37.6167),
    'lozova': (48.8900, 36.3167),
    'chuhuiv': (49.8333, 36.6833),
    'kherson': (46.6354, 32.6169),
    'skadovsk': (46.1167, 32.9167),
    'khmelnytskyi': (49.4230, 26.9871),
    'kamianets': (48.6833, 26.5833),
    'shepetivka': (50.1833, 27.0667),
    'cherkasy': (49.4444, 32.0598),
    'uman': (48.7500, 30.2167),
    'smila': (49.2333, 31.8667),
    'zolotonosha': (49.6667, 32.0333),
    'chernivtsi': (48.2915, 25.9403),
    'chernihiv': (51.4982, 31.2893),
    'nizhyn': (51.0481, 31.8864),
    'pryluky': (50.5933, 32.3875),
    'simferopol': (44.9521, 34.1024),
    'kerch': (45.3562, 36.4674),
    'yalta': (44.4952, 34.1663),
    'sevastopol': (44.6167, 33.5254),
}

WEATHER_SOURCE = "Based on data from MET Norway"      # требование лицензии CC BY 4.0 / NLOD 2.0
_WEATHER_CACHE = {}                                   # город -> (до какого времени не спрашивать, результат)


def _met_kind(symbol):
    """Код погоды MET Norway (например «partlycloudy_night») -> (вид анимации, день ли)."""
    sym = str(symbol or "")
    is_day = not sym.endswith("_night")
    base = sym.rsplit("_", 1)[0] if sym.endswith(("_day", "_night", "_polartwilight")) else sym
    if "thunder" in base:
        return "storm", is_day
    if "sleet" in base:
        return "sleet", is_day
    if "snow" in base:
        return "snow", is_day
    if base.startswith("lightrain"):
        return "drizzle", is_day
    if "rain" in base:
        return "rain", is_day
    if base == "fog":
        return "fog", is_day
    if base == "clearsky":
        return ("sun" if is_day else "moon"), is_day
    if base in ("fair", "partlycloudy"):
        return ("partly" if is_day else "partly_night"), is_day
    return "cloud", is_day


def _weather_coords(city_key):
    """Координаты выбранного города (из таблицы в коде; не больше 4 знаков после запятой — требование MET Norway)."""
    key = str(city_key or ALARM_DEFAULT_CITY)
    if key.startswith("obl:"):                   # вся область -> её главный город
        for region, _s, _names, cities in ALARM_REGIONS:
            if region == key[4:] and cities:
                key = cities[0][0]
                break
    return WEATHER_COORDS.get(key) or WEATHER_COORDS["kyiv"]


def weather_contact_ok():
    """MET Norway требует в User-Agent настоящий контакт (e-mail или сайт). Без него погоду не запрашиваем."""
    c = (APP_CONTACT or "").strip()
    try:
        c.encode("ascii")
    except UnicodeEncodeError:
        return False
    return "@" in c or c.lower().startswith("http")


def fetch_weather(city_key):
    """(вид анимации, температура °C целым) для города; бросает исключение при сбое сети.
    Источник: MET Norway Locationforecast (api.met.no), без ключа. Повторные запросы — не раньше
    времени из заголовка Expires (требование сервиса)."""
    from .transparency import _http_user_agent
    import email.utils
    key = str(city_key or ALARM_DEFAULT_CITY)
    hit = _WEATHER_CACHE.get(key)
    if hit and time.time() < hit[0]:
        return hit[1]
    if not weather_contact_ok():
        raise RuntimeError("не задан контакт автора APP_CONTACT (нужен MET Norway в User-Agent)")
    lat, lon = _weather_coords(key)
    url = "https://api.met.no/weatherapi/locationforecast/2.0/compact?lat=%.4f&lon=%.4f" % (lat, lon)
    req = urllib.request.Request(url, headers={"User-Agent": _http_user_agent(), "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=10.0, context=_ssl_ctx()) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
        expires = r.headers.get("Expires", "")
    ts = (data.get("properties") or {}).get("timeseries") or []
    if not ts:
        raise ValueError("пустой ответ погоды")
    d = ts[0].get("data") or {}
    temp = int(round(float(d["instant"]["details"]["air_temperature"])))
    sym = ""
    for k in ("next_1_hours", "next_6_hours", "next_12_hours"):
        sym = ((d.get(k) or {}).get("summary") or {}).get("symbol_code") or ""
        if sym:
            break
    kind, _day = _met_kind(sym)
    result = (kind, temp)
    try:
        until = email.utils.parsedate_to_datetime(expires).timestamp()
    except Exception:  # noqa: BLE001
        until = time.time() + 600
    _WEATHER_CACHE[key] = (max(until, time.time() + 60), result)
    return result


class _WeatherSignal(QObject):
    ready = pyqtSignal(str, int)
    failed = pyqtSignal()


class WeatherOverlay(QWidget):
    """Небольшая область БЕЗ фона над головой: нарисованное в коде солнце / тучка /
    дождь / снег / гроза / туман и рядом крупная температура. Всё анимировано."""

    DURATION = 8.0
    H = 104
    ICON_W = 104

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.kind = "sun"
        self.temp = 0
        self.t0 = time.monotonic()
        self.font_ = QFont("Segoe UI", 21)
        self.font_.setBold(True)
        self.timer = QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self._step)
        self._set_size()

    # ---------------------------------------------------------- служебное
    def _temp_text(self):
        t = int(self.temp)
        return ("+%d°" % t) if t > 0 else ("%d°" % t)

    def _set_size(self):
        fm = QFontMetrics(self.font_)
        self.resize(self.ICON_W + fm.horizontalAdvance(self._temp_text()) + 14, self.H)

    def play(self, kind, temp):
        self.kind, self.temp = kind, int(temp)
        self._set_size()
        self.t0 = time.monotonic()
        self.show()
        self.raise_()
        self.timer.start()

    def stop(self):
        self.timer.stop()
        self.hide()

    def _step(self):
        if time.monotonic() - self.t0 >= self.DURATION:
            self.stop()
            return
        self.update()

    # ------------------------------------------------------------ рисунок
    @staticmethod
    def _rnd(i, salt=0):
        return ((i * 7919 + salt * 104729 + 13) * 2654435761 % 1000003) / 1000003.0

    def _cloud_path(self, cx, cy, s):
        path = QPainterPath()
        for dx, dy, rx, ry in ((-17, 4, 15, 11), (-2, -6, 17, 15), (15, 3, 14, 11), (0, 8, 30, 9)):
            e = QPainterPath()
            e.addEllipse(QPointF(cx + dx * s, cy + dy * s), rx * s, ry * s)
            path = path.united(e)
        return path

    def _draw_cloud(self, p, cx, cy, s=1.0, dark=0.0):
        path = self._cloud_path(cx, cy, s)
        top = QColor(int(250 - 120 * dark), int(252 - 115 * dark), int(255 - 100 * dark))
        bot = QColor(int(190 - 90 * dark), int(205 - 90 * dark), int(228 - 80 * dark))
        g = QLinearGradient(cx, cy - 22 * s, cx, cy + 18 * s)
        g.setColorAt(0.0, top)
        g.setColorAt(1.0, bot)
        p.setPen(QPen(QColor(90, 110, 150, 150), 1.4))
        p.setBrush(QBrush(g))
        p.drawPath(path)

    def _draw_sun(self, p, cx, cy, r, t):
        p.save()
        p.translate(cx, cy)
        p.rotate(t * 25.0)
        pulse = 1.0 + 0.08 * math.sin(t * 3.0)
        p.setPen(QPen(QColor(255, 176, 30), 3.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        for k in range(12):
            a = math.radians(k * 30)
            long = 1.0 if k % 2 == 0 else 0.7
            r1, r2 = r * 1.22, r * (1.22 + 0.42 * long) * pulse
            p.drawLine(QPointF(math.cos(a) * r1, math.sin(a) * r1), QPointF(math.cos(a) * r2, math.sin(a) * r2))
        p.restore()
        glow = QRadialGradient(QPointF(cx, cy), r * 2.0)
        glow.setColorAt(0.0, QColor(255, 220, 90, 120))
        glow.setColorAt(1.0, QColor(255, 220, 90, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(glow))
        p.drawEllipse(QPointF(cx, cy), r * 2.0, r * 2.0)
        g = QRadialGradient(QPointF(cx - r * 0.3, cy - r * 0.3), r * 1.3)
        g.setColorAt(0.0, QColor(255, 244, 150))
        g.setColorAt(0.6, QColor(255, 205, 55))
        g.setColorAt(1.0, QColor(255, 160, 20))
        p.setPen(QPen(QColor(235, 130, 10), 1.5))
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(cx, cy), r, r)
        # весёлое личико
        p.setPen(QPen(QColor(150, 80, 10), 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawPoint(QPointF(cx - r * 0.33, cy - r * 0.12))
        p.drawPoint(QPointF(cx + r * 0.33, cy - r * 0.12))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawArc(QRectF(cx - r * 0.4, cy - r * 0.05, r * 0.8, r * 0.5), 200 * 16, 140 * 16)

    def _draw_moon(self, p, cx, cy, r, t):
        full = QPainterPath()
        full.addEllipse(QPointF(cx, cy), r, r)
        cut = QPainterPath()
        cut.addEllipse(QPointF(cx + r * 0.55, cy - r * 0.2), r * 0.88, r * 0.88)
        crescent = full.subtracted(cut)
        g = QLinearGradient(cx - r, cy - r, cx + r, cy + r)
        g.setColorAt(0.0, QColor(255, 250, 205))
        g.setColorAt(1.0, QColor(240, 200, 110))
        p.setPen(QPen(QColor(200, 160, 70), 1.4))
        p.setBrush(QBrush(g))
        p.drawPath(crescent)
        for i, (dx, dy) in enumerate(((0.9, -0.9), (1.35, 0.1), (0.55, 1.0))):
            a = 0.45 + 0.55 * abs(math.sin(t * 2.2 + i * 1.7))
            self._draw_star(p, cx + dx * r, cy + dy * r, 3.2 + 1.5 * a, QColor(255, 240, 150, int(255 * a)))

    @staticmethod
    def _draw_star(p, x, y, r, col):
        p.setPen(QPen(col, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(QPointF(x - r, y), QPointF(x + r, y))
        p.drawLine(QPointF(x, y - r), QPointF(x, y + r))

    def _draw_rain(self, p, cx, cy, t, n=9, heavy=False, y0=14):
        p.setPen(QPen(QColor(70, 140, 240, 230), 2.4 if heavy else 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        span = 40.0
        for i in range(n):
            ph = (t * (1.9 if heavy else 1.4) + self._rnd(i)) % 1.0
            x = cx - 28 + (i + 0.5) * (56.0 / n) + self._rnd(i, 3) * 4 - ph * 6
            y = cy + y0 + ph * span
            ln = 8 if heavy else 6
            a = int(255 * min(1.0, (1 - ph) * 2.2))
            p.setPen(QPen(QColor(70, 140, 240, a), 2.4 if heavy else 2.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(x, y), QPointF(x - 2.0, y + ln))

    def _draw_snow(self, p, cx, cy, t, n=11, y0=12):
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(n):
            ph = (t * 0.45 + self._rnd(i)) % 1.0
            x = cx - 28 + (i + 0.5) * (56.0 / n) + math.sin(t * 2.0 + i * 1.9) * 5
            y = cy + y0 + ph * 42
            a = int(255 * min(1.0, (1 - ph) * 2.0))
            r = 2.0 + 1.6 * self._rnd(i, 5)
            p.setBrush(QColor(255, 255, 255, a))
            p.drawEllipse(QPointF(x, y), r, r)
            p.setPen(QPen(QColor(190, 225, 255, a), 1.0))
            p.drawLine(QPointF(x - r - 1.5, y), QPointF(x + r + 1.5, y))
            p.drawLine(QPointF(x, y - r - 1.5), QPointF(x, y + r + 1.5))
            p.setPen(Qt.PenStyle.NoPen)

    def _draw_bolt(self, p, cx, cy, t):
        ph = t % 1.6
        if ph > 0.45:
            return
        a = 1.0 if (ph < 0.12 or 0.2 < ph < 0.32) else 0.35
        pts = [QPointF(cx + 4, cy + 8), QPointF(cx - 8, cy + 30), QPointF(cx, cy + 30),
               QPointF(cx - 6, cy + 52), QPointF(cx + 12, cy + 24), QPointF(cx + 3, cy + 24),
               QPointF(cx + 12, cy + 8)]
        poly = QPainterPath()
        poly.moveTo(pts[0])
        for q in pts[1:]:
            poly.lineTo(q)
        poly.closeSubpath()
        p.setPen(QPen(QColor(255, 170, 0, int(255 * a)), 1.6))
        p.setBrush(QColor(255, 236, 60, int(255 * a)))
        p.drawPath(poly)

    def _draw_fog(self, p, cx, cy, t):
        for i in range(4):
            y = cy - 18 + i * 14
            off = math.sin(t * 0.9 + i * 1.3) * 9
            w = 54 - (i % 2) * 12
            p.setPen(QPen(QColor(205, 215, 230, 215), 6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
            p.drawLine(QPointF(cx - w / 2 + off, y), QPointF(cx + w / 2 + off, y))

    def paintEvent(self, event):
        el = time.monotonic() - self.t0
        fade_in = min(1.0, el / 0.6)
        fade_out = min(1.0, max(0.0, (self.DURATION - el) / 0.9))
        alpha = fade_in * fade_out
        rise = (1.0 - fade_in) * 12.0                      # плавно «всплывает» снизу
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setOpacity(alpha)
        p.translate(0, rise)
        cx, cy = self.ICON_W / 2.0, self.H / 2.0 - 12
        bob = math.sin(el * 2.0) * 2.5
        k = self.kind
        if k == "sun":
            self._draw_sun(p, cx, cy + 4, 17, el)
        elif k == "moon":
            self._draw_moon(p, cx - 2, cy + 4, 19, el)
        elif k in ("partly", "partly_night"):
            if k == "partly":
                self._draw_sun(p, cx - 14, cy - 4, 14, el)
            else:
                self._draw_moon(p, cx - 14, cy - 4, 14, el)
            self._draw_cloud(p, cx + 6, cy + 14 + bob, 0.85)
        elif k == "cloud":
            self._draw_cloud(p, cx - 6, cy - 2 + bob, 0.7, 0.15)
            self._draw_cloud(p, cx + 6, cy + 12 - bob, 0.95)
        elif k == "fog":
            self._draw_cloud(p, cx, cy - 8 + bob, 0.8, 0.1)
            self._draw_fog(p, cx, cy + 14, el)
        elif k == "drizzle":
            self._draw_cloud(p, cx, cy - 6 + bob, 0.95, 0.15)
            self._draw_rain(p, cx, cy + bob, el, n=6)
        elif k == "rain":
            self._draw_cloud(p, cx, cy - 6 + bob, 1.0, 0.45)
            self._draw_rain(p, cx, cy + bob, el, n=10, heavy=True)
        elif k == "snow":
            self._draw_cloud(p, cx, cy - 6 + bob, 1.0, 0.1)
            self._draw_snow(p, cx, cy + bob, el)
        elif k == "sleet":
            self._draw_cloud(p, cx, cy - 6 + bob, 1.0, 0.35)
            self._draw_rain(p, cx - 8, cy + bob, el, n=5)
            self._draw_snow(p, cx + 8, cy + bob, el, n=6)
        elif k == "storm":
            self._draw_cloud(p, cx, cy - 10 + bob, 1.05, 0.8)
            self._draw_rain(p, cx, cy + bob - 4, el, n=8, heavy=True)
            self._draw_bolt(p, cx, cy + bob - 4, el)
        # температура: крупно, с контуром
        t = int(self.temp)
        col = (QColor(90, 160, 255) if t <= -10 else QColor(130, 200, 255) if t <= 0
               else QColor(255, 255, 255) if t <= 12 else QColor(255, 220, 100) if t <= 24
               else QColor(255, 150, 70) if t <= 32 else QColor(255, 90, 70))
        fm = QFontMetrics(self.font_)
        tp = QPainterPath()
        tp.addText(self.ICON_W - 2, (self.H + fm.ascent() - fm.descent()) / 2.0 - 8, self.font_, self._temp_text())
        p.setPen(QPen(QColor(25, 40, 80, 235), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawPath(tp)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(col)
        p.drawPath(tp)
        p.end()


def temp_color(t):
    if t is None:
        return QColor(110, 110, 110)
    if t < 60:
        return QColor(30, 150, 60)    # зелёный — всё хорошо
    if t < 80:
        return QColor(220, 130, 0)    # оранжевый — тепло
    return QColor(210, 30, 30)        # красный — горячо
