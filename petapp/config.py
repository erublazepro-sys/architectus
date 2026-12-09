import ctypes
import json
import os
import sys
from ctypes import wintypes


try:
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    HAVE_AUDIO = True
except ImportError:
    HAVE_AUDIO = False

try:
    # QSoundEffect играет .wav почти без задержки (для коротких звуков действий)
    from PyQt6.QtMultimedia import QSoundEffect
    HAVE_SOUND_EFFECT = True
except ImportError:
    HAVE_SOUND_EFFECT = False

try:
    # чтение mp3/ogg/flac/m4a для рамки обрезки
    from PyQt6.QtMultimedia import QAudioDecoder, QAudioFormat
    HAVE_DECODER = True
except ImportError:
    HAVE_DECODER = False

IS_WINDOWS = sys.platform == "win32"

# папка, где лежит main.py (на уровень выше petapp)
BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "pet_config.json")
DEBUG_PATH = os.path.join(BASE_DIR, "pet_debug.txt")

# ---- иконка приложения ----------------------------------------------------
# Положи рядом с main.py файл icon.ico (лучше всего — для Windows) или icon.png.
APP_ID = "architectus.desktop.pet"   # отдельный ID, чтобы Windows показывала НАШУ иконку, а не python.exe


def _resource_dir():
    """Папка с ресурсами: рядом с main.py, а в запакованном (PyInstaller) виде — во временной папке _MEIPASS."""
    return getattr(sys, "_MEIPASS", BASE_DIR)


# Функции с неясной лицензией/условиями сервисов отключены; на их месте красная заглушка «В разработке».
# Чтобы вернуть функцию (на свой риск и после проверки условий сервиса) — поставь False.
STUB_WEATHER = False     # погода: MET Norway (api.met.no), CC BY 4.0 — нужен APP_CONTACT и строка об источнике данных
STUB_SPEECH = True       # ТОЛЬКО режим переводчика: Google recognize_google (общий ключ) + Google Translate gtx (неофициальный).
                         # Режим прозрачности от этого флага не зависит: речь там распознаётся локально (faster-whisper).
STUB_SONG = True         # shazamio (неофициальный доступ к Shazam)

APP_NAME = "Architectus"
APP_VERSION = "1.0.0"
APP_COPYRIGHT = "Copyright (C) 2026 erublazepro"
# Контактный e-mail не зашит в код: впиши его сам в эту строку (или задай переменную окружения ARCHITECTUS_CONTACT).
APP_CONTACT = os.environ.get("ARCHITECTUS_CONTACT", "erublazepro@gmail.com")
# TODO(перед публикацией): замени на настоящую ссылку репозитория GitHub
REPO_URL = "https://github.com/ник/название"


def get_resource_path(relative_path):
    """Путь к ресурсу (LICENSE, THIRD_PARTY_NOTICES.txt, картинки, звуки...).
    В собранном PyInstaller/Nuitka виде ресурсы лежат в sys._MEIPASS (или рядом с exe),
    при запуске из исходников — рядом с main.py."""
    bases = []
    mei = getattr(sys, "_MEIPASS", None)
    if mei:
        bases.append(mei)
    if getattr(sys, "frozen", False):
        bases.append(os.path.dirname(os.path.abspath(sys.executable)))
    bases.append(BASE_DIR)
    for b in bases:
        p = os.path.join(b, relative_path)
        if os.path.exists(p):
            return p
    return os.path.join(bases[0], relative_path)


def find_icon_path():
    for d in (_resource_dir(), BASE_DIR):
        for name in ("icon.ico", "icon.png", "architectus.ico", "architectus.png"):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
    return None

CONFIG_VERSION = 3

