import os
import tempfile
import threading
import time
import urllib.request
from PyQt6.QtWidgets import QApplication, QToolTip
from PyQt6.QtGui import QColor, QCursor, QImage, QPixmap
from PyQt6.QtCore import QRect, QTimer, QUrl
from .image_buffer import (
    BUFFER_MAX_DOWNLOAD,
    IMAGE_EXTS,
    MODEL3D_ERR,
    MODEL_EXTS,
    load_buffer_image,
    model3d,
    prepare_buffer_image,
)
from .config import HAVE_AUDIO, HAVE_DECODER, SOUND_EXTS, enum_real_windows
from .i18n import T
from .trim import _AudioDecoder, _write_wav, load_wav_native, trim_audio_file
from .config import HAVE_AUDIO

if HAVE_AUDIO:
    from .config import QAudioOutput, QMediaPlayer


class PetMediaMixin:
    # ------------------------------------------- быстрая обрезка аудио (drag & drop)
    @staticmethod
    def _dropped_audio(mime):
        if not mime.hasUrls():
            return None
        for url in mime.urls():
            if url.isLocalFile():
                p = url.toLocalFile()
                if p.lower().endswith(SOUND_EXTS) and os.path.isfile(p):
                    return p
        return None

    @staticmethod
    def _dropped_images(mime):
        """Что перетащили: ("files", [пути]) — картинки с диска, ("image", QImage) — картинка из памяти
        (например, из браузера), ("urls", [адреса]) — картинки в интернете. Иначе None."""
        if mime.hasUrls():
            files = []
            web = []
            for url in mime.urls():
                if url.isLocalFile():
                    p = url.toLocalFile()
                    if p.lower().endswith(IMAGE_EXTS) and os.path.isfile(p):
                        files.append(p)
                elif url.scheme().lower() in ("http", "https"):
                    web.append(url.toString())
            if files:
                return ("files", files)
        else:
            web = []
        if mime.hasImage():
            img = mime.imageData()
            if isinstance(img, QImage) and not img.isNull():
                return ("image", img)
        if web:
            exts_ok = [u for u in web if urllib.parse.urlparse(u).path.lower().endswith(IMAGE_EXTS)]
            if exts_ok:
                return ("urls", exts_ok[:8])
            if mime.hasHtml() and "<img" in mime.html().lower():
                return ("urls", web[:1])
        return None

    @staticmethod
    def _dropped_models(mime):
        """Файлы 3D-моделей с диска (.glb .obj .fbx ...) — список путей, иначе пустой список."""
        out = []
        if mime.hasUrls():
            for url in mime.urls():
                if url.isLocalFile():
                    p = url.toLocalFile()
                    if p.lower().endswith(MODEL_EXTS) and os.path.isfile(p):
                        out.append(p)
        return out

    def dragEnterEvent(self, event):
        mime = event.mimeData()
        if self._dropped_audio(mime) or self._dropped_images(mime) or self._dropped_models(mime):
            event.acceptProposedAction()

    def dragMoveEvent(self, event):
        mime = event.mimeData()
        if self._dropped_audio(mime) or self._dropped_images(mime) or self._dropped_models(mime):
            event.acceptProposedAction()

    def dropEvent(self, event):
        mime = event.mimeData()
        path = self._dropped_audio(mime)
        if path:
            event.acceptProposedAction()
            self._open_trim(path)
            return
        got = self._dropped_images(mime)
        if got:
            event.acceptProposedAction()
            self._buffer_add(got)
            return
        models = self._dropped_models(mime)
        if models:
            event.acceptProposedAction()
            self._buffer_add_models(models)

    # ------------------------------------------------------------ 3D-модели в буфере
    def _buffer_add_models(self, paths):
        if model3d is None:
            QToolTip.showText(QCursor.pos(), T("Не удалось открыть модель: {}", T(MODEL3D_ERR)), None, QRect(), 4000)
            return
        started = False
        for p in paths:
            if self.buffer_win.has_key(p) or p in self._model_loading:
                continue
            self._model_loading.add(p)
            started = True
            threading.Thread(target=self._model_work, args=(p,), daemon=True).start()
        if started:
            QToolTip.showText(QCursor.pos(), T("⏳ Загружаю 3D-модель…"), None, QRect(), 2500)

    def _model_work(self, path):
        """Фоновый поток: читаем файл и рисуем превьюшку, чтобы не подвешивать питомца."""
        try:
            mesh = model3d.load_model(path)
            thumb = model3d.render_thumb(mesh, 192)
            self._model_signal.done.emit(path, mesh, thumb, "")
        except Exception as e:  # noqa: BLE001
            self._model_signal.done.emit(path, None, None, str(e) or type(e).__name__)

    def _on_model_loaded(self, path, mesh, thumb, err):
        self._model_loading.discard(path)
        if mesh is None:
            QToolTip.showText(QCursor.pos(), T("Не удалось открыть модель: {}", err), None, QRect(), 4000)
            return
        img = QImage(thumb.tobytes(), thumb.shape[1], thumb.shape[0], thumb.shape[1] * 4,
                     QImage.Format.Format_RGBA8888_Premultiplied).copy()
        if self.buffer_win.add_model(path, os.path.basename(path), mesh, QPixmap.fromImage(img)):
            self._buffer_feedback()

    # ------------------------------------------------------------ буфер картинок
    def _buffer_add(self, got):
        kind, data = got
        if kind == "files":
            for p in data:
                if self.buffer_win.has_key(p):
                    continue
                self.buffer_win.add_image(p, os.path.basename(p), load_buffer_image(p))
        elif kind == "image":
            n = self.buffer_win.count() + 1
            self.buffer_win.add_image("mem:%d:%d" % (time.monotonic_ns(), n), "image %d" % n, prepare_buffer_image(data))
        elif kind == "urls":
            for u in data:
                self._buffer_fetch(u)
        self._buffer_feedback()

    def _buffer_feedback(self):
        n = self.buffer_win.count()
        if n:
            QToolTip.showText(QCursor.pos(), T("📋 В буфере: {}", n), None, QRect(), 2000)

    def _buffer_fetch(self, url):
        """Картинка из интернета (перетащили из браузера): качаем в фоне, потом кладём в буфер."""
        def work():
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
                with urllib.request.urlopen(req, timeout=10) as r:
                    data = r.read(BUFFER_MAX_DOWNLOAD + 1)
                if len(data) <= BUFFER_MAX_DOWNLOAD:
                    self._buffer_signal.got.emit(url, data)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=work, daemon=True).start()

    def _on_buffer_downloaded(self, url, data):
        if self.buffer_win.has_key(url):
            return
        img = prepare_buffer_image(QImage.fromData(data))
        name = os.path.basename(urllib.parse.urlparse(url).path) or "image"
        if self.buffer_win.add_image(url, name, img):
            self._buffer_feedback()

    def _buffer_other_rects(self):
        """Границы окон других программ (логические px) — к ним магнитится окно буфера."""
        out = []
        for _h, l, t, r, b in enum_real_windows(int(self.buffer_win.winId())):
            L, T_ = self._to_logical(l, t)
            R, B = self._to_logical(r, b)
            out.append((int(round(L)), int(round(T_)), int(round(R)), int(round(B))))
        return out

    def _buffer_open(self):
        w = self.buffer_win
        if w.count() == 0:
            return
        if w.isVisible():
            w.raise_()
            return
        w.reset_view()
        if w.placed and QApplication.screenAt(w.geometry().center()) is None:
            w.placed = False                  # монитор пропал — ставим заново
        if not w.placed:
            body = float(self.cfg["body_height"])
            x = int(self._foot_x() + body * 0.5 + 10)
            if x + w.width() > self.screen_right:
                x = int(self._foot_x() - body * 0.5 - 10 - w.width())
            y = int(self._feet_y() - w.height())
            x = int(max(self.screen_left, min(self.screen_right - w.width(), x)))
            y = int(max(self.screen_top, y))
            w.move(x, y)
            w.placed = True
        w.show()
        w.raise_()

    def _buffer_clear(self):
        self.buffer_win.clear()

    def _trim_reset(self):
        """Останавливает чтение файла и освобождает память."""
        if self._trim_decoder is not None:
            self._trim_decoder.abort()
            self._trim_decoder.deleteLater()
            self._trim_decoder = None
        self._trim_audio = None

    def _trim_close(self):
        self._trim_token += 1
        self._trim_reset()
        if self._trim_preview_player is not None:
            self._trim_preview_player.stop()
        self.trim_panel.hide()
        self.trim_open = False
        self._idle_leave()

    def _trim_autoclose(self, token):
        if token == self._trim_token and not self._trim_busy:
            self._trim_close()

    def _place_trim_panel(self):
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05
        pw, ph = self.trim_panel.width(), self.trim_panel.height()
        bx = self._foot_x() - pw / 2.0
        by = head_y - ph
        for other in (self.bubble, self.timer_bubble, self.alert_bubble, self.dl_bubble,
                      self.song_bubble):
            if other.isVisible():
                by -= other.height() + 4
        bx = max(self.screen_left, min(self.screen_right - pw, bx))
        by = max(self.screen_top, by)
        self.trim_panel.move(int(round(bx)), int(round(by)))

    def _open_trim(self, path):
        if self._trim_busy:
            return   # пока сохраняется прошлый файл — новый не берём
        if self.mode_picker.isVisible():
            self._mode_picker_close()
        if self.sketch_panel.isVisible():
            self._sketch_close()
        self._trim_reset()
        self._trim_token += 1
        token = self._trim_token
        self.trim_path = path
        self._idle_enter()
        self.trim_open = True            # питомец встаёт и ждёт (поза ожидания из папки idle)
        self.frame_idx["walk"] = 0
        name = os.path.basename(path)
        self.trim_panel.set_message(T("Читаю «{}»…", name), QColor(80, 80, 80))
        self._place_trim_panel()
        self.trim_panel.show()

        audio = None
        if path.lower().endswith(".wav"):
            try:
                audio = load_wav_native(path)
            except Exception:  # noqa: BLE001  (например, float-wav) -> прочтёт QtMultimedia
                audio = None
        if audio is not None:
            self._on_trim_loaded(token, audio)
            return
        if not HAVE_DECODER:
            self._trim_error(token, T("Нет QtMultimedia — не могу прочитать этот файл"))
            return
        dec = _AudioDecoder(path)
        self._trim_decoder = dec
        dec.done.connect(lambda a, t=token: self._on_trim_loaded(t, a))
        dec.failed.connect(lambda m, t=token: self._trim_error(t, m))
        dec.start()

    def _trim_error(self, token, msg, delay=4500):
        if token != self._trim_token:
            return
        self._trim_reset()
        self.trim_panel.set_message(msg, QColor(200, 40, 40))
        QTimer.singleShot(delay, lambda t=token: self._trim_autoclose(t))

    def _on_trim_loaded(self, token, audio):
        if token != self._trim_token:
            return
        if self._trim_decoder is not None:
            self._trim_decoder.deleteLater()
            self._trim_decoder = None
        if audio.frames <= 0 or audio.duration < 0.1:
            self._trim_error(token, T("В файле нет звука"))
            return
        self._trim_audio = audio
        self.trim_panel.set_audio(os.path.basename(self.trim_path),
                                  lambda v0, v1, bins: audio.peaks(bins, v0, v1), audio.duration)

    def _ensure_preview_player(self):
        """Отдельный плеер для кнопки Play (не трогает звуки самого питомца)."""
        if self._trim_preview_player is not None:
            return
        self._trim_preview_path = os.path.join(
            tempfile.gettempdir(), f"pet_preview_{os.getpid()}.wav")
        out = QAudioOutput(self)
        out.setVolume(max(0.0, min(1.0, float(self.cfg.get("sound_volume", 0.8)))))
        player = QMediaPlayer(self)
        player.setAudioOutput(out)
        player.setLoops(QMediaPlayer.Loops.Once)
        self._trim_preview_out = out
        self._trim_preview_player = player

    def _on_trim_play(self):
        """Проигрывает именно тот кусок, что сейчас выделен ползунками (без сохранения)."""
        audio = self._trim_audio
        if audio is None or not HAVE_AUDIO:
            return
        dur = self.trim_panel.duration
        t0 = max(0.0, self.trim_panel.a * dur)
        t1 = min(dur, self.trim_panel.b * dur)
        if t1 - t0 < 0.02:
            return
        self._ensure_preview_player()
        self._stop_all_sounds()
        try:
            _write_wav(self._trim_preview_path, audio, t0, t1)
        except OSError:
            return
        # сбрасываем источник, чтобы плеер точно перечитал файл, даже если путь тот же
        self._trim_preview_player.setSource(QUrl())
        self._trim_preview_player.setSource(QUrl.fromLocalFile(self._trim_preview_path))
        self._trim_preview_player.play()

    def _on_trim_ok(self, t0, t1):
        audio = self._trim_audio
        if audio is None or self._trim_busy:
            return
        if self._trim_preview_player is not None:
            self._trim_preview_player.stop()
        token = self._trim_token
        if t0 < 0.01 and t1 > audio.duration - 0.01:
            self.trim_panel.set_message(T("Ничего не обрезано"), QColor(80, 80, 80))
            QTimer.singleShot(1200, lambda t=token: self._trim_autoclose(t))
            return
        self._trim_busy = True
        self.trim_panel.set_message(T("Сохраняю…"), QColor(80, 80, 80), locked=True)
        path = self.trim_path

        def work():
            try:
                note = trim_audio_file(path, audio, t0, t1)
                self._trim_signal.done.emit(token, True, note)
            except PermissionError:
                self._trim_signal.done.emit(token, False, T("файл занят — закрой его в плеере и попробуй снова"))
            except Exception as exc:  # noqa: BLE001
                self._trim_signal.done.emit(token, False, str(exc))

        threading.Thread(target=work, daemon=True).start()

    def _on_trim_done(self, token, ok, msg):
        self._trim_busy = False
        if token != self._trim_token:
            return
        self._trim_audio = None
        if ok:
            self.trim_panel.set_message(T("Готово ✓") + (f"\n{msg}" if msg else ""), QColor(30, 150, 60))
            delay = 1500 if not msg else 4500
        else:
            self.trim_panel.set_message(T("Не вышло: {}", msg), QColor(200, 40, 40))
            delay = 5000
        QTimer.singleShot(delay, lambda t=token: self._trim_autoclose(t))
