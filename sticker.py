# Architectus — стикеры
# Copyright (C) 2026 erublazepro
# SPDX-License-Identifier: GPL-3.0-or-later
import io
import json
import math
import os
import random
import struct
import sys
import tempfile
import threading
import time
import traceback
import wave

from PyQt6.QtCore import (
    QEasingCurve,
    QEvent,
    QObject,
    QParallelAnimationGroup,
    QPoint,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    Qt,
    QTimer,
    QUrl,
    pyqtProperty,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QRadialGradient,
    QTransform,
)
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from PyQt6.QtWidgets import (
    QApplication,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

try:
    from PyQt6.QtMultimedia import QSoundEffect
except Exception:
    QSoundEffect = None


_ACTIVE_STICKERS: list["StylishSquareSticker"] = []
_STICKER_COUNTER = 0
_WAVE_TIMERS: list[QTimer] = []
_ACTIVE_TEAR_OVERLAYS: list["PaperTearOverlay"] = []
_SHARED_AUDIO: "StickerAudioEngine | None" = None
_GLOBAL_CLICK_FILTER: "GlobalClickConfirmFilter | None" = None
_APP_QUIT_HOOKED = False
_SINGLE_INSTANCE_SERVER: QLocalServer | None = None
_SINGLE_INSTANCE_LOCK_PATH: str | None = None
DEFAULT_STICKER_TEXT = "ERUBLAZEPRO"   # надпись нового стикера; при первом клике на правку стирается сама
_PERSIST = True      # сохранять стикеры в sticker_state.json и возвращать при запуске
_RESTORING = False
_SAVE_TIMER: "QTimer | None" = None
_PASTE_OFFER_HOOK = None   # питомец ставит сюда функцию: «двойной клик по стикеру — предложить вставить нарисованное»
_STANDALONE = False   # True только при запуске sticker.py отдельно; внутри питомца приложение не закрываем


def _clear_wave_timers() -> None:
    global _WAVE_TIMERS
    for timer in _WAVE_TIMERS:
        try:
            timer.stop()
            timer.deleteLater()
        except Exception:
            pass
    _WAVE_TIMERS = []


def _get_debug_log_path() -> str:
    base_dir = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_dir, "sticker_debug.log")


DEBUG_LOG_PATH = _get_debug_log_path()


def log_debug(message: str) -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    ms = int((time.monotonic() * 1000) % 1000)
    line = f"[{ts}.{ms:03d}] {message}\n"
    try:
        with open(DEBUG_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
            f.flush()
    except Exception:
        pass


def reset_debug_log() -> None:
    ts = time.strftime("%Y-%m-%d %H:%M:%S")
    header = (
        f"=== STICKER DEBUG LOG STARTED: {ts} ===\n"
        f"Python: {sys.version}\n"
        f"Executable: {sys.executable}\n"
        f"Platform: {sys.platform}\n"
        f"PID: {os.getpid()}\n"
        f"Script: {os.path.abspath(__file__)}\n"
        f"QtMultimedia QSoundEffect available: {QSoundEffect is not None}\n"
        f"{'=' * 48}\n"
    )
    try:
        with open(DEBUG_LOG_PATH, "w", encoding="utf-8") as f:
            f.write(header)
            f.flush()
    except Exception:
        pass


def _is_pid_running(pid: int) -> bool:
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            import ctypes

            kernel32 = ctypes.windll.kernel32
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            handle = kernel32.OpenProcess(
                PROCESS_QUERY_LIMITED_INFORMATION, False, pid
            )
            if not handle:
                return False
            try:
                exit_code = ctypes.c_ulong(0)
                if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return exit_code.value == STILL_ACTIVE
                return False
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except Exception:
        return False


def _instance_channel_name() -> str:
    norm_path = os.path.abspath(__file__).lower().replace("\\", "/")
    h = 2166136261
    for b in norm_path.encode("utf-8"):
        h ^= b
        h = (h * 16777619) & 0xFFFFFFFF
    return f"StylishSquareSticker_SingleInstance_{h:08x}"


def _release_single_instance() -> None:
    global _SINGLE_INSTANCE_SERVER, _SINGLE_INSTANCE_LOCK_PATH
    if _SINGLE_INSTANCE_SERVER is not None:
        try:
            _SINGLE_INSTANCE_SERVER.close()
        except Exception:
            pass
        _SINGLE_INSTANCE_SERVER = None
    if _SINGLE_INSTANCE_LOCK_PATH:
        try:
            if os.path.exists(_SINGLE_INSTANCE_LOCK_PATH):
                with open(_SINGLE_INSTANCE_LOCK_PATH, "r", encoding="utf-8") as f:
                    content = f.read().strip()
                if content == str(os.getpid()):
                    os.remove(_SINGLE_INSTANCE_LOCK_PATH)
        except Exception:
            pass
        _SINGLE_INSTANCE_LOCK_PATH = None


def _acquire_single_instance() -> bool:
    """
    Возвращает True, если это первый/единственный экземпляр.
    Если экземпляр уже запущен — возвращает False, чтобы повторный запуск сразу закрылся.
    """
    global _SINGLE_INSTANCE_SERVER, _SINGLE_INSTANCE_LOCK_PATH
    channel = _instance_channel_name()
    lock_path = os.path.join(tempfile.gettempdir(), f"{channel}.lock")

    if os.path.exists(lock_path):
        try:
            with open(lock_path, "r", encoding="utf-8") as f:
                raw_pid = f.read().strip()
            existing_pid = int(raw_pid) if raw_pid.isdigit() else 0
            if existing_pid and existing_pid != os.getpid() and _is_pid_running(existing_pid):
                log_debug(
                    f"Duplicate instance blocked by active lock PID={existing_pid}"
                )
                return False
        except Exception:
            pass

    probe = QLocalSocket()
    probe.connectToServer(channel)
    if probe.waitForConnected(250):
        probe.disconnectFromServer()
        probe.close()
        log_debug(f"Duplicate instance blocked by active QLocalServer '{channel}'")
        return False
    probe.close()

    QLocalServer.removeServer(channel)
    server = QLocalServer()
    if not server.listen(channel):
        log_debug(
            f"QLocalServer listen failed for '{channel}': {server.errorString()}"
        )
        return False

    try:
        with open(lock_path, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))
        _SINGLE_INSTANCE_LOCK_PATH = lock_path
    except Exception as exc:
        log_debug(f"Failed to write lock file '{lock_path}': {exc!r}")

    _SINGLE_INSTANCE_SERVER = server
    log_debug(f"Single instance acquired on channel '{channel}' (PID={os.getpid()})")
    return True


def _install_exception_hooks() -> None:
    def _handle_uncaught(exc_type, exc_value, exc_tb):
        tb_text = "".join(traceback.format_exception(exc_type, exc_value, exc_tb))
        log_debug(f"UNHANDLED EXCEPTION:\n{tb_text}")
        if sys.__excepthook__ is not None:
            try:
                sys.__excepthook__(exc_type, exc_value, exc_tb)
            except Exception:
                pass

    def _handle_thread_uncaught(args):
        tb_text = "".join(
            traceback.format_exception(args.exc_type, args.exc_value, args.exc_traceback)
        )
        log_debug(f"THREAD UNHANDLED EXCEPTION ({args.thread}):\n{tb_text}")

    sys.excepthook = _handle_uncaught
    threading.excepthook = _handle_thread_uncaught


def _synthesize_silence_wav_bytes(duration: float = 0.02) -> bytes:
    """Генерирует короткую тишину для очистки звукового буфера."""
    sample_rate = 22050
    num_samples = max(1, int(sample_rate * duration))
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)
        wav.writeframes(b"\x00\x00" * num_samples)
    return buf.getvalue()


def _synthesize_snap_click_wav_bytes() -> bytes:
    """Генерирует короткий 'магнитный щелчок' в формате WAV."""
    sample_rate = 44100
    duration = 0.026
    num_samples = int(sample_rate * duration)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)

        frames = bytearray()
        for i in range(num_samples):
            t = i / sample_rate
            env = math.exp(-t * 185.0)
            low_freq = 220.0 * math.exp(-t * 45.0) + 115.0
            body_wave = math.sin(2.0 * math.pi * low_freq * t)
            transient = (
                random.uniform(-1.0, 1.0) * 0.45
                + math.sin(2.0 * math.pi * 1700.0 * t) * 0.35
            ) * math.exp(-t * 370.0)

            sample = (body_wave * 0.65 + transient) * env * 0.75
            clamped = max(-1.0, min(1.0, sample))
            frames.extend(struct.pack("<h", int(clamped * 32767)))

        wav.writeframes(bytes(frames))

    return buf.getvalue()


