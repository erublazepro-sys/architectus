import math
import os
import shutil
import subprocess
import sys
import wave
from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtCore import QObject, QRectF, QTimer, QUrl, Qt, pyqtSignal
from PyQt6.QtWidgets import QWidget
from array import array
from .config import BASE_DIR
from .i18n import T
from .sensors import _NO_WINDOW
from .config import HAVE_DECODER

if HAVE_DECODER:
    from .config import QAudioDecoder, QAudioFormat


# ----------------------------------------------------------------------------
# Быстрая обрезка аудио: перетащи файл на питомца -> рамка с волной и ползунками
# ----------------------------------------------------------------------------
TRIM_MIN_SECONDS = 0.2   # короче этого кусок оставить нельзя


# --- TRIM-CORE-BEGIN (без Qt: чтение звука и сама обрезка) ---
def find_ffmpeg():
    """ffmpeg нужен только чтобы резать mp3/ogg/m4a/flac без потери формата.
    Ищем рядом с main.py (ffmpeg.exe, или папка ffmpeg/, ffmpeg/bin/), потом в PATH."""
    for folder in (BASE_DIR, os.path.join(BASE_DIR, "ffmpeg"), os.path.join(BASE_DIR, "ffmpeg", "bin")):
        for name in ("ffmpeg.exe", "ffmpeg"):
            p = os.path.join(folder, name)
            if os.path.isfile(p):
                return p
    return shutil.which("ffmpeg")


