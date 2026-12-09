import ctypes
import os
import queue
import threading
import time
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen, QPixmap
from PyQt6.QtCore import QObject, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtWidgets import QWidget
from ctypes import wintypes
from .typofix import FIX_IGNORED_VKS
from .config import GLITCH_EDGE_A, GLITCH_EDGE_B, IS_WINDOWS
from .i18n import T


# --- FIX-CORE-END ---


# ----------------------------------------------------------------------------
# Win32: слежение за клавиатурой/мышью и подмена набранного текста
# ----------------------------------------------------------------------------
FIX_BUBBLE_SECONDS = 12.0    # сколько секунд висит вопрос «Перевести?», потом пропадает сам

if IS_WINDOWS:
    # отдельные "копии" функций user32, чтобы не трогать настройки, заданные выше
    _u32 = ctypes.WinDLL("user32", use_last_error=True)
    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _LRESULT = ctypes.c_ssize_t
    _HOOKPROC = ctypes.WINFUNCTYPE(_LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

    class _KBDLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("vkCode", wintypes.DWORD), ("scanCode", wintypes.DWORD),
                    ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class _MSLLHOOKSTRUCT(ctypes.Structure):
        _fields_ = [("pt", wintypes.POINT), ("mouseData", wintypes.DWORD),
                    ("flags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class _KEYBDINPUT(ctypes.Structure):
        _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD),
                    ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                    ("dwExtraInfo", ctypes.c_size_t)]

    class _MOUSEINPUT(ctypes.Structure):
        _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG),
                    ("mouseData", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
                    ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]

    class _INPUTUNION(ctypes.Union):
        _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]

    class _INPUT(ctypes.Structure):
        _fields_ = [("type", wintypes.DWORD), ("u", _INPUTUNION)]

    _u32.SetWindowsHookExW.argtypes = [ctypes.c_int, _HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    _u32.SetWindowsHookExW.restype = wintypes.HANDLE
    _u32.CallNextHookEx.argtypes = [wintypes.HANDLE, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
    _u32.CallNextHookEx.restype = _LRESULT
    _u32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    _u32.GetMessageW.restype = ctypes.c_int
    _u32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _u32.GetAsyncKeyState.restype = ctypes.c_short
    _u32.GetKeyState.argtypes = [ctypes.c_int]
    _u32.GetKeyState.restype = ctypes.c_short
    _u32.GetForegroundWindow.argtypes = []
    _u32.GetForegroundWindow.restype = wintypes.HWND
    _u32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _u32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _u32.GetKeyboardLayout.argtypes = [wintypes.DWORD]
    _u32.GetKeyboardLayout.restype = ctypes.c_size_t
    _u32.GetKeyboardLayoutList.argtypes = [ctypes.c_int, ctypes.POINTER(ctypes.c_size_t)]
    _u32.GetKeyboardLayoutList.restype = ctypes.c_int
    _u32.LoadKeyboardLayoutW.argtypes = [wintypes.LPCWSTR, wintypes.UINT]
    _u32.LoadKeyboardLayoutW.restype = ctypes.c_size_t
    _u32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    _u32.PostMessageW.restype = wintypes.BOOL
    _u32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    _u32.SendInput.restype = wintypes.UINT
    _u32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _u32.SetForegroundWindow.restype = wintypes.BOOL
    _k32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    _k32.GetModuleHandleW.restype = wintypes.HMODULE


# ----------------------------------------------------------------------------
# Игровой режим (всегда включён, в меню и настройках его нет)
# ----------------------------------------------------------------------------
# Если на мониторе питомца запущена полноэкранная игра (или любое другое
# приложение во весь экран), питомец прячется и молчит, пока она открыта.
# Если игра на другом мониторе — питомец живёт как обычно на своём.
# Пока игра в фокусе, глобальные хуки ничего не перехватывают (колёсико мыши,
# Enter для «Перевести?») и не реагируют на нажатия в игре.
GAME_POLL_MS = 700          # как часто проверяем, не запущена ли игра
GAME_RELEASE_POLLS = 2      # сколько проверок подряд игры не должно быть, чтобы питомец вернулся

if IS_WINDOWS:
    _g32 = ctypes.WinDLL("user32", use_last_error=True)   # своя копия: чужие argtypes не трогаем

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("rcMonitor", wintypes.RECT),
                    ("rcWork", wintypes.RECT), ("dwFlags", wintypes.DWORD)]

    _g32.GetForegroundWindow.argtypes = []
    _g32.GetForegroundWindow.restype = wintypes.HWND
    _g32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
    _g32.MonitorFromWindow.restype = wintypes.HANDLE
    _g32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
    _g32.GetMonitorInfoW.restype = wintypes.BOOL
    _g32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    _g32.GetWindowRect.restype = wintypes.BOOL
    for _fn in ("IsWindow", "IsWindowVisible", "IsIconic", "IsZoomed"):
        getattr(_g32, _fn).argtypes = [wintypes.HWND]
        getattr(_g32, _fn).restype = wintypes.BOOL
    _g32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _g32.GetClassNameW.restype = ctypes.c_int
    _g32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _g32.GetWindowThreadProcessId.restype = wintypes.DWORD
    _g32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.UINT]
    _g32.SetWindowPos.restype = wintypes.BOOL
    try:
        _shell32 = ctypes.WinDLL("shell32")
        _shell32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
        _shell32.SHQueryUserNotificationState.restype = ctypes.c_long
    except Exception:  # noqa: BLE001
        _shell32 = None

    _MONITOR_DEFAULTTONULL = 0
    _MONITOR_DEFAULTTONEAREST = 2
    _QUNS_RUNNING_D3D_FULL_SCREEN = 3