def _synthesize_long_stretch_wav_bytes() -> bytes:
    """
    Генерирует длинный (4.5 сек) звук растягивания с медленно меняющимся натягом
    и плавным затуханием в конце (уровень громкости снижен до ~10%).
    """
    sample_rate = 22050
    duration = 4.50
    num_samples = int(sample_rate * duration)
    rng = random.Random(2026)

    buf = io.BytesIO()
    with wave.open(buf, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(sample_rate)

        frames = bytearray()
        phase_body = 0.0
        phase_overtone = 0.0
        phase_creep = 0.0
        lp1 = 0.0
        lp2 = 0.0

        attack_samples = int(sample_rate * 0.04)
        release_samples = int(sample_rate * 0.35)

        for i in range(num_samples):
            t = i / sample_rate

            slow_pull = (
                0.35
                + 0.45 * (math.sin(2.0 * math.pi * 0.22 * t - math.pi / 2.0) * 0.5 + 0.5)
                + 0.14 * math.sin(2.0 * math.pi * 0.57 * t + 0.7)
            )
            pull = max(0.05, min(1.0, slow_pull))

            freq_body = 105.0 + 130.0 * (pull ** 1.2)
            phase_body += 2.0 * math.pi * freq_body / sample_rate
            body = 0.78 * math.sin(phase_body) + 0.22 * math.sin(2.0 * phase_body)

            freq_over = 260.0 + 180.0 * pull + 14.0 * math.sin(2.0 * math.pi * 1.9 * t)
            phase_overtone += 2.0 * math.pi * freq_over / sample_rate
            overtone = 0.24 * (0.3 + 0.7 * pull) * math.sin(phase_overtone)

            freq_creep = 7.5 + 4.5 * math.sin(2.0 * math.pi * 0.41 * t)
            phase_creep += 2.0 * math.pi * freq_creep / sample_rate
            creep = 0.12 * math.sin(phase_creep)

            white = rng.uniform(-1.0, 1.0)
            lp1 = 0.90 * lp1 + 0.10 * white
            lp2 = 0.82 * lp2 + 0.18 * lp1
            rub = (lp1 - lp2) * 3.1 * (0.4 + 0.6 * pull)

            if i < attack_samples:
                env = i / attack_samples
            elif i > num_samples - release_samples:
                rem = (num_samples - 1 - i) / release_samples
                env = max(0.0, rem) ** 1.6
            else:
                env = 1.0

            breath = 0.82 + 0.18 * math.sin(2.0 * math.pi * 0.33 * t)
            sample = (body * 0.44 + overtone + rub + creep * 0.25) * 0.62 * env * breath * 0.10
            clamped = max(-1.0, min(1.0, sample))
            frames.extend(struct.pack("<h", int(clamped * 32767)))

        wav.writeframes(bytes(frames))

    return buf.getvalue()


class StickerAudioEngine:
    """Управляет щелчком прилипания и плавным звуком растягивания при изменении размера."""

    STRETCH_VOLUME = 0.10

    def __init__(self, parent: QObject | None = None) -> None:
        self._snap_effect = None
        self._stretch_effect = None
        self._snap_wav_path: str | None = None
        self._stretch_wav_path: str | None = None
        self._silence_wav_path: str | None = None
        self._snap_url: QUrl | None = None
        self._stretch_url: QUrl | None = None
        self._silence_url: QUrl | None = None
        self._last_snap_ms = 0
        self._is_stretching_sound = False
        self._using_winsound_stretch = False
        self._cleaned = False

        self._idle_timer = QTimer(parent)
        self._idle_timer.setSingleShot(True)
        self._idle_timer.setInterval(260)
        self._idle_timer.timeout.connect(self.stop_stretch_sound)

        self._snap_wav_path = self._write_temp_wav(_synthesize_snap_click_wav_bytes(), "snap")
        self._stretch_wav_path = self._write_temp_wav(
            _synthesize_long_stretch_wav_bytes(), "stretch_long"
        )
        self._silence_wav_path = self._write_temp_wav(
            _synthesize_silence_wav_bytes(), "silence"
        )

        if self._snap_wav_path:
            self._snap_url = QUrl.fromLocalFile(self._snap_wav_path)
        if self._stretch_wav_path:
            self._stretch_url = QUrl.fromLocalFile(self._stretch_wav_path)
        if self._silence_wav_path:
            self._silence_url = QUrl.fromLocalFile(self._silence_wav_path)

        if QSoundEffect is not None:
            try:
                if self._snap_url:
                    eff = QSoundEffect(parent)
                    eff.setSource(self._snap_url)
                    eff.setVolume(0.45)
                    self._snap_effect = eff
            except Exception as exc:
                log_debug(f"StickerAudioEngine snap QSoundEffect error: {exc!r}")

            try:
                if self._stretch_url:
                    seff = QSoundEffect(parent)
                    seff.setSource(self._stretch_url)
                    seff.setLoopCount(1)
                    seff.setVolume(self.STRETCH_VOLUME)
                    self._stretch_effect = seff
            except Exception as exc:
                log_debug(f"StickerAudioEngine stretch QSoundEffect error: {exc!r}")

    def _write_temp_wav(self, data: bytes, tag: str) -> str | None:
        try:
            tmp = tempfile.NamedTemporaryFile(prefix=f"sticker_{tag}_", suffix=".wav", delete=False)
            tmp.write(data)
            tmp.flush()
            tmp.close()
            log_debug(f"StickerAudioEngine: wrote {tag} wav -> {tmp.name}")
            return tmp.name
        except Exception as exc:
            log_debug(f"StickerAudioEngine temp wav error ({tag}): {exc!r}")
            return None

    def play_snap(self) -> None:
        self.stop_stretch_sound()

        now = int(time.monotonic() * 1000)
        if now - self._last_snap_ms < 60:
            return
        self._last_snap_ms = now

        if self._snap_effect is not None:
            try:
                if self._snap_effect.status() != QSoundEffect.Status.Error:
                    self._snap_effect.stop()
                    self._snap_effect.play()
                    return
            except Exception as exc:
                log_debug(f"play_snap QSoundEffect error: {exc!r}")

        if sys.platform == "win32" and self._snap_wav_path:
            try:
                import winsound

                winsound.PlaySound(
                    self._snap_wav_path,
                    winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT,
                )
            except Exception:
                pass

    def pulse_stretch_motion(self) -> None:
        """Запускает или продлевает звук растягивания без резких перезапусков при каждом пикселе."""
        self._idle_timer.start()

        if self._stretch_effect is not None and not self._using_winsound_stretch:
            try:
                if self._stretch_url and self._stretch_effect.source() != self._stretch_url:
                    self._stretch_effect.setSource(self._stretch_url)
                self._stretch_effect.setMuted(False)
                self._stretch_effect.setVolume(self.STRETCH_VOLUME)
            except Exception:
                pass

        if self._is_stretching_sound:
            if self._stretch_effect is not None and not self._using_winsound_stretch:
                try:
                    if (
                        self._stretch_effect.status() != QSoundEffect.Status.Error
                        and not self._stretch_effect.isPlaying()
                    ):
                        self._stretch_effect.play()
                except Exception:
                    pass
            return

        self._is_stretching_sound = True
        self._using_winsound_stretch = False

        if self._stretch_effect is not None:
            try:
                if self._stretch_effect.status() != QSoundEffect.Status.Error:
                    self._stretch_effect.stop()
                    self._stretch_effect.play()
                    return
            except Exception as exc:
                log_debug(f"pulse_stretch_motion QSoundEffect error: {exc!r}")

        if sys.platform == "win32" and self._stretch_wav_path:
            try:
                import winsound

                self._using_winsound_stretch = True
                winsound.PlaySound(
                    self._stretch_wav_path,
                    winsound.SND_FILENAME
                    | winsound.SND_ASYNC
                    | winsound.SND_LOOP
                    | winsound.SND_NODEFAULT,
                )
            except Exception:
                self._using_winsound_stretch = False

    def stop_stretch_sound(self) -> None:
        self._idle_timer.stop()
        was_playing = self._is_stretching_sound
        self._is_stretching_sound = False

        if self._stretch_effect is not None:
            try:
                self._stretch_effect.setMuted(True)
                self._stretch_effect.setVolume(0.0)
                self._stretch_effect.stop()
                if was_playing and self._silence_url:
                    self._stretch_effect.setSource(self._silence_url)
            except Exception:
                pass

        if self._using_winsound_stretch and sys.platform == "win32":
            self._using_winsound_stretch = False
            try:
                import winsound

                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass

    def cleanup(self) -> None:
        if self._cleaned:
            return
        self._cleaned = True
        _clear_wave_timers()
        self.stop_stretch_sound()
        for path in (self._snap_wav_path, self._stretch_wav_path, self._silence_wav_path):
            if path:
                try:
                    if os.path.exists(path):
                        os.remove(path)
                except Exception:
                    pass


def _get_shared_audio() -> StickerAudioEngine:
    global _SHARED_AUDIO
    if _SHARED_AUDIO is None:
        _SHARED_AUDIO = StickerAudioEngine()
    return _SHARED_AUDIO


class PaperTearOverlay(QWidget):
    """Динамичная анимация разрыва стикера на две половины с разлётом в стороны."""

    finished = pyqtSignal()

    def __init__(self, pixmap: QPixmap, target_rect: QRect) -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

        pad_x = max(110, int(target_rect.width() * 0.55))
        pad_y = max(80, int(target_rect.height() * 0.38))
        self._pixmap = pixmap
        self._tear_progress = 0.0
        self._finished_emitted = False

        self.setGeometry(
            target_rect.x() - pad_x,
            target_rect.y() - pad_y,
            target_rect.width() + pad_x * 2,
            target_rect.height() + pad_y * 2,
        )
        self._img_offset = QPointF(float(pad_x), float(pad_y))

        w = float(max(1, pixmap.width()))
        h = float(max(1, pixmap.height()))
        mid_x = w * 0.5
        steps = 22
        rng = random.Random(int(time.monotonic() * 10000) & 0xFFFF)
        self._seam_points: list[QPointF] = []
        for i in range(steps + 1):
            t = i / steps
            y = t * h
            if i == 0 or i == steps:
                tooth = 0.0
            else:
                sign = 1.0 if (i % 2 == 0) else -1.0
                tooth = sign * rng.uniform(3.5, 11.0)
            self._seam_points.append(QPointF(mid_x + tooth, y))

        self._anim = QPropertyAnimation(self, b"tearProgress", self)
        self._anim.setDuration(460)
        self._anim.setStartValue(0.0)
        self._anim.setEndValue(1.0)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.finished.connect(self._on_anim_finished)

        self._safety_timer = QTimer(self)
        self._safety_timer.setSingleShot(True)
        self._safety_timer.setInterval(700)
        self._safety_timer.timeout.connect(self._on_anim_finished)

    def get_tear_progress(self) -> float:
        return self._tear_progress

    def set_tear_progress(self, value: float) -> None:
        self._tear_progress = max(0.0, min(1.0, float(value)))
        self.update()

    tearProgress = pyqtProperty(float, fget=get_tear_progress, fset=set_tear_progress)

    def start(self) -> None:
        _ACTIVE_TEAR_OVERLAYS.append(self)
        self.show()
        self._safety_timer.start()
        self._anim.start()

    def _on_anim_finished(self) -> None:
        if self._finished_emitted:
            return
        self._finished_emitted = True
        try:
            self._safety_timer.stop()
            self._anim.stop()
        except Exception:
            pass
        self.hide()
        if self in _ACTIVE_TEAR_OVERLAYS:
            _ACTIVE_TEAR_OVERLAYS.remove(self)
        self.finished.emit()
        self.deleteLater()

    def _left_clip_path(self) -> QPainterPath:
        w = float(self._pixmap.width())
        h = float(self._pixmap.height())
        poly = QPolygonF()
        poly.append(QPointF(-8.0, -8.0))
        for pt in self._seam_points:
            poly.append(pt)
        poly.append(QPointF(-8.0, h + 8.0))
        path = QPainterPath()
        path.addPolygon(poly)
        path.closeSubpath()
        return path

    def _right_clip_path(self) -> QPainterPath:
        w = float(self._pixmap.width())
        h = float(self._pixmap.height())
        poly = QPolygonF()
        poly.append(QPointF(w + 8.0, -8.0))
        for pt in reversed(self._seam_points):
            poly.append(pt)
        poly.append(QPointF(w + 8.0, h + 8.0))
        path = QPainterPath()
        path.addPolygon(poly)
        path.closeSubpath()
        return path

    def paintEvent(self, _event) -> None:
        if self._pixmap.isNull():
            return

        p = self._tear_progress
        w = float(self._pixmap.width())
        h = float(self._pixmap.height())

        if p < 0.28:
            rip_t = p / 0.28
            fly_t = 0.0
        else:
            rip_t = 1.0
            fly_t = (p - 0.28) / 0.72

        ease_fly = fly_t ** 1.35
        alpha_factor = 1.0 if p < 0.42 else max(0.0, 1.0 - ((p - 0.42) / 0.58) ** 1.3)
        if alpha_factor <= 0.01:
            return

        spread_x = rip_t * max(12.0, w * 0.06) + ease_fly * max(85.0, w * 0.44)
        left_dy = -rip_t * 5.0 - ease_fly * 26.0
        right_dy = rip_t * 5.0 + ease_fly * 30.0
        left_angle = -rip_t * 3.0 - ease_fly * 16.0
        right_angle = rip_t * 3.0 + ease_fly * 15.0
        scale_factor = 1.0 - ease_fly * 0.12

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        painter.setOpacity(alpha_factor)

        left_cx = self._img_offset.x() + w * 0.25 - spread_x
        left_cy = self._img_offset.y() + h * 0.5 + left_dy
        left_tr = QTransform()
        left_tr.translate(left_cx, left_cy)
        left_tr.rotate(left_angle)
        left_tr.scale(scale_factor, scale_factor)
        left_tr.translate(-w * 0.25, -h * 0.5)

        painter.save()
        painter.setTransform(left_tr)
        painter.setClipPath(self._left_clip_path())
        painter.drawPixmap(0, 0, self._pixmap)
        painter.restore()

        right_cx = self._img_offset.x() + w * 0.75 + spread_x
        right_cy = self._img_offset.y() + h * 0.5 + right_dy
        right_tr = QTransform()
        right_tr.translate(right_cx, right_cy)
        right_tr.rotate(right_angle)
        right_tr.scale(scale_factor, scale_factor)
        right_tr.translate(-w * 0.75, -h * 0.5)

        painter.save()
        painter.setTransform(right_tr)
        painter.setClipPath(self._right_clip_path())
        painter.drawPixmap(0, 0, self._pixmap)
        painter.restore()


def get_marker_font(size: int = 16, bold: bool = True) -> QFont:
    preferred = [
        "Comic Sans MS",
        "MV Boli",
        "Segoe Print",
        "Bradley Hand",
        "Chalkboard SE",
        "Ink Free",
    ]
    available = set(QFontDatabase.families())
    chosen = next((name for name in preferred if name in available), "Comic Sans MS")

    font = QFont(chosen, size)
    font.setBold(bold)
    if chosen not in available:
        font.setStyleHint(QFont.StyleHint.Cursive)
    return font


def fit_marker_font_size(
    text: str,
    width: int,
    height: int,
    max_size: int = 20,
    min_size: int = 8,
    bold: bool = True,
) -> int:
    clean = text.strip()
    if not clean:
        return max_size

    w = max(20, width - 14)
    h = max(20, height - 14)
    box = QRectF(0.0, 0.0, float(w), float(h * 2))

    for size in range(max_size, min_size - 1, -1):
        font = get_marker_font(size, bold=bold)
        metrics = QFontMetricsF(font)
        bounding = metrics.boundingRect(
            box,
            int(Qt.TextFlag.TextWordWrap | Qt.AlignmentFlag.AlignHCenter),
            clean,
        )
        if bounding.width() <= w and bounding.height() <= h:
            return size

    return min_size


class GlobalClickConfirmFilter(QObject):
    """Единый фильтр кликов: завершает редактирование текста при клике вне редактора активного стикера."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

    def eventFilter(self, _obj, event) -> bool:
        if event.type() == QEvent.Type.MouseButtonPress:
            try:
                global_pos = event.globalPosition().toPoint()
                for sticker in list(_ACTIVE_STICKERS):
                    if sticker._is_editing and not sticker._is_closing_anim:
                        editor_top_left = sticker.editor.mapToGlobal(QPoint(0, 0))
                        editor_rect = QRect(editor_top_left, sticker.editor.size())
                        if not editor_rect.contains(global_pos):
                            sticker.finish_editing()
            except Exception as exc:
                log_debug(f"GlobalClickConfirmFilter error: {exc!r}")
        return False


STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sticker_state.json")


def _collect_state() -> list[dict]:
    items = []
    for st in list(_ACTIVE_STICKERS):
        if st._is_closing_anim:
            continue
        try:
            g = st.geometry()
            text = st.editor.toPlainText() if st._is_editing else st.content_label.text()
            items.append(
                {
                    "title": st._title_text,
                    "text": text,
                    "x": g.x(),
                    "y": g.y(),
                    "w": g.width(),
                    "h": g.height(),
                    "bg_top": st.bg_top.name(),
                    "bg_bottom": st.bg_bottom.name(),
                    "text_color": st.text_color.name(),
                    "opacity": float(st.sticker_opacity),
                    "image": st._image_path,
                }
            )
        except Exception as exc:
            log_debug(f"_collect_state error: {exc!r}")
    return items


def _save_state_now() -> None:
    if not _PERSIST or _RESTORING:
        return
    try:
        data = {"version": 1, "stickers": _collect_state()}
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, STATE_PATH)
    except Exception as exc:
        log_debug(f"_save_state_now error: {exc!r}")


def schedule_state_save() -> None:
    """Сохранение с небольшой задержкой — чтобы не писать файл на каждый пиксель перетаскивания."""
    global _SAVE_TIMER
    if not _PERSIST or _RESTORING:
        return
    try:
        if _SAVE_TIMER is None:
            _SAVE_TIMER = QTimer()
            _SAVE_TIMER.setSingleShot(True)
            _SAVE_TIMER.setInterval(400)
            _SAVE_TIMER.timeout.connect(_save_state_now)
        _SAVE_TIMER.start()
    except Exception as exc:
        log_debug(f"schedule_state_save error: {exc!r}")


def _fit_rect_on_screens(rect: QRect) -> QRect:
    """Если сохранённое место сейчас вне экранов (монитор отключили) — вернуть стикер на основной экран."""
    screens = QApplication.screens()
    for sc in screens:
        if sc.availableGeometry().intersects(rect):
            inter = sc.availableGeometry().intersected(rect)
            if inter.width() >= 40 and inter.height() >= 40:
                return rect
    prim = QApplication.primaryScreen()
    if prim is None:
        return rect
    avail = prim.availableGeometry()
    w = min(rect.width(), avail.width())
    h = min(rect.height(), avail.height())
    x = max(avail.left(), min(rect.x(), avail.right() - w + 1))
    y = max(avail.top(), min(rect.y(), avail.bottom() - h + 1))
    return QRect(x, y, w, h)


def restore_saved_stickers() -> int:
    """Вернуть стикеры, которые были на экране при прошлом выключении. Нет файла / пусто — ничего не делает."""
    global _RESTORING
    if not _PERSIST or not os.path.exists(STATE_PATH):
        return 0
    try:
        with open(STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        items = data.get("stickers", [])
    except Exception as exc:
        log_debug(f"restore_saved_stickers: bad state file: {exc!r}")
        try:
            os.replace(STATE_PATH, STATE_PATH + ".bad")
        except Exception:
            pass
        return 0
    count = 0
    _RESTORING = True
    try:
        for it in items:
            try:
                img_path = str(it.get("image", "") or "")
                if img_path and not os.path.isfile(img_path):
                    continue            # файл рисунка удалили — этот стикер не возвращаем
                st = StylishSquareSticker(
                    title=str(it.get("title", "СТИКЕР")),
                    body=str(it.get("text", " ")) or " ",
                )
                st.set_sticker_colors(QColor(it.get("bg_top", "#1c212b")), QColor(it.get("bg_bottom", "#12161e")))
                st.set_text_color(QColor(it.get("text_color", "#FFF3D6")))
                st.set_sticker_opacity(float(it.get("opacity", 0.96)))
                w = max(StylishSquareSticker.MIN_SIZE, int(it.get("w", 230)))
                h = max(StylishSquareSticker.MIN_SIZE, int(it.get("h", 230)))
                rect = _fit_rect_on_screens(QRect(int(it.get("x", 100)), int(it.get("y", 100)), w, h))
                if img_path:
                    st.set_image(img_path)
                st.show_restored(rect)
                count += 1
            except Exception:
                log_debug(f"restore_saved_stickers item error:\n{traceback.format_exc()}")
    finally:
        _RESTORING = False
    _save_state_now()
    log_debug(f"restore_saved_stickers: restored {count}")
    return count



def _is_dark_pixmap(pm: QPixmap) -> bool:
    """Рисунок в среднем тёмный (учитывая прозрачность)?"""
    img = pm.toImage().convertToFormat(QImage.Format.Format_ARGB32)
    iw, ih = img.width(), img.height()
    total = 0.0
    weight = 0.0
    step = max(1, min(iw, ih) // 64)
    for yy in range(0, ih, step):
        for xx in range(0, iw, step):
            col = QColor.fromRgba(img.pixel(xx, yy))
            a = col.alphaF()
            if a > 0.05:
                total += (0.299 * col.red() + 0.587 * col.green() + 0.114 * col.blue()) * a
                weight += a
    return weight > 0 and (total / weight) < 110


def create_image_sticker(path: str, topleft: QPoint | None = None) -> bool:
    """Стикер с рисунком из нотатки (PNG без фона). topleft — где поставить (иначе по центру экрана)."""
    pm = QPixmap(path)
    if pm.isNull():
        return False
    iw, ih = pm.width(), pm.height()
    k = min(1.0, 300.0 / max(1, iw), 300.0 / max(1, ih))
    sw, sh = int(iw * k), int(ih * k)
    w = max(StylishSquareSticker.MIN_SIZE, sw + 44)
    h = max(StylishSquareSticker.MIN_SIZE, sh + 104)

    st = StylishSquareSticker(title="РИСУНОК", body=" ")
    # тёмный рисунок на тёмной карточке не видно — для тёмных рисунков берём светлую карточку
    if _is_dark_pixmap(pm):
        st.set_sticker_colors(QColor("#D5DAE2"), QColor("#BCC3CE"))

    if topleft is not None:
        rect = QRect(topleft.x(), topleft.y(), w, h)
    else:
        scr = QApplication.primaryScreen().availableGeometry()
        rect = QRect(scr.x() + (scr.width() - w) // 2, scr.y() + (scr.height() - h) // 2, w, h)
    rect = _fit_rect_on_screens(rect)
    st.set_image(path)
    st.show_restored(rect)
    schedule_state_save()
    return True


_CLICK_POLL_TIMER: "QTimer | None" = None
_CLICK_POLL_PREV_DOWN = False


def _left_button_down() -> bool:
    """Зажата ли левая кнопка мыши прямо сейчас — в любом окне и на рабочем столе."""
    if sys.platform == "win32":
        try:
            import ctypes

            swapped = bool(ctypes.windll.user32.GetSystemMetrics(23))   # кнопки мыши поменяны местами
            vk = 0x02 if swapped else 0x01
            return bool(ctypes.windll.user32.GetAsyncKeyState(vk) & 0x8000)
        except Exception:
            pass
    return bool(QApplication.mouseButtons() & Qt.MouseButton.LeftButton)


def _click_poll_tick() -> None:
    """Пока какой-то стикер в режиме правки: клик ЛКМ где угодно вне поля текста подтверждает написанное."""
    global _CLICK_POLL_PREV_DOWN
    down = _left_button_down()
    pressed_now = down and not _CLICK_POLL_PREV_DOWN
    _CLICK_POLL_PREV_DOWN = down
    editing = [s for s in list(_ACTIVE_STICKERS) if s._is_editing and not s._is_closing_anim]
    if pressed_now:
        pos = QCursor.pos()
        for st in editing:
            try:
                rect = QRect(st.editor.mapToGlobal(QPoint(0, 0)), st.editor.size())
                if not rect.contains(pos):
                    st.finish_editing()
            except Exception as exc:
                log_debug(f"_click_poll_tick error: {exc!r}")
    if not any(s._is_editing for s in list(_ACTIVE_STICKERS)) and _CLICK_POLL_TIMER is not None:
        _CLICK_POLL_TIMER.stop()


def _ensure_click_poll() -> None:
    global _CLICK_POLL_TIMER, _CLICK_POLL_PREV_DOWN
    try:
        if _CLICK_POLL_TIMER is None:
            _CLICK_POLL_TIMER = QTimer()
            _CLICK_POLL_TIMER.setInterval(30)
            _CLICK_POLL_TIMER.timeout.connect(_click_poll_tick)
        _CLICK_POLL_PREV_DOWN = _left_button_down()     # клик, которым открыли правку, не считается
        if not _CLICK_POLL_TIMER.isActive():
            _CLICK_POLL_TIMER.start()
    except Exception as exc:
        log_debug(f"_ensure_click_poll error: {exc!r}")


def _on_app_about_to_quit() -> None:
    _save_state_now()
    _get_shared_audio().cleanup()
    _release_single_instance()


def _ensure_global_click_filter(app_instance: QApplication) -> None:
    global _GLOBAL_CLICK_FILTER, _APP_QUIT_HOOKED
    if _GLOBAL_CLICK_FILTER is None:
        _GLOBAL_CLICK_FILTER = GlobalClickConfirmFilter(app_instance)
        app_instance.installEventFilter(_GLOBAL_CLICK_FILTER)
    if not _APP_QUIT_HOOKED:
        _APP_QUIT_HOOKED = True
        app_instance.aboutToQuit.connect(_on_app_about_to_quit)


class CenteredMarkerEditor(QTextEdit):
    def __init__(self, parent: "StylishSquareSticker") -> None:
        super().__init__(parent)
        self.sticker = parent
        self._updating_layout = False

        self.setFrameShape(QTextEdit.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFont(get_marker_font(16, bold=True))
        self.apply_text_color(self.sticker.text_color)
        self.textChanged.connect(self.refresh_layout)

    def apply_text_color(self, color: QColor) -> None:
        self.setStyleSheet(
            f"""
            QTextEdit {{
                background-color: rgba(255, 255, 255, 10);
                color: {color.name()};
                border: 1px dashed rgba(255, 140, 66, 130);
                border-radius: 10px;
                padding: 4px;
                selection-background-color: rgba(255, 140, 66, 140);
                selection-color: #FFFFFF;
            }}
            """
        )

    def refresh_layout(self) -> None:
        if self._updating_layout:
            return
        self._updating_layout = True
        try:
            vp_w = max(20, self.viewport().width())
            vp_h = max(20, self.viewport().height())
            text = self.toPlainText()

            fitted_size = fit_marker_font_size(text, vp_w, vp_h, max_size=20, min_size=8)
            if self.font().pointSize() != fitted_size:
                self.setFont(get_marker_font(fitted_size, bold=True))

            cursor = self.textCursor()
            old_pos = cursor.position()
            block_fmt = cursor.blockFormat()
            block_fmt.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            cursor.select(cursor.SelectionType.Document)
            cursor.mergeBlockFormat(block_fmt)
            cursor.clearSelection()
            cursor.setPosition(min(old_pos, len(text)))
            self.setTextCursor(cursor)

            self.document().setTextWidth(float(vp_w))
            doc_h = self.document().size().height()
            top_pad = max(2, int((vp_h - doc_h) / 2))
            self.setViewportMargins(0, top_pad, 0, 2)
        except Exception as exc:
            log_debug(f"CenteredMarkerEditor.refresh_layout error: {exc!r}")
        finally:
            self._updating_layout = False

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        QTimer.singleShot(0, self.refresh_layout)


class StickerSettingsPopup(QWidget):
    STICKER_PALETTE = [
        ("#1C212B", "#12161E"),
        ("#2B2118", "#1A130D"),
        ("#16262E", "#0D171C"),
        ("#2A1926", "#180E16"),
        ("#2E2A14", "#1A170B"),
        ("#2D333B", "#1C2128"),
    ]

    TEXT_PALETTE = [
        "#FFF3D6",
        "#FF9E44",
        "#7CE8A6",
        "#7CC6FE",
        "#FF758F",
        "#FFFFFF",
    ]

    def __init__(self, sticker: "StylishSquareSticker") -> None:
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool,
        )
        self.sticker = sticker
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setFixedWidth(236)
        self._build_ui()

    def _build_ui(self) -> None:
        card = QFrame(self)
        card.setStyleSheet(
            """
            QFrame {
                background-color: #161B24;
                border: 1px solid rgba(255, 140, 66, 170);
                border-radius: 14px;
            }
            QLabel {
                color: #DCE3EC;
                border: none;
                background: transparent;
            }
            """
        )

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(card)

        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(8)

        title = QLabel("НАСТРОЙКИ СТИКЕРА")
        title.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
        title.setStyleSheet("color: #FF8C42; letter-spacing: 0.8px;")
        layout.addWidget(title)

        bg_lbl = QLabel("Цвет стикера")
        bg_lbl.setFont(QFont("Segoe UI", 9))
        layout.addWidget(bg_lbl)

        bg_row = QHBoxLayout()
        bg_row.setSpacing(6)
        for c_top, c_bot in self.STICKER_PALETTE:
            btn = QPushButton()
            btn.setFixedSize(26, 26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background: qlineargradient(x1:0, y1:0, x2:1, y2:1, stop:0 {c_top}, stop:1 {c_bot});
                    border: 1.5px solid rgba(255, 255, 255, 65);
                    border-radius: 7px;
                }}
                QPushButton:hover {{
                    border: 2px solid #FF8C42;
                }}
                """
            )
            btn.clicked.connect(
                lambda _checked=False, top=c_top, bot=c_bot: self.sticker.set_sticker_colors(
                    QColor(top), QColor(bot)
                )
            )
            bg_row.addWidget(btn)
        layout.addLayout(bg_row)

        txt_lbl = QLabel("Цвет текста")
        txt_lbl.setFont(QFont("Segoe UI", 9))
        layout.addWidget(txt_lbl)

        txt_row = QHBoxLayout()
        txt_row.setSpacing(6)
        for hex_col in self.TEXT_PALETTE:
            btn = QPushButton()
            btn.setFixedSize(26, 26)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setStyleSheet(
                f"""
                QPushButton {{
                    background-color: {hex_col};
                    border: 1.5px solid rgba(255, 255, 255, 80);
                    border-radius: 13px;
                }}
                QPushButton:hover {{
                    border: 2px solid #FF8C42;
                }}
                """
            )
            btn.clicked.connect(
                lambda _checked=False, col=hex_col: self.sticker.set_text_color(QColor(col))
            )
            txt_row.addWidget(btn)
        layout.addLayout(txt_row)

        op_header = QHBoxLayout()
        op_lbl = QLabel("Прозрачность")
        op_lbl.setFont(QFont("Segoe UI", 9))
        self.op_val_lbl = QLabel(f"{int(self.sticker.sticker_opacity * 100)}%")
        self.op_val_lbl.setFont(QFont("Consolas", 8))
        self.op_val_lbl.setStyleSheet("color: #9FB0C4;")
        op_header.addWidget(op_lbl)
        op_header.addStretch()
        op_header.addWidget(self.op_val_lbl)
        layout.addLayout(op_header)

        self.opacity_slider = QSlider(Qt.Orientation.Horizontal)
        self.opacity_slider.setRange(25, 100)
        self.opacity_slider.setValue(int(self.sticker.sticker_opacity * 100))
        self.opacity_slider.setCursor(Qt.CursorShape.PointingHandCursor)
        self.opacity_slider.setStyleSheet(
            """
            QSlider::groove:horizontal {
                height: 5px;
                background: rgba(255, 255, 255, 28);
                border-radius: 2px;
            }
            QSlider::handle:horizontal {
                background: #FF8C42;
                width: 14px;
                height: 14px;
                margin: -5px 0;
                border-radius: 7px;
            }
            """
        )
        self.opacity_slider.valueChanged.connect(self._on_opacity_changed)
        layout.addWidget(self.opacity_slider)

    def _on_opacity_changed(self, value: int) -> None:
        self.op_val_lbl.setText(f"{value}%")
        self.sticker.set_sticker_opacity(value / 100.0)


