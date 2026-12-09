import os
import threading
import time
from PyQt6.QtWidgets import QApplication, QLabel, QWidget
from PyQt6.QtGui import QColor
from PyQt6.QtCore import QPointF, QTimer, QUrl, Qt
from .config import BASE_DIR, HAVE_SOUND_EFFECT, STATE_FOLDERS, TICK_MS, load_config
from .image_buffer import ImageBufferWindow, _BufferSignal, _ModelSignal
from .bubbles import MicLabel, TempBubble
from .effects import ModePicker
from .sketch import NoteTitle, SketchPanel, _TgSignal
from .pet_alerts import PetAlertsMixin
from .pet_animation import PetAnimationMixin
from .pet_climbing import PetClimbingMixin
from .pet_games import PetGamesMixin
from .pet_listening import PetListeningMixin
from .pet_media import PetMediaMixin
from .pet_menu import PetMenuMixin
from .pet_movement import PetMovementMixin
from .pet_sounds import PetSoundsMixin
from .pet_tools import PetToolsMixin
from .pet_view import PetViewMixin
from .info_windows import PunchingBag
from .trim import TrimPanel, _TrimSignal
from .sensors import _AlertSignal, _DownloadSignal, _TempSignal, _monitor
from .sprites import load_pool
from .menu_style import set_menu_sound_cfg
from .config import HAVE_AUDIO, HAVE_SOUND_EFFECT

if HAVE_AUDIO:
    from .config import QAudioOutput, QMediaPlayer

if HAVE_SOUND_EFFECT:
    from .config import QSoundEffect