STATE_FOLDERS = {
    "walk": "frames",
    "hang": "frames_hang",
    "fall": "frames_fall",
    "standup": "frames_standup",
    "look": "frames_look",
    "climb": "frames_climb",
    "climbing": "frames_climbing",   # залезание на верх окна (после лазания)
    "down": "frames_down",           # спрыгивание вниз с края окна
    "trip": "frames_trip",
    "hook": "frames_hook",           # стоит возле меню по ПКМ, пока оно открыто
    "udivlenie": "udivlenie",        # случайный осмотр во время ходьбы (со звуком из misli)
    "prozrachnost": "prozrachnost",  # сидит в режиме прозрачности (стикеры с подсказками)
    "perevod": "perevod",            # стоит в режиме переводчика (окошко с переводом речи)
    "miska_stop": "miska_stop",      # мышка наведена на ходящего питомца: стоит в этой позе, пока мышка на нём
    "idle": "idle",                  # ПОЗА ОЖИДАНИЯ по умолчанию: заметки/стикеры/обрезка и все новые функции, где поза не задана
    "sidit": "sidit",                # сидит на стульчике, пока на его мониторе что-то открыто на весь экран (видео, игра)
}
SIT_STATE = "sidit"

# Названия действий в меню «Звуки» (ПКМ -> ⚙ -> «🔊 Звуки»)
SOUND_STATE_LABELS = {
    "walk": "Ходьба", "hang": "Висит в руке", "fall": "Падение", "standup": "Вставание",
    "look": "Осмотр", "climb": "Лазание", "climbing": "Залезание на окно", "down": "Спрыгивание",
    "trip": "Спотыкание", "hook": "Меню по ПКМ", "udivlenie": "Удивление",
    "prozrachnost": "Режим прозрачности", "perevod": "Режим переводчика",
    "miska_stop": "Мышка на питомце", "idle": "Ожидание", "sidit": "Сидит на стульчике",
}

# Звуки: берутся из папки кадров каждого действия (первый аудиофайл по имени).
SOUND_EXTS = (".wav", ".mp3", ".ogg", ".flac", ".m4a")
# Эти звуки повторяются, пока длится действие; остальные играют один раз в начале
LOOP_SOUND_STATES = ()
# Звуки лазания и ходьбы не тянутся по кругу, а играют по разу на каждый хват рукой / каждый шаг:
# в состоянии -> (настройка «сколько раз за цикл», настройка «сдвиг по циклу»), см. _step_sound_check
STEP_SOUND_CFG = {"climb": ("climb_beep_count", "climb_beep_shift"),
                  "walk": ("walk_step_count", "walk_step_shift")}
# Эти разовые звуки резко обрываются, как только действие закончилось
# (звук падения глохнет в момент приземления)

# Какую долю от роста (body_height) занимает персонаж в каждой анимации.
# Каждая анимация масштабируется ОТДЕЛЬНО под эту высоту, поэтому неважно,
# с какого расстояния камера Blender снимала каждую анимацию.
#   walk     — стоит во весь рост
#   standup  — в конце стоит во весь рост (меряем по самым высоким кадрам)
#   hang     — висит с поднятыми руками, поэтому выше роста
#   fall     — в полёте раскинут/сгруппирован, меряем по большей стороне
#   look     — стоит и осматривается
#   climb    — лезет по стенке окна (руки вверх, как у виса, поэтому тоже выше роста)
#   climbing — залезает наверх; меряем по самым высоким кадрам (как standup)
#   trip     — спотыкается и выпрямляется (меряем по самым высоким кадрам)
#   down     — спрыгивает с края окна (меряем по самым высоким кадрам)
#   hook     — стоит возле меню по ПКМ, пока оно открыто (играет по кругу)
# (hang был 1.2 — в руках казался чуть крупнее, чем при падении, снижено до 1.1)
# ВАЖНО: эти коэффициенты используются ТОЛЬКО для старых кадров, отрендеренных
# без "px_per_m" в anim_info.json. Если кадры сделаны новыми скриптами Blender,
# размер берётся из настоящего масштаба камеры Blender — все анимации
# получаются ОДИНАКОВОГО размера независимо от позы, и эти числа не нужны.
HEIGHT_TARGETS = {"walk": 1.0, "standup": 1.0, "hang": 1.1, "fall": 0.9, "look": 1.0,
                  "climb": 1.15, "climbing": 1.0, "trip": 1.0, "down": 1.0, "hook": 1.0,
                  "udivlenie": 1.0, "prozrachnost": 1.0, "perevod": 1.0, "miska_stop": 1.0, "idle": 1.0,
                  "sidit": 1.0}

# Во сколько раз быстрее/медленнее играется анимация конкретного действия
# (остальные — 1.0, то есть с обычной скоростью anim_fps)
STATE_SPEED = {"standup": 2.0}