def _monitor_of(hwnd):
    """Монитор (HMONITOR как число), на котором окно; 0 — не понять."""
    if not IS_WINDOWS or not hwnd:
        return 0
    try:
        return int(_g32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONEAREST) or 0)
    except Exception:  # noqa: BLE001
        return 0


# Мини-игры раздела «Предсказания»: ключ, название в меню, папка рядом с main.py, файл запуска
PREDICTION_GAMES = (
    ("cube", "Куб", "кубик", "start_cube.pyw"),
    ("coin", "Монета", "монета", "start_coin.pyw"),
    ("ball", "Шар предсказаний", "шар предсказаний", "start_ball.pyw"),
    ("cards", "Карты предсказаний", "карты", "metaphor_cards.py"),
)
from .config import IS_WINDOWS

if IS_WINDOWS:
    from .config import IGNORED_CLASSES, _get_window_long
GAME_PIDS = set()      # процессы запущенных мини-игр: их окна не считаются «игрой во весь экран»


def fullscreen_monitor(hwnd):
    """Если окно hwnd — чужое приложение во весь экран (игра, видео на весь экран),
    возвращает его монитор. Иначе 0. Развёрнутые окна (кнопка «□») не считаются."""
    if not IS_WINDOWS or not hwnd:
        return 0
    try:
        if not _g32.IsWindow(hwnd) or not _g32.IsWindowVisible(hwnd) or _g32.IsIconic(hwnd):
            return 0
        if _g32.IsZoomed(hwnd) and (_get_window_long(hwnd, -16) & 0x00C00000):
            return 0                       # обычное развёрнутое окно (с заголовком), кнопка «□» — не полный экран
        pid = wintypes.DWORD(0)
        _g32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) == os.getpid() or int(pid.value) in GAME_PIDS:
            return 0                       # свои окна (оверлей скриншота, мини-игры и т.п.)
        buf = ctypes.create_unicode_buffer(256)
        _g32.GetClassNameW(hwnd, buf, 256)
        if buf.value in IGNORED_CLASSES:
            return 0                       # рабочий стол, панель задач
        mon = _g32.MonitorFromWindow(hwnd, _MONITOR_DEFAULTTONULL)
        if not mon:
            return 0
        mi = _MONITORINFO()
        mi.cbSize = ctypes.sizeof(_MONITORINFO)
        if not _g32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            return 0
        r = wintypes.RECT()
        if not _g32.GetWindowRect(hwnd, ctypes.byref(r)):
            return 0
        m = mi.rcMonitor
        tol = 2    # допуск в пикселях (на мониторах с другим масштабом рамки округляются)
        if (r.left <= m.left + tol and r.top <= m.top + tol
                and r.right >= m.right - tol and r.bottom >= m.bottom - tol):
            return int(mon)
        # игра в «эксклюзивном» полноэкранном режиме — Windows сама об этом говорит
        if _shell32 is not None and hwnd == _g32.GetForegroundWindow():
            st = ctypes.c_int(0)
            if (_shell32.SHQueryUserNotificationState(ctypes.byref(st)) == 0
                    and st.value == _QUNS_RUNNING_D3D_FULL_SCREEN):
                return int(mon)
    except Exception:  # noqa: BLE001
        pass
    return 0