class StylishSquareSticker(QWidget):
    CORNER_MARGIN = 16
    MIN_SIZE = 140
    SNAP_DISTANCE = 14
    STICKER_SNAP_DISTANCE = 8
    STICKER_RELEASE_DISTANCE = 18
    PLANE_MIN_OVERLAP = 36

    def __init__(
        self,
        title: str = "ЗАМЕТКА",
        body: str = DEFAULT_STICKER_TEXT,
        spawn_centered: bool = False,
        shared_audio: StickerAudioEngine | None = None,
    ) -> None:
        super().__init__()
        global _STICKER_COUNTER
        _STICKER_COUNTER += 1
        self.sticker_id = _STICKER_COUNTER
        self._spawn_centered = spawn_centered

        log_debug(f"StylishSquareSticker.__init__ started (id={self.sticker_id})")
        self.sticker_size = 230
        self._drag_pos: QPoint | None = None
        self._resize_corner: str | None = None
        self._resize_start_global: QPoint | None = None
        self._resize_start_geom: QRect | None = None
        self._last_resize_global: QPoint | None = None
        self._active_snap_edges: set[str] = set()
        self._active_sticker_snaps: set[tuple[int, str]] = set()
        self._is_editing = False
        self._is_closing_anim = False

        self._snap_glow = 0.0
        self._pulse_progress = 0.0
        self._pulse_dir = "radial"
        self._pulse_origin: QPointF | None = None
        self._relay_fired = False
        self._pulse_visited: set[int] = set()

        self.audio = shared_audio if shared_audio is not None else _get_shared_audio()

        self.bg_top = QColor(28, 33, 43)
        self.bg_bottom = QColor(18, 22, 30)
        self.text_color = QColor("#FFF3D6")
        self.sticker_opacity = 0.96

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setMouseTracking(True)
        self.setMinimumSize(self.MIN_SIZE, self.MIN_SIZE)
        self.resize(self.sticker_size, self.sticker_size)

        self.opacity_effect = QGraphicsOpacityEffect(self)
        self.opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self.opacity_effect)

        self._build_ui(title, body)
        self._setup_animations()
        self.settings_popup = StickerSettingsPopup(self)

        _ACTIVE_STICKERS.append(self)

        app_instance = QApplication.instance()
        if isinstance(app_instance, QApplication):
            _ensure_global_click_filter(app_instance)

        log_debug(f"StylishSquareSticker.__init__ completed (id={self.sticker_id})")

    def get_snap_glow(self) -> float:
        return self._snap_glow

    def set_snap_glow(self, value: float) -> None:
        self._snap_glow = max(0.0, min(1.0, float(value)))
        self.update()

    snapGlow = pyqtProperty(float, fget=get_snap_glow, fset=set_snap_glow)

    def get_pulse_progress(self) -> float:
        return self._pulse_progress

    def set_pulse_progress(self, value: float) -> None:
        self._pulse_progress = max(0.0, min(1.0, float(value)))
        if (
            not self._relay_fired
            and self._pulse_progress >= 0.68
            and self._pulse_dir in ("left", "right", "up", "down")
        ):
            self._relay_fired = True
            self._relay_pulse_further()
        self.update()

    pulseProgress = pyqtProperty(float, fget=get_pulse_progress, fset=set_pulse_progress)

    def _trigger_snap_glow(self) -> None:
        self._pulse_dir = "radial"
        self._pulse_origin = None
        self._pulse_progress = 0.0
        self._relay_fired = True
        self.pulse_anim.stop()
        self.snap_glow_anim.stop()
        self.snap_glow_anim.setKeyValueAt(0.0, 0.0)
        self.snap_glow_anim.setKeyValueAt(0.32, 1.0)
        self.snap_glow_anim.setKeyValueAt(1.0, 0.0)
        self.snap_glow_anim.start()

    def start_directional_pulse(
        self,
        direction: str,
        origin_local: QPointF | None = None,
        visited_ids: set[int] | None = None,
    ) -> None:
        if self._is_closing_anim or not self.isVisible():
            return

        if visited_ids is None:
            visited_ids = set()
        visited_ids.add(self.sticker_id)
        self._pulse_visited = visited_ids

        self._pulse_dir = direction
        self._pulse_origin = origin_local
        self._pulse_progress = 0.0
        self._relay_fired = False

        self.snap_glow_anim.stop()
        self._snap_glow = 0.0
        self.pulse_anim.stop()
        self.pulse_anim.setStartValue(0.0)
        self.pulse_anim.setEndValue(1.0)
        self.pulse_anim.start()

    def _relay_pulse_further(self) -> None:
        visited = self._pulse_visited
        direction = self._pulse_dir
        flush_tol = 3

        x1, y1, w1, h1 = self.x(), self.y(), self.width(), self.height()

        for candidate in _ACTIVE_STICKERS:
            if (
                candidate is self
                or candidate._is_closing_anim
                or not candidate.isVisible()
                or candidate.sticker_id in visited
            ):
                continue

            x2, y2, w2, h2 = candidate.x(), candidate.y(), candidate.width(), candidate.height()
            horiz_overlap = min(x1 + w1, x2 + w2) - max(x1, x2) >= self.PLANE_MIN_OVERLAP
            vert_overlap = min(y1 + h1, y2 + h2) - max(y1, y2) >= self.PLANE_MIN_OVERLAP

            if direction == "left" and vert_overlap and abs((x2 + w2) - x1) <= flush_tol:
                ov_top = max(y1, y2)
                ov_bot = min(y1 + h1, y2 + h2)
                seam_y = ((ov_top + ov_bot) * 0.5) - y2
                candidate.start_directional_pulse(
                    "left", QPointF(float(w2), float(seam_y)), visited
                )

            elif direction == "right" and vert_overlap and abs(x2 - (x1 + w1)) <= flush_tol:
                ov_top = max(y1, y2)
                ov_bot = min(y1 + h1, y2 + h2)
                seam_y = ((ov_top + ov_bot) * 0.5) - y2
                candidate.start_directional_pulse(
                    "right", QPointF(0.0, float(seam_y)), visited
                )

            elif direction == "up" and horiz_overlap and abs((y2 + h2) - y1) <= flush_tol:
                ov_left = max(x1, x2)
                ov_right = min(x1 + w1, x2 + w2)
                seam_x = ((ov_left + ov_right) * 0.5) - x2
                candidate.start_directional_pulse(
                    "up", QPointF(float(seam_x), float(h2)), visited
                )

            elif direction == "down" and horiz_overlap and abs(y2 - (y1 + h1)) <= flush_tol:
                ov_left = max(x1, x2)
                ov_right = min(x1 + w1, x2 + w2)
                seam_x = ((ov_left + ov_right) * 0.5) - x2
                candidate.start_directional_pulse(
                    "down", QPointF(float(seam_x), 0.0), visited
                )

    def _emit_seam_impulses(
        self, peer: "StylishSquareSticker", snap_kind: str
    ) -> None:
        _clear_wave_timers()
        visited: set[int] = {self.sticker_id, peer.sticker_id}

        x1, y1, w1, h1 = self.x(), self.y(), self.width(), self.height()
        x2, y2, w2, h2 = peer.x(), peer.y(), peer.width(), peer.height()

        if snap_kind == "side_left":
            ov_top = max(y1, y2)
            ov_bot = min(y1 + h1, y2 + h2)
            seam_y_self = ((ov_top + ov_bot) * 0.5) - y1 if ov_bot > ov_top else h1 * 0.5
            seam_y_peer = ((ov_top + ov_bot) * 0.5) - y2 if ov_bot > ov_top else h2 * 0.5

            self.start_directional_pulse("left", QPointF(float(w1), float(seam_y_self)), visited)
            peer.start_directional_pulse("right", QPointF(0.0, float(seam_y_peer)), visited)

        elif snap_kind == "side_right":
            ov_top = max(y1, y2)
            ov_bot = min(y1 + h1, y2 + h2)
            seam_y_self = ((ov_top + ov_bot) * 0.5) - y1 if ov_bot > ov_top else h1 * 0.5
            seam_y_peer = ((ov_top + ov_bot) * 0.5) - y2 if ov_bot > ov_top else h2 * 0.5

            self.start_directional_pulse("right", QPointF(0.0, float(seam_y_self)), visited)
            peer.start_directional_pulse("left", QPointF(float(w2), float(seam_y_peer)), visited)

        elif snap_kind == "stack_top":
            ov_left = max(x1, x2)
            ov_right = min(x1 + w1, x2 + w2)
            seam_x_self = ((ov_left + ov_right) * 0.5) - x1 if ov_right > ov_left else w1 * 0.5
            seam_x_peer = ((ov_left + ov_right) * 0.5) - x2 if ov_right > ov_left else w2 * 0.5

            self.start_directional_pulse("up", QPointF(float(seam_x_self), float(h1)), visited)
            peer.start_directional_pulse("down", QPointF(float(seam_x_peer), 0.0), visited)

        elif snap_kind == "stack_bottom":
            ov_left = max(x1, x2)
            ov_right = min(x1 + w1, x2 + w2)
            seam_x_self = ((ov_left + ov_right) * 0.5) - x1 if ov_right > ov_left else w1 * 0.5
            seam_x_peer = ((ov_left + ov_right) * 0.5) - x2 if ov_right > ov_left else w2 * 0.5

            self.start_directional_pulse("down", QPointF(float(seam_x_self), 0.0), visited)
            peer.start_directional_pulse("up", QPointF(float(seam_x_peer), float(h2)), visited)

        else:
            self_is_left = (x1 + w1 * 0.5) <= (x2 + w2 * 0.5)
            ov_top = max(y1, y2)
            ov_bot = min(y1 + h1, y2 + h2)
            mid_y = (ov_top + ov_bot) * 0.5 if ov_bot > ov_top else (y1 + h1 * 0.5)

            if self_is_left:
                self.start_directional_pulse("left", QPointF(float(w1), float(mid_y - y1)), visited)
                peer.start_directional_pulse("right", QPointF(0.0, float(mid_y - y2)), visited)
            else:
                self.start_directional_pulse("right", QPointF(0.0, float(mid_y - y1)), visited)
                peer.start_directional_pulse("left", QPointF(float(w2), float(mid_y - y2)), visited)

    def _build_ui(self, title: str, body: str) -> None:
        self._title_text = title
        self._image_src = None      # QPixmap рисунка, если это стикер-рисунок
        self._image_path = ""
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 12, 12)
        root.setSpacing(6)

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(4)

        badge = QLabel(f"● {title}")
        badge.setFont(QFont("Segoe UI", 9, QFont.Weight.Bold))
        badge.setStyleSheet("color: #FF8C42; letter-spacing: 0.8px;")

        btn_style = """
            QPushButton {
                background-color: rgba(255, 255, 255, 18);
                color: #C5D0DE;
                border: none;
                border-radius: 12px;
                font-size: 12px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: rgba(255, 140, 66, 210);
                color: #FFFFFF;
            }
        """

        self.add_btn = QPushButton("+")
        self.add_btn.setFixedSize(24, 24)
        self.add_btn.setToolTip("Создать новый стикер по центру экрана")
        self.add_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.add_btn.setStyleSheet(btn_style)
        self.add_btn.clicked.connect(self.spawn_new_sticker)

        self.gear_btn = QPushButton("⚙")
        self.gear_btn.setFixedSize(24, 24)
        self.gear_btn.setToolTip("Настройки стикера")
        self.gear_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gear_btn.setStyleSheet(btn_style)
        self.gear_btn.clicked.connect(self.toggle_settings)

        close_btn = QPushButton("✕")
        close_btn.setFixedSize(24, 24)
        close_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        close_btn.setStyleSheet(
            btn_style
            + """
            QPushButton:hover {
                background-color: #FF5E5B;
                color: #FFFFFF;
            }
            """
        )
        close_btn.clicked.connect(self.animate_close)

        header.addWidget(badge)
        header.addStretch()
        header.addWidget(self.add_btn)
        header.addWidget(self.gear_btn)
        header.addWidget(close_btn)

        self.content_label = QLabel(body)
        self.content_label.setWordWrap(True)
        self.content_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.content_label.setStyleSheet(f"color: {self.text_color.name()};")

        self.editor = CenteredMarkerEditor(self)
        self.editor.hide()
        self.editor.textChanged.connect(schedule_state_save)

        footer = QLabel("CORNERS: SIZE • DRAG: SNAP")
        footer.setFont(QFont("Consolas", 7))
        footer.setStyleSheet("color: rgba(150, 165, 185, 140);")

        root.addLayout(header)
        root.addWidget(self.content_label, 1)
        root.addWidget(self.editor, 1)
        root.addWidget(footer, 0, Qt.AlignmentFlag.AlignRight)

        QTimer.singleShot(0, self._update_label_fitted_font)

    def spawn_new_sticker(self) -> None:
        if self._is_closing_anim:
            return
        offset_step = ((_STICKER_COUNTER - 1) % 5) * 18 - 36
        new_sticker = StylishSquareSticker(
            title=f"СТИКЕР #{_STICKER_COUNTER + 1}",
            body=DEFAULT_STICKER_TEXT,
            spawn_centered=True,
            shared_audio=self.audio,
        )
        new_sticker._spawn_offset_x = offset_step
        new_sticker._spawn_offset_y = offset_step // 2
        new_sticker.set_sticker_colors(QColor(self.bg_top), QColor(self.bg_bottom))
        new_sticker.set_text_color(QColor(self.text_color))
        new_sticker.set_sticker_opacity(self.sticker_opacity)
        new_sticker.show_with_animation()

    def _hit_test_corner(self, pos: QPoint) -> str | None:
        m = self.CORNER_MARGIN
        w = self.width()
        h = self.height()

        in_left = pos.x() <= m
        in_right = pos.x() >= w - m
        in_top = pos.y() <= m
        in_bottom = pos.y() >= h - m

        if in_top and in_left:
            return "top_left"
        if in_top and in_right:
            return "top_right"
        if in_bottom and in_left:
            return "bottom_left"
        if in_bottom and in_right:
            return "bottom_right"
        return None

    def _cursor_for_corner(self, corner: str | None) -> Qt.CursorShape:
        if corner in ("top_left", "bottom_right"):
            return Qt.CursorShape.SizeFDiagCursor
        if corner in ("top_right", "bottom_left"):
            return Qt.CursorShape.SizeBDiagCursor
        return Qt.CursorShape.ArrowCursor

    def _clamp_rect_to_screen(
        self, rect: QRect, avail: QRect, full_screen: QRect | None = None
    ) -> QRect:
        bounds = full_screen if full_screen is not None else avail
        w = min(rect.width(), bounds.width())
        h = min(rect.height(), bounds.height())
        x = max(bounds.left(), min(rect.x(), bounds.right() - w + 1))
        y = max(bounds.top(), min(rect.y(), bounds.bottom() - h + 1))
        return QRect(x, y, w, h)

    def _snap_position(self, desired_pos: QPoint, width: int, height: int) -> QPoint:
        screen = QApplication.screenAt(
            QPoint(desired_pos.x() + width // 2, desired_pos.y() + height // 2)
        )
        if screen is None:
            screen = QApplication.primaryScreen()
        if screen is None:
            self._active_snap_edges.clear()
            self._active_sticker_snaps.clear()
            return desired_pos

        avail = screen.availableGeometry()
        full = screen.geometry()

        min_x = avail.left()
        max_x = avail.right() - width + 1
        min_y = avail.top()
        max_avail_y = avail.bottom() - height + 1
        max_taskbar_y = full.bottom() - height + 1

        x = max(min_x, min(desired_pos.x(), max_x))
        y = max(min_y, min(desired_pos.y(), max_taskbar_y))
        snap = self.SNAP_DISTANCE
        enter_snap = self.STICKER_SNAP_DISTANCE
        hold_snap = self.STICKER_RELEASE_DISTANCE
        min_ov = self.PLANE_MIN_OVERLAP

        prev_snapped_ids = {sid for sid, _ in self._active_sticker_snaps}
        new_sticker_snaps: set[tuple[int, str]] = set()
        snapped_events: list[tuple["StylishSquareSticker", str]] = []
        snapped_x = False
        snapped_y = False

        for other in _ACTIVE_STICKERS:
            if other is self or other._is_closing_anim or not other.isVisible():
                continue

            ox, oy, ow, oh = other.x(), other.y(), other.width(), other.height()
            thresh = hold_snap if other.sticker_id in prev_snapped_ids else enter_snap

            vert_plane_overlap = (min(y + height, oy + oh) - max(y, oy)) >= min_ov
            horiz_plane_overlap = (min(x + width, ox + ow) - max(x, ox)) >= min_ov

            if not snapped_x and vert_plane_overlap:
                if abs((x + width) - ox) <= thresh:
                    x = max(min_x, min(ox - width, max_x))
                    new_sticker_snaps.add((other.sticker_id, "side_left"))
                    snapped_events.append((other, "side_left"))
                    snapped_x = True
                elif abs(x - (ox + ow)) <= thresh:
                    x = max(min_x, min(ox + ow, max_x))
                    new_sticker_snaps.add((other.sticker_id, "side_right"))
                    snapped_events.append((other, "side_right"))
                    snapped_x = True

            if not snapped_y and horiz_plane_overlap:
                if abs((y + height) - oy) <= thresh:
                    target_y = oy - height
                    y = max(min_y, min(target_y, max_taskbar_y))
                    new_sticker_snaps.add((other.sticker_id, "stack_top"))
                    snapped_events.append((other, "stack_top"))
                    snapped_y = True
                elif abs(y - (oy + oh)) <= thresh:
                    target_y = oy + oh
                    y = max(min_y, min(target_y, max_taskbar_y))
                    new_sticker_snaps.add((other.sticker_id, "stack_bottom"))
                    snapped_events.append((other, "stack_bottom"))
                    snapped_y = True

        left_delta = min_x - x
        right_delta = max_x - x
        top_delta = min_y - y
        avail_bottom_delta = max_avail_y - y
        taskbar_bottom_delta = max_taskbar_y - y

        new_edges: set[str] = set()
        if not snapped_x:
            if abs(left_delta) <= snap:
                new_edges.add("left")
                x += left_delta
            elif abs(right_delta) <= snap:
                new_edges.add("right")
                x += right_delta

        if not snapped_y:
            if abs(top_delta) <= snap:
                new_edges.add("top")
                y += top_delta
            elif max_taskbar_y > max_avail_y and abs(taskbar_bottom_delta) <= snap:
                new_edges.add("taskbar_bottom")
                y += taskbar_bottom_delta
            elif abs(avail_bottom_delta) <= snap:
                new_edges.add("bottom")
                y += avail_bottom_delta

        newly_snapped_stickers = new_sticker_snaps - self._active_sticker_snaps
        newly_snapped_edges = new_edges - self._active_snap_edges

        if newly_snapped_stickers:
            log_debug(
                f"Sticker #{self.sticker_id} snapped to stickers={sorted(newly_snapped_stickers)} at ({x}, {y})"
            )
            self.audio.play_snap()
            prev_pos = self.pos()
            super().move(QPoint(x, y))
            for peer, kind in snapped_events:
                if (peer.sticker_id, kind) in newly_snapped_stickers:
                    self._emit_seam_impulses(peer, kind)
            super().move(prev_pos)
        elif newly_snapped_edges:
            log_debug(
                f"Sticker #{self.sticker_id} snapped to monitor edges={sorted(newly_snapped_edges)} at ({x}, {y})"
            )
            self.audio.play_snap()
            self._trigger_snap_glow()

        self._active_sticker_snaps = new_sticker_snaps
        self._active_snap_edges = new_edges
        return QPoint(x, y)

    def moveEvent(self, event) -> None:
        super().moveEvent(event)
        schedule_state_save()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        schedule_state_save()
        QTimer.singleShot(0, self._update_label_fitted_font)
        if self._is_editing:
            QTimer.singleShot(0, self.editor.refresh_layout)

    def _update_label_fitted_font(self) -> None:
        if self._image_src is not None:
            self._apply_image_scale()
            return
        try:
            w = max(20, self.content_label.width())
            h = max(20, self.content_label.height())
            size = fit_marker_font_size(self.content_label.text(), w, h, max_size=20, min_size=8)
            self.content_label.setFont(get_marker_font(size, bold=True))
        except Exception as exc:
            log_debug(f"_update_label_fitted_font error: {exc!r}")

    def set_sticker_colors(self, top: QColor, bottom: QColor) -> None:
        self.bg_top = top
        self.bg_bottom = bottom
        self.update()
        schedule_state_save()

    def set_text_color(self, color: QColor) -> None:
        self.text_color = color
        self.content_label.setStyleSheet(f"color: {self.text_color.name()};")
        self.editor.apply_text_color(self.text_color)
        self.editor.refresh_layout()
        schedule_state_save()

    def set_sticker_opacity(self, opacity: float) -> None:
        self.sticker_opacity = max(0.25, min(1.0, opacity))
        if not self._is_closing_anim:
            self.opacity_effect.setOpacity(self.sticker_opacity)
        self.update()
        schedule_state_save()

    def toggle_settings(self) -> None:
        if self.settings_popup.isVisible():
            self.settings_popup.hide()
            return

        popup_w = self.settings_popup.width()
        popup_h = self.settings_popup.sizeHint().height()
        gear_pos = self.gear_btn.mapToGlobal(QPoint(0, 0))

        x = gear_pos.x() - popup_w + self.gear_btn.width()
        y = gear_pos.y() - popup_h - 6
        if y < 8:
            y = gear_pos.y() + self.gear_btn.height() + 6

        self.settings_popup.move(max(8, x), max(8, y))
        self.settings_popup.show()

    def start_editing(self) -> None:
        if self._is_editing or self._is_closing_anim or self._image_src is not None:
            return
        self._is_editing = True
        self.content_label.hide()
        current = self.content_label.text()
        # заглушка по умолчанию стирается сразу, свой текст остаётся для правки
        self.editor.setPlainText("" if current.strip() == DEFAULT_STICKER_TEXT else current)
        self.editor.show()
        self.editor.setFocus()
        self.editor.selectAll()
        QTimer.singleShot(0, self.editor.refresh_layout)
        _ensure_click_poll()
        hook = _PASTE_OFFER_HOOK
        if hook is not None:
            try:
                hook(self)
            except Exception as exc:
                log_debug(f"paste offer hook error: {exc!r}")

    def finish_editing(self) -> None:
        if not self._is_editing:
            return
        self._is_editing = False
        new_text = self.editor.toPlainText().strip()
        self.editor.hide()
        self.content_label.setText(new_text if new_text else " ")
        self.content_label.show()
        QTimer.singleShot(0, self._update_label_fitted_font)
        schedule_state_save()

    def mouseDoubleClickEvent(self, event) -> None:
        if self._is_closing_anim:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            if self._hit_test_corner(event.pos()) is None:
                self.start_editing()
                event.accept()

    def mousePressEvent(self, event) -> None:
        if self._is_closing_anim:
            return
        if event.button() == Qt.MouseButton.LeftButton:
            corner = self._hit_test_corner(event.pos())
            if corner is not None:
                self._resize_corner = corner
                self._resize_start_global = event.globalPosition().toPoint()
                self._resize_start_geom = self.geometry()
                self._last_resize_global = event.globalPosition().toPoint()
                self.audio.pulse_stretch_motion()
                event.accept()
                return

            self.audio.stop_stretch_sound()
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._active_snap_edges = self._detect_current_monitor_edges()
            self._active_sticker_snaps.clear()
            event.accept()

    def _detect_current_monitor_edges(self) -> set[str]:
        screen = QApplication.screenAt(self.geometry().center()) or QApplication.primaryScreen()
        if screen is None:
            return set()
        avail = screen.availableGeometry()
        full = screen.geometry()
        max_x = avail.right() - self.width() + 1
        max_avail_y = avail.bottom() - self.height() + 1
        max_taskbar_y = full.bottom() - self.height() + 1
        edges: set[str] = set()
        if abs(self.x() - avail.left()) <= 1:
            edges.add("left")
        elif abs(self.x() - max_x) <= 1:
            edges.add("right")
        if abs(self.y() - avail.top()) <= 1:
            edges.add("top")
        elif max_taskbar_y > max_avail_y and abs(self.y() - max_taskbar_y) <= 1:
            edges.add("taskbar_bottom")
        elif abs(self.y() - max_avail_y) <= 1:
            edges.add("bottom")
        return edges

    def mouseMoveEvent(self, event) -> None:
        if self._is_closing_anim:
            return
        pos = event.pos()
        global_pos = event.globalPosition().toPoint()

        if (
            self._resize_corner is not None
            and self._resize_start_geom is not None
            and self._resize_start_global is not None
        ):
            self._last_resize_global = global_pos

            dx = global_pos.x() - self._resize_start_global.x()
            dy = global_pos.y() - self._resize_start_global.y()
            start = self._resize_start_geom

            left, top, right, bottom = (
                start.left(),
                start.top(),
                start.right(),
                start.bottom(),
            )

            if "left" in self._resize_corner:
                left = min(right - self.MIN_SIZE + 1, left + dx)
            if "right" in self._resize_corner:
                right = max(left + self.MIN_SIZE - 1, right + dx)
            if "top" in self._resize_corner:
                top = min(bottom - self.MIN_SIZE + 1, top + dy)
            if "bottom" in self._resize_corner:
                bottom = max(top + self.MIN_SIZE - 1, bottom + dy)

            new_rect = QRect(QPoint(left, top), QPoint(right, bottom))
            screen = QApplication.screenAt(new_rect.center()) or QApplication.primaryScreen()
            if screen is not None:
                new_rect = self._clamp_rect_to_screen(
                    new_rect, screen.availableGeometry(), screen.geometry()
                )

            self.setGeometry(new_rect)
            self.audio.pulse_stretch_motion()

            event.accept()
            return

        if self._drag_pos is not None and (event.buttons() & Qt.MouseButton.LeftButton):
            raw_pos = global_pos - self._drag_pos
            snapped_pos = self._snap_position(raw_pos, self.width(), self.height())
            self.move(snapped_pos)
            event.accept()
            return

        if not (event.buttons() & Qt.MouseButton.LeftButton):
            self.audio.stop_stretch_sound()
            self.setCursor(self._cursor_for_corner(self._hit_test_corner(pos)))

    def mouseReleaseEvent(self, event) -> None:
        self.audio.stop_stretch_sound()
        self._drag_pos = None
        self._resize_corner = None
        self._resize_start_global = None
        self._resize_start_geom = None
        self._last_resize_global = None
        self._active_snap_edges.clear()
        self._active_sticker_snaps.clear()
        self.setCursor(self._cursor_for_corner(self._hit_test_corner(event.pos())))

    def keyPressEvent(self, event) -> None:
        if self._is_editing and event.key() in (
            Qt.Key.Key_Escape,
            Qt.Key.Key_Return,
            Qt.Key.Key_Enter,
        ):
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
                event.modifiers() & Qt.KeyboardModifier.ShiftModifier
            ):
                super().keyPressEvent(event)
                return
            self.finish_editing()
            event.accept()
            return
        super().keyPressEvent(event)

    def _setup_animations(self) -> None:
        self.fade_anim = QPropertyAnimation(self.opacity_effect, b"opacity", self)
        self.fade_anim.setDuration(420)
        self.fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        # только сдвиг (без изменения размера): размер меняется — окно дёргается и текст пересчитывается каждый кадр
        self.geo_anim = QPropertyAnimation(self, b"pos", self)
        self.geo_anim.setDuration(460)
        self.geo_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self.show_group = QParallelAnimationGroup(self)
        self.show_group.addAnimation(self.fade_anim)
        self.show_group.addAnimation(self.geo_anim)

        self.snap_glow_anim = QPropertyAnimation(self, b"snapGlow", self)
        self.snap_glow_anim.setDuration(360)
        self.snap_glow_anim.setEasingCurve(QEasingCurve.Type.InOutSine)

        self.pulse_anim = QPropertyAnimation(self, b"pulseProgress", self)
        self.pulse_anim.setDuration(360)
        self.pulse_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

    def _paint_directional_wave(self, painter: QPainter, path: QPainterPath) -> None:
        p = self._pulse_progress
        if p <= 0.001 or p >= 0.999:
            return

        envelope = math.sin(p * math.pi) * self.sticker_opacity
        if envelope <= 0.01:
            return

        w = float(self.width())
        h = float(self.height())
        band = 0.34

        if self._pulse_dir == "left":
            front = 1.0 - p
            tail = min(1.0, front + band)
            lead = max(0.0, front - band * 0.65)
            grad = QLinearGradient(QPointF(w, 0.0), QPointF(0.0, 0.0))
            grad.setColorAt(0.0, QColor(225, 233, 243, int(25 * envelope)))
            grad.setColorAt(max(0.0, min(1.0, 1.0 - tail)), QColor(225, 233, 243, 0))
            grad.setColorAt(max(0.0, min(1.0, 1.0 - front)), QColor(235, 241, 248, int(115 * envelope)))
            grad.setColorAt(max(0.0, min(1.0, 1.0 - lead)), QColor(220, 228, 238, 0))
            grad.setColorAt(1.0, QColor(220, 228, 238, 0))
            painter.fillPath(path, grad)

        elif self._pulse_dir == "right":
            front = p
            tail = max(0.0, front - band)
            lead = min(1.0, front + band * 0.65)
            grad = QLinearGradient(QPointF(0.0, 0.0), QPointF(w, 0.0))
            grad.setColorAt(0.0, QColor(225, 233, 243, int(25 * envelope)))
            grad.setColorAt(max(0.0, min(1.0, tail)), QColor(225, 233, 243, 0))
            grad.setColorAt(max(0.0, min(1.0, front)), QColor(235, 241, 248, int(115 * envelope)))
            grad.setColorAt(max(0.0, min(1.0, lead)), QColor(220, 228, 238, 0))
            grad.setColorAt(1.0, QColor(220, 228, 238, 0))
            painter.fillPath(path, grad)

        elif self._pulse_dir == "up":
            front = 1.0 - p
            tail = min(1.0, front + band)
            lead = max(0.0, front - band * 0.65)
            grad = QLinearGradient(QPointF(0.0, h), QPointF(0.0, 0.0))
            grad.setColorAt(0.0, QColor(225, 233, 243, int(25 * envelope)))
            grad.setColorAt(max(0.0, min(1.0, 1.0 - tail)), QColor(225, 233, 243, 0))
            grad.setColorAt(max(0.0, min(1.0, 1.0 - front)), QColor(235, 241, 248, int(115 * envelope)))
            grad.setColorAt(max(0.0, min(1.0, 1.0 - lead)), QColor(220, 228, 238, 0))
            grad.setColorAt(1.0, QColor(220, 228, 238, 0))
            painter.fillPath(path, grad)

        elif self._pulse_dir == "down":
            front = p
            tail = max(0.0, front - band)
            lead = min(1.0, front + band * 0.65)
            grad = QLinearGradient(QPointF(0.0, 0.0), QPointF(0.0, h))
            grad.setColorAt(0.0, QColor(225, 233, 243, int(25 * envelope)))
            grad.setColorAt(max(0.0, min(1.0, tail)), QColor(225, 233, 243, 0))
            grad.setColorAt(max(0.0, min(1.0, front)), QColor(235, 241, 248, int(115 * envelope)))
            grad.setColorAt(max(0.0, min(1.0, lead)), QColor(220, 228, 238, 0))
            grad.setColorAt(1.0, QColor(220, 228, 238, 0))
            painter.fillPath(path, grad)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        rect = self.rect().adjusted(2, 2, -2, -2)
        path = QPainterPath()
        path.addRoundedRect(rect.x(), rect.y(), rect.width(), rect.height(), 18, 18)

        alpha = int(self.sticker_opacity * 255)
        c1 = QColor(self.bg_top)
        c1.setAlpha(alpha)
        c2 = QColor(self.bg_bottom)
        c2.setAlpha(alpha)

        gradient = QLinearGradient(0, 0, self.width(), self.height())
        gradient.setColorAt(0.0, c1)
        gradient.setColorAt(1.0, c2)
        painter.fillPath(path, gradient)

        self._paint_directional_wave(painter, path)

        if self._snap_glow > 0.001:
            glow_strength = self._snap_glow * self.sticker_opacity
            center_f = QPointF(self.width() / 2.0, self.height() / 2.0)
            radius_f = float(max(self.width(), self.height()) * 0.72)
            soft_gray_wash = QRadialGradient(center_f, radius_f)
            soft_gray_wash.setColorAt(0.0, QColor(220, 228, 238, int(42 * glow_strength)))
            soft_gray_wash.setColorAt(0.7, QColor(210, 218, 228, int(68 * glow_strength)))
            soft_gray_wash.setColorAt(1.0, QColor(225, 232, 240, int(95 * glow_strength)))
            painter.fillPath(path, soft_gray_wash)

        border_color = QColor(255, 140, 66, min(255, int(170 * self.sticker_opacity)))
        painter.setPen(QPen(border_color, 1.5))
        painter.drawPath(path)

        active_border_strength = max(
            self._snap_glow,
            math.sin(self._pulse_progress * math.pi) if self._pulse_progress > 0.001 else 0.0,
        )
        if active_border_strength > 0.001:
            gray_border = QColor(
                222,
                230,
                240,
                min(255, int(175 * active_border_strength * self.sticker_opacity)),
            )
            painter.setPen(QPen(gray_border, 2.0))
            painter.drawPath(path)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(
            QColor(255, 140, 66, min(255, int(220 * self.sticker_opacity)))
        )
        painter.drawRoundedRect(18, 2, 46, 3, 1.5, 1.5)

        grip_pen = QPen(
            QColor(255, 140, 66, min(255, int(120 * self.sticker_opacity))), 1.5
        )
        painter.setPen(grip_pen)
        w, h = self.width(), self.height()
        painter.drawLine(w - 13, h - 5, w - 5, h - 13)
        painter.drawLine(w - 9, h - 5, w - 5, h - 9)

    def show_with_animation(self) -> None:
        try:
            screen_obj = QApplication.primaryScreen()
            screen = screen_obj.availableGeometry()
            full = screen_obj.geometry()

            if self._spawn_centered:
                ox = getattr(self, "_spawn_offset_x", 0)
                oy = getattr(self, "_spawn_offset_y", 0)
                target_x = screen.x() + (screen.width() - self.width()) // 2 + ox
                target_y = screen.y() + (screen.height() - self.height()) // 2 + oy
            else:
                margin = 28
                target_x = screen.right() - self.width() - margin
                target_y = screen.bottom() - self.height() - margin

            end_rect = self._clamp_rect_to_screen(
                QRect(target_x, target_y, self.width(), self.height()), screen, full
            )
            start_pos = QPoint(end_rect.x(), end_rect.y() + 26)

            # сразу итоговый размер и готовый текст — до показа, чтобы после появления ничего не прыгало
            self.opacity_effect.setOpacity(0.0)
            self.setGeometry(end_rect)
            lay = self.layout()
            if lay is not None:
                lay.activate()
            self._update_label_fitted_font()
            self.move(start_pos)
            self.show()

            self.fade_anim.setStartValue(0.0)
            self.fade_anim.setEndValue(self.sticker_opacity)
            self.geo_anim.setStartValue(start_pos)
            self.geo_anim.setEndValue(end_rect.topLeft())
            self.show_group.start()
            log_debug(
                f"show_with_animation started (id={self.sticker_id}, centered={self._spawn_centered}) -> target=({end_rect.x()}, {end_rect.y()})"
            )
        except Exception as exc:
            log_debug(f"show_with_animation error:\n{traceback.format_exc()}")
            raise

    def set_image(self, path: str) -> bool:
        """Показать в стикере рисунок (PNG с прозрачным фоном) вместо текста."""
        pm = QPixmap(path)
        if pm.isNull():
            return False
        self._image_src = pm
        self._image_path = path
        self.content_label.setText("")
        self.content_label.setMinimumSize(1, 1)
        self.content_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.content_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._apply_image_scale()
        return True

    def insert_image(self, path: str) -> bool:
        """Вставить рисунок в уже существующий стикер (вместо текста)."""
        if self._is_editing:
            self._is_editing = False
            self.editor.hide()
            self.content_label.show()
        if not self.set_image(path):
            return False
        if _is_dark_pixmap(self._image_src):
            self.set_sticker_colors(QColor("#D5DAE2"), QColor("#BCC3CE"))
        QTimer.singleShot(0, self._apply_image_scale)
        schedule_state_save()
        return True

    def _apply_image_scale(self) -> None:
        if self._image_src is None:
            return
        w = max(20, self.content_label.width() - 4)
        h = max(20, self.content_label.height() - 4)
        self.content_label.setPixmap(
            self._image_src.scaled(
                w, h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
            )
        )

    def show_restored(self, rect: QRect) -> None:
        """Показать стикер ровно на сохранённом месте (без «вылета» с угла) — мягкое проявление."""
        self.opacity_effect.setOpacity(0.0)
        self.setGeometry(rect)
        lay = self.layout()
        if lay is not None:
            lay.activate()
        self._update_label_fitted_font()
        self.show()
        self.fade_anim.stop()
        self.fade_anim.setStartValue(0.0)
        self.fade_anim.setEndValue(self.sticker_opacity)
        self.fade_anim.start()

    def _cleanup_on_close(self) -> None:
        try:
            self.settings_popup.close()
        except Exception:
            pass
        if self in _ACTIVE_STICKERS:
            _ACTIVE_STICKERS.remove(self)
        _save_state_now()
        if not _ACTIVE_STICKERS and not _ACTIVE_TEAR_OVERLAYS:
            _clear_wave_timers()
            if _STANDALONE:
                _on_app_about_to_quit()
                app = QApplication.instance()
                if app is not None:
                    app.quit()
        self.deleteLater()

    def animate_close(self) -> None:
        log_debug(f"animate_close (paper tear) called (id={self.sticker_id})")
        if self._is_closing_anim:
            return
        self._is_closing_anim = True
        _save_state_now()      # закрыл крестиком — в сохранении этого стикера больше нет
        self._is_editing = False
        self._drag_pos = None
        self._resize_corner = None
        self.audio.stop_stretch_sound()
        try:
            self.settings_popup.hide()
        except Exception:
            pass
        self.show_group.stop()
        self.snap_glow_anim.stop()
        self.pulse_anim.stop()

        target_rect = self.geometry()
        snapshot = self.grab()
        self.hide()

        overlay = PaperTearOverlay(snapshot, target_rect)
        overlay.finished.connect(self._cleanup_on_close)
        overlay.start()


def main() -> int:
    global _STANDALONE, _PERSIST
    _STANDALONE = True
    _PERSIST = False      # отдельный тестовый запуск не трогает сохранённые стикеры питомца
    reset_debug_log()
    _install_exception_hooks()
    log_debug("Creating QApplication")

    app = QApplication(sys.argv)
    if not _acquire_single_instance():
        log_debug("Another instance is already running; closing duplicate instance immediately")
        return 0

    _ensure_global_click_filter(app)
    screens = app.screens()
    log_debug(f"Screens count: {len(screens)}")
    for idx, sc in enumerate(screens):
        log_debug(f"Screen {idx}: name={sc.name()}, avail={sc.availableGeometry()}")

    sticker = StylishSquareSticker(
        title="ИНФО-СТИКЕР",
        body=DEFAULT_STICKER_TEXT,
    )
    QTimer.singleShot(100, sticker.show_with_animation)
    log_debug("Entering Qt event loop")
    exit_code = app.exec()
    _on_app_about_to_quit()
    log_debug(f"Qt event loop exited with code {exit_code}")
    return exit_code


if __name__ == "__main__":
    sys.exit(main())