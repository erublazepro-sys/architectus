"""Куб (игральная кость-комета), вынесенный из main.py.

Использование: cube = ParkourCube(host); cube.spawn(); затем каждый кадр cube.step(dt).
host — это питомец (DesktopPet) или заменитель из run_cube.py.
Звуки: папка «Куб» рядом с этим файлом (подпапки «Полет», «Падение», «Искры»).
"""
import collections
import math
import os
import random
import time

from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, QUrl
from PyQt6.QtGui import QBrush, QColor, QCursor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient
from PyQt6.QtWidgets import QWidget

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

# настройки куба
# громкость звуков: 1.0 — как в файле, 0.5 — вдвое меньше, 0 — выключить
CUBE_VOLUME = {"fly": 1.0, "fall": 0.30, "sparks": 0.22}
SOUND_EXTS = (".wav", ".mp3", ".ogg", ".flac", ".m4a")
PARKOUR_CUBE_FALLS = True   # True: отпущенный куб падает на поверхность под ним (пол / верх окна);
CUBE_THROW_MAX = 3600.0     # самая большая скорость, с которой можно бросить куб мышкой, px/с
CUBE_HEAT_START = 450.0     # с какой скорости полёта куб начинает раскаляться, px/с
CUBE_HEAT_FULL = 2000.0     # при какой скорости он раскалён полностью (комета), px/с
CUBE_DICE_STEP = 0.08       # игральные точки: как часто меняется число в полёте, секунды (больше — медленнее)
CUBE_DICE_MIN_AIR = 0.10    # сколько надо пролететь, чтобы число начало меняться (аккуратно поставил — не меняется)
CUBE_SOUND_DIR = "Куб"
CUBE_SOUND_SUBS = {"fly": ("Полет", "Полёт"), "fall": ("Падение",), "sparks": ("Искры",)}
GRAVITY = 2100.0          # px/с²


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


def render_rounded_cube(target_w, yaw_deg=0.0, pitch_deg=0.0, radius=0.12):
    """Рисует серый куб со скруглёнными рёбрами и углами (честная 3D-сцена: лучи по SDF,
    мягкий свет сверху-слева, блик, затемнение к низу). Чистый Python, без numpy.
    target_w — желаемая ширина картинки в пикселях. Возвращает (w, h, BGRA-байты, premultiplied)."""
    a = math.radians(yaw_deg)
    p = math.radians(pitch_deg)
    ca, sa, cp, sp = math.cos(a), math.sin(a), math.cos(p), math.sin(p)
    # камера = Rx(pitch) * Ry(yaw) * куб. По умолчанию вид как в 2D-играх с видом сбоку: передняя грань
    # смотрит прямо на зрителя (yaw = 0), верхней грани не видно (pitch = 0) — чистый вид сбоку, плоский
    # квадрат со скруглёнными гранями; скругления дают объём за счёт света и тени
    M = ((ca, 0.0, sa),
         (sp * sa, cp, -sp * ca),
         (-cp * sa, sp, cp * ca))
    half = 1.0
    r = radius
    b = half - r
    # размер силуэта на экране
    ext_x = ext_y = 0.0
    for sx in (-b, b):
        for sy in (-b, b):
            for sz in (-b, b):
                ext_x = max(ext_x, abs(M[0][0] * sx + M[0][1] * sy + M[0][2] * sz))
                ext_y = max(ext_y, abs(M[1][0] * sx + M[1][1] * sy + M[1][2] * sz))
    ext_x += r
    ext_y += r
    ppu = (target_w - 2.0) / (2.0 * ext_x)
    w = int(math.ceil(2.0 * ext_x * ppu)) + 2
    h = int(math.ceil(2.0 * ext_y * ppu)) + 2
    pix = 1.0 / ppu
    dl = (-M[2][0], -M[2][1], -M[2][2])      # направление луча в системе куба

    def norm(v):
        ln = math.sqrt(v[0] ** 2 + v[1] ** 2 + v[2] ** 2)
        return (v[0] / ln, v[1] / ln, v[2] / ln)

    L1 = norm((-0.55, 0.85, 0.65))           # основной свет (сверху-слева, на зрителя)
    L2 = norm((0.8, -0.25, 0.45))            # слабая подсветка справа
    H1 = norm((L1[0], L1[1], L1[2] + 1.0))
    base = (0.60, 0.615, 0.65)               # серый материал
    rb = math.sqrt(3.0) * half + 0.01
    sqrt = math.sqrt
    out = bytearray(w * h * 4)
    for j in range(h):
        v = (h / 2.0 - (j + 0.5)) * pix
        for i in range(w):
            u = ((i + 0.5) - w / 2.0) * pix
            ox = M[0][0] * u + M[1][0] * v + M[2][0] * 8.0
            oy = M[0][1] * u + M[1][1] * v + M[2][1] * 8.0
            oz = M[0][2] * u + M[1][2] * v + M[2][2] * 8.0
            bq = ox * dl[0] + oy * dl[1] + oz * dl[2]
            disc = bq * bq - (ox * ox + oy * oy + oz * oz - rb * rb)
            if disc < 0.0:
                continue
            t = -bq - sqrt(disc)
            mind = 1e9
            hit = False
            for _ in range(48):
                px_ = ox + dl[0] * t
                py_ = oy + dl[1] * t
                pz_ = oz + dl[2] * t
                qx = abs(px_) - b
                qy = abs(py_) - b
                qz = abs(pz_) - b
                mx = qx if qx > 0.0 else 0.0
                my = qy if qy > 0.0 else 0.0
                mz = qz if qz > 0.0 else 0.0
                d = sqrt(mx * mx + my * my + mz * mz) - r
                if d < mind:
                    mind = d
                if d < 0.0004:
                    hit = True
                    break
                t += d
                if t > 20.0:
                    break
            if hit:
                alpha = 1.0
            elif mind < pix:
                alpha = 1.0 - mind / pix          # мягкий край (сглаживание)
            else:
                continue
            cxp = px_ if -b < px_ < b else (b if px_ >= b else -b)
            cyp = py_ if -b < py_ < b else (b if py_ >= b else -b)
            czp = pz_ if -b < pz_ < b else (b if pz_ >= b else -b)
            nx, ny, nz = px_ - cxp, py_ - cyp, pz_ - czp
            nl = sqrt(nx * nx + ny * ny + nz * nz)
            if nl < 1e-9:
                nx, ny, nz = 0.0, 0.0, 1.0
            else:
                nx, ny, nz = nx / nl, ny / nl, nz / nl
            cx_ = M[0][0] * nx + M[0][1] * ny + M[0][2] * nz
            cy_ = M[1][0] * nx + M[1][1] * ny + M[1][2] * nz
            cz_ = M[2][0] * nx + M[2][1] * ny + M[2][2] * nz
            d1 = max(0.0, cx_ * L1[0] + cy_ * L1[1] + cz_ * L1[2])
            d2 = max(0.0, cx_ * L2[0] + cy_ * L2[1] + cz_ * L2[2])
            hs = cx_ * H1[0] + cy_ * H1[1] + cz_ * H1[2]
            spec = (hs ** 40) * 0.30 if hs > 0.0 else 0.0
            amb = 0.30 + 0.16 * cy_
            ao = 0.80 + 0.20 * min(1.0, max(0.0, (py_ + half) / (2.0 * half)))
            rim = ((1.0 - max(0.0, cz_)) ** 3) * 0.10
            lum = (amb + 0.78 * d1 + 0.20 * d2) * ao + rim
            idx = (j * w + i) * 4
            out[idx] = int(min(1.0, max(0.0, base[2] * lum + spec)) ** 0.8 * alpha * 255.0 + 0.5)
            out[idx + 1] = int(min(1.0, max(0.0, base[1] * lum + spec)) ** 0.8 * alpha * 255.0 + 0.5)
            out[idx + 2] = int(min(1.0, max(0.0, base[0] * lum + spec)) ** 0.8 * alpha * 255.0 + 0.5)
            out[idx + 3] = int(alpha * 255.0 + 0.5)
    return w, h, bytes(out)