def force_topmost(hwnd):
    """Заново ставит окно поверх всех: после полного экрана Windows может сбросить порядок окон."""
    if not IS_WINDOWS or not hwnd:
        return
    try:
        # HWND_TOPMOST, флаги: не двигать, не менять размер, не забирать фокус
        _g32.SetWindowPos(hwnd, wintypes.HWND(-1), 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)
    except Exception:  # noqa: BLE001
        pass


def foreground_window():
    if not IS_WINDOWS:
        return 0
    try:
        return int(_g32.GetForegroundWindow() or 0)
    except Exception:  # noqa: BLE001
        return 0


# ----------------------------------------------------------------------------
# Скриншот по колёсику мыши
# ----------------------------------------------------------------------------
SHOT_PENDING_SECONDS = 900.0   # сколько скриншот ждёт вставки, потом забывается
SHOT_PROMPT_SECONDS = 8.0      # сколько висит вопрос «Вставить скриншот?»

if IS_WINDOWS:
    class _CURSORINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("hCursor", wintypes.HANDLE), ("ptScreenPos", wintypes.POINT)]

    class _GUITHREADINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD),
                    ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
                    ("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND),
                    ("hwndMoveSize", wintypes.HWND), ("hwndCaret", wintypes.HWND),
                    ("rcCaret", wintypes.RECT)]

    _u32.GetCursorInfo.argtypes = [ctypes.POINTER(_CURSORINFO)]
    _u32.GetCursorInfo.restype = wintypes.BOOL
    _u32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
    _u32.LoadCursorW.restype = wintypes.HANDLE
    _u32.GetGUIThreadInfo.argtypes = [wintypes.DWORD, ctypes.POINTER(_GUITHREADINFO)]
    _u32.GetGUIThreadInfo.restype = wintypes.BOOL
    _u32.WindowFromPoint.argtypes = [wintypes.POINT]
    _u32.WindowFromPoint.restype = wintypes.HWND
    _IBEAM_CURSOR = int(_u32.LoadCursorW(None, 32513) or 0)   # IDC_IBEAM


def _is_text_target(x, y):
    """Клик (x, y в физических px) пришёлся на поле ввода текста в чужом окне?
    Признаки: курсор над ним — текстовая «палочка» (так делают и обычные окна, и браузеры),
    либо у окна есть системная каретка."""
    if not IS_WINDOWS:
        return False
    try:
        hwnd = _u32.WindowFromPoint(wintypes.POINT(int(x), int(y)))
        if hwnd:
            pid = wintypes.DWORD(0)
            _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if int(pid.value) == os.getpid():
                return False                 # это окно самого питомца
        ci = _CURSORINFO()
        ci.cbSize = ctypes.sizeof(_CURSORINFO)
        if _u32.GetCursorInfo(ctypes.byref(ci)) and _IBEAM_CURSOR and int(ci.hCursor or 0) == _IBEAM_CURSOR:
            return True
        fg = _u32.GetForegroundWindow()
        if fg:
            tid = _u32.GetWindowThreadProcessId(fg, None)
            gi = _GUITHREADINFO()
            gi.cbSize = ctypes.sizeof(_GUITHREADINFO)
            if _u32.GetGUIThreadInfo(tid, ctypes.byref(gi)) and gi.hwndCaret:
                return True
    except Exception:  # noqa: BLE001
        pass
    return False


def _send_ctrl_v():
    """Нажимает Ctrl+V в активном окне."""
    if not IS_WINDOWS:
        return
    items = []
    for vk, flags in ((0x11, 0), (0x56, 0), (0x56, 0x0002), (0x11, 0x0002)):
        inp = _INPUT()
        inp.type = 1
        inp.u.ki = _KEYBDINPUT(vk, 0, flags, 0, 0)
        items.append(inp)
    arr = (_INPUT * len(items))(*items)
    _u32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))