class DesktopPet(PetSoundsMixin, PetMovementMixin, PetClimbingMixin, PetAnimationMixin, PetGamesMixin, PetMenuMixin, PetAlertsMixin, PetToolsMixin, PetMediaMixin, PetListeningMixin, PetViewMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)   # перетащили аудиофайл -> рамка обрезки

        _t_start = time.perf_counter()
        self.cfg = load_config()
        self._game_block = False   # игровой режим: на мониторе питомца полноэкранная игра
        self._sit_mode = False     # полный экран на его мониторе: питомец не прячется, а сидит на стульчике
        self._sit_walking = False  # идёт в угол экрана, чтобы там сесть
        self._sit_target_x = 0.0   # x ног в углу, куда он идёт
        self._ground_y_normal = 0.0   # обычный уровень земли (пока сидит, земля — самый низ экрана)
        self._chair_alpha = 0.0    # прозрачность стульчика (плавно появляется и исчезает)

        screen = QApplication.primaryScreen()
        self.dpr = float(screen.devicePixelRatio())
        geo = screen.geometry()
        avail = screen.availableGeometry()
        self.origin_x = float(geo.left())
        self.origin_y = float(geo.top())
        self.screen_left = float(geo.left())
        self.screen_right = float(geo.left() + geo.width())
        self.screen_top = float(geo.top())
        self.screen_bottom = float(geo.top() + geo.height())
        self.ground_y = float(avail.top() + avail.height())

        self.x = 0.0
        self.y = 0.0
        self.direction = -1
        self.vy = 0.0
        self.falling = True
        self.standing_up = False
        self.tripping = False     # спотыкается
        self.last_trip_time = time.monotonic()
        self.last_idle_look_time = time.monotonic()
        self.trip_scale = 1.0
        self.climbing = False     # лезет по стенке окна
        self.climb_target = None  # окно (hwnd), по стенке которого лезет
        self.climb_rect = None    # где окно было в начале лазания (если сдвинули — падает)
        self.climb_wall_dist = 20.0  # от центра спрайта до точки касания стенки, px
        # Готовые наборы кадров по (масштаб экрана, рост, размеры) — чтобы при перетаскивании
        # между мониторами с разным масштабом Windows не пересчитывать и не сглаживать кадры
        # заново каждый раз (именно это и вызывало лаги на ~30 с при переносе туда-сюда):
        # второй и следующие разы кадры просто берутся отсюда, мгновенно.
        self._sprite_cache_by_dpr = {}
        self.climb_over = None    # залезание на верх окна (словарь с точками) или None
        self.jumping = False      # спрыгивает с края окна
        self.jump_launched = False  # уже оттолкнулся и летит
        self.jump_from = None     # окно, с которого прыгнул (на него не приземляется)
        self.vx = 0.0             # скорость по горизонтали в прыжке/падении, px/с
        self.dancing = False      # танцует под музыку
        self.transparency = False # режим прозрачности: сидит, вокруг летают стикеры
        self.translating = False  # режим переводчика: стоит, рядом окошко с переводом
        self.mouse_hover_stop = False  # мышка на ходящем питомце: стоит и играет позу из miska_stop
        self.rope = None          # верёвка для лазания по стенке окна (ClimbRope) или None
        self._games = {}          # запущенные мини-игры: ключ -> subprocess.Popen
        self._game_spare = None   # заранее запущенная пустая заготовка: игра открывается быстрее
        self._games_paused = []   # какие закрыли на время полноэкранной игры
        QApplication.instance().aboutToQuit.connect(self._games_quit)
        self.dance_state = None   # какой именно танец (dance_0, dance_1, ...) играет сейчас
        self.dance_started = 0.0
        self._dance_pending = False        # песню узнали, ждём подходящий момент, чтобы начать
        self._dance_pending_until = 0.0
        self._dance_block_until = 0.0      # сирена тревоги / отбой: до этого момента не танцуем
        self._dance_session = False        # музыка играет и мы под неё танцевали: после перетаскивания/падения сразу продолжаем
        self.dragging = False
        self.drag_offset = QPointF(0, 0)
        self._drag_lost = 0   # сколько кадров подряд кнопка мыши отпущена, а питомец ещё «в руке»
        self.current_surface = None
        self.current_state = "fall"
        self.frame_idx = {st: 0 for st in STATE_FOLDERS}
        self.anim_accum = 0.0
        self.step_phase = 0.0
        self._xf = None            # идущий переход между анимациями (старая плавно уходит в новую)
        self._walk_ramp = 1.0      # 0..1: прогресс плавного выхода на скорость ходьбы
        self._ramp_f0 = 1.0        # с какой доли скорости ходьбы начинался выход
        self._speed_cur = 0.0      # скорость, с которой питомец шёл в последнем тике
        self.last_time = time.perf_counter()

        self._surfaces = None
        self._surfaces_time = 0.0
        self._windows = []

        # меню по ПКМ: питомец подходит к нему и стоит рядом (анимация hook)
        self.menu_open = False
        self._hook_pending = False  # ПКМ нажали на лазании: сначала упасть, потом идти к меню и бить грушу
        self._hook_menu = None
        self.hook_target_x = None   # куда встать (x ног), пока считаем None — стоит
        self.hook_face = 1          # куда смотреть (в сторону меню)
        self.hook_arrived = False   # дошёл -> играет hook
        self.hook_limit_x = None    # кромка меню: дальше неё руки заходить не должны
        self.hook_reach = 0.0       # как далеко вперёд достаёт фигура в анимации hook
        self.punch_bag = PunchingBag()   # боксёрская груша там, куда питомец бьёт у меню
        self._bag_on = False        # груша сейчас нужна (меню открыто, место нашлось)
        self._bag_abs_y = None      # на какой высоте экрана кулак (после замера по кадру удара)
        self._bag_prev_ext = False  # кулак был вытянут в прошлый тик (ловим момент удара)
        self._bag_fallback_t = 0.0

        # осматривание у края
        self.looking = False
        self.look_count = 0
        self.look_reason = None   # "wall" (стенка окна) или "cliff" (край окна)
        self.look_target = None   # окно, у которого остановился

        self.label = QLabel(self)
        self.label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.label.setScaledContents(False)

        log_lines = [f"Экран: {geo.width()}x{geo.height()}, масштаб Windows: {self.dpr * 100:.0f}%"]
        self.pools = {
            st: load_pool(st, os.path.join(BASE_DIR, folder), log_lines.append)
            for st, folder in STATE_FOLDERS.items()
        }
        self._walk_orig_pool = self.pools.get("walk")   # исходная ходьба (слот "walk" потом подменяется вариантами)
        self._walk_variant = "walk"
        self._walk_orig_sprites = ([], [])
        self._walk_orig_scale = 1.0
        self._walk_scales = {}
        self._log_lines = log_lines
        _t_pools = time.perf_counter()
        log_lines.append(f"[время] загрузка кадров: {_t_pools - _t_start:.1f} с")
        self._init_sounds(log_lines.append)
        set_menu_sound_cfg(self.cfg)   # звук меню загружаем заранее
        _t_sounds = time.perf_counter()
        log_lines.append(f"[время] звуки: {_t_sounds - _t_pools:.1f} с")

        self.sprites = {}
        self.has_frames = False
        self.canvas_w = 90
        self.canvas_h = 90
        self.feet_base = 19.0
        self.body_half_w = 20.0
        self.walk_scale = 1.0
        # буфер картинок (перетащить картинку на питомца; кнопка «📋 Буфер» в меню ПКМ)
        self.buffer_win = ImageBufferWindow(self._buffer_other_rects)
        self._buffer_signal = _BufferSignal()
        self._buffer_signal.got.connect(self._on_buffer_downloaded)
        self._model_signal = _ModelSignal()
        self._model_signal.done.connect(self._on_model_loaded)
        self._model_loading = set()
        self._buffer_game_hidden = False
        # быстрая обрезка аудио (перетащить файл на питомца)
        self.trim_panel = TrimPanel()
        self.trim_panel.ok_clicked.connect(self._on_trim_ok)
        self.trim_panel.cancel_clicked.connect(self._trim_close)
        self.trim_panel.play_clicked.connect(self._on_trim_play)
        self._trim_signal = _TrimSignal()
        self._trim_signal.done.connect(self._on_trim_done)
        self.trim_open = False        # рамка открыта -> питомец стоит на месте
        # рисование стикера (двойной клик по питомцу); пока открыто — тоже стоит на месте (trim_open)
        self.sketch_panel = SketchPanel()
        self.sketch_panel.pen_w = max(1.0, min(14.0, float(self.cfg.get("sticker_pen", 2.6))))
        _qc = QColor(str(self.cfg.get("sticker_color", "#000000")))
        self.sketch_panel.pen_color = _qc if _qc.isValid() else QColor(0, 0, 0)
        _qb = QColor(str(self.cfg.get("sticker_bg", "#ffffff")))
        self.sketch_panel.bg_color = _qb if _qb.isValid() else QColor(255, 255, 255)
        self.sketch_panel.png_mode = bool(self.cfg.get("sticker_png", False))
        self.sketch_panel.ok_clicked.connect(self._sketch_ok)
        self.sketch_panel.style_changed.connect(self._sketch_style)
        self.note_title = NoteTitle()          # надпись «Заметка» над дощечкой
        self.mode_picker = ModePicker()        # двойной клик: выбор «Заметка» / «Стикер»
        self.mode_picker.chosen.connect(self._mode_chosen)
        self._sticker_webp = ""
        self._tg_signal = _TgSignal()
        self._tg_signal.done.connect(self._tg_done)
        self.trim_path = ""
        self._trim_audio = None
        self._trim_decoder = None
        self._trim_token = 0
        self._trim_busy = False
        self._trim_preview_player = None   # отдельный плеер для кнопки Play
        self._trim_preview_out = None
        self._trim_preview_path = None
        _t_b0 = time.perf_counter()
        self._build_sprites(keep_feet=False)
        self._log_lines.append(f"[время] сборка спрайтов: {time.perf_counter() - _t_b0:.1f} с")
        self._write_debug()

        self._set_foot_x(avail.left() + avail.width() / 2.0)
        self.y = self._top_from_feet(avail.top() + max(80, avail.height() // 4))
        self._apply_position()

        # окошко с температурой над головой
        self.bubble = TempBubble()
        self._temp_signal = _TempSignal()
        self._temp_signal.done.connect(self._on_temp_ready)
        self._temp_busy = False
        QTimer.singleShot(5000, _monitor.start)  # датчики — чуть позже, чтобы не мешать появлению

        # таймер ("засеки N минут")
        self.timer_bubble = TempBubble()
        self._timer_end = None
        self._timer_preview_until = 0.0
        self._timer_blink_token = 0
        self._timer_ticker = QTimer(self)
        self._timer_ticker.setInterval(100)
        self._timer_ticker.timeout.connect(self._timer_update)

        # предупреждение о перегреве
        self.alert_bubble = TempBubble()
        self.mic_label = MicLabel()
        self.terms_win = None
        self._alert_token = 0
        self._alert_busy = False
        self._alert_queue = []
        self._alert_last = {}
        self._alert_signal = _AlertSignal()
        self._alert_signal.fire.connect(self._on_overheat)
        threading.Thread(target=self._overheat_loop, daemon=True).start()

        # уведомление "что-то скачалось"
        self.dl_bubble = TempBubble()
        self._dl_token = 0
        self._dl_signal = _DownloadSignal()
        self._dl_signal.done.connect(self._on_download)
        threading.Thread(target=self._download_loop, daemon=True).start()
        self._bubble_token = 0

        self._weather_init()

        # исправление раскладки: вопрос «Перевести?» над головой
        self._fix_init()

        # скриншот по колёсику мыши + «Вставить скриншот?» при клике в поле ввода
        self._shot_init()

        # распознавание музыки: окошко «О, это же ...» и танец
        self._song_init()
        self._transp_init()
        self._translate_init()

        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.TimerType.PreciseTimer)
        self.timer.timeout.connect(self.tick)
        self.timer.start(TICK_MS)
        self._game_init()
        self._log_lines.append(f"[время] всего до появления окна: {time.perf_counter() - _t_start:.1f} с")
        self._write_debug()

    class _ActionSound:
        """Звук одного действия. Загружается заранее и остаётся "прогретым",
        чтобы при смене действия играл сразу, без задержки.
        .wav (один раз) -> QSoundEffect: почти мгновенный старт.
        остальные форматы / звуки по кругу -> QMediaPlayer, но без stop():
        stop() выгружает файл, и следующий запуск тормозит."""

        def __init__(self, parent, path, loop, volume):
            self.loop = loop
            self.effect = None
            self.player = None
            if (not loop and HAVE_SOUND_EFFECT
                    and path.lower().endswith(".wav")):
                self.effect = QSoundEffect(parent)
                self.effect.setSource(QUrl.fromLocalFile(path))
                self.effect.setVolume(volume)
                self.effect.setLoopCount(1)
                self.kind = "мгновенный"
            else:
                self.out = QAudioOutput(parent)
                self.out.setVolume(volume)
                self.player = QMediaPlayer(parent)
                self.player.setAudioOutput(self.out)
                self.player.setSource(QUrl.fromLocalFile(path))
                self.player.setLoops(
                    QMediaPlayer.Loops.Infinite if loop else QMediaPlayer.Loops.Once
                )
                self.kind = "обычный"

        def play(self):
            if self.effect is not None:
                self.effect.stop()
                self.effect.play()
                return
            p = self.player
            if p.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
                p.setPosition(0)
                return
            p.setPosition(0)
            p.play()

        def stop(self):
            if self.effect is not None:
                self.effect.stop()
                return
            # pause вместо stop: файл остаётся загруженным -> следующий старт без задержки
            self.player.pause()
            self.player.setPosition(0)

    # ------------------------------------------------------------------ таймер
    _TIMER_CHOICES = ((1, "Засечь 1 минуту"), (5, "Засечь 5 минут"), (10, "Засечь 10 минут"))

    _TIMER_PREVIEW = 1.5   # сколько секунд окошко показывает тикающий отсчёт

    _TIMER_BLINKS = 6      # сколько раз мигнуть красным в конце

    TIMER_SOUND_DIR = "sound"  # папка рядом с main.py: звук, когда время вышло

    DOWNLOAD_SOUND_NAME = "докачало"  # файл в папке sound: звук "что-то скачалось"

    # ---------------------------------------------------------------- перегрев
    _ALERT_NAMES = {"cpu": "процессор", "gpu": "видяха"}

    # ------------------------------------------------------------ температура
    _TEMP_LABELS = {"cpu": "Процессор", "gpu": "Видеокарта"}

    # -------------------------------------------------------------- клавиатура
    # Физические клавиши Windows -> работают на любой раскладке (рус/англ)
    _VK_TO_KEY = {
        0xDB: Qt.Key.Key_BracketLeft,   # [ / Х
        0xDD: Qt.Key.Key_BracketRight,  # ] / Ъ
        0xBC: Qt.Key.Key_Comma,         # , / Б
        0xBE: Qt.Key.Key_Period,        # . / Ю
        0xBD: Qt.Key.Key_Minus,         # -
        0xBB: Qt.Key.Key_Plus,          # = / +
        0xBA: Qt.Key.Key_Semicolon,     # ; / Ж
        0xDE: Qt.Key.Key_Apostrophe,    # ' / Э
    }