# Анимации, где персонаж стоит на земле: ноги каждого кадра ставятся ровно на пол

# Анимации, в которых Mixamo "зашил" подъём/спуск тела вверх-вниз прямо в кадры
# (прыжок: подбрасывает вверх, потом опускает на воображаемую землю).
# Высоту полёта у питомца считает физика, поэтому зашитое движение вверх-вниз
# убираем: низ фигуры в каждом кадре ставится на одну линию. Позы (присел,
# оттолкнулся, раскинул руки) остаются как были.
# Если станет хуже — поставь () вместо ("down",), и всё вернётся как было.
FLATTEN_VERTICAL_STATES = ("down",)

# --- Подбор позы при смене анимации (в духе Motion Matching из Unreal Engine) ---
# Каждый кадр каждой анимации получает "паспорт позы": маленький силуэт + куда
# движется фигура. При смене анимации питомец не начинает новую с кадра 0, а
# ищет кадр, максимально похожий на ту позу, в которой он сейчас, и входит сразу
# в него. Старая анимация при этом не замирает, а доигрывается и плавно уходит.
POSE_GW, POSE_GH = 14, 20       # сетка силуэта кадра (ширина x высота)
POSE_VEL_STEP = 2               # на сколько кадров смотрим вперёд/назад, чтобы понять скорость движения
POSE_W_VEL = 2.0                # насколько важно совпадение скорости/направления движения
POSE_W_ASPECT = 0.5             # насколько важно совпадение пропорций фигуры (ширина/высота)
POSE_ONESHOT_WINDOW = 0.25      # у разовых анимаций (спотыкание, осмотр...) вход ищется в первой четверти кадров
POSE_SKIP_PENALTY = 0.02        # штраф за пропуск начала разовой анимации (чтобы не скакать без причины)
# Глитч при смене анимации: цвета квадратиков (фиолетовая голограмма) и боковой "хроматики"
GLITCH_COLORS = ("#b44cff", "#8a3dff", "#d34bff", "#6a5cff", "#ff5cf2")
GLITCH_EDGE_A = "#46e6ff"
GLITCH_EDGE_B = "#ff4cf0"
WALK_RAMP_SEC = 0.35            # за сколько секунд ходьба разгоняется после остановки

DEFAULT_CONFIG = {
    "version": CONFIG_VERSION,
    # 2 = единый размер всех анимаций. Старые ручные масштабы [ ] сбрасываются
    # один раз (они подгонялись под старый способ и теперь дали бы разнобой).
    "size_mode": 2,
    "body_height": 150,  # рост персонажа на экране, px
    "feet_adjust": 0,    # ручная подстройка уровня ног
    "speed": 80.0,       # (не используется: скорость считается от шага)
    "stride": 0.85,      # длина цикла ходьбы (2 шага) в долях роста
    "anim_fps": 24.0,    # скорость анимации, кадров в секунду
    "scales": {"walk": 1.0, "hang": 1.0, "fall": 1.0, "standup": 1.0, "look": 1.0,
               "climb": 1.0, "climbing": 1.0, "trip": 1.0, "down": 1.0, "hook": 1.0,
               "udivlenie": 1.0, "prozrachnost": 1.0, "perevod": 1.0, "miska_stop": 1.0, "idle": 1.0,
               "sidit": 1.0},
    # --- сидит на стульчике, когда на экране что-то открыто на весь экран ---
    "sit_on_fullscreen": True,   # false = как раньше: при полноэкранном режиме питомец просто прячется
    "sit_loop": True,            # true = анимация из папки sidit играет по кругу; false = один раз и замирает на последнем кадре
    "sit_chair_seat": 0.27,      # высота сиденья стульчика в долях роста питомца (подгони под свою анимацию)
    "sit_chair_dx": 0.0,         # сдвиг стульчика по горизонтали, px (плюс — вперёд, туда, куда смотрит питомец)
    "sit_chair_dy": 0.0,         # сдвиг стульчика по вертикали, px (плюс — ниже)
    "sit_chair_scale": 1.0,      # размер стульчика (1.0 — стандартный)
    # --- осматривание у края окна ---
    "look_chance": 1.0,     # (не используется: оглядывается только перед лазанием)
    "look_repeats": 1,      # сколько раз проиграть анимацию осматривания
    "look_at_walls": True,  # оглядываться перед тем, как полезть по стенке окна
    "look_at_cliffs": True, # (не используется: у края окна просто разворот/прыжок)
    # --- лазание по стенке окна (после осматривания у стенки) ---
    "climb_chance": 1.0,    # вероятность полезть вверх (0..1), 0 = не лазать
    "climb_speed": 0.35,    # скорость подъёма: доля роста питомца в секунду
    "climb_wall_gap": 0,    # отступ от стенки, px (минус = ближе к стенке)
    "climb_beep_count": 2,  # сколько раз за один цикл лазания играет звук из frames_climb (по разу на каждый хват рукой)
    "climb_beep_shift": 0.0, # сдвиг звука по циклу лазания, 0..1 (если «пик» не попадает в хват — подвинь)
    "walk_step_count": 2,   # сколько раз за один цикл ходьбы играет звук из frames (по разу на каждый шаг; цикл = 2 шага)
    "walk_step_shift": 0.0, # сдвиг звука по циклу ходьбы, 0..1 (если звук не попадает в шаг — подвинь)
    "walk_step_volume": 0.10, # громкость именно звука шага (0..1), отдельно от общей sound_volume
    "walk_step_ref": 0.0,     # положение ползунка, при котором шаг звучит «стандартно» (0 = запомнить текущее при запуске); выше — шаг не громче, ниже — тише
    "sound_volume": 0.8,    # громкость звуков (0..1)
    "sound_enabled": True,  # false = совсем выключить звуки
    "sound_overrides": {},  # свои звуки по действиям: {"walk": "путь к файлу", ...} (ПКМ -> ⚙ -> «Звуки»); пусто = звуки по умолчанию
    # --- спотыкание при ходьбе ---
    "trip_interval": 60.0,  # в среднем раз в столько секунд ходьбы (0 = не спотыкаться)
    # --- случайный осмотр во время ходьбы (звук из папки misli) ---
    "look_idle_interval": 40.0,  # в среднем раз в столько секунд ходьбы (0 = не осматриваться)
    # --- спрыгивание с края окна (когда идёт по верху окна) ---
    "jump_chance": 0.3,     # вероятность спрыгнуть вместо осматривания (0..1)
    "jump_takeoff": 0.35,   # какую часть анимации он ещё стоит на краю (толчок)
    "jump_forward": 1.0,    # скорость прыжка вперёд: роста питомца в секунду
    "jump_lift": 0.0,       # подброс вверх при прыжке: роста питомца в секунду (0 = прыгает
                            # с места вперёд-вниз, без подкидывания)
    # --- окошко с температурой (ПКМ по питомцу) ---
    "temp_show_seconds": 4.0,  # сколько секунд окошко висит над головой
    # --- предупреждение о перегреве (само, без нажатий) ---
    "overheat_enabled": True,   # false = не следить за температурой
    "overheat_cpu": 90.0,       # порог для процессора, °C
    "overheat_gpu": 80.0,       # порог для видеокарты, °C
    "overheat_seconds": 5.0,    # сколько секунд мигает предупреждение
    "overheat_repeat": 60.0,    # не чаще, чем раз в столько секунд, для каждого устройства
    # --- слежение за папкой "Загрузки" ---
    "download_watch": True,     # false = не следить за загрузками
    "download_seconds": 5.0,    # сколько секунд висит зелёное уведомление
    # --- исправление раскладки (как Punto Switcher) ---
    "layout_fix": True,         # false = не следить за набором и не предлагать перевести
    "selection_fix": True,      # выделил текст мышью — питомец спросит «Перевести выделенное?» (если похоже на кашу)
    "selection_fix_always": False,  # true = спрашивать после ЛЮБОГО выделения, даже если текст выглядит нормально
    # --- распознавание музыки («как Шазам») и танцы ---
    "song_detect": True,          # false = не слушать музыку и не танцевать
    "song_bubble_seconds": 8.0,   # сколько секунд висит окошко «О, это же ...»
    "song_recheck_seconds": 25.0, # как часто проверять, не сменился ли трек
    # --- режим прозрачности (стикеры-подсказки) ---
    "ui_lang": "ru",                  # язык интерфейса: ru / uk / en (ПКМ -> ⚙ -> Язык)
    "punching_bag": True,             # у меню по ПКМ питомец бьёт боксёрскую грушу, которая качается (false = без груши)
    "bag_size": 1.0,                  # размер груши (1.0 — как нарисована, 0.7 — поменьше, 1.3 — побольше)
    "menu_theme": "blueprint",        # тема меню ПКМ: blueprint = синий чертёж, обычные кнопки; classic = обычное тёмное меню
    "transparency_lang": "ru-RU",     # язык речи (uk-UA — украинский, en-US — английский)
    "transparency_wiki": "ru",        # в какой Википедии искать (ru / uk / en)
    "library_enabled": True,          # искать подсказки в своей офлайн-библиотеке (папка library рядом с main.py)
    "library_wiki_fallback": False,   # true = если в библиотеке нет, дополнительно спросить Википедию по интернету
    "library_dir": "",                # папка с library_ru.db; пусто — папка library рядом с main.py
    "transparency_mic": True,         # слушать микрофон (тебя)
    "transparency_system": True,      # слушать звук компьютера (собеседника)
    "transparency_mic_rms": 300,      # чувствительность микрофона: меньше = чувствительнее
    "transparency_system_rms": 120,   # то же для звука компьютера
    "transparency_max_stickers": 5,   # сколько стикеров летает одновременно (больше 5 не бывает)
    "transparency_repeat_seconds": 120,  # через сколько секунд тему можно показать снова
    "transparency_voice_rate": "+0%", # скорость озвучки: "-10%" медленнее, "+15%" быстрее
    "transparency_piper_model": "",   # локальный голос Piper (файл .onnx); пусто — ищется в папке piper
    "transparency_whisper_model": "",  # папка с моделью faster-whisper; пусто — ищется в папке whisper рядом с main.py
    # --- режим переводчика (окошко с переводом речи, как Google Translate) ---
    "translate_from": "ru",             # с какого языка распознавать речь (ru / uk / en)
    "translate_to": "en",               # на какой язык переводить
    "translate_mic": True,              # слушать микрофон (тебя)
    "translate_system": True,           # слушать звук компьютера (собеседника, видео...)
    "translate_mic_rms": 300,           # чувствительность микрофона: меньше = чувствительнее
    "translate_system_rms": 120,        # то же для звука компьютера
    # --- плавность переходов между анимациями ---
    "transition_blend_ms": 90.0,  # (не используется: см. transition_xfade_ms)
    "transition_xfade_ms": 220.0, # плавный переход между анимациями, мс (0 = без растворения)
    "pose_match": True,           # подбирать кадр входа, похожий на текущую позу (False = всегда с кадра 0)
    "transition_glitch": True,    # фиолетовый голографический глитч при каждой смене анимации
    "transition_glitch_ms": 360.0,  # сколько длится глитч, мс
    "transition_glitch_debris": True,  # после глитча кубики рассыпаются по полу (физика)
    "screenshot_tool": True,      # колёсико мыши -> выделить область -> скриншот; клик в поле ввода -> «Вставить?»
    "screenshot_swallow_middle": True,  # колёсико не передавать окну под курсором (иначе в браузере будет автоскролл)
    "sticker_tool": True,         # двойной клик ЛКМ по питомцу -> окошко для рисования -> «Ок» -> стикер (PNG без фона)
    "sticker_pen": 2.6,           # толщина кисти (маленькая чёрная точка), px
    "tg_bot_token": "",           # токен бота из @BotFather: стикеры будут добавляться в твой набор в Telegram
    "tg_user_id": "",             # твой числовой Telegram ID (узнать: бот @userinfobot)
    "tg_set_name": "pet_stickers",  # имя набора (латиница, цифры, _); к нему сам добавится «_by_имя_бота»
    "sticker_png": False,         # галочка «PNG» на дощечке: True = стикер без фона, False = с фоном (по умолчанию)
    "sticker_bg": "#ffffff",      # цвет фона дощечки (кружок слева от цвета кисти); сохраняется, если «PNG» выключена
    "sticker_color": "#000000",   # цвет кисти (кружок справа внизу дощечки)
    "sticker_paste_mode": "file", # как вставлять: file = файл .webp (Telegram примет как стикер, фон прозрачный),
                                  # image = картинка в буфер (Telegram отправит как фото с белым фоном), both = и то и другое
    # --- город и погода (ПКМ -> ⚙ -> «📍 Мой город») ---
    "weather_greet": True,        # при запуске показать погоду города из настроек тревоги
    "air_city": "kyiv",           # свой город/область для погоды (выбирается в меню: ⚙ -> 📍 Мой город)
}

