"""Шар предсказаний, вынесенный из main.py.

Использование: ball = ParkourBall(host); ball.spawn()
host — это питомец или заменитель из run_ball.py.
Свой звук тряски: положите файл в папку «Шар» рядом с этим файлом.
"""
import ctypes
import math
import os
import random
import sys
import tempfile
import time
import traceback
import wave
from array import array

from PyQt6.QtCore import QPointF, QRectF, Qt, QTimer, QUrl
from PyQt6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPolygonF,
                         QRadialGradient)
from PyQt6.QtWidgets import QApplication, QMenu, QWidget

try:
    from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
    HAVE_AUDIO = True
except ImportError:
    HAVE_AUDIO = False

try:
    from PyQt6.QtMultimedia import QSoundEffect
    HAVE_SOUND_EFFECT = True
except ImportError:
    HAVE_SOUND_EFFECT = False

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
IS_WINDOWS = sys.platform == "win32"
_u32 = ctypes.windll.user32 if IS_WINDOWS else None
UI_LANG = "ru"

# настройки шара
SOUND_EXTS = (".wav", ".mp3", ".ogg", ".flac", ".m4a")
BALL_SOUND_DIR = "Шар"      # сюда можно положить свой звук тряски (плеск жидкости)
BALL_SHAKE_REVERSALS = 3    # сколько раз надо сменить направление мышкой, чтобы это считалось тряской
BALL_SHAKE_WINDOW = 0.9     # за сколько секунд
BALL_ENERGY_DECAY = 1.6     # как быстро успокаивается жидкость после тряски (больше — быстрее)
BALL_REVEAL_TIME = 2.2      # сколько секунд всплывает треугольник с ответом
# 20 классических ответов шара (10 «да», 5 «неясно», 5 «нет»)
BALL_ANSWERS = (
    "Бесспорно", "Предрешено", "Никаких сомнений", "Определённо да", "Можешь быть уверен",
    "Мне кажется — да", "Вероятнее всего", "Хорошие перспективы", "Знаки говорят — да", "Да",
    "Пока не ясно, попробуй снова", "Спроси позже", "Лучше не рассказывать", "Сейчас нельзя предсказать",
    "Сконцентрируйся и спроси опять",
    "Даже не думай", "Мой ответ — нет", "По моим данным — нет", "Перспективы не очень", "Весьма сомнительно",
)


# ---- то, что в main.py было общим для всей программы ----
def T(text):
    return text


def _pose_log(message):
    print(message, file=sys.stderr)


PetMenu = QMenu


def set_menu_sound_cfg(cfg):
    pass


def _style_blueprint_menu(menu):
    menu.setStyleSheet("QMenu { background: #101c33; color: #eef3ff; border: 1px solid #5b86c9; padding: 4px; }"
                       "QMenu::item { padding: 6px 20px; } QMenu::item:selected { background: #2c5aa8; }")


def set_volume(snd, vol):
    try:
        if snd.effect is not None:
            snd.effect.setVolume(vol)
        else:
            snd.out.setVolume(vol)
    except Exception:  # noqa: BLE001
        pass


def find_all_sounds(folder: str):
    """Все аудиофайлы в папке (пустой список, если папки нет)."""
    try:
        return [os.path.join(folder, name) for name in sorted(os.listdir(folder))
                if name.lower().endswith(SOUND_EXTS)]
    except OSError:
        return []


class ActionSound:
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


