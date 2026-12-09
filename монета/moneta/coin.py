"""Монета «орёл или решка», вынесенная из main.py.

Использование: coin = ParkourCoin(host); coin.spawn()
host — это питомец или заменитель из run_coin.py.
Свой звук вращения: положите файл в папку «Монета» рядом с этим файлом.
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
                         QPen, QPixmap, QRadialGradient, QTransform)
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

# настройки монеты
SOUND_EXTS = (".wav", ".mp3", ".ogg", ".flac", ".m4a")
COIN_SPIN_TIME = 2.8        # сколько секунд крутится после щелчка
COIN_SETTLE_TIME = 0.45     # сколько покачивается перед тем, как замереть
COIN_HALF_TURNS = 20        # сколько полуоборотов делает (больше — крутится быстрее)
COIN_EASE = 2.4             # насколько резко замедляется
COIN_SOUND_DIR = "Монета"   # сюда можно положить свой звук вращения
COIN_GLINT_PERIOD = 3.0     # раз во сколько секунд по монете пробегает блик
COIN_GLINT_TIME = 0.9       # сколько секунд длится пробег блика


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


def _coin_text_arc(path, text, font, radius):
    """Надпись дугой по верху монеты (добавляет буквы в path)."""
    fm = QFontMetricsF(font)
    widths = [fm.horizontalAdvance(ch) + 12.0 for ch in text]
    a = -sum(widths) / radius / 2.0
    for ch, w in zip(text, widths):
        mid = a + w / radius / 2.0
        glyph = QPainterPath()
        glyph.addText(-fm.horizontalAdvance(ch) / 2.0, 0.0, font, ch)
        tr = QTransform()
        tr.translate(radius * math.sin(mid), -radius * math.cos(mid))
        tr.rotate(math.degrees(mid))
        path.addPath(tr.map(glyph))
        a += w / radius


def _coin_emboss(q, path):
    """Выпуклый чеканный рельеф: тень снизу-справа, блик сверху-слева, сам металл."""
    q.fillPath(path.translated(6.0, 8.0), QColor(92, 58, 6, 190))
    q.fillPath(path.translated(-4.0, -5.0), QColor(255, 248, 200, 230))
    g = QLinearGradient(-250.0, -300.0, 250.0, 300.0)
    g.setColorAt(0.0, QColor(255, 226, 124))
    g.setColorAt(0.5, QColor(226, 176, 52))
    g.setColorAt(1.0, QColor(178, 126, 24))
    q.fillPath(path, QBrush(g))


def _coin_eagle(q):
    q.save()
    q.translate(0.0, 38.0)
    q.scale(0.84, 0.84)
    for s in (-1.0, 1.0):                                   # крылья с перьями
        wing = QPainterPath()
        wing.moveTo(s * 35, -55)
        wing.cubicTo(s * 90, -170, s * 200, -230, s * 320, -225)
        for cx, cy, x, y in ((305, -180, 262, -165), (325, -125, 300, -120), (270, -95, 245, -100),
                             (300, -45, 275, -42), (240, -30, 213, -38), (255, 25, 230, 22),
                             (185, 20, 165, 5), (180, 70, 155, 68), (110, 55, 98, 38), (90, 90, 40, 95)):
            wing.quadTo(s * cx, cy, s * x, y)
        wing.closeSubpath()
        _coin_emboss(q, wing)
        q.setPen(QPen(QColor(120, 80, 10, 170), 6.0))
        q.setBrush(Qt.BrushStyle.NoBrush)
        for x0, y0, x1, y1 in ((60, -45, 262, -165), (62, -20, 245, -100), (62, 5, 213, -38),
                               (58, 30, 165, 5), (52, 52, 98, 38)):
            line = QPainterPath()
            line.moveTo(s * x0, y0)
            line.quadTo(s * (x0 + x1) / 2.0, y0 + (y1 - y0) * 0.25, s * x1, y1)
            q.drawPath(line)
    tail = QPainterPath()
    tail.moveTo(-38, 90)
    for x, y in ((-95, 215), (-52, 200), (-30, 240), (0, 208), (30, 240), (52, 200), (95, 215), (38, 90)):
        tail.lineTo(x, y)
    tail.closeSubpath()
    _coin_emboss(q, tail)
    body = QPainterPath()
    body.moveTo(0, -95)
    body.cubicTo(80, -80, 78, 60, 0, 145)
    body.cubicTo(-78, 60, -80, -80, 0, -95)
    _coin_emboss(q, body)
    beak = QPainterPath()                                   # клюв смотрит влево
    beak.moveTo(-28, -168)
    beak.quadTo(-112, -168, -108, -92)
    beak.quadTo(-88, -125, -30, -112)
    beak.closeSubpath()
    _coin_emboss(q, beak)
    head = QPainterPath()
    head.addEllipse(QPointF(0, -132), 52, 50)
    _coin_emboss(q, head)
    q.setPen(Qt.PenStyle.NoPen)
    q.setBrush(QColor(82, 50, 4))
    q.drawEllipse(QPointF(-18, -142), 9, 9)
    q.setPen(QPen(QColor(120, 80, 10, 170), 6.0))
    q.setBrush(Qt.BrushStyle.NoBrush)
    for y in (-30, 10, 50, 90):                             # оперение на груди
        v = QPainterPath()
        v.moveTo(-28, y)
        v.quadTo(0, y + 24, 28, y)
        q.drawPath(v)
    q.restore()


def _coin_one(q):
    one = QPainterPath()
    one.moveTo(-95, -105)
    for x, y in ((5, -200), (70, -200), (70, 120), (122, 120), (122, 180), (-102, 180), (-102, 120),
                 (-20, 120), (-20, -105), (-62, -62)):
        one.lineTo(x, y)
    one.closeSubpath()
    _coin_emboss(q, one)
    for s in (-1.0, 1.0):                                   # лавровый венок
        for i in range(7):
            a = math.radians(14.0 + i * 19.0)               # угол от низа монеты вверх
            for side, r in ((-1.0, 252.0), (1.0, 292.0)):
                leaf = QPainterPath()
                leaf.moveTo(-36, 0)
                leaf.quadTo(0, -24, 36, 0)
                leaf.quadTo(0, 24, -36, 0)
                tr = QTransform()
                tr.translate(s * r * math.sin(a), r * math.cos(a))
                tr.rotate(-s * math.degrees(a) + (180.0 if s < 0 else 0.0) + s * side * 24.0)
                _coin_emboss(q, tr.map(leaf))


COIN_TEXTURES = {True: "coin_front.png", False: "coin_back.png"}   # аверс (король) и реверс (1 крона)


def _coin_texture(size_px, heads):
    """Фото стороны монеты нужного размера или None, если файла рядом нет."""
    path = os.path.join(BASE_DIR, COIN_TEXTURES[heads])
    if not os.path.exists(path):
        return None
    src = QPixmap(path)
    if src.isNull():
        return None
    return src.scaled(size_px, size_px, Qt.AspectRatioMode.IgnoreAspectRatio,
                      Qt.TransformationMode.SmoothTransformation)


def render_coin_face(size_px, heads, title):
    """Картинка одной стороны монеты size_px x size_px."""
    tex = _coin_texture(size_px, heads)
    if tex is not None:
        return tex
    pm = QPixmap(size_px, size_px)
    pm.fill(Qt.GlobalColor.transparent)
    q = QPainter(pm)
    q.setRenderHint(QPainter.RenderHint.Antialiasing)
    q.translate(size_px / 2.0, size_px / 2.0)
    q.scale(size_px / 1004.0, size_px / 1004.0)             # дальше рисуем в монете радиусом 500
    q.setPen(Qt.PenStyle.NoPen)
    o = QPointF(0.0, 0.0)

    def disk(radius, x0, y0, x1, y1, stops):
        g = QLinearGradient(x0, y0, x1, y1)
        for pos, rgb in stops:
            g.setColorAt(pos, QColor(*rgb))
        q.setPen(Qt.PenStyle.NoPen)
        q.setBrush(QBrush(g))
        q.drawEllipse(o, radius, radius)

    disk(500, -354, -354, 354, 354, ((0.0, (255, 236, 150)), (0.5, (205, 152, 36)), (1.0, (122, 82, 10))))
    disk(462, -327, -327, 327, 327, ((0.0, (148, 102, 16)), (1.0, (255, 224, 120))))      # скат бортика
    disk(440, -311, -311, 311, 311, ((0.0, (250, 214, 100)), (0.45, (222, 170, 48)), (1.0, (186, 134, 28))))
    glow = QRadialGradient(-130.0, -170.0, 430.0)           # блик на поле монеты
    glow.setColorAt(0.0, QColor(255, 250, 205, 120))
    glow.setColorAt(1.0, QColor(255, 250, 205, 0))
    q.setBrush(QBrush(glow))
    q.drawEllipse(o, 440, 440)
    for i in range(64):                                     # бусины по кругу
        a = math.tau * i / 64.0
        c = QPointF(408.0 * math.cos(a), 408.0 * math.sin(a))
        q.setBrush(QColor(110, 72, 8, 190))
        q.drawEllipse(c + QPointF(3.0, 4.0), 12, 12)
        q.setBrush(QColor(255, 232, 140))
        q.drawEllipse(c, 11, 11)
    font = QFont("Times New Roman")
    font.setPixelSize(82)
    font.setBold(True)
    letters = QPainterPath()
    letters.setFillRule(Qt.FillRule.WindingFill)
    _coin_text_arc(letters, title, font, 305.0)
    _coin_emboss(q, letters)
    stars = QPainterPath()
    stars.setFillRule(Qt.FillRule.WindingFill)
    for deg in (-24.0, 0.0, 24.0):                          # три звёздочки внизу
        a = math.radians(deg)
        cx, cy = 340.0 * math.sin(a), 340.0 * math.cos(a)
        for i in range(10):
            r = 30.0 if i % 2 == 0 else 13.0
            b = math.pi * i / 5.0 - math.pi / 2.0
            pt = QPointF(cx + r * math.cos(b), cy + r * math.sin(b))
            stars.moveTo(pt) if i == 0 else stars.lineTo(pt)
        stars.closeSubpath()
    if heads:
        _coin_emboss(q, stars)                              # у «решки» внизу венок, звёзды не нужны
        _coin_eagle(q)
    else:
        _coin_one(q)
    q.end()
    return pm


def make_coin_sound(path):
    """Звук щелчка по монете: щелчок и звон, свист оборотов («фу-фу-фу», всё реже) и дребезг в конце.
    Моменты оборотов считаются по той же формуле, что и анимация, поэтому звук и вращение совпадают."""
    rate = 44100
    total = COIN_SPIN_TIME + COIN_SETTLE_TIME + 0.25
    buf = [0.0] * int(rate * total)
    rnd = random.Random(7)

    def ping(t0, amp, decay, freqs=(2350.0, 3720.0, 5410.0, 7080.0)):
        i0 = int(t0 * rate)
        for n, f in enumerate(freqs):
            a = amp / (1.0 + n * 0.8)
            step = math.tau * f / rate
            for i in range(min(int(decay * 5.0 * rate), len(buf) - i0)):
                buf[i0 + i] += a * math.exp(-i / (decay * rate)) * math.sin(step * i)

    def whoosh(t0, length, amp):
        i0 = int(t0 * rate)
        n = min(int(length * rate), len(buf) - i0)
        low = low2 = 0.0
        for i in range(n):
            x = rnd.uniform(-1.0, 1.0)
            low += 0.22 * (x - low)
            low2 += 0.04 * (x - low2)
            buf[i0 + i] += amp * 2.2 * (low - low2) * math.sin(math.pi * i / n) ** 2

    for i in range(int(0.012 * rate)):                      # сам щелчок пальцем
        buf[i] += rnd.uniform(-0.8, 0.8) * math.exp(-i / (0.0025 * rate))
    ping(0.004, 0.42, 0.22)
    half_turns = COIN_HALF_TURNS
    prev = 0.0
    for k in range(1, half_turns):
        t = COIN_SPIN_TIME * (1.0 - (1.0 - k / float(half_turns)) ** (1.0 / COIN_EASE))
        gap = max(0.04, min(0.2, t - prev))
        prev = t
        strength = 1.0 - 0.55 * k / half_turns
        whoosh(max(0.0, t - gap / 2.0), gap, 0.55 * strength)
        ping(t, 0.07 * strength, 0.035)
    t, gap, amp = COIN_SPIN_TIME - 0.08, 0.13, 0.30         # монета укладывается: дзынь-дзынь-дзынь
    for _ in range(6):
        ping(t, amp, 0.03)
        t += gap
        gap *= 0.72
        amp *= 0.8
    ping(t, 0.2, 0.12)
    peak = max(abs(v) for v in buf) or 1.0
    data = array("h", (int(v / peak * 28000) for v in buf))
    if sys.byteorder != "little":
        data.byteswap()
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data.tobytes())


class ParkourCoin(QWidget):
    """Монета из раздела «Фигуры».
      * ЛКМ щелчок — подбросить: кувыркается вокруг горизонтальной оси и останавливается орлом или решкой;
      * ЛКМ зажать и вести — переместить (где отпустил, там и лежит);
      * ПКМ по монете — меню «Закрыть» (щелчок в любом другом месте убирает меню).
    Свой звук: положи файлы в папку «Монета» рядом с main.py (играет случайный); папки нет — звук
    делается программой."""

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
        self._glint_timer = QTimer(self)
        self._glint_timer.setInterval(30)
        self._glint_timer.timeout.connect(self.update)

    # ------------------------------------------------------------ показать / убрать
    def spawn(self):
        """Монета появляется посередине экрана питомца."""
        pet = self.pet
        k = max(0.15, min(1.5, float(pet.cfg.get("coin_diameter", 0.7))))
        self.d = max(40.0, float(pet.cfg["body_height"]) * k)
        side = int(math.ceil(self.d * 1.16))
        self.resize(side, int(math.ceil(self.d * 1.56)))       # сверху запас под подскок
        self.angle = 0.0
        self.lift = 0.0
        self.spinning = False
        self._faces = None
        self.move(int((pet.screen_left + pet.screen_right) / 2.0 - side / 2.0),
                  int((pet.screen_top + pet.screen_bottom) / 2.0 - self.height() / 2.0))
        self.active = True
        self._prepare_sound()
        self.show()
        self.raise_()
        self._glint_timer.start()

    def remove(self):
        self.active = False
        self._glint_timer.stop()
        self.pause()
        self.hide()

    def pause(self):
        """Остановить вращение, звук и меню (монету убрали или запустилась игра)."""
        if self.spinning:
            self._finish()
        if self._snd is not None:
            try:
                self._snd.stop()
            except Exception:  # noqa: BLE001
                pass
        self._press = None
        self._close_menu()

    # ------------------------------------------------------------------ звук
    def _prepare_sound(self):
        """Заранее готовит звук, чтобы первый щелчок прозвучал без задержки."""
        if not HAVE_AUDIO:
            return
        try:
            files = find_all_sounds(os.path.join(BASE_DIR, COIN_SOUND_DIR))
            if not files:
                path = os.path.join(tempfile.gettempdir(), "pet_coin_spin_v1.wav")
                if not os.path.isfile(path):
                    make_coin_sound(path)
                files = [path]
            vol = max(0.0, min(1.0, float(self.pet.cfg.get("sound_volume", 0.8))))
            for path in files:
                if path not in self._snd_objs:
                    self._snd_objs[path] = self.pet._ActionSound(self.pet, path, False, vol)
        except Exception as exc:  # noqa: BLE001
            _pose_log("звук монеты: " + repr(exc))

    def _play_sound(self):
        pet = self.pet
        if pet._game_block or not pet.cfg.get("sound_enabled", True) or not self._snd_objs:
            return
        try:
            self._snd = random.choice(list(self._snd_objs.values()))
            set_volume(self._snd, max(0.0, min(1.0, float(pet.cfg.get("sound_volume", 0.8)))))
            self._snd.play()
        except Exception:  # noqa: BLE001
            pass

    # ------------------------------------------------------------------ вращение
    def flip(self):
        """Щелчок по монете. Можно щёлкать сколько угодно раз, не дожидаясь остановки:
        каждый щелчок заново раскручивает монету с того положения, где она сейчас, и заново играет звук."""
        heads = random.random() < 0.5                     # результат решается честно, 50 на 50
        cur = self.angle % math.tau                       # текущий угол (вид монеты от этого не меняется)
        n = int(round(cur / math.pi)) + COIN_HALF_TURNS   # на каком полуобороте остановимся
        if (n % 2 == 0) != heads:                         # чётное — орёл, нечётное — решка
            n += 1
        self._spin_from = cur
        self._spin_by = n * math.pi - cur
        self._lift0 = self.lift                           # откуда продолжаем подскок (без рывка)
        self._spin_t0 = time.perf_counter()
        self.spinning = True
        self._play_sound()                                # звук перезапускается с начала
        self._timer.start()

    def _finish(self):
        self._timer.stop()
        self.spinning = False
        self.angle = (self._spin_from + self._spin_by) % math.tau
        self.lift = 0.0
        self.update()

    def _tick(self):
        t = time.perf_counter() - self._spin_t0
        if t >= COIN_SPIN_TIME + COIN_SETTLE_TIME:
            self._finish()
            return
        if t < COIN_SPIN_TIME:
            k = 1.0 - (1.0 - t / COIN_SPIN_TIME) ** COIN_EASE      # быстро в начале, всё медленнее
            self.angle = self._spin_from + self._spin_by * k
        else:                                                      # чуть покачивается и замирает
            u = t - COIN_SPIN_TIME
            self.angle = self._spin_from + self._spin_by + 0.5 * math.exp(-7.0 * u) * math.sin(20.0 * u)
        self.lift = (math.sin(math.pi * min(1.0, t / 0.6)) * self.d * 0.32
                     + self._lift0 * max(0.0, 1.0 - t / 0.12))
        self.update()

    # ------------------------------------------------------------------ рисование
    def _face_pix(self):
        rdpr = max(1.0, min(2.5, float(self.pet.dpr)))
        key = (int(round(self.d * rdpr * 2.0)), UI_LANG)
        if self._faces is None or self._faces_key != key:
            self._faces = (render_coin_face(key[0], True, T("ОРЁЛ")),
                           render_coin_face(key[0], False, T("РЕШКА")))
            self._faces_key = key
        return self._faces

    def _center(self):
        return QPointF(self.width() / 2.0, self.height() - self.d * 0.58 - self.lift)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        # почти невидимая заливка (альфа 2 из 255): иначе Windows пропускает клик сквозь полностью
        # прозрачные пиксели, и когда монета ребром, быстрый щелчок «проваливается» под неё
        p.fillRect(self.rect(), QColor(0, 0, 0, 2))
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        faces = self._face_pix()
        p.translate(self._center())
        r = self.d / 2.0
        c = math.cos(self.angle)
        s = math.sin(self.angle)
        sign = 1.0 if c >= 0.0 else -1.0
        ry = max(0.4, r * abs(c))                       # поворот вокруг горизонтальной оси сплющивает монету
        th = self.d * 0.09                              # толщина
        off = th / 2.0 * s * sign
        # ребро: задний круг, передний круг и полоса между ними
        edge = QPainterPath()
        edge.setFillRule(Qt.FillRule.WindingFill)
        edge.addEllipse(QPointF(0.0, -off), r, ry)
        edge.addEllipse(QPointF(0.0, off), r, ry)
        edge.addRect(QRectF(-r, -abs(off), 2.0 * r, 2.0 * abs(off)))
        g = QLinearGradient(-r, 0.0, r, 0.0)
        g.setColorAt(0.0, QColor(222, 170, 40))
        g.setColorAt(0.35, QColor(255, 236, 140))
        g.setColorAt(1.0, QColor(132, 86, 8))
        p.fillPath(edge, QBrush(g))
        p.save()
        p.setClipPath(edge)
        p.setPen(QPen(QColor(110, 70, 4, 180), max(0.8, self.d * 0.009)))
        for i in range(1, 40):                          # насечка на ребре
            x = -r * math.cos(math.pi * i / 40.0)
            p.drawLine(QPointF(x, -r - th), QPointF(x, r + th))
        p.restore()
        pix = faces[0] if sign > 0.0 else faces[1]
        target = QRectF(-r, off - ry, 2.0 * r, 2.0 * ry)
        p.drawPixmap(target, pix, QRectF(pix.rect()))
        shade = int(110 * abs(s))                       # боком к свету — темнее, с пробегающим бликом
        if shade > 4:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(20, 24, 36, shade) if s > 0 else QColor(255, 255, 255, shade // 2))
            p.drawEllipse(QPointF(0.0, off), r, ry)
        phase = time.perf_counter() % COIN_GLINT_PERIOD
        if phase < COIN_GLINT_TIME:                     # блик: светлая полоса наискосок
            x = r * (-2.0 + 4.0 * phase / COIN_GLINT_TIME)
            band = QLinearGradient(x - r * 0.35, -r * 0.2, x + r * 0.35, r * 0.2)
            band.setColorAt(0.0, QColor(255, 250, 210, 0))
            band.setColorAt(0.5, QColor(255, 250, 210, 150))
            band.setColorAt(1.0, QColor(255, 250, 210, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(band))
            p.drawEllipse(QPointF(0.0, off), r, ry)
        p.end()

    # ------------------------------------------------------------------ мышь и меню
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = (event.globalPosition().toPoint(), self.pos())
            self._moved = False

    def mouseDoubleClickEvent(self, event):
        self.mousePressEvent(event)                  # быстрые щелчки приходят как двойной клик

    def mouseMoveEvent(self, event):
        if self._press is None or not (event.buttons() & Qt.MouseButton.LeftButton):
            return
        delta = event.globalPosition().toPoint() - self._press[0]
        if not self._moved and abs(delta.x()) + abs(delta.y()) < 16:
            return                                   # рука чуть дрогнула — это всё ещё щелчок
        self._moved = True
        self.move(self._press[1] + delta)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self._press is not None and not self._moved:
                self.flip()
            self._press = None
        elif event.button() == Qt.MouseButton.RightButton:
            self._open_menu(event.globalPosition().toPoint())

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