# --- Танцы под музыку ---------------------------------------------------------
# Папка dance рядом с main.py. Внутри либо сразу PNG-кадры одного танца, либо
# несколько папок (по одной на каждый танец) с кадрами. Всё найденное подхватывается
# при запуске как отдельные "состояния" dance_0, dance_1, ... — дальше они живут
# так же, как остальные анимации (масштаб, растворение при смене и т.д.).
DANCE_DIR = "dance"
DANCE_STATES = []


def _has_png(folder):
    try:
        return any(n.lower().endswith(".png") and not n.lower().startswith("test_")
                   for n in os.listdir(folder))
    except OSError:
        return False


def _register_dance_states():
    root = os.path.join(BASE_DIR, DANCE_DIR)
    if not os.path.isdir(root):
        return
    folders = []
    if _has_png(root):
        folders.append(DANCE_DIR)
    try:
        subs = sorted(n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n)))
    except OSError:
        subs = []
    for name in subs:
        if _has_png(os.path.join(root, name)):
            folders.append(os.path.join(DANCE_DIR, name))
    for i, folder in enumerate(folders):
        st = f"dance_{i}"
        DANCE_STATES.append(st)
        STATE_FOLDERS[st] = folder
        HEIGHT_TARGETS[st] = 1.0
        DEFAULT_CONFIG["scales"][st] = 1.0