class _ShotMouseHook:
    """Свой низкоуровневый хук мыши: слышит нажатие колёсика (запуск скриншота) и левые
    клики (чтобы показать «Вставить скриншот?» при клике в поле ввода). Колёсико по
    умолчанию не отдаётся окну под курсором — иначе в браузере включится автоскролл
    или закроется вкладка. Хук только кладёт события в очередь, дальше разбирает питомец."""

    def __init__(self):
        self.events = queue.SimpleQueue()
        self.swallow = True
        self._thread = None
        self._mid_down = False
        self.game_hwnd = 0      # окно полноэкранной игры: пока оно в фокусе, хук ничего не трогает

    def start(self):
        if not IS_WINDOWS or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            self._proc = _HOOKPROC(self._on_mouse)       # ссылку держим, иначе её съест сборщик мусора
            hook = _u32.SetWindowsHookExW(14, self._proc, _k32.GetModuleHandleW(None), 0)   # WH_MOUSE_LL
            if not hook:
                return
            msg = wintypes.MSG()
            while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _u32.TranslateMessage(ctypes.byref(msg))
                _u32.DispatchMessageW(ctypes.byref(msg))
        except Exception:  # noqa: BLE001
            pass

    def _on_mouse(self, code, wparam, lparam):
        if wparam == 0x0200:   # WM_MOUSEMOVE: движение не нужно — отдаём сразу, чтобы курсор не тормозил
            return _u32.CallNextHookEx(None, code, wparam, lparam)
        try:
            if code >= 0:
                info = ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                gh = self.game_hwnd
                in_game = bool(gh) and int(_u32.GetForegroundWindow() or 0) == gh
                if in_game and not (self._mid_down and wparam == 0x0208):
                    pass                                 # идёт игра: колёсико и клики достаются ей
                elif not (info.flags & 0x01):            # не от программы, а от человека
                    if wparam == 0x0207:                 # WM_MBUTTONDOWN
                        self.events.put(("mid", int(info.pt.x), int(info.pt.y)))
                        if self.swallow:
                            self._mid_down = True
                            return 1
                    elif wparam == 0x0208:               # WM_MBUTTONUP
                        if self._mid_down:
                            self._mid_down = False
                            return 1
                    elif wparam == 0x0201:               # WM_LBUTTONDOWN
                        self.events.put(("l", int(info.pt.x), int(info.pt.y)))
        except Exception:  # noqa: BLE001
            pass
        return _u32.CallNextHookEx(None, code, wparam, lparam)


class ShotOverlay(QWidget):
    """Экран «замораживается» и затемняется; левой кнопкой выделяешь область — она
    остаётся светлой. Отпустил кнопку — скриншот готов. Esc или правая кнопка — отмена."""
    done = pyqtSignal(object)      # QImage или None, если отменили

    def __init__(self, screen, bg):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self.bg = bg                           # снимок экрана целиком (в device px)
        self.setGeometry(screen.geometry())
        self.a = self.b = None
        self.dragging = False
        self._finished = False
        self._font = QFont("Segoe UI", 10)
        self._font.setBold(True)

    def _sel(self):
        if self.a is None or self.b is None:
            return None
        return QRectF(self.a, self.b).normalized()

    def _pill(self, p, text, cx, y):
        fm = QFontMetrics(self._font)
        w = fm.horizontalAdvance(text) + 22
        r = QRectF(cx - w / 2.0, y, w, fm.height() + 10)
        r.moveLeft(max(6.0, min(self.width() - w - 6.0, r.left())))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 14, 40, 225))
        p.drawRoundedRect(r, 8, 8)
        p.setPen(QColor(235, 235, 255))
        p.setFont(self._font)
        p.drawText(r, int(Qt.AlignmentFlag.AlignCenter), text)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = float(self.width()), float(self.height())
        bw, bh = float(self.bg.width()), float(self.bg.height())
        p.drawPixmap(QRectF(0, 0, w, h), self.bg, QRectF(0, 0, bw, bh))
        p.fillRect(QRectF(0, 0, w, h), QColor(8, 6, 22, 130))
        sel = self._sel()
        if sel is None or sel.width() < 1 or sel.height() < 1:
            self._pill(p, T("Выделите область мышкой   ·   Esc или ПКМ — отмена"), w / 2.0, 22)
            p.end()
            return
        k = bw / max(1.0, w)
        p.drawPixmap(sel, self.bg, QRectF(sel.x() * k, sel.y() * k, sel.width() * k, sel.height() * k))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(GLITCH_EDGE_A), 1.6))
        p.drawRect(sel)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(GLITCH_EDGE_B))                # угловые квадратики в цвет глитча
        for cx, cy in ((sel.left(), sel.top()), (sel.right(), sel.top()),
                       (sel.left(), sel.bottom()), (sel.right(), sel.bottom())):
            p.drawRect(QRectF(cx - 3, cy - 3, 6, 6))
        label = f"{int(round(sel.width() * k))} × {int(round(sel.height() * k))}"
        y = sel.top() - 34 if sel.top() > 40 else sel.bottom() + 8
        self._pill(p, label, sel.center().x(), y)
        p.end()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.a = self.b = e.position()
            self.dragging = True
            self.update()
        else:                                            # ПКМ / колёсико — отмена
            self.cancel()

    def mouseMoveEvent(self, e):
        if self.dragging:
            self.b = e.position()
            self.update()

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton or not self.dragging:
            return
        self.dragging = False
        self.b = e.position()
        sel = self._sel()
        if sel is None or sel.width() < 4 or sel.height() < 4:
            self.a = self.b = None                       # случайный клик — выделяем заново
            self.update()
            return
        k = float(self.bg.width()) / max(1.0, float(self.width()))
        rect = QRect(int(round(sel.x() * k)), int(round(sel.y() * k)),
                     max(1, int(round(sel.width() * k))), max(1, int(round(sel.height() * k))))
        img = self.bg.copy(rect).toImage()
        img.setDevicePixelRatio(1.0)
        self._finish(img)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape:
            self.cancel()

    def cancel(self):
        self._finish(None)

    def _finish(self, img):
        if self._finished:
            return
        self._finished = True
        self.hide()
        self.done.emit(img)
        self.close()