class _FxPart:
    __slots__ = ("x", "y", "vx", "vy", "t", "life", "size", "kind", "fy")

    def __init__(self, x, y, vx, vy, life, size, kind, fy=None):
        self.x, self.y, self.vx, self.vy = x, y, vx, vy
        self.t = 0.0
        self.life = life
        self.size = size
        self.kind = kind      # 0 — уголёк хвоста, 1 — искра
        self.fy = fy          # линия поверхности, об которую искра отскакивает


def _ember_color(u, alpha):
    """Цвет уголька по возрасту u (0..1): белый-жёлтый -> оранжевый -> красный -> гаснет."""
    if u < 0.3:
        k = u / 0.3
        r, g, b = 255, 245 - 95 * k, 200 - 170 * k
    elif u < 0.7:
        k = (u - 0.3) / 0.4
        r, g, b = 255, 150 - 90 * k, 30 - 10 * k
    else:
        k = (u - 0.7) / 0.3
        r, g, b = 255 - 90 * k, 60 - 40 * k, 20 - 10 * k
    a = alpha * (1.0 - u) ** 1.2
    return QColor(int(r), int(g), int(b), int(max(0.0, min(255.0, a))))


class CubeFx(QWidget):
    """Прозрачный оверлей на весь экран питомца, без реакции на мышь: свечение раскалённого куба,
    огненный хвост кометы, угольки и искры от удара. Показывается, только пока есть что рисовать."""
    MAX_PARTS = 420

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.parts = []
        self.halo = None          # (x, y, радиус, жар 0..1, vx, vy, ширина куба) или None
        self._area = None
        self._prev = None

    def attach(self, pet):
        """Оверлей занимает весь экран, на котором живёт питомец."""
        self._area = QRect(int(pet.screen_left), int(pet.screen_top),
                           int(pet.screen_right - pet.screen_left),
                           int(pet.screen_bottom - pet.screen_top))

    def clear(self):
        self.parts = []
        self.halo = None
        self.hide()
        self._prev = None

    def ember(self, x, y, vx, vy, life, size):
        if len(self.parts) < self.MAX_PARTS:
            self.parts.append(_FxPart(x, y, vx, vy, life, size, 0))

    def spark(self, x, y, vx, vy, life, size, fy=None):
        if len(self.parts) < self.MAX_PARTS:
            self.parts.append(_FxPart(x, y, vx, vy, life, size, 1, fy))

    def step(self, dt, visible=True):
        keep = []
        for q in self.parts:
            q.t += dt
            if q.t >= q.life:
                continue
            if q.kind == 1:
                q.vy += 1800.0 * dt
                q.x += q.vx * dt
                q.y += q.vy * dt
                if q.fy is not None and q.vy > 0.0 and q.y >= q.fy:
                    q.y = q.fy
                    q.vy = -q.vy * 0.38
                    q.vx *= 0.72
            else:
                k = math.exp(-3.2 * dt)
                q.vx *= k
                q.vy = q.vy * k - 70.0 * dt          # горячий воздух поднимает угольки вверх
                q.x += q.vx * dt
                q.y += q.vy * dt
            keep.append(q)
        self.parts = keep
        area = self._area
        need = visible and area is not None and (bool(self.parts) or self.halo is not None)
        if not need:
            if self.isVisible():
                self.hide()
            self._prev = None
            return
        if not self.isVisible():
            self.setGeometry(area)
            self.show()
            self.raise_()
        cur = self._bounds()
        full = cur if self._prev is None else cur.united(self._prev)
        self._prev = cur
        self.update(full.translated(-area.x(), -area.y()))

    def _bounds(self):
        rect = None
        if self.parts:
            xs = [q.x for q in self.parts]
            ys = [q.y for q in self.parts]
            pad = 16
            rect = QRect(int(min(xs)) - pad, int(min(ys)) - pad,
                         int(max(xs) - min(xs)) + 2 * pad, int(max(ys) - min(ys)) + 2 * pad)
        if self.halo is not None:
            x, y, r, _heat, _vx, _vy, _box = self.halo
            reach = int(max(r, 440.0)) + 24
            hr = QRect(int(x) - reach, int(y) - reach, 2 * reach, 2 * reach)
            rect = hr if rect is None else rect.united(hr)
        return rect if rect is not None else QRect(0, 0, 1, 1)

    def paintEvent(self, event):
        area = self._area
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        if area is None:
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(-area.x(), -area.y())
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Plus)

        def ac(v):
            return int(max(0, min(255, v)))

        halo = self.halo
        if halo is not None:
            cx, cy, r, heat, vx, vy, box = halo
            sp = math.hypot(vx, vy)
            if sp > 250.0 and heat > 0.15:
                # хвост кометы: широкий у куба, тонкий и прозрачный на конце
                ux, uy = vx / sp, vy / sp
                tl = min(420.0, sp * 0.2) * (0.35 + 0.65 * heat)
                wd = box * 0.55 * (0.5 + 0.5 * heat)
                tipx, tipy = cx - ux * tl, cy - uy * tl
                nx, ny = -uy, ux
                tail = QPainterPath()
                tail.moveTo(cx + nx * wd, cy + ny * wd)
                tail.lineTo(tipx, tipy)
                tail.lineTo(cx - nx * wd, cy - ny * wd)
                tail.closeSubpath()
                gt = QLinearGradient(cx, cy, tipx, tipy)
                gt.setColorAt(0.0, QColor(255, 190, 90, ac(190 * heat)))
                gt.setColorAt(0.5, QColor(255, 100, 20, ac(110 * heat)))
                gt.setColorAt(1.0, QColor(255, 40, 0, 0))
                p.fillPath(tail, QBrush(gt))
            gr = QRadialGradient(cx, cy, r)
            gr.setColorAt(0.0, QColor(255, 210, 130, ac(150 * heat)))
            gr.setColorAt(0.45, QColor(255, 110, 30, ac(100 * heat)))
            gr.setColorAt(1.0, QColor(255, 60, 0, 0))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QBrush(gr))
            p.drawEllipse(QPointF(cx, cy), r, r)

        p.setPen(Qt.PenStyle.NoPen)
        for q in self.parts:
            u = q.t / q.life
            if q.kind == 1:                            # искра: яркая короткая чёрточка
                col = QColor(255, ac(235 - 115 * u), ac(150 - 125 * u), ac(255 * (1.0 - u)))
                pen = QPen(col)
                pen.setWidthF(max(0.8, q.size * (1.0 - 0.6 * u)))
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.drawLine(QPointF(q.x - q.vx * 0.022, q.y - q.vy * 0.022), QPointF(q.x, q.y))
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 170, 70, ac(70 * (1.0 - u))))
                p.drawEllipse(QPointF(q.x, q.y), q.size * 1.8, q.size * 1.8)
            else:                                      # уголёк хвоста
                p.setBrush(_ember_color(u, 235.0))
                rad = max(0.6, q.size * (1.0 - 0.55 * u))
                p.drawEllipse(QPointF(q.x, q.y), rad, rad)
        p.end()