_register_dance_states()

# --- Несколько вариантов ходьбы ------------------------------------------------
# Внутри папки frames могут лежать подпапки (в каждой — свои PNG-кадры ходьбы).
# Каждый раз, когда питомец начинает идти, он случайно выбирает одну из них.
WALK_EXTRA_STATES = []     # walk_v1, walk_v2, ... (вариант №0 — это сам "walk")


def _register_walk_variants():
    base = STATE_FOLDERS["walk"]
    root = os.path.join(BASE_DIR, base)
    if not os.path.isdir(root):
        return
    folders = [base] if _has_png(root) else []
    try:
        subs = sorted(n for n in os.listdir(root) if os.path.isdir(os.path.join(root, n)))
    except OSError:
        subs = []
    for name in subs:
        if _has_png(os.path.join(root, name)):
            folders.append(os.path.join(base, name))
    if not folders:
        return
    STATE_FOLDERS["walk"] = folders[0]
    for i, folder in enumerate(folders[1:], 1):
        st = f"walk_v{i}"
        WALK_EXTRA_STATES.append(st)
        STATE_FOLDERS[st] = folder
        HEIGHT_TARGETS[st] = HEIGHT_TARGETS["walk"]
        DEFAULT_CONFIG["scales"][st] = 1.0


_register_walk_variants()