class ShotPrompt(QWidget):
    """Маленькое уведомление возле курсора: миниатюра скриншота, «Вставить скриншот?»
    и кнопки «Да» / «Нет». Не забирает фокус, чтобы вставка попала в то поле, куда кликнули."""
    yes_clicked = pyqtSignal()
    no_clicked = pyqtSignal()
    M = 4
    THUMB_W, THUMB_H = 92, 64
    BTN_W, BTN_H = 62, 28

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool | Qt.WindowType.WindowDoesNotAcceptFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.font_t = QFont("Segoe UI", 10)
        self.font_t.setBold(True)
        self.font_b = QFont("Segoe UI", 10)
        self.font_b.setBold(True)
        self.thumb = None
        self.title = ""
        self.resize(self.M * 2 + 12 + self.THUMB_W + 12 + 2 * self.BTN_W + 8 + 12,
                    self.M * 2 + 12 + self.THUMB_H + 12)
        x0 = self.M + 12 + self.THUMB_W + 12
        y0 = self.M + 12 + self.THUMB_H - self.BTN_H
        self._yes = QRectF(x0, y0, self.BTN_W, self.BTN_H)
        self._no = QRectF(x0 + self.BTN_W + 8, y0, self.BTN_W, self.BTN_H)

    def set_image(self, img, title=""):
        self.title = title
        pm = QPixmap.fromImage(img)
        self.thumb = pm.scaled(self.THUMB_W * 2, self.THUMB_H * 2, Qt.AspectRatioMode.KeepAspectRatio,
                               Qt.TransformationMode.SmoothTransformation)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        body = QRectF(self.M, self.M, self.width() - 2 * self.M, self.height() - 2 * self.M)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 40))
        p.drawRoundedRect(body.translated(1, 2), 10, 10)
        p.setPen(QPen(QColor(90, 90, 90), 2))
        p.setBrush(QColor(255, 255, 255, 247))
        p.drawRoundedRect(body, 10, 10)
        # миниатюра
        tx, ty = body.left() + 12, body.top() + 12
        box = QRectF(tx, ty, self.THUMB_W, self.THUMB_H)
        p.setPen(QPen(QColor(200, 200, 210), 1))
        p.setBrush(QColor(238, 238, 244))
        p.drawRoundedRect(box, 5, 5)
        if self.thumb is not None and not self.thumb.isNull():
            tw = self.thumb.width() / (self.thumb.devicePixelRatio() or 1.0)
            th = self.thumb.height() / (self.thumb.devicePixelRatio() or 1.0)
            s = min(self.THUMB_W / tw, self.THUMB_H / th)
            r = QRectF(0, 0, tw * s, th * s)
            r.moveCenter(box.center())
            p.drawPixmap(r, self.thumb, QRectF(0, 0, float(self.thumb.width()), float(self.thumb.height())))
        # текст и кнопки
        x0 = tx + self.THUMB_W + 12
        p.setFont(self.font_t)
        p.setPen(QColor(40, 40, 40))
        p.drawText(QRectF(x0, ty, 2 * self.BTN_W + 8, 36),
                   int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignTop)
                   | int(Qt.TextFlag.TextWordWrap), self.title or T("Вставить скриншот?"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setFont(self.font_b)
        for rect, color, label in ((self._yes, QColor(40, 160, 80), T("Да")),
                                   (self._no, QColor(150, 150, 150), T("Нет"))):
            p.setBrush(color)
            p.drawRoundedRect(rect, 8, 8)
            p.setPen(QColor(255, 255, 255))
            p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), label)
            p.setPen(Qt.PenStyle.NoPen)
        p.end()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position()
        if self._yes.contains(pos):
            self.yes_clicked.emit()
        elif self._no.contains(pos):
            self.no_clicked.emit()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._yes.contains(pos) or self._no.contains(pos):
            self.setCursor(Qt.CursorShape.PointingHandCursor)
        else:
            self.unsetCursor()