class BaseFigure(QWidget):
    """Общее окошко фигуры: без рамки, поверх всех, с меню «Закрыть»."""

    def __init__(self, pet):
        super().__init__()
        self.pet = pet
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.active = False
        self.d = 80.0                 # диаметр монеты, логические px
        self.angle = 0.0              # поворот вокруг горизонтальной оси: 0 — орёл, pi — решка
        self.lift = 0.0               # подскок после щелчка, px
        self.spinning = False
        self._spin_t0 = 0.0
        self._spin_from = 0.0
        self._spin_by = 0.0
        self._lift0 = 0.0
        self._faces = None
        self._faces_key = None
        self._press = None            # (точка нажатия, позиция окна)
        self._moved = False
        self._menu = None
        self._menu_down = False
        self._snd_objs = {}
        self._snd = None
        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._tick)
        self._menu_timer = QTimer(self)
        self._menu_timer.setInterval(25)
        self._menu_timer.timeout.connect(self._watch_menu)

    def remove(self):
        self.active = False
        self.pause()
        self.hide()

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)                  # быстрые щелчки приходят как двойной клик

    @staticmethod
    def _any_button_down():
        if IS_WINDOWS:
            try:
                return bool((_u32.GetAsyncKeyState(0x01) | _u32.GetAsyncKeyState(0x02)) & 0x8000)
            except Exception:  # noqa: BLE001
                pass
        return QApplication.mouseButtons() != Qt.MouseButton.NoButton

    def _open_menu(self, pos):
        self._close_menu()
        menu = PetMenu(self)
        set_menu_sound_cfg(self.pet.cfg)
        _style_blueprint_menu(menu)
        menu.addAction(T("Закрыть")).triggered.connect(lambda _=False: self.remove())
        self._menu = menu
        self._menu_down = self._any_button_down()
        menu.popup(pos)
        self._menu_timer.start()

    def _watch_menu(self):
        """Windows не всегда сама закрывает меню по щелчку мимо — следим за кнопками мыши."""
        menu = self._menu
        if menu is None or not menu.isVisible():
            self._close_menu()
            return
        down = self._any_button_down()
        if down and not self._menu_down and not menu.geometry().contains(QCursor.pos()):
            self._close_menu()
        self._menu_down = down

    def _close_menu(self):
        self._menu_timer.stop()
        menu, self._menu = self._menu, None
        if menu is not None:
            menu.close()
            menu.deleteLater()