CLIMB_SMOOTH = 0.25       # сглаживание привязки к стенке: доля цикла лазания (0 = точно по кадрам, 1.0 = без качания)
CLIMB_FLATTEN = True      # убрать "качание" корпуса вверх-вниз внутри кадров лазания (питомец ползёт ровно вверх)
CLIMB_GRIP_PART = 0.40    # какая верхняя часть фигуры считается "руками" при лазании
ROPE_HAND_PART = 0.08     # верхняя доля фигуры в кадре лазания, по которой ищется точка, где руки держат верёвку
ROPE_HAND_DX = 0.0        # подстройка верёвки по горизонтали, px (плюс — ближе к окну, минус — дальше от него)
ROPE_HAND_DY = 0.0        # подстройка точки хвата по вертикали, px (плюс — ниже)
ALPHA_THRESHOLD = 24      # пиксели прозрачнее этого считаются пустыми
HIT_PAD = 28              # зона попадания по питомцу: на сколько px вокруг фигуры ПКМ/ЛКМ ещё считается «попал»
HIT_ALPHA = 3             # почти невидимая заливка зоны (0 = клик проходит сквозь окно, 3 = глазом не видно)
CANVAS_PAD = 4 + HIT_PAD  # запас холста вокруг самой большой анимации (в нём живёт зона попадания)
MIN_WINDOW_W = 220
MIN_WINDOW_H = 120
MIN_SURFACE_W = 40
TRIP_MIN_GAP = 15.0       # минимум секунд между двумя спотыканиями
LOOK_IDLE_MIN_GAP = 12.0  # минимум секунд между двумя случайными осмотрами
MISLI_DIR = "misli"       # папка рядом с main.py: случайные звуки на время осмотра
TICK_MS = 15
# ---- настройки нагрузки (оптимизация) --------------------------------------
DEBRIS_MAX_CUBES = 300          # сколько кубиков максимум при рассыпании (было 650)
DEBRIS_GLOW_LIMIT = 180         # кубиков в воздухе больше этого — без свечения и шлейфов
DEBRIS_WHILE_DRAGGING = False   # True — кубики сыплются и когда держишь питомца мышкой
GRAVITY = 2100.0          # px/с²
MAX_FALL_SPEED = 900.0    # px/с

_ALPHA_TABLE = bytes(0 if i < ALPHA_THRESHOLD else 255 for i in range(256))


# ----------------------------------------------------------------------------
# Win32: поиск настоящих видимых окон
# ----------------------------------------------------------------------------
if IS_WINDOWS:
    user32 = ctypes.windll.user32
    dwmapi = ctypes.windll.dwmapi

    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    DWMWA_CLOAKED = 14
    GWL_EXSTYLE = -20
    WS_EX_TRANSPARENT = 0x00000020
    WS_EX_TOOLWINDOW = 0x00000080
    WS_EX_APPWINDOW = 0x00040000
    WS_EX_NOACTIVATE = 0x08000000

    IGNORED_CLASSES = {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow",
        "Windows.UI.Core.CoreWindow",
        "TopLevelWindowForOverflowXamlIsland",
    }

    WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    user32.EnumWindows.argtypes = [WNDENUMPROC, wintypes.LPARAM]
    user32.EnumWindows.restype = wintypes.BOOL
    user32.IsWindowVisible.argtypes = [wintypes.HWND]
    user32.IsIconic.argtypes = [wintypes.HWND]
    # InternalGetWindowText не шлёт сообщений окну -> не зависает на
    # "подвисших" программах (GetWindowTextLength мог тормозить анимацию)
    user32.InternalGetWindowText.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.InternalGetWindowText.restype = ctypes.c_int
    user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]

    if ctypes.sizeof(ctypes.c_void_p) == 8:
        _get_window_long = user32.GetWindowLongPtrW
    else:
        _get_window_long = user32.GetWindowLongW
    _get_window_long.argtypes = [wintypes.HWND, ctypes.c_int]
    _get_window_long.restype = ctypes.c_ssize_t

    dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD
    ]
    dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long


def enum_real_windows(ignore_hwnd: int):
    """Окна верхнего уровня в порядке Z (сверху вниз), в ФИЗИЧЕСКИХ пикселях."""
    result = []
    if not IS_WINDOWS:
        return result

    class_buf = ctypes.create_unicode_buffer(256)
    title_buf = ctypes.create_unicode_buffer(2)

    def callback(hwnd, _lparam):
        try:
            h = int(hwnd or 0)
            if not h or h == ignore_hwnd:
                return True
            if not user32.IsWindowVisible(h) or user32.IsIconic(h):
                return True

            cloaked = wintypes.DWORD(0)
            if (
                dwmapi.DwmGetWindowAttribute(
                    h, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)
                ) == 0
                and cloaked.value != 0
            ):
                return True

            ex = _get_window_long(h, GWL_EXSTYLE)
            if ex & WS_EX_TRANSPARENT:
                return True
            if (ex & (WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE)) and not (ex & WS_EX_APPWINDOW):
                return True
            if user32.InternalGetWindowText(h, title_buf, 2) <= 0:
                return True

            user32.GetClassNameW(h, class_buf, 256)
            if class_buf.value in IGNORED_CLASSES:
                return True

            rect = wintypes.RECT()
            if (
                dwmapi.DwmGetWindowAttribute(
                    h, DWMWA_EXTENDED_FRAME_BOUNDS, ctypes.byref(rect), ctypes.sizeof(rect)
                ) != 0
            ):
                if not user32.GetWindowRect(h, ctypes.byref(rect)):
                    return True

            if rect.right - rect.left <= 0 or rect.bottom - rect.top <= 0:
                return True

            result.append((h, rect.left, rect.top, rect.right, rect.bottom))
        except Exception:
            pass
        return True

    proc = WNDENUMPROC(callback)
    user32.EnumWindows(proc, 0)
    return result