class _KeyHook:
    """Слушает нажатия клавиш и клики мыши во всех окнах (низкоуровневые хуки Windows,
    так же работает Punto Switcher). Хук только складывает события в очередь и сразу
    отдаёт управление — разбирает их уже сам питомец (см. _fix_poll). Ничего не
    пишется на диск."""

    def __init__(self):
        self.events = queue.SimpleQueue()
        self._thread = None
        self._caps = False
        # Пока вопрос «Перевести?» на экране, сюда кладётся окно, где печатали: первый Enter
        # в нём хук забирает себе (питомец исправляет текст), а не отдаёт программе.
        self.swallow_hwnd = 0
        self._enter_held = False
        self._enter_t = 0.0
        self.game_hwnd = 0      # окно полноэкранной игры: пока оно в фокусе, хук ничего не трогает
        self._ld_t = 0.0        # последнее нажатие левой кнопки (для двойного клика и «протяжки»)
        self._ld_x = 0
        self._ld_y = 0
        self._clicks = 0

    def start(self):
        if not IS_WINDOWS or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            self._caps = bool(_u32.GetKeyState(0x14) & 1)
            self._kb_proc = _HOOKPROC(self._on_keyboard)   # ссылки держим, иначе их съест сборщик мусора
            self._ms_proc = _HOOKPROC(self._on_mouse)
            hmod = _k32.GetModuleHandleW(None)
            kb = _u32.SetWindowsHookExW(13, self._kb_proc, hmod, 0)   # WH_KEYBOARD_LL
            if not kb:
                return
            _u32.SetWindowsHookExW(14, self._ms_proc, hmod, 0)         # WH_MOUSE_LL
            msg = wintypes.MSG()
            while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                _u32.TranslateMessage(ctypes.byref(msg))
                _u32.DispatchMessageW(ctypes.byref(msg))
        except Exception:  # noqa: BLE001
            pass

    def _swallow_enter(self, wparam):
        """True — этот Enter надо проглотить: его заберёт питомец. Срабатывает один раз
        на вопрос «Перевести?», так что второй Enter всегда доходит до программы."""
        now = time.monotonic()
        if wparam in (0x0100, 0x0104):                      # нажатие
            if self._enter_held and now - self._enter_t < 2.0:
                self._enter_t = now
                return True                                  # автоповтор того же нажатия
            self._enter_held = False
            hwnd = self.swallow_hwnd
            if not hwnd:
                return False
            for k in (0x10, 0x11, 0x12, 0x5B, 0x5C):         # Shift/Ctrl/Alt/Win — это не обычный Enter
                if _u32.GetAsyncKeyState(k) & 0x8000:
                    return False
            if _u32.GetForegroundWindow() != hwnd:
                return False
            self.swallow_hwnd = 0
            self._enter_held = True
            self._enter_t = now
            self.events.put(("enter",))
            return True
        if wparam in (0x0101, 0x0105) and self._enter_held:  # отпускание того же Enter
            self._enter_held = False
            return True
        return False

    def _in_game(self):
        gh = self.game_hwnd
        return bool(gh) and int(_u32.GetForegroundWindow() or 0) == gh

    def _on_keyboard(self, code, wparam, lparam):
        try:
            if code >= 0 and not self._enter_held and self._in_game():
                return _u32.CallNextHookEx(None, code, wparam, lparam)   # идёт игра: все клавиши ей
        except Exception:  # noqa: BLE001
            pass
        try:
            if code >= 0 and wparam in (0x0100, 0x0101, 0x0104, 0x0105):
                info = ctypes.cast(lparam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                if int(info.vkCode) == 0x0D and not (info.flags & 0x10) and self._swallow_enter(wparam):
                    return 1                                 # Enter не уходит дальше, в программу
        except Exception:  # noqa: BLE001
            pass
        try:
            if code >= 0 and wparam in (0x0100, 0x0104):   # WM_KEYDOWN, WM_SYSKEYDOWN
                info = ctypes.cast(lparam, ctypes.POINTER(_KBDLLHOOKSTRUCT)).contents
                vk = int(info.vkCode)
                if not (info.flags & 0x10):                # 0x10 = нажато программой, не человеком
                    if vk == 0x14:
                        self._caps = not self._caps
                    elif vk not in FIX_IGNORED_VKS:
                        self._push_key(vk)
        except Exception:  # noqa: BLE001
            pass
        return _u32.CallNextHookEx(None, code, wparam, lparam)

    def _push_key(self, vk):
        def down(k):
            return bool(_u32.GetAsyncKeyState(k) & 0x8000)
        mods = down(0x11) or down(0x12) or down(0x5B) or down(0x5C)   # Ctrl, Alt, Win
        hwnd = _u32.GetForegroundWindow() or 0
        pid = wintypes.DWORD(0)
        tid = _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)) if hwnd else 0
        layout = (_u32.GetKeyboardLayout(tid) & 0xFFFF) if tid else 0
        self.events.put(("k", vk, down(0x10), self._caps, mods, int(hwnd), int(pid.value), layout))

    def _on_mouse(self, code, wparam, lparam):
        if wparam == 0x0200:   # WM_MOUSEMOVE: движение не нужно — отдаём сразу, чтобы курсор не тормозил
            return _u32.CallNextHookEx(None, code, wparam, lparam)
        try:
            if code >= 0 and self._in_game():
                return _u32.CallNextHookEx(None, code, wparam, lparam)
        except Exception:  # noqa: BLE001
            pass
        try:
            if code >= 0 and wparam in (0x0201, 0x0202, 0x0204, 0x0207, 0x020B):   # нажатие / отпускание левой
                info = ctypes.cast(lparam, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
                if not (info.flags & 0x01):
                    x, y = int(info.pt.x), int(info.pt.y)
                    if wparam == 0x0202:               # левую отпустили: если тянули или кликнули дважды — выделение
                        if self._clicks >= 2 or max(abs(x - self._ld_x), abs(y - self._ld_y)) >= 8:
                            self.events.put(("sel", x, y))
                    else:
                        if wparam == 0x0201:
                            now = time.monotonic()
                            dbl = max(0.2, _u32.GetDoubleClickTime() / 1000.0)
                            if now - self._ld_t <= dbl and abs(x - self._ld_x) <= 6 and abs(y - self._ld_y) <= 6:
                                self._clicks += 1
                            else:
                                self._clicks = 1
                            self._ld_t, self._ld_x, self._ld_y = now, x, y
                        self.events.put(("m", x, y))
        except Exception:  # noqa: BLE001
            pass
        return _u32.CallNextHookEx(None, code, wparam, lparam)


class _HotkeySignal(QObject):
    """Фоновый поток сообщает окну питомца: нажали горячую клавишу."""
    fired = pyqtSignal()


class _CtrlSpaceHotkey:
    """Глобальная горячая клавиша Ctrl+Пробел (работает в любом окне).
    Windows отдаёт это сочетание только питомцу, другим программам оно не доходит."""

    def __init__(self, signal):
        self.sig = signal
        self._thread = None

    def start(self):
        if not IS_WINDOWS or self._thread is not None:
            return
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            # MOD_CONTROL | MOD_NOREPEAT, VK_SPACE
            if not _u32.RegisterHotKey(None, 1, 0x0002 | 0x4000, 0x20):
                return   # сочетание уже занято другой программой
            msg = wintypes.MSG()
            while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == 0x0312:   # WM_HOTKEY
                    self.sig.fired.emit()
        except Exception:  # noqa: BLE001
            pass


def _send_replace(erase, text):
    """В активном окне: стирает erase символов (Backspace) и печатает text.
    Буквы вводятся как Unicode, поэтому не зависят от текущей раскладки."""
    items = []

    def key(vk, scan, flags):
        inp = _INPUT()
        inp.type = 1   # INPUT_KEYBOARD
        inp.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
        items.append(inp)

    for _ in range(erase):
        key(0x08, 0, 0)
        key(0x08, 0, 0x0002)             # KEYEVENTF_KEYUP
    for ch in text:
        code = ord(ch)
        if code > 0xFFFF:
            continue
        key(0, code, 0x0004)             # KEYEVENTF_UNICODE
        key(0, code, 0x0004 | 0x0002)
    for i in range(0, len(items), 64):
        chunk = items[i:i + 64]
        arr = (_INPUT * len(chunk))(*chunk)
        _u32.SendInput(len(chunk), arr, ctypes.sizeof(_INPUT))


def _send_enter():
    """Нажимает Enter в активном окне (когда проглоченный Enter исправлять не пришлось)."""
    items = []
    for flags in (0, 0x0002):                                # нажать, отпустить
        inp = _INPUT()
        inp.type = 1
        inp.u.ki = _KEYBDINPUT(0x0D, 0, flags, 0, 0)
        items.append(inp)
    arr = (_INPUT * len(items))(*items)
    _u32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))