class PcmAudio:
    """Распакованный звук (сырые отсчёты): по нему рисуется волна, из него же
    можно собрать wav, если ffmpeg нет."""
    _FMT = {"u8": ("B", 1), "i16": ("h", 2), "i24": (None, 3), "i32": ("i", 4), "f32": ("f", 4)}

    def __init__(self, raw, rate, channels, kind, from_wave=False):
        self.rate = max(1, int(rate))
        self.channels = max(1, int(channels))
        self.kind = kind
        self.from_wave = from_wave   # прочитан модулем wave -> wav режем точно, без перекодирования
        code, self.width = self._FMT[kind]
        self.frames = len(raw) // (self.width * self.channels)
        self.raw = raw
        self._mv = None
        if code:
            usable = self.frames * self.width * self.channels
            self._mv = memoryview(raw)[:usable].cast(code)
        self.duration = self.frames / float(self.rate)

    def _value(self, idx):
        k = self.kind
        if k == "i16":
            return self._mv[idx] / 32768.0
        if k == "f32":
            return float(self._mv[idx])
        if k == "u8":
            return (self._mv[idx] - 128) / 128.0
        if k == "i32":
            return self._mv[idx] / 2147483648.0
        o = idx * 3
        return int.from_bytes(self.raw[o:o + 3], "little", signed=True) / 8388608.0

    def _raw_peaks(self, f_from, f_to, bins):
        n = self.frames
        span = max(1, f_to - f_from)
        out = []
        for b in range(bins):
            a = f_from + span * b // bins
            z = max(a + 1, f_from + span * (b + 1) // bins)
            step = max(1, (z - a) // 48)
            m = 0.0
            for f in range(a, min(z, n), step):
                for c in range(min(self.channels, 2)):
                    v = abs(self._value(f * self.channels + c))
                    if v > m:
                        m = v
            out.append(m)
        return out

    def peaks(self, bins, v0=0.0, v1=1.0):
        """Громкость по кускам трека (0..1) — для рисования волны. v0..v1 — какая часть
        трека видна (при приближении Ctrl+колесо). Смотрим не каждый отсчёт, а ~48 на
        каждый столбик, поэтому считается мгновенно даже для длинных треков.
        Громкость нормируется по всему треку, чтобы при приближении волна не прыгала."""
        top = getattr(self, "_top", None)
        if top is None:
            whole = self._raw_peaks(0, self.frames, 400)
            top = max(whole) if whole else 0.0
            self._top = top = top if top > 0.0 else 1.0
        f0 = int(self.frames * max(0.0, v0))
        f1 = int(math.ceil(self.frames * min(1.0, v1)))
        return [min(1.0, v / top) for v in self._raw_peaks(f0, max(f0 + 1, f1), bins)]

    def pcm16_bytes(self, f0, f1):
        """Кадры [f0, f1) как 16-битный PCM (для записи wav)."""
        ch = self.channels
        if self.kind == "i16":
            return bytes(self.raw[f0 * ch * 2:f1 * ch * 2])
        out = array("h")
        for idx in range(f0 * ch, f1 * ch):
            v = int(self._value(idx) * 32767.0)
            out.append(-32768 if v < -32768 else 32767 if v > 32767 else v)
        if sys.byteorder == "big":
            out.byteswap()
        return out.tobytes()


def load_wav_native(path):
    with wave.open(path, "rb") as w:
        ch, width, rate, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = bytearray(w.readframes(n))
    kind = {1: "u8", 2: "i16", 3: "i24", 4: "i32"}.get(width)
    if kind is None:
        raise ValueError(T("такой wav не поддерживается"))
    return PcmAudio(raw, rate, ch, kind, from_wave=True)


def _trim_wav_native(src, dst, t0, t1):
    """Точная обрезка wav без перекодирования."""
    with wave.open(src, "rb") as r:
        rate, n = r.getframerate(), r.getnframes()
        f0 = max(0, int(t0 * rate))
        f1 = min(n, int(round(t1 * rate)))
        r.setpos(f0)
        data = r.readframes(max(0, f1 - f0))
        with wave.open(dst, "wb") as w:
            w.setparams(r.getparams())
            w.writeframes(data)


def _write_wav(dst, audio, t0, t1):
    f0 = max(0, int(t0 * audio.rate))
    f1 = min(audio.frames, int(round(t1 * audio.rate)))
    with wave.open(dst, "wb") as w:
        w.setnchannels(audio.channels)
        w.setsampwidth(2)
        w.setframerate(audio.rate)
        w.writeframes(audio.pcm16_bytes(f0, f1))


# Чем кодировать результат (mp3 просто копируем без перекодирования — без потери качества)
_FFMPEG_CODEC_ARGS = {
    ".mp3": ["-c:a", "copy"],
    ".ogg": ["-c:a", "libvorbis", "-q:a", "6"],
    ".m4a": ["-c:a", "aac", "-b:a", "256k"],
}


def _trim_with_ffmpeg(ff, src, dst, t0, t1, ext):
    base = [ff, "-y", "-v", "error", "-i", src, "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}",
            "-map", "0:a:0", "-map_metadata", "0"]
    attempts = [_FFMPEG_CODEC_ARGS.get(ext, [])]
    if attempts[0]:
        attempts.append([])   # если нужного кодека в ffmpeg нет — пусть выберет сам
    err = T("ошибка")
    for codec_args in attempts:
        res = subprocess.run(base + codec_args + [dst], capture_output=True, text=True,
                             timeout=300, creationflags=_NO_WINDOW,
                             encoding="utf-8", errors="replace")
        if res.returncode == 0 and os.path.isfile(dst):
            return
        lines = (res.stderr or "").strip().splitlines()
        err = lines[-1] if lines else err
    raise RuntimeError("ffmpeg: " + err[:120])


def _unique_path(folder, stem, ext):
    p = os.path.join(folder, stem + ext)
    k = 0
    while os.path.exists(p):
        k += 1
        tag = T(" (обрезано)") if k == 1 else T(" (обрезано {})", k)
        p = os.path.join(folder, stem + tag + ext)
    return p


def trim_audio_file(path, audio, t0, t1):
    """Оставляет в файле только кусок [t0, t1] секунд и подменяет им оригинал.
    Возвращает пояснение (пустая строка, если всё обычно). Ошибки — исключением,
    при этом оригинал не трогается."""
    t0 = max(0.0, t0)
    t1 = min(audio.duration, t1)
    if t1 - t0 < 0.05:
        raise ValueError(T("кусок слишком короткий"))
    folder, name = os.path.split(path)
    stem, ext = os.path.splitext(name)
    ext_l = ext.lower()
    tmp = os.path.join(folder, f"{stem}.trimtmp{ext}")
    final = path
    note = ""
    try:
        if ext_l == ".wav" and audio.from_wave:
            _trim_wav_native(path, tmp, t0, t1)
        else:
            ff = find_ffmpeg()
            if ff:
                _trim_with_ffmpeg(ff, path, tmp, t0, t1, ext_l)
            else:
                # ffmpeg нет, а mp3/ogg/m4a/flac кодировать нечем -> кусок сохраняем как wav
                tmp = os.path.join(folder, f"{stem}.trimtmp.wav")
                _write_wav(tmp, audio, t0, t1)
                if ext_l != ".wav":
                    final = _unique_path(folder, stem, ".wav")
                    note = T("ffmpeg не найден — сохранил как ") + os.path.basename(final)
        os.replace(tmp, final)
    except BaseException:
        try:
            if os.path.exists(tmp):
                os.remove(tmp)
        except OSError:
            pass
        raise
    if final != path:
        try:
            os.remove(path)
        except OSError:
            note += T(" (старый файл удалить не вышло)")
    return note
# --- TRIM-CORE-END ---


class _TrimSignal(QObject):
    done = pyqtSignal(int, bool, str)   # (номер попытки, получилось ли, пояснение)


class _AudioDecoder(QObject):
    """Читает любой аудиофайл через QtMultimedia (mp3/ogg/flac/m4a...) в PcmAudio."""
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, path):
        super().__init__()
        self._raw = bytearray()
        self._fmt = None
        self._over = False
        self._dec = QAudioDecoder(self)
        self._dec.setSource(QUrl.fromLocalFile(path))
        self._dec.bufferReady.connect(self._on_buffer)
        self._dec.finished.connect(self._on_finished)
        err = getattr(self._dec, "errorOccurred", None)
        if err is not None:
            err.connect(lambda *_: self._fail(self._dec.errorString() or T("не смог прочитать файл")))
        # если данные вдруг перестали идти — не висим вечно
        self._watch = QTimer(self)
        self._watch.setSingleShot(True)
        self._watch.setInterval(8000)
        self._watch.timeout.connect(lambda: self._fail(T("не смог прочитать файл")))

    def start(self):
        self._watch.start()
        self._dec.start()

    def abort(self):
        self._over = True
        self._watch.stop()
        try:
            self._dec.stop()
        except Exception:  # noqa: BLE001
            pass

    def _fail(self, msg):
        if self._over:
            return
        self.abort()
        self.failed.emit(msg)

    @staticmethod
    def _kind_of(fmt):
        sf = fmt.sampleFormat()
        sfs = QAudioFormat.SampleFormat
        if sf == sfs.Int16:
            return "i16"
        if sf == sfs.Int32:
            return "i32"
        if sf == sfs.Float:
            return "f32"
        if sf == sfs.UInt8:
            return "u8"
        return None

    def _on_buffer(self):
        if self._over:
            return
        self._watch.start()
        while self._dec.bufferAvailable():
            buf = self._dec.read()
            if not buf.isValid():
                break
            fmt = buf.format()
            kind = self._kind_of(fmt)
            if kind is None:
                self._fail(T("неизвестный формат звука"))
                return
            if self._fmt is None:
                self._fmt = (fmt.sampleRate(), fmt.channelCount(), kind)
            self._raw += buf.constData().asstring(buf.byteCount())

    def _on_finished(self):
        if self._over:
            return
        self._on_buffer()          # забираем последние данные, если остались
        if self._over:
            return
        self._over = True
        self._watch.stop()
        if not self._raw or self._fmt is None:
            self.failed.emit(T("в файле не нашёл звука"))
            return
        rate, ch, kind = self._fmt
        self.done.emit(PcmAudio(self._raw, rate, ch, kind))


def _fmt_clock(sec):
    sec = max(0.0, sec)
    m = int(sec // 60)
    return f"{m}:{sec - m * 60:04.1f}"


class TrimPanel(QWidget):
    """Рамка над головой питомца: волна трека, два ползунка (начало/конец), кнопка «Ок»."""
    ok_clicked = pyqtSignal(float, float)   # начало, конец (секунды)
    cancel_clicked = pyqtSignal()
    play_clicked = pyqtSignal()             # прослушать именно выделенный кусок

    W = 392
    BODY_H = 142
    TAIL = 9
    PAD = 14
    OK_W = 50
    HANDLE_W = 8
    GRAB = 9
    ACCENT = QColor(45, 120, 230)

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus   # клавиатура остаётся у питомца
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.resize(self.W, self.BODY_H + self.TAIL + 4)
        self.mode = "msg"          # "msg" — просто текст, "wave" — редактор
        self.text = ""
        self.text_color = QColor(80, 80, 80)
        self.locked = False        # идёт сохранение: ничего не нажимается
        self.name = ""
        self.peaks = []
        self.peak_source = None    # функция (v0, v1, bins) -> громкости для видимой части
        self._peaks_key = None
        self.v0 = 0.0              # видимая часть трека (доли 0..1): Ctrl+колесо — приблизить
        self.v1 = 1.0
        self.duration = 0.0
        self.a = 0.0               # начало (доля 0..1)
        self.b = 1.0               # конец (доля 0..1)
        self._drag = None
        self.font_b = QFont("Segoe UI", 10)
        self.font_b.setBold(True)
        self.font_s = QFont("Segoe UI", 9)

    # ---- содержимое
    def bins(self):
        return max(10, int(self._wave().width() // 2))

    def set_message(self, text, color, locked=False):
        self.mode = "msg"
        self.text = text
        self.text_color = color
        self.locked = locked
        self._drag = None
        self.update()

    def set_audio(self, name, peak_source, duration):
        self.mode = "wave"
        self.name = name
        self.peak_source = peak_source
        self._peaks_key = None
        self.peaks = []
        self.duration = duration
        self.v0, self.v1 = 0.0, 1.0
        self.a, self.b = 0.0, 1.0
        self.locked = False
        self._drag = None
        self.update()

    # ---- геометрия
    def _wave(self):
        return QRectF(self.PAD, 34, self.W - self.PAD * 2 - self.OK_W - 10, 46)

    def _ok(self):
        w = self._wave()
        return QRectF(w.right() + 10, w.top() + 7, self.OK_W, 32)

    def _play(self):
        ok = self._ok()
        return QRectF(ok.left(), ok.bottom() + 8, self.OK_W, 32)

    def _close_rect(self):
        return QRectF(self.W - self.PAD - 14, 9, 14, 14)

    def _frac_to_x(self, f):
        w = self._wave()
        return w.left() + (f - self.v0) / (self.v1 - self.v0) * w.width()

    def _x_to_frac(self, x):
        w = self._wave()
        return self.v0 + (x - w.left()) / w.width() * (self.v1 - self.v0)

    def _handle_x(self):
        return self._frac_to_x(self.a), self._frac_to_x(self.b)

    def _zoom(self):
        return 1.0 / max(1e-9, self.v1 - self.v0)

    def _min_span(self):
        # сильнее всего можно приблизить до ~0.5 секунды на всю шкалу
        return min(1.0, max(0.5 / max(self.duration, 0.001), 1.0 / 2000.0))

    def _set_view(self, v0, span):
        span = max(self._min_span(), min(1.0, span))
        v0 = max(0.0, min(1.0 - span, v0))
        self.v0, self.v1 = v0, v0 + span
        self.update()

    def _visible_peaks(self):
        bins = self.bins()
        key = (round(self.v0, 7), round(self.v1, 7), bins)
        if key != self._peaks_key and self.peak_source is not None:
            self.peaks = self.peak_source(self.v0, self.v1, bins)
            self._peaks_key = key
        return self.peaks

    def _min_gap(self):
        return min(0.45, TRIM_MIN_SECONDS / max(self.duration, 0.001))

    def _move_handle(self, x):
        w = self._wave()
        # тянем ползунок за край приближенной шкалы — шкала едет следом
        span = self.v1 - self.v0
        if x < w.left() and self.v0 > 0.0:
            self._set_view(self.v0 - span * 0.04, span)
        elif x > w.right() and self.v1 < 1.0:
            self._set_view(self.v0 + span * 0.04, span)
        frac = max(0.0, min(1.0, self._x_to_frac(max(w.left(), min(w.right(), x)))))
        if self._drag == "a":
            self.a = max(0.0, min(frac, self.b - self._min_gap()))
        elif self._drag == "b":
            self.b = min(1.0, max(frac, self.a + self._min_gap()))
        self.update()

    # ---- рисование
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w_, h_ = self.width(), self.height()
        body = QRectF(2, 2, w_ - 4, h_ - 4 - self.TAIL)
        path = QPainterPath()
        path.addRoundedRect(body, 12, 12)
        tail = QPainterPath()
        cx = w_ / 2.0
        tail.moveTo(cx - 8, body.bottom() - 1)
        tail.lineTo(cx, body.bottom() + self.TAIL)
        tail.lineTo(cx + 8, body.bottom() - 1)
        tail.closeSubpath()
        path = path.united(tail)
        p.setPen(QPen(QColor(90, 90, 90), 2))
        p.setBrush(QColor(255, 255, 255, 245))
        p.drawPath(path)

        if self.mode == "msg":
            p.setFont(self.font_b)
            p.setPen(self.text_color)
            p.drawText(body.adjusted(16, 10, -16, -10),
                       int(Qt.AlignmentFlag.AlignCenter.value) | int(Qt.TextFlag.TextWordWrap.value), self.text)
            if not self.locked:
                self._paint_close(p)
            p.end()
            return

        # название файла
        p.setFont(self.font_s)
        p.setPen(QColor(70, 70, 70))
        fm = QFontMetrics(self.font_s)
        title = fm.elidedText(self.name, Qt.TextElideMode.ElideMiddle, int(self.W - self.PAD * 2 - 26))
        p.drawText(QRectF(self.PAD, 8, self.W - self.PAD * 2 - 26, 18),
                   int((Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter).value), title)
        self._paint_close(p)

        # волна
        w = self._wave()
        xa, xb = self._handle_x()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(238, 241, 247))
        p.drawRoundedRect(w, 5, 5)
        peaks = self._visible_peaks()
        n = len(peaks)
        if n:
            pitch = w.width() / n
            cy = w.center().y()
            half = w.height() / 2.0 - 3
            for i, v in enumerate(peaks):
                x = w.left() + i * pitch
                hh = max(1.0, v * half)
                inside = xa <= x + pitch / 2 <= xb
                p.setBrush(self.ACCENT if inside else QColor(172, 180, 192))
                p.drawRect(QRectF(x + 0.3, cy - hh, max(1.0, pitch - 0.8), 2 * hh))

        # приближено: снизу тонкая полоска — какая часть трека сейчас видна
        if self._zoom() > 1.001:
            track = QRectF(w.left(), w.bottom() + 6, w.width(), 3)
            p.setBrush(QColor(215, 220, 228))
            p.drawRoundedRect(track, 1.5, 1.5)
            p.setBrush(QColor(120, 130, 145))
            p.drawRoundedRect(QRectF(track.left() + self.v0 * track.width(), track.top(),
                                     max(4.0, (self.v1 - self.v0) * track.width()), 3), 1.5, 1.5)

        # ползунки (если ползунок ушёл за край приближенной шкалы — не рисуем)
        hw = self.HANDLE_W
        p.setClipRect(w.adjusted(-hw, -6, hw, 6))
        for x in (xa, xb):
            if x < w.left() - hw or x > w.right() + hw:
                continue
            p.setBrush(QColor(25, 80, 170))
            p.drawRoundedRect(QRectF(x - hw / 2.0, w.top() - 4, hw, w.height() + 8), 3, 3)
            p.setBrush(QColor(255, 255, 255, 220))
            p.drawRoundedRect(QRectF(x - 0.75, w.center().y() - 7, 1.5, 14), 0.75, 0.75)
        p.setClipping(False)

        # кнопка «Ок»
        ok = self._ok()
        p.setBrush(QColor(40, 160, 80))
        p.drawRoundedRect(ok, 8, 8)
        p.setFont(self.font_b)
        p.setPen(QColor(255, 255, 255))
        p.drawText(ok, int(Qt.AlignmentFlag.AlignCenter), T("Ок"))

        # кнопка «Play» — прослушать именно выделенный кусок, без сохранения
        play = self._play()
        p.setBrush(self.ACCENT)
        p.drawRoundedRect(play, 8, 8)
        tri = QPainterPath()
        cx, cy = play.center().x() - 2, play.center().y()
        s = 7.0
        tri.moveTo(cx - s * 0.6, cy - s)
        tri.lineTo(cx - s * 0.6, cy + s)
        tri.lineTo(cx + s * 0.9, cy)
        tri.closeSubpath()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(255, 255, 255))
        p.drawPath(tri)

        # время
        p.setFont(self.font_s)
        p.setPen(QColor(90, 90, 90))
        dur = self.duration
        txt = T("{} – {}     длина {}", _fmt_clock(self.a * dur), _fmt_clock(self.b * dur), _fmt_clock((self.b - self.a) * dur))
        z = self._zoom()
        txt += f"     ×{z:.0f}" if z >= 1.5 else T("     Ctrl+колесо — приблизить")
        p.drawText(QRectF(self.PAD, 119, self.W - self.PAD * 2, 18),
                   int((Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter).value), txt)
        p.end()

    def _paint_close(self, p):
        r = self._close_rect().adjusted(3, 3, -3, -3)
        p.setPen(QPen(QColor(130, 130, 130), 1.6))
        p.drawLine(r.topLeft(), r.bottomRight())
        p.drawLine(r.topRight(), r.bottomLeft())

    # ---- мышь
    def _near_handle(self, pos):
        w = self._wave()
        return w.adjusted(-self.GRAB, -6, self.GRAB, 6).contains(pos)

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.locked:
            return
        pos = event.position()
        if self.mode == "msg":
            self.cancel_clicked.emit()      # клик по сообщению — закрыть
            return
        if self._close_rect().adjusted(-3, -3, 3, 3).contains(pos):
            self.cancel_clicked.emit()
            return
        if self._ok().contains(pos):
            self.ok_clicked.emit(self.a * self.duration, self.b * self.duration)
            return
        if self._play().contains(pos):
            self.play_clicked.emit()
            return
        if self._near_handle(pos):
            xa, xb = self._handle_x()
            self._drag = "a" if abs(pos.x() - xa) <= abs(pos.x() - xb) else "b"
            self._move_handle(pos.x())

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self._drag:
            self._move_handle(pos.x())
            return
        if self.mode == "wave" and not self.locked:
            if self._near_handle(pos):
                self.setCursor(Qt.CursorShape.SizeHorCursor)
                return
            if (self._ok().contains(pos) or self._play().contains(pos)
                    or self._close_rect().contains(pos)):
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                return
        self.unsetCursor()

    def mouseReleaseEvent(self, event):
        self._drag = None

    def wheelEvent(self, event):
        """Ctrl + колесо — растянуть/сжать шкалу вокруг курсора.
        Просто колесо (когда шкала растянута) — листать влево/вправо."""
        if self.mode != "wave" or self.duration <= 0.0:
            return
        d = event.angleDelta()
        notches = (d.y() or d.x()) / 120.0
        if not notches:
            return
        span = self.v1 - self.v0
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            w = self._wave()
            x = max(w.left(), min(w.right(), event.position().x()))
            anchor = self._x_to_frac(x)                 # точка под курсором остаётся на месте
            rel = (x - w.left()) / w.width()
            new_span = max(self._min_span(), min(1.0, span / (1.35 ** notches)))
            self._set_view(anchor - rel * new_span, new_span)
        elif span < 1.0:
            self._set_view(self.v0 - notches * span * 0.15, span)
        event.accept()