def subtract_interval(spans, a, b):
    out = []
    for left, right in spans:
        if b <= left or a >= right:
            out.append((left, right))
            continue
        if a > left:
            out.append((left, a))
        if b < right:
            out.append((b, right))
    return out


# ----------------------------------------------------------------------------
# Конфиг
# ----------------------------------------------------------------------------
def load_config():
    from .i18n import set_menu_theme, set_ui_lang
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        # Старый конфиг (от прошлых версий) игнорируем: там другие единицы
        if isinstance(data, dict) and data.get("version") == CONFIG_VERSION:
            for key in ("body_height", "feet_adjust", "speed", "anim_fps", "stride",
                        "look_chance", "look_repeats", "look_at_walls", "look_at_cliffs",
                        "climb_chance", "climb_speed", "climb_wall_gap", "climb_beep_count", "climb_beep_shift", "walk_step_count", "walk_step_shift", "walk_step_volume", "walk_step_ref", "sound_volume", "sound_enabled", "trip_interval", "look_idle_interval",
                        "jump_chance", "jump_takeoff", "jump_forward", "jump_lift",
                        "temp_show_seconds", "overheat_enabled", "overheat_cpu", "overheat_gpu",
                        "overheat_seconds", "overheat_repeat", "download_watch",
                        "download_seconds", "transition_blend_ms", "layout_fix", "selection_fix", "selection_fix_always", "punching_bag", "bag_size",
                        "transition_xfade_ms", "pose_match", "transition_glitch", "transition_glitch_ms", "transition_glitch_debris",
                        "screenshot_tool", "screenshot_swallow_middle", "sticker_tool", "sticker_pen", "sticker_png",
                        "weather_greet",
                        "sit_on_fullscreen", "sit_loop", "sit_chair_seat", "sit_chair_dx",
                        "sit_chair_dy", "sit_chair_scale",
                        "song_detect", "song_bubble_seconds", "song_recheck_seconds",
                        "transparency_mic", "transparency_system", "transparency_mic_rms",
                        "transparency_system_rms", "transparency_max_stickers", "transparency_repeat_seconds",
                        "library_enabled", "library_wiki_fallback",
                        "translate_mic", "translate_system", "translate_mic_rms",
                        "translate_system_rms"):
                if isinstance(data.get(key), (int, float)):
                    cfg[key] = data[key]
            for key in ("ui_lang", "menu_theme", "transparency_lang", "transparency_wiki",
                        "transparency_voice_rate", "transparency_whisper_model", "library_dir",
                        "transparency_piper_model",
                        "translate_from", "translate_to", "air_city", "sticker_color", "sticker_bg", "sticker_paste_mode",
                        "tg_bot_token", "tg_user_id", "tg_set_name"):
                if isinstance(data.get(key), str) and data[key].strip():
                    cfg[key] = data[key].strip()
            ov = data.get("sound_overrides")
            if isinstance(ov, dict):
                cfg["sound_overrides"] = {k: v for k, v in ov.items()
                                          if k in STATE_FOLDERS and isinstance(v, str) and v.strip()}
            scales = data.get("scales")
            if data.get("size_mode") != 2:
                scales = None  # старые ручные масштабы — сбрасываем один раз
            if isinstance(scales, dict):
                for st, val in scales.items():
                    if st in cfg["scales"] and isinstance(val, (int, float)):
                        cfg["scales"][st] = float(val)
    except (OSError, ValueError):
        pass
    set_ui_lang(cfg.get("ui_lang", "ru"))
    set_menu_theme(cfg.get("menu_theme", "blueprint"))
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError:
        pass