class ParkourCube(QWidget):
    """Куб из раздела «Фигуры». Отдельное окошко без рамки.

    Физика как у настоящего предмета:
      * ЛКМ (зажать) — взять куб; куда и с какой скоростью мышка его вела, туда он и полетит,
        когда отпустишь (бросок);
      * в полёте: гравитация, сопротивление воздуха, кувыркание; от краёв экрана отскакивает;
      * садится на пол или на верх окна (прилетает сверху), отскакивает, скользит с трением,
        потом ложится плашмя; если съехал с края окна — падает дальше;
      * чем быстрее летит, тем сильнее раскаляется: свечение, огненный хвост как у кометы;
      * при ударе о поверхность летят искры и угольки.
    Игральная кость: на передней грани от 1 до 6 точек. Пока куб летит (и подпрыгивает), число
    случайно меняется; как только куб остался на поверхности — число фиксируется.
    Звуки лежат в папке «Куб» рядом с main.py: подпапки «Полет», «Падение», «Искры» — из каждой
    берётся случайный файл.
    Питомец прыгает через куб, когда идёт к нему по тому же полу, на котором куб стоит.
    Другие фигуры: сделать ещё один такой класс и добавить пункт в _build_settings_menu."""

    HALF_PI = math.pi / 2.0
    # где стоят точки для каждого числа: (x, y) в долях стороны куба от его центра
    DICE_DOTS = {
        1: ((0, 0),),
        2: ((-1, -1), (1, 1)),
        3: ((-1, -1), (0, 0), (1, 1)),
        4: ((-1, -1), (1, -1), (-1, 1), (1, 1)),
        5: ((-1, -1), (1, -1), (0, 0), (-1, 1), (1, 1)),
        6: ((-1, -1), (1, -1), (-1, 0), (1, 0), (-1, 1), (1, 1)),
    }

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
        self.pix = None
        self.box_w = 60.0         # размер куба на экране (логические px) = то, во что упирается питомец
        self.box_h = 60.0
        self.pad = 14             # запас вокруг куба в окошке — чтобы повёрнутый куб не обрезался
        self.pos_x = 0.0          # левый верхний угол куба без поворота (у QWidget уже есть x() и y())
        self.pos_y = 0.0
        self.vx = 0.0             # скорость, px/с
        self.vy = 0.0
        self.ang = 0.0            # поворот, радианы
        self.ang_vel = 0.0        # скорость вращения, рад/с
        self.settle = 0.0         # 1 — только что приземлился (освещение ещё «крутится» вместе с кубом), 0 — улёгся
        self.heat = 0.0           # раскалённость 0..1
        self.active = False       # куб выбран в меню и лежит на экране
        self.dragging = False
        self.grounded = False     # стоит/скользит по поверхности (не в воздухе)
        self.resting = False      # лежит неподвижно и плашмя — только тогда питомец через него прыгает
        self.floor = None         # поверхность под кубом (кортеж из _get_surfaces)
        self.surface_key = None   # на какой поверхности стоит ("ground" или окно)
        self.bounces = 0
        self.face = random.randint(1, 6)   # сколько точек сейчас на кубе
        self._air_t = 0.0                  # сколько длится текущий полёт
        self._dice_acc = 0.0               # время с последней смены числа
        self._drag_dx = 0.0
        self._drag_dy = 0.0
        self._samples = collections.deque(maxlen=64)   # (время, x, y) курсора — отсюда скорость броска
        self._ember_acc = 0.0
        self._spark_acc = 0.0
        self._painted = None
        self.fx = CubeFx()
        # звуки
        self._snd_cache = {}
        self._snd_objs = {}
        self._snd_last = {}
        self._fly_snd = None

    # ------------------------------------------------------------ вид и размер
    def build(self, size):
        """Рисует куб заново под нужный размер (size — ширина в логических px)."""
        rdpr = max(1.0, min(2.5, float(self.pet.dpr)))
        w, h, data = render_rounded_cube(max(40, int(round(size * rdpr))))
        img = QImage(data, w, h, w * 4, QImage.Format.Format_ARGB32_Premultiplied).copy()
        self.pix = QPixmap.fromImage(img)
        self.pix.setDevicePixelRatio(rdpr)
        self.box_w = w / rdpr
        self.box_h = h / rdpr
        self.pad = int(math.ceil(self.box_w * 0.22)) + 2
        self.resize(int(math.ceil(self.box_w)) + 2 * self.pad, int(math.ceil(self.box_h)) + 2 * self.pad)
        self._painted = None

    def spawn(self):
        """Куб появляется внизу, на полу, впереди питомца."""
        pet = self.pet
        body = float(pet.cfg["body_height"])
        k = max(0.2, min(1.5, float(pet.cfg.get("parkour_cube_size", 0.5))))
        self.build(body * k)
        self.face = random.randint(1, 6)
        self._air_t = self._dice_acc = 0.0
        lo = pet.screen_left + self.box_w / 2.0 + 10.0
        hi = pet.screen_right - self.box_w / 2.0 - 10.0
        fx, d = pet._foot_x(), pet.direction
        cx = None
        for sign in (d, -d):
            c = fx + sign * 3.0 * body
            if lo <= c <= hi:
                cx = c
                break
        if cx is None:
            cx = max(lo, min(hi, (pet.screen_left + pet.screen_right) / 2.0))
        self.pos_x = cx - self.box_w / 2.0
        self.pos_y = pet.ground_y - self.box_h
        self.vx = self.vy = 0.0
        self.ang = self.ang_vel = 0.0
        self.settle = 0.0
        self.heat = 0.0
        self.bounces = 0
        self.dragging = False
        self.grounded = True
        self.resting = True
        self.floor = (pet.screen_left, pet.ground_y, pet.screen_right, "ground")
        self.surface_key = "ground"
        self._snd_cache = {}
        self.fx.attach(pet)
        self.active = True
        self._apply()
        self.show()
        pet.raise_()          # питомец поверх куба

    def remove(self):
        self._stop_fly()
        self.active = False
        self.dragging = False
        self.grounded = False
        self.resting = False
        self.floor = None
        self.surface_key = None
        self.vx = self.vy = 0.0
        self.heat = 0.0
        self.fx.clear()
        self.hide()

    def hideEvent(self, event):
        self.fx.hide()
        super().hideEvent(event)

    def center_x(self):
        return self.pos_x + self.box_w / 2.0

    def sits_on(self, surface):
        """Куб лежит неподвижно на этой поверхности (кортеж из _get_surfaces)?"""
        return (self.resting and not self.dragging and surface is not None
                and surface[3] == self.surface_key
                and abs(self.pos_y + self.box_h - surface[1]) <= 3.0)

    def _keep_above_floor(self):
        """Не даёт кубу оказаться ниже пола (в руке или в момент отпускания)."""
        half = self.box_w / 2.0
        if not self.pet.screen_left <= self.pos_x + half <= self.pet.screen_right:
            return                       # другой монитор сбоку — там свой уровень пола
        ext = half * (abs(math.cos(self.ang)) + abs(math.sin(self.ang)))
        lowest = self.pet.ground_y - ext - self.box_h / 2.0
        if self.pos_y > lowest:
            self.pos_y = lowest

    def _apply(self):
        self.move(int(round(self.pos_x - self.pad)), int(round(self.pos_y - self.pad)))

    # ------------------------------------------------------------------ звуки
    def _snd_files(self, kind):
        files = self._snd_cache.get(kind)
        if files is None:
            root = os.path.join(BASE_DIR, CUBE_SOUND_DIR)
            files = []
            for sub in CUBE_SOUND_SUBS.get(kind, ()):
                files.extend(find_all_sounds(os.path.join(root, sub)))
            self._snd_cache[kind] = files
        return files

    @staticmethod
    def _snd_set_volume(snd, vol):
        try:
            if snd.effect is not None:
                snd.effect.setVolume(vol)
            else:
                snd.out.setVolume(vol)
        except Exception:  # noqa: BLE001
            pass

    def _snd_play(self, kind, strength=1.0, loop=False):
        """Играет случайный файл из подпапки куба (kind: fly / fall / sparks). Возвращает звук или None."""
        pet = self.pet
        if not HAVE_AUDIO or pet._game_block or not pet.cfg.get("sound_enabled", True):
            return None
        files = self._snd_files(kind)
        if not files:
            return None
        path = random.choice(files)
        if len(files) > 1 and path == self._snd_last.get(kind):
            path = random.choice(files)
        self._snd_last[kind] = path
        base = max(0.0, min(1.0, float(pet.cfg.get("sound_volume", 0.8))))
        try:
            key = (path, loop)
            snd = self._snd_objs.get(key)
            if snd is None:
                snd = pet._ActionSound(pet, path, loop, base)
                self._snd_objs[key] = snd
            self._snd_set_volume(snd, max(0.0, min(1.0, base * strength * CUBE_VOLUME.get(kind, 1.0))))
            snd.play()
            return snd
        except Exception:  # noqa: BLE001
            return None

    def _start_fly(self):
        if self._fly_snd is None:
            self._fly_snd = self._snd_play("fly", 0.6, loop=True)

    def _stop_fly(self):
        snd, self._fly_snd = self._fly_snd, None
        if snd is not None:
            try:
                snd.stop()
            except Exception:  # noqa: BLE001
                pass

    # ------------------------------------------------------------------ бросок
    def _cursor_velocity(self):
        """Скорость курсора за последние ~0.12 с (px/с) — это и есть скорость броска."""
        now = time.perf_counter()
        s = [t for t in self._samples if now - t[0] <= 0.12]
        if len(s) < 2:
            return 0.0, 0.0
        t0, x0, y0 = s[0]
        t1, x1, y1 = s[-1]
        dt = t1 - t0
        if dt < 0.012:
            return 0.0, 0.0
        return (x1 - x0) / dt, (y1 - y0) / dt

    def _release(self):
        """Отпустили кнопку: куб летит туда, куда его вела мышка."""
        if not self.dragging:
            return
        self.dragging = False
        self._keep_above_floor()
        cp = QCursor.pos()
        self._samples.append((time.perf_counter(), cp.x(), cp.y()))
        vx, vy = self._cursor_velocity()
        self._samples.clear()
        if not PARKOUR_CUBE_FALLS:
            self.vx = self.vy = 0.0
            return
        sp = math.hypot(vx, vy)
        if sp > CUBE_THROW_MAX:
            vx, vy = vx * CUBE_THROW_MAX / sp, vy * CUBE_THROW_MAX / sp
            sp = CUBE_THROW_MAX
        if sp < 140.0:
            vx = vy = 0.0
        self.vx, self.vy = vx, vy
        self.ang_vel = max(-14.0, min(14.0, vx * 0.0035 + (random.uniform(-0.8, 0.8) if sp > 300.0 else 0.0)))
        self.grounded = False
        self.resting = False
        self.floor = None
        self.surface_key = None
        self.bounces = 0
        self.settle = 1.0
        self._air_t = self._dice_acc = 0.0
        if sp > 300.0:
            self._start_fly()

    # ------------------------------------------------------------------ физика
    def step(self, dt):
        """Вызывается каждый тик питомца: тащим за курсором или считаем физику."""
        pet = self.pet
        dt = max(0.0, min(0.05, dt))
        if self.dragging:
            if not pet._left_button_down():          # отпускание кнопки могло не дойти до куба
                self._release()
            else:
                cp = QCursor.pos()
                self._samples.append((time.perf_counter(), cp.x(), cp.y()))
                nx, ny = cp.x() - self._drag_dx, cp.y() - self._drag_dy
                self.pos_x, self.pos_y = nx, ny
                cvx, _cvy = self._cursor_velocity()
                self.ang = math.remainder(self.ang, math.tau)
                tgt = round(self.ang / self.HALF_PI) * self.HALF_PI + max(-0.32, min(0.32, cvx * 0.00035))
                self.ang += (tgt - self.ang) * min(1.0, 12.0 * dt)   # в руке висит ровно, чуть кренится по ходу
                self._stop_fly()
                self._keep_above_floor()
                self._apply()
                self._heat_step(dt)
                self._fx_step(dt)
                self._repaint_if_needed()
                return
        if not PARKOUR_CUBE_FALLS:
            self._static_check()
            self._fx_step(dt)
            return
        self._keep_above_floor()
        cx = self.center_x()
        if not (pet.screen_left <= cx <= pet.screen_right
                and pet.screen_top <= self.pos_y + self.box_h / 2.0 <= pet.screen_bottom):
            # куб за пределами экрана питомца (другой монитор) — просто лежит там, где оставили
            self.resting = False
            self.grounded = False
            self.floor = None
            self.surface_key = None
            self.vx = self.vy = 0.0
            self._stop_fly()
            self._fx_step(dt)
            return
        n = max(1, int(math.ceil(dt / (1.0 / 120.0))))
        h = dt / n if n else dt
        for _ in range(n):
            if self.grounded:
                self._phys_ground(h)
            else:
                self._phys_air(h)
        self._apply()
        self._heat_step(dt)
        self._emit(dt)
        self._fx_step(dt)
        self._repaint_if_needed()

    def _static_check(self):
        """Режим без падения (PARKOUR_CUBE_FALLS = False): куб остаётся где оставили."""
        pet = self.pet
        cx = self.center_x()
        bottom = self.pos_y + self.box_h
        for s in pet._get_surfaces(0.2):
            sl, st, sr, key = s
            if sl <= cx <= sr and abs(st - bottom) <= 3.0:
                self.resting = True
                self.grounded = True
                self.floor = s
                self.surface_key = key
                return
        self.resting = False
        self.grounded = False
        self.floor = None
        self.surface_key = None

    def _phys_ground(self, h):
        """Куб стоит или скользит по поверхности."""
        pet = self.pet
        half = self.box_w / 2.0
        cx = self.pos_x + half
        surf = None
        if self.floor is not None:
            for s in pet._get_surfaces(0.2):
                if s[3] == self.floor[3] and s[0] - 2.0 <= cx <= s[2] + 2.0:
                    surf = s
                    break
        if surf is None:
            # опора ушла (окно закрыли, сдвинули или куб съехал с края) — падает дальше
            self.grounded = False
            self.resting = False
            self.floor = None
            self.surface_key = None
            self.vy = 0.0
            self.ang_vel = max(-6.0, min(6.0, self.vx * 0.004))
            self.settle = 1.0
            self._air_t = self._dice_acc = 0.0
            return
        self.floor = surf
        self.surface_key = surf[3]
        if self.vx != 0.0:
            self.vx *= math.exp(-8.0 * h)          # трение
            if abs(self.vx) < 5.0:
                self.vx = 0.0
            elif abs(self.vx) > 220.0:             # скользит быстро — из-под него сыплются искры
                self._spark_acc += h * min(70.0, abs(self.vx) * 0.07)
                while self._spark_acc >= 1.0:
                    self._spark_acc -= 1.0
                    sgn = 1.0 if self.vx > 0 else -1.0
                    self.fx.spark(cx - sgn * half * 0.8, surf[1] - 1.0,
                                  -self.vx * 0.22 + random.gauss(0.0, 60.0), -random.uniform(60.0, 260.0),
                                  random.uniform(0.2, 0.5), random.uniform(1.4, 2.6), surf[1])
        cx += self.vx * h
        if cx - half < pet.screen_left:
            cx = pet.screen_left + half
            self._side_hit(pet.screen_left + 1.0, self.pos_y + half, -self.vx, 1.0, 0.0)
            self.vx = abs(self.vx) * 0.4
        elif cx + half > pet.screen_right:
            cx = pet.screen_right - half
            self._side_hit(pet.screen_right - 1.0, self.pos_y + half, self.vx, -1.0, 0.0)
            self.vx = -abs(self.vx) * 0.4
        # ложится плашмя
        self.ang = math.remainder(self.ang, math.tau)
        tgt = round(self.ang / self.HALF_PI) * self.HALF_PI
        self.ang += (tgt - self.ang) * min(1.0, 18.0 * h)
        if abs(tgt - self.ang) < 0.003:
            self.ang = tgt
        self.settle = max(0.0, self.settle - 7.0 * h)
        ext = half * (abs(math.cos(self.ang)) + abs(math.sin(self.ang)))
        self.pos_x = cx - half
        self.pos_y = surf[1] - ext - self.box_h / 2.0
        self.vy = 0.0
        self.resting = (self.vx == 0.0 and self.ang == tgt)
        if self.resting and self.settle <= 0.0:
            self.ang = 0.0                          # квадрат, повёрнутый на 90°, выглядит так же

    def _phys_air(self, h):
        """Куб в полёте: гравитация, сопротивление воздуха, кувыркание, отскок от краёв экрана."""
        pet = self.pet
        half = self.box_w / 2.0
        cx = self.pos_x + half
        cy = self.pos_y + self.box_h / 2.0
        self.settle = 1.0
        self._dice_step(h)
        self.vy = min(self.vy + GRAVITY * h, 3600.0)
        self.vx *= math.exp(-0.12 * h)
        self.ang += self.ang_vel * h
        ext = half * (abs(math.cos(self.ang)) + abs(math.sin(self.ang)))
        prev_bottom = cy + ext
        cx += self.vx * h
        cy += self.vy * h
        if cx - ext < pet.screen_left:
            cx = pet.screen_left + ext
            self._side_hit(pet.screen_left + 1.0, cy, -self.vx, 1.0, 0.0)
            self.vx = abs(self.vx) * 0.55
            self.ang_vel *= -0.7
        elif cx + ext > pet.screen_right:
            cx = pet.screen_right - ext
            self._side_hit(pet.screen_right - 1.0, cy, self.vx, -1.0, 0.0)
            self.vx = -abs(self.vx) * 0.55
            self.ang_vel *= -0.7
        if cy - ext < pet.screen_top:
            cy = pet.screen_top + ext
            self._side_hit(cx, pet.screen_top + 1.0, -self.vy, 0.0, 1.0)
            self.vy = abs(self.vy) * 0.45
        new_bottom = cy + ext
        if self.vy > 0.0:
            best = None
            for s in pet._get_surfaces(0.2):
                if s[0] <= cx <= s[2] and prev_bottom <= s[1] + 1.0 and new_bottom >= s[1]:
                    if best is None or s[1] < best[1]:
                        best = s
            if best is not None:
                cy = best[1] - ext
                self.pos_x = cx - half
                self.pos_y = cy - self.box_h / 2.0
                self._land(best, cx)
                return
        if new_bottom > pet.ground_y:
            cy = pet.ground_y - ext
            self.pos_x = cx - half
            self.pos_y = cy - self.box_h / 2.0
            if self.vy > 0.0:
                self._land((pet.screen_left, pet.ground_y, pet.screen_right, "ground"), cx)
            return
        self.pos_x = cx - half
        self.pos_y = cy - self.box_h / 2.0

    def _dice_step(self, h):
        """Куб в полёте: число точек случайно меняется. На поверхности не вызывается — число застывает."""
        self._air_t += h
        if self._air_t < CUBE_DICE_MIN_AIR:
            return
        self._dice_acc += h
        if self._dice_acc >= CUBE_DICE_STEP:
            self._dice_acc = 0.0
            self.face = random.choice([n for n in range(1, 7) if n != self.face])

    def _land(self, surf, cx):
        """Удар о поверхность: искры, звук, отскок; если отскок слабый — куб остаётся на ней."""
        impact = self.vy
        self._impact_fx(surf, cx, impact)
        vy_new = -impact * 0.36
        self.vx *= 0.82
        self.bounces += 1
        if abs(vy_new) < 150.0 or self.bounces >= 4:
            self.vy = 0.0
            self.grounded = True
            self.floor = surf
            self.surface_key = surf[3]
            self.ang_vel = 0.0
            self.settle = 1.0
            self.bounces = 0
        else:
            self.vy = vy_new
            self.ang_vel = self.ang_vel * 0.55 + self.vx * 0.0012

    def _side_hit(self, x, y, speed, nx, ny):
        """Удар о бок или потолок: звук и искры. (x, y) — точка удара, (nx, ny) — направление от стенки."""
        if speed < 180.0:
            return
        self._snd_play("fall", min(1.0, 0.28 + speed / 1500.0))
        if speed < 380.0:
            return
        half = self.box_w / 2.0
        for _ in range(int(min(40, 5 + speed / 70.0))):
            along = random.uniform(-half, half) * 0.9
            out = random.uniform(0.15, 1.0) * (120.0 + speed * 0.35)
            side = random.gauss(0.0, 140.0)
            self.fx.spark(x - ny * along, y + nx * along, nx * out - ny * side, ny * out + nx * side,
                          random.uniform(0.25, 0.7), random.uniform(1.5, 3.0))
        self._snd_play("sparks", min(1.0, 0.3 + speed / 1800.0))

    def _impact_fx(self, surf, cx, impact):
        if impact < 180.0:
            return
        self._snd_play("fall", min(1.0, 0.28 + impact / 1500.0))
        if impact < 380.0:
            return
        half = self.box_w / 2.0
        st = surf[1]
        n = int(min(52, 6 + impact / 55.0 * (1.0 + self.heat * 0.8)))
        for _ in range(n):
            a = random.uniform(math.radians(-172.0), math.radians(-8.0))
            sp = random.uniform(0.2, 1.0) * (160.0 + impact * 0.5)
            self.fx.spark(cx + random.uniform(-half, half) * 0.9, st - 1.0,
                          math.cos(a) * sp + self.vx * 0.4, math.sin(a) * sp,
                          random.uniform(0.3, 0.8), random.uniform(1.5, 3.2), st)
        for _ in range(4 + int(self.heat * 6)):
            self.fx.ember(cx + random.uniform(-half, half) * 0.8, st - 2.0,
                          random.gauss(0.0, 60.0) + self.vx * 0.2, -random.uniform(20.0, 110.0),
                          random.uniform(0.3, 0.7), self.box_w * random.uniform(0.08, 0.16))
        self._snd_play("sparks", min(1.0, 0.3 + impact / 1800.0))

    # --------------------------------------------------------- жар и эффекты
    def _heat_step(self, dt):
        spd = math.hypot(self.vx, self.vy) if not self.grounded else 0.0
        tgt = max(0.0, min(1.0, (spd - CUBE_HEAT_START) / (CUBE_HEAT_FULL - CUBE_HEAT_START)))
        if tgt > self.heat:
            self.heat += (tgt - self.heat) * min(1.0, 8.0 * dt)   # раскаляется быстро
        else:
            self.heat = max(tgt, self.heat - 0.5 * dt)            # остывает за пару секунд

    def _emit(self, dt):
        """Огненный хвост кометы и громкость звука полёта."""
        spd = math.hypot(self.vx, self.vy)
        if not self.grounded and self.heat > 0.12 and spd > 250.0:
            self._ember_acc += dt * (50.0 + 230.0 * self.heat)
            ux, uy = self.vx / spd, self.vy / spd
            cx = self.pos_x + self.box_w / 2.0
            cy = self.pos_y + self.box_h / 2.0
            while self._ember_acc >= 1.0:
                self._ember_acc -= 1.0
                side = random.uniform(-0.3, 0.3) * self.box_w
                back = random.uniform(0.15, 0.5) * self.box_w
                self.fx.ember(cx - ux * back - uy * side, cy - uy * back + ux * side,
                              -self.vx * 0.05 + random.gauss(0.0, 40.0),
                              -self.vy * 0.05 + random.gauss(0.0, 40.0) - 30.0,
                              random.uniform(0.3, 0.7) * (0.6 + 0.6 * self.heat),
                              self.box_w * random.uniform(0.10, 0.22) * (0.6 + 0.8 * self.heat))
        else:
            self._ember_acc = 0.0
        if not self.grounded and spd > 550.0:
            self._start_fly()
        if self._fly_snd is not None:
            if self.grounded or spd < 300.0:
                self._stop_fly()
            else:
                base = max(0.0, min(1.0, float(self.pet.cfg.get("sound_volume", 0.8))))
                self._snd_set_volume(self._fly_snd, base * min(1.0, 0.25 + spd / 2200.0))

    def _fx_step(self, dt):
        if self.heat > 0.04:
            cx = self.pos_x + self.box_w / 2.0
            cy = self.pos_y + self.box_h / 2.0
            self.fx.halo = (cx, cy, self.box_w * (0.7 + 0.9 * self.heat), self.heat,
                            self.vx, self.vy, self.box_w)
        else:
            self.fx.halo = None
        self.fx.step(dt, self.isVisible())

    def _repaint_if_needed(self):
        key = (round(self.ang, 3), round(self.heat, 2), round(self.settle, 2), self.grounded, self.face)
        if key != self._painted:
            self._painted = key
            self.update()

    # --------------------------------------------------------- рисование и мышь
    def _hot_pix(self):
        """Картинка куба, раскалённая: жёлто-белая середина, оранжевые и красные края."""
        tmp = QPixmap(self.pix.size())
        tmp.setDevicePixelRatio(self.pix.devicePixelRatio())
        tmp.fill(Qt.GlobalColor.transparent)
        q = QPainter(tmp)
        q.drawPixmap(0, 0, self.pix)
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceAtop)
        hv = self.heat
        g = QRadialGradient(self.box_w / 2.0, self.box_h / 2.0, self.box_w * 0.75)
        g.setColorAt(0.0, QColor(255, 240, 190, int(235 * hv)))
        g.setColorAt(0.55, QColor(255, 140, 40, int(215 * hv)))
        g.setColorAt(1.0, QColor(190, 40, 10, int(200 * hv)))
        q.fillRect(QRectF(0.0, 0.0, self.box_w, self.box_h), QBrush(g))
        q.end()
        return tmp

    def _draw_dots(self, p):
        """Игральные точки-лунки на передней грани (центр куба — в начале координат)."""
        step = self.box_w * 0.25
        r = self.box_w * 0.085
        p.setPen(Qt.PenStyle.NoPen)
        for gx, gy in self.DICE_DOTS[self.face]:
            c = QPointF(gx * step, gy * step)
            p.setBrush(QColor(255, 255, 255, 120))            # светлая кромка снизу — точка вдавлена
            p.drawEllipse(c + QPointF(r * 0.10, r * 0.18), r, r)
            p.setBrush(QColor(34, 36, 43))
            p.drawEllipse(c, r, r)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_Source)
        p.fillRect(self.rect(), Qt.GlobalColor.transparent)
        p.setCompositionMode(QPainter.CompositionMode.CompositionMode_SourceOver)
        if self.pix is None:
            p.end()
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        pix = self._hot_pix() if self.heat > 0.03 else self.pix
        p.translate(self.width() / 2.0, self.height() / 2.0)
        top_left = QPointF(-self.box_w / 2.0, -self.box_h / 2.0)
        a = self.ang
        if self.grounded and self.settle < 1.0:
            # ложится: под низом — куб с правильным освещением (повёрнут только на остаточный угол),
            # сверху — повёрнутый, он растворяется — так освещение не «перескакивает» в конце
            res = a - round(a / self.HALF_PI) * self.HALF_PI
            p.save()
            p.rotate(math.degrees(res))
            p.drawPixmap(top_left, pix)
            p.restore()
            if self.settle > 0.01:
                p.setOpacity(self.settle)
                p.rotate(math.degrees(a))
                p.drawPixmap(top_left, pix)
        else:
            p.rotate(math.degrees(a))
            p.drawPixmap(top_left, pix)
        # точки: в полёте крутятся вместе с кубом, на поверхности и в руке — ровно
        p.resetTransform()
        p.setOpacity(1.0)
        p.translate(self.width() / 2.0, self.height() / 2.0)
        if self.grounded or self.dragging:
            a -= round(a / self.HALF_PI) * self.HALF_PI
        p.rotate(math.degrees(a))
        self._draw_dots(p)
        p.end()

    def _hit(self, pos):
        """Попал ли клик в сам куб (а не в прозрачный запас вокруг него)?"""
        lx = pos.x() - self.width() / 2.0
        ly = pos.y() - self.height() / 2.0
        c, s = math.cos(-self.ang), math.sin(-self.ang)
        ux, uy = lx * c - ly * s, lx * s + ly * c
        return abs(ux) <= self.box_w / 2.0 + 1.0 and abs(uy) <= self.box_h / 2.0 + 1.0

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if not self._hit(event.position()):
                event.ignore()
                return
            gp = event.globalPosition()
            self._drag_dx = gp.x() - self.pos_x
            self._drag_dy = gp.y() - self.pos_y
            self.dragging = True
            self.vx = self.vy = 0.0
            self.ang_vel = 0.0
            self.grounded = False
            self.resting = False
            self.floor = None
            self.surface_key = None
            self.bounces = 0
            self._samples.clear()
            self._samples.append((time.perf_counter(), gp.x(), gp.y()))
            self._stop_fly()

    def mouseMoveEvent(self, event):
        if self.dragging:
            gp = event.globalPosition()
            self._samples.append((time.perf_counter(), gp.x(), gp.y()))
            self.pos_x = gp.x() - self._drag_dx
            self.pos_y = gp.y() - self._drag_dy
            self._keep_above_floor()
            self._apply()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._release()