def make_ball_sounds(slosh_path, bloop_path):
    """Два звука шара: плеск жидкости при тряске и «блюп» — когда всплывает ответ."""
    rate = 44100
    rnd = random.Random(11)

    def save(buf, path):
        peak = max(abs(v) for v in buf) or 1.0
        data = array("h", (int(v / peak * 26000) for v in buf))
        if sys.byteorder != "little":
            data.byteswap()
        with wave.open(path, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(data.tobytes())

    n = int(rate * 0.9)                                     # плеск: шум, плавно качающийся по громкости
    buf = [0.0] * n
    low = low2 = 0.0
    for i in range(n):
        t = i / float(rate)
        x = rnd.uniform(-1.0, 1.0)
        low += 0.12 * (x - low)
        low2 += 0.02 * (x - low2)
        env = (0.55 + 0.45 * math.sin(math.tau * 3.2 * t + 0.6)) ** 2 * min(1.0, t / 0.03) * max(0.0, 1.0 - t / 0.9) ** 0.8
        buf[i] = (low - low2) * env * 2.0
    for t0, f0, f1 in ((0.08, 260.0, 520.0), (0.31, 300.0, 640.0), (0.57, 240.0, 480.0)):   # булькает
        i0 = int(t0 * rate)
        length = int(0.11 * rate)
        ph = 0.0
        for k in range(min(length, n - i0)):
            u = k / float(length)
            ph += math.tau * (f0 + (f1 - f0) * u) / rate
            buf[i0 + k] += 0.35 * math.sin(ph) * math.sin(math.pi * u) ** 2
    save(buf, slosh_path)

    n = int(rate * 0.4)                                     # «блюп»: пузырь поднимается и лопается
    buf = [0.0] * n
    ph = 0.0
    for i in range(n):
        t = i / float(rate)
        ph += math.tau * (170.0 + 520.0 * min(1.0, t / 0.16)) / rate
        buf[i] = math.sin(ph) * math.exp(-t / 0.09) * min(1.0, t / 0.004)
        buf[i] += 0.35 * math.sin(math.tau * 95.0 * t) * math.exp(-t / 0.05)
    save(buf, bloop_path)


def _ball_text_layout(text, s):
    """Раскладывает ответ по строкам внутри треугольника (остриём вниз) со стороной s.
    Подбирает самый крупный шрифт, при котором всё помещается. Возвращает (шрифт, строки, высота строки, отступ сверху)."""
    h = s * 0.8660254
    words = text.split() or [text]
    top = h * 0.10
    px = max(7, int(s * 0.19))
    font = QFont("Segoe UI")
    while px >= 6:
        font = QFont("Segoe UI")
        font.setPixelSize(px)
        font.setWeight(QFont.Weight.DemiBold)
        fm = QFontMetricsF(font)
        lh = fm.height() * 0.92

        def avail(i):
            return s * (1.0 - (top + (i + 1) * lh) / h) - s * 0.10

        lines, cur, ok = [], "", True
        for wd in words:
            trial = (cur + " " + wd).strip()
            if fm.horizontalAdvance(trial) <= avail(len(lines)):
                cur = trial
                continue
            if not cur:
                ok = False
                break
            lines.append(cur)
            cur = wd
            if fm.horizontalAdvance(cur) > avail(len(lines)):
                ok = False
                break
        if ok and cur:
            lines.append(cur)
        if ok and len(lines) <= 4 and top + len(lines) * lh <= h * 0.82:
            return font, lines, lh, top
        px -= 1
    fm = QFontMetricsF(font)
    return font, [text], fm.height() * 0.92, top


class ParkourBall(BaseFigure):
    """Шар предсказаний из раздела «Фигуры»: чёрный шар с прозрачным окошком, внутри синяя жидкость и
    плавающий треугольник с ответом.
      * ЛКМ зажать и трясти мышкой из стороны в сторону — шар двигается за мышкой, жидкость бурлит, ответ
        исчезает; перестал трясти — из глубины всплывает новый ответ;
      * простой щелчок шар не перемешивает — только тряска;
      * ЛКМ зажать и вести спокойно — просто переместить шар;
      * ПКМ по шару — меню «Закрыть».
    Свой звук тряски: положи файлы в папку «Шар» рядом с main.py (играет случайный); папки нет — звук
    делается программой. Меню и перетаскивание — те же, что у монеты (ParkourCoin)."""

    def __init__(self, pet):
        super().__init__(pet)
        self.phase = "idle"           # idle — ответ показан, shake — трясут, reveal — ответ всплывает
        self._answer_key = "?"        # ответ по-русски (переводится при рисовании)
        self._energy = 0.0            # насколько бурлит жидкость, 0..1
        self._last_rev = 0.0
        self._rev = []                # моменты смены направления мыши
        self._dirs = [0, 0]
        self._runs = [0.0, 0.0]
        self._back = [0.0, 0.0]
        self._last_pos = None
        self._t_prev = 0.0
        self._t_reveal = 0.0
        self._swirl = 0.0
        self._tri_rot = 0.0           # градусы
        self._tri_alpha = 1.0
        self._tri_dy = 0.0            # смещение треугольника вниз, в радиусах окошка
        self._tri_scale = 1.0
        self._bubbles = []            # [x, y, радиус, скорость] в долях радиуса окошка
        self._sl = [0.0, 0.0, 0.0, 0.0]   # «масса слизи» на пружине: x, y, vx, vy (в радиусах окошка) — запаздывает за шаром
        self._clock = 0.0             # время для плавного дрейфа слизи
        self._snd_last = 0.0
        self._bloop = None
        self._layout_key = None
        self._layout = None

    # ------------------------------------------------------------ показать / убрать
    def spawn(self):
        pet = self.pet
        k = max(0.3, min(2.5, float(pet.cfg.get("ball_diameter", 1.3))))
        self.d = max(90.0, float(pet.cfg["body_height"]) * k)
        side = int(math.ceil(self.d * 1.08))
        self.resize(side, side)
        self._reset_state()
        x = int((pet.screen_left + pet.screen_right) / 2.0 - side / 2.0)
        y = int((pet.screen_top + pet.screen_bottom) / 2.0 - side / 2.0)
        coin = pet.coin
        if coin is not None and coin.active:                   # не ложиться поверх монеты
            x += coin.width() + 20
        self.move(x, y)
        self.active = True
        self._prepare_sound()
        self.show()
        self.raise_()

    def _reset_state(self):
        self._timer.stop()
        self.phase = "idle"
        self._energy = 0.0
        self._rev = []
        self._bubbles = []
        self._sl = [0.0, 0.0, 0.0, 0.0]
        self._tri_rot = 0.0
        self._tri_alpha = 1.0
        self._tri_dy = 0.0
        self._tri_scale = 1.0
        self._press = None

    def pause(self):
        """Игра запустилась или шар убрали: останавливаем всё, а недопоказанный ответ показываем сразу."""
        if self.phase == "shake":
            self._pick_answer()
        self._reset_state()
        for snd in list(self._snd_objs.values()) + ([self._bloop] if self._bloop is not None else []):
            try:
                snd.stop()
            except Exception:  # noqa: BLE001
                pass
        self._close_menu()
        self.update()

    # ------------------------------------------------------------------ звук
    def _prepare_sound(self):
        if not HAVE_AUDIO:
            return
        try:
            files = find_all_sounds(os.path.join(BASE_DIR, BALL_SOUND_DIR))
            tmp = tempfile.gettempdir()
            p_slosh = os.path.join(tmp, "pet_ball_slosh_v1.wav")
            p_bloop = os.path.join(tmp, "pet_ball_bloop_v1.wav")
            if not (os.path.isfile(p_slosh) and os.path.isfile(p_bloop)):
                make_ball_sounds(p_slosh, p_bloop)
            if not files:
                files = [p_slosh]
            vol = max(0.0, min(1.0, float(self.pet.cfg.get("sound_volume", 0.8))))
            for path in files:
                if path not in self._snd_objs:
                    self._snd_objs[path] = self.pet._ActionSound(self.pet, path, False, vol)
            if self._bloop is None:
                self._bloop = self.pet._ActionSound(self.pet, p_bloop, False, vol)
        except Exception as exc:  # noqa: BLE001
            _pose_log("звук шара: " + repr(exc))

    def _play_one(self, snd):
        pet = self.pet
        if snd is None or pet._game_block or not pet.cfg.get("sound_enabled", True):
            return
        try:
            set_volume(snd, max(0.0, min(1.0, float(pet.cfg.get("sound_volume", 0.8)))))
            snd.play()
        except Exception:  # noqa: BLE001
            pass

    def _play_slosh(self, now):
        if now - self._snd_last < 0.55 or not self._snd_objs:      # не чаще, чем звук успевает прозвучать
            return
        self._snd_last = now
        self._play_one(random.choice(list(self._snd_objs.values())))

    # ------------------------------------------------------------------ ответ и тряска
    def _pick_answer(self):
        choices = [a for a in BALL_ANSWERS if a != self._answer_key]
        self._answer_key = random.choice(choices)

    def _ensure_timer(self):
        if not self._timer.isActive():
            self._t_prev = 0.0
            self._timer.start()

    def _begin_shake(self, now, energy=0.7):
        self.phase = "shake"
        self._energy = max(self._energy, energy)
        self._last_rev = now
        self._play_slosh(now)
        self._ensure_timer()

    def _start_reveal(self, now):
        self._pick_answer()
        self.phase = "reveal"
        self._t_reveal = now
        self._tri_alpha = 0.0
        self._tri_dy = 0.75
        self._tri_scale = 0.55
        self._play_one(self._bloop)

    def _shake_axis(self, i, delta, now):
        """Считает, сколько раз мышь развернулась по оси i (0 — x, 1 — y): это и есть тряска."""
        if delta == 0:
            return
        sg = 1 if delta > 0 else -1
        if self._dirs[i] == 0 or sg == self._dirs[i]:
            self._dirs[i] = sg
            self._runs[i] += abs(delta)
            self._back[i] = 0.0
            return
        self._back[i] += abs(delta)
        if self._back[i] >= 8.0:
            if self._runs[i] >= 12.0:
                self._rev.append(now)
                self._last_rev = now
                if self.phase == "shake":
                    self._energy = min(1.0, self._energy + 0.3)
                    self._play_slosh(now)
            self._dirs[i] = sg
            self._runs[i] = self._back[i]
            self._back[i] = 0.0

    def _tick(self):
        now = time.perf_counter()
        dt = min(0.05, now - self._t_prev) if self._t_prev else 0.015
        self._t_prev = now
        self._energy = max(0.0, self._energy - dt * BALL_ENERGY_DECAY)
        self._swirl += dt * (0.8 + 9.0 * self._energy)
        self._clock += dt * (1.0 + 2.5 * self._energy)
        sl = self._sl                                           # слизь на пружине: качается и успокаивается
        sl[2] += (-70.0 * sl[0] - 4.5 * sl[2]) * dt
        sl[3] += (-70.0 * sl[1] - 4.5 * sl[3]) * dt
        sl[0] = max(-0.6, min(0.6, sl[0] + sl[2] * dt))
        sl[1] = max(-0.6, min(0.6, sl[1] + sl[3] * dt))
        if self.phase == "shake":
            self._tri_alpha = max(0.0, self._tri_alpha - dt * 4.0)
            self._tri_rot += dt * (200.0 + 700.0 * self._energy)
            self._tri_dy += (0.3 - self._tri_dy) * min(1.0, dt * 6.0)
            self._tri_scale += (0.8 - self._tri_scale) * min(1.0, dt * 6.0)
            if self._energy <= 0.04 and now - self._last_rev > 0.4:
                self._start_reveal(now)
        elif self.phase == "reveal":
            t = now - self._t_reveal
            if t >= BALL_REVEAL_TIME:
                self.phase = "idle"
                self._tri_alpha, self._tri_dy, self._tri_scale, self._tri_rot = 1.0, 0.0, 1.0, 0.0
            else:
                u = t / BALL_REVEAL_TIME
                ease = 1.0 - (1.0 - u) ** 3
                self._tri_alpha = max(0.0, min(1.0, (t - 0.15) / 0.9))
                self._tri_dy = (1.0 - ease) * 0.75 + 0.06 * math.sin(t * 3.5) * (1.0 - u)
                self._tri_scale = 0.55 + 0.45 * ease
                self._tri_rot = 14.0 * math.exp(-2.2 * t) * math.sin(6.0 * t + 1.0)
        if self._energy > 0.05 and random.random() < dt * 70.0 * self._energy:     # пузырьки
            self._bubbles.append([random.uniform(-0.8, 0.8), random.uniform(0.3, 0.95),
                                  random.uniform(0.025, 0.07), random.uniform(0.25, 0.75)])
        for b in self._bubbles:
            b[1] -= b[3] * dt
            b[0] += 0.12 * math.sin(self._swirl * 2.0 + b[1] * 6.0) * dt
        self._bubbles = [b for b in self._bubbles if b[1] > -1.0]
        busy = self.phase != "idle" or self._energy > 0.02 or bool(self._bubbles) or abs(sl[0]) + abs(sl[1]) > 0.02
        self._timer.setInterval(15 if busy else 33)
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        if self.active:
            self._ensure_timer()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    # ------------------------------------------------------------------ рисование
    def _text_layout(self, text, s):
        key = (text, int(round(s)))
        if self._layout_key != key:
            self._layout = _ball_text_layout(text, s)
            self._layout_key = key
        return self._layout

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        # почти невидимая заливка: иначе Windows пропускает клик сквозь полностью прозрачные пиксели
        p.fillRect(self.rect(), QColor(0, 0, 0, 2))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.translate(self.width() / 2.0, self.height() / 2.0)
        R = self.d / 2.0
        rw = R * 0.58                                           # радиус окошка
        e = self._energy
        p.setPen(Qt.PenStyle.NoPen)
        # --- чёрный шар
        g = QRadialGradient(QPointF(-0.35 * R, -0.4 * R), 1.55 * R)
        g.setColorAt(0.0, QColor(88, 90, 102))
        g.setColorAt(0.28, QColor(34, 35, 42))
        g.setColorAt(0.7, QColor(12, 12, 16))
        g.setColorAt(1.0, QColor(2, 2, 4))
        p.setBrush(QBrush(g))
        p.drawEllipse(QPointF(0.0, 0.0), R, R)
        hl = QRadialGradient(QPointF(-0.38 * R, -0.52 * R), 0.36 * R)
        hl.setColorAt(0.0, QColor(255, 255, 255, 120))
        hl.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(hl))
        p.drawEllipse(QPointF(-0.38 * R, -0.52 * R), 0.36 * R, 0.36 * R)
        # --- оправа окошка
        rim = QLinearGradient(-rw, -rw, rw, rw)
        rim.setColorAt(0.0, QColor(125, 128, 140))
        rim.setColorAt(1.0, QColor(18, 18, 24))
        p.setBrush(QBrush(rim))
        p.drawEllipse(QPointF(0.0, 0.0), rw * 1.14, rw * 1.14)
        p.setBrush(QColor(0, 0, 0))
        p.drawEllipse(QPointF(0.0, 0.0), rw * 1.05, rw * 1.05)
        clip = QPainterPath()
        clip.addEllipse(QPointF(0.0, 0.0), rw, rw)
        p.save()
        p.setClipPath(clip)
        # --- жидкость: зелёная тягучая слизь, которая телепается
        t = self._clock
        sx, sy = self._sl[0] * rw, self._sl[1] * rw
        jig = min(1.6, 0.35 + 0.9 * e + 1.2 * math.hypot(self._sl[0], self._sl[1]))   # насколько сейчас трясётся
        lg = QRadialGradient(QPointF(0.2 * rw * math.cos(t * 0.5) + sx * 0.6, 0.2 * rw * math.sin(t * 0.4) + sy * 0.6),
                             rw * 1.25)
        lg.setColorAt(0.0, QColor(175, 238, 72))
        lg.setColorAt(0.45, QColor(98, 198, 42))
        lg.setColorAt(0.8, QColor(42, 132, 30))
        lg.setColorAt(1.0, QColor(12, 55, 16))
        p.fillRect(QRectF(-rw, -rw, 2.0 * rw, 2.0 * rw), QBrush(lg))
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(6):                                      # густые комки: то светлее, то темнее, вихляются
            bx = rw * 0.55 * math.sin(t * (0.35 + 0.11 * i) + i * 1.7) + sx * (0.5 + 0.1 * i)
            by = rw * 0.5 * math.cos(t * (0.29 + 0.09 * i) + i * 2.3) + sy * (0.5 + 0.1 * i)
            br = rw * (0.30 + 0.05 * (i % 3))
            wob = 1.0 + 0.18 * jig * math.sin(t * (2.2 + 0.7 * i) * (1.0 + 1.5 * e) + i)
            bg = QRadialGradient(QPointF(bx, by), br * 1.1)
            if i % 2 == 0:
                bg.setColorAt(0.0, QColor(205, 255, 115, 160))
                bg.setColorAt(1.0, QColor(205, 255, 115, 0))
            else:
                bg.setColorAt(0.0, QColor(18, 92, 26, 150))
                bg.setColorAt(1.0, QColor(18, 92, 26, 0))
            p.setBrush(QBrush(bg))
            p.drawEllipse(QPointF(bx, by), br * wob, br / wob)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(215, 255, 150, 130))                  # пузырьки
        for b in self._bubbles:
            p.drawEllipse(QPointF(b[0] * rw, b[1] * rw), b[2] * rw, b[2] * rw)
        # --- треугольник с ответом (остриём вниз)
        if self._tri_alpha > 0.01:
            s = rw * 1.62
            th = s * 0.8660254
            p.save()
            p.translate(self._sl[0] * rw * 0.5, self._tri_dy * rw + self._sl[1] * rw * 0.5
                        + 0.03 * rw * math.sin(self._clock * 1.3))
            p.rotate(self._tri_rot)
            p.scale(self._tri_scale, self._tri_scale)
            p.setOpacity(max(0.0, min(1.0, self._tri_alpha)))
            tg = QLinearGradient(0.0, -th / 3.0, 0.0, 2.0 * th / 3.0)
            tg.setColorAt(0.0, QColor(22, 112, 52, 235))
            tg.setColorAt(1.0, QColor(6, 58, 30, 235))
            p.setBrush(QBrush(tg))
            p.setPen(QPen(QColor(170, 255, 120, 200), max(1.0, rw * 0.03), Qt.PenStyle.SolidLine,
                          Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawPolygon(QPolygonF([QPointF(-s / 2.0, -th / 3.0), QPointF(s / 2.0, -th / 3.0),
                                     QPointF(0.0, 2.0 * th / 3.0)]))
            font, lines, lh, top = self._text_layout(T(self._answer_key), s)
            p.setFont(font)
            for k, line in enumerate(lines):
                rect = QRectF(-s / 2.0, -th / 3.0 + top + k * lh, s, lh)
                p.setPen(QColor(0, 30, 0, 190))
                p.drawText(rect.translated(0.7, 0.7), Qt.AlignmentFlag.AlignCenter, line)
                p.setPen(QColor(236, 255, 214))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, line)
            p.restore()
        vg = QRadialGradient(QPointF(0.0, 0.0), rw)
        vg.setColorAt(0.55, QColor(0, 25, 0, 0))
        vg.setColorAt(1.0, QColor(0, 25, 0, 150))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(vg))
        p.drawEllipse(QPointF(0.0, 0.0), rw, rw)
        # --- блик на стекле
        gl = QLinearGradient(0.0, -rw, 0.0, -0.15 * rw)
        gl.setColorAt(0.0, QColor(255, 255, 255, 85))
        gl.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(gl))
        p.drawEllipse(QRectF(-0.7 * rw, -0.85 * rw, 1.4 * rw, 0.7 * rw))
        p.restore()
        p.setPen(QPen(QColor(0, 0, 0, 160), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(0.0, 0.0), rw, rw)
        p.end()

    # ------------------------------------------------------------------ мышь
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            gp = event.globalPosition()
            self._press = (gp.toPoint(), self.pos())
            self._moved = False
            self._last_pos = gp
            self._dirs, self._runs, self._back = [0, 0], [0.0, 0.0], [0.0, 0.0]
            self._rev = []

    def mouseMoveEvent(self, event):
        if self._press is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        gp = event.globalPosition()
        delta = gp.toPoint() - self._press[0]
        if not self._moved and abs(delta.x()) + abs(delta.y()) < 10:
            return                                   # рука чуть дрогнула — это всё ещё щелчок
        self._moved = True
        old_pos = self.pos()
        self.move(self._press[1] + delta)
        new_pos = self.pos()
        rw = max(1.0, self.d * 0.29)
        self._sl[2] -= (new_pos.x() - old_pos.x()) / rw * 6.0     # шар поехал вправо — слизь отстала влево
        self._sl[3] -= (new_pos.y() - old_pos.y()) / rw * 6.0
        self._ensure_timer()
        now = time.perf_counter()
        if self._last_pos is not None:
            self._shake_axis(0, gp.x() - self._last_pos.x(), now)
            self._shake_axis(1, gp.y() - self._last_pos.y(), now)
        self._last_pos = gp
        self._rev = [t for t in self._rev if now - t < BALL_SHAKE_WINDOW]
        if self.phase != "shake" and len(self._rev) >= BALL_SHAKE_REVERSALS:
            self._begin_shake(now)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = None                                       # просто щелчок ничего не делает
        elif event.button() == Qt.MouseButton.RightButton:
            self._open_menu(event.globalPosition().toPoint())