def _send_ctrl_c():
    """Нажимает Ctrl+C в активном окне (копирует выделенное)."""
    if not IS_WINDOWS:
        return
    items = []
    for vk, flags in ((0x11, 0), (0x43, 0), (0x43, 0x0002), (0x11, 0x0002)):
        inp = _INPUT()
        inp.type = 1
        inp.u.ki = _KEYBDINPUT(vk, 0, flags, 0, 0)
        items.append(inp)
    arr = (_INPUT * len(items))(*items)
    _u32.SendInput(len(items), arr, ctypes.sizeof(_INPUT))


def _send_text(text):
    """Печатает text в активном окне как Unicode (выделенный кусок при этом заменяется).
    Перенос строки — настоящий Enter."""
    items = []

    def key(vk, scan, flags):
        inp = _INPUT()
        inp.type = 1
        inp.u.ki = _KEYBDINPUT(vk, scan, flags, 0, 0)
        items.append(inp)

    for ch in text:
        if ch == "\r":
            continue
        if ch == "\n":
            key(0x0D, 0, 0)
            key(0x0D, 0, 0x0002)
            continue
        code = ord(ch)
        if code > 0xFFFF:
            continue
        key(0, code, 0x0004)
        key(0, code, 0x0004 | 0x0002)
    for i in range(0, len(items), 64):
        chunk = items[i:i + 64]
        arr = (_INPUT * len(chunk))(*chunk)
        _u32.SendInput(len(chunk), arr, ctypes.sizeof(_INPUT))


# окна консолей: там Ctrl+C = «прервать программу», поэтому выделение в них не читаем
_SEL_SKIP_CLASSES = frozenset(["ConsoleWindowClass", "CASCADIA_HOSTING_WINDOW_CLASS", "mintty",
                               "VirtualConsoleClass", "PuTTY"])


def _switch_layout(hwnd, lang):
    """Переключает раскладку в окне hwnd на русскую ("ru") или английскую ("en")."""
    hkl = 0
    n = _u32.GetKeyboardLayoutList(0, None)
    if n > 0:
        arr = (ctypes.c_size_t * n)()
        n = _u32.GetKeyboardLayoutList(n, arr)
        for h in arr[:n]:
            lid = h & 0xFFFF
            if (lang == "ru" and lid == 0x0419) or (lang == "en" and (lid & 0xFF) == 0x09):
                hkl = h
                break
    if not hkl:
        hkl = _u32.LoadKeyboardLayoutW("00000419" if lang == "ru" else "00000409", 0)
    if hkl:
        _u32.PostMessageW(hwnd, 0x0050, 0, hkl)   # WM_INPUTLANGCHANGEREQUEST
