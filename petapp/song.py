import asyncio
import collections
import io
import math
import sys
import threading
import time
import wave
from PyQt6.QtCore import QObject, pyqtSignal
from array import array
from .config import DEBUG_PATH, IS_WINDOWS
from .i18n import T


# ----------------------------------------------------------------------------
# Распознавание музыки («как Шазам»)
# ----------------------------------------------------------------------------
# Питомец слушает то, что играет в колонках/наушниках (звук системы, WASAPI loopback —
# микрофон не нужен), и пока что-то играет, раз в несколько секунд отправляет в Shazam
# кусочек трека (~8 с). Если трек узнан — сообщает название и исполнителя.
# Нужны библиотеки:   pip install shazamio PyAudioWPatch
# Кусочек живёт только в памяти на время запроса, на диск ничего не пишется.
SONG_SAMPLE_SECONDS = 8.0   # сколько секунд трека отправляем на распознавание
SONG_LOUD_RMS = 60.0        # громкость (int16), выше которой считаем, что что-то играет
SONG_RETRY_SECONDS = 15.0   # если трек не узнали — повторить через столько секунд
SONG_GIVEUP_SECONDS = 90.0  # после трёх неудач подряд — подождать подольше (речь, шум и т.п.)
DANCE_QUICK_START = 3.0     # столько секунд подряд играет музыка — и питомец уже танцует (без ожидания Shazam)
SONG_QUIET_RESET = 20.0     # столько секунд тишины — и тот же трек можно объявить снова


def _song_log(msg):
    """Короткая строка про музыку в pet_debug.txt (дописывается в конец)."""
    try:
        with open(DEBUG_PATH, "a", encoding="utf-8") as f:
            f.write(f"[музыка] {msg}\n")
    except OSError:
        pass


def _rms16(data):
    """Громкость куска звука (16 бит), смотрим ~400 отсчётов — этого хватает и это быстро."""
    n = len(data) // 2
    if n <= 0:
        return 0.0
    a = array("h")
    a.frombytes(data[:n * 2])
    if sys.byteorder == "big":
        a.byteswap()
    sub = a[::max(1, n // 400)]
    return math.sqrt(sum(v * v for v in sub) / len(sub))


class _SongSignal(QObject):
    """Фоновый поток сообщает окну питомца: трек узнан / что-то не так."""
    found = pyqtSignal(str, str)   # название, исполнитель
    notice = pyqtSignal(str)       # сообщение для облачка (например, не стоит библиотека)


class SongListener:
    """Слушает звук системы и узнаёт трек. Всё в фоновом потоке, окна не трогает —
    только шлёт сигнал _SongSignal.found."""

    def __init__(self, cfg, signal, own_busy):
        self.cfg = cfg
        self.sig = signal
        self.own_busy = own_busy            # функция: питомец сам сейчас играет звук?
        self._lock = threading.Lock()
        self._chunks = collections.deque()  # (время, байты, громко ли)
        self.rate = 44100
        self.channels = 2
        self.last_loud = 0.0                # когда последний раз было слышно музыку
        self.loud_run_start = 0.0           # с какого момента музыка играет без перерыва (для быстрого старта танца)
        self.last_gap = 0.0                 # когда звук прерывался/менялся: образец берём только ПОСЛЕ этого
        self._quiet_since = None
        self._last_cb = 0.0
        self._pa = None
        self._stream = None
        self._device = None                 # имя устройства вывода, с которого слушаем
        self._started = False

    def start(self):
        if not IS_WINDOWS or self._started:
            return
        self._started = True
        threading.Thread(target=self._run, daemon=True).start()

    def playing_for(self):
        """Сколько секунд музыка играет без перерыва (0 — сейчас тихо)."""
        if not self.is_playing() or not self.loud_run_start:
            return 0.0
        return time.monotonic() - self.loud_run_start

    def is_playing(self):
        """Слышно ли сейчас музыку (за последние ~3 секунды)."""
        return time.monotonic() - self.last_loud < 3.0

    # ---- захват звука системы
    def _default_device_name(self):
        import pyaudiowpatch as pyaudio
        pa = pyaudio.PyAudio()
        try:
            host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            return pa.get_device_info_by_index(host["defaultOutputDevice"])["name"]
        finally:
            pa.terminate()

    def _close(self):
        try:
            if self._stream is not None:
                self._stream.stop_stream()
                self._stream.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            if self._pa is not None:
                self._pa.terminate()
        except Exception:  # noqa: BLE001
            pass
        self._stream = None
        self._pa = None

    def _open(self):
        import pyaudiowpatch as pyaudio
        self._close()
        pa = pyaudio.PyAudio()
        try:
            host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
            spk = pa.get_device_info_by_index(host["defaultOutputDevice"])
            out_name = spk["name"]
            if not spk.get("isLoopbackDevice"):
                for lb in pa.get_loopback_device_info_generator():
                    if out_name in lb["name"]:
                        spk = lb
                        break
                else:
                    raise RuntimeError("нет loopback-устройства для " + out_name)
            self.rate = int(spk["defaultSampleRate"])
            self.channels = max(1, int(spk["maxInputChannels"]))
            with self._lock:
                self._chunks.clear()
                self.last_gap = time.monotonic()
                self._quiet_since = None
                self._last_cb = 0.0
            stream = pa.open(
                format=pyaudio.paInt16, channels=self.channels, rate=self.rate,
                frames_per_buffer=max(256, self.rate // 10), input=True,
                input_device_index=spk["index"], stream_callback=self._callback)
        except Exception:
            pa.terminate()
            raise
        self._pa = pa
        self._stream = stream
        self._device = out_name
        _song_log(f"слушаю: {out_name} ({self.rate} Гц, каналов: {self.channels})")

    def _callback(self, in_data, frame_count, time_info, status):
        """Вызывается PortAudio примерно 10 раз в секунду. Работает быстро: только
        складывает кусочек в память и отмечает, громко ли он."""
        try:
            now = time.monotonic()
            own = bool(self.own_busy())    # свои звуки питомца (таймер, мысли...) не считаем музыкой
            loud = (not own) and _rms16(in_data) >= SONG_LOUD_RMS
            with self._lock:
                if own:
                    self.last_gap = now
                if loud:
                    if self._quiet_since is not None and now - self._quiet_since >= 0.6:
                        self.last_gap = now - 0.1       # после паузы — это уже новый кусок
                    self._quiet_since = None
                    if now - self.last_loud > 2.5:      # короткие тихие места в песне не сбрасывают отсчёт
                        self.loud_run_start = now       # музыка только что началась
                    self.last_loud = now
                elif self._quiet_since is None:
                    self._quiet_since = now
                if self._last_cb and now - self._last_cb > 0.6:
                    self.last_gap = now - 0.1           # поток замолкал (в тишине Windows может ничего не присылать)
                self._last_cb = now
                self._chunks.append((now, in_data, loud))
                while self._chunks and now - self._chunks[0][0] > SONG_SAMPLE_SECONDS * 2:
                    self._chunks.popleft()
        except Exception:  # noqa: BLE001
            pass
        return (None, 0)    # 0 = paContinue

    def _take_window(self):
        """Последние SONG_SAMPLE_SECONDS секунд сплошного звука (после последнего перерыва)
        или None, если такого куска ещё нет / в нём в основном тишина."""
        need = int(SONG_SAMPLE_SECONDS * self.rate) * self.channels * 2
        with self._lock:
            after = self.last_gap
            chunks = [c for c in self._chunks if c[0] > after]
        if not chunks or time.monotonic() - chunks[-1][0] > 1.0:
            return None
        data = b"".join(c[1] for c in chunks)
        if len(data) < need:
            return None
        if sum(1 for c in chunks if c[2]) / len(chunks) < 0.6:
            return None
        return data[-need:]

    def _mono_wav(self, raw):
        a = array("h")
        a.frombytes(raw)
        if sys.byteorder == "big":
            a.byteswap()
        ch = self.channels
        if ch >= 2:
            mono = array("h", [(l + r) >> 1 for l, r in zip(a[0::ch], a[1::ch])])
        else:
            mono = a
        if sys.byteorder == "big":
            mono.byteswap()
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(self.rate)
            w.writeframes(mono.tobytes())
        return buf.getvalue()

    @staticmethod
    async def _recognize(wav_bytes):
        from shazamio import Shazam
        shazam = Shazam()
        try:
            recognize = getattr(shazam, "recognize", None) or shazam.recognize_song   # старые версии
            return await asyncio.wait_for(recognize(wav_bytes), timeout=30)
        finally:
            close = getattr(shazam, "close", None)   # закрываем соединение, чтобы не копились сессии
            if close is not None:
                try:
                    await close()
                except Exception:  # noqa: BLE001
                    pass

    # ---- главный цикл
    def _missing(self, what):
        _song_log(f"нет библиотеки {what}: pip install shazamio PyAudioWPatch")
        self.sig.notice.emit(T("Для музыки нужна библиотека {}\npip install shazamio PyAudioWPatch", what))

    def _run(self):
        try:
            import pyaudiowpatch  # noqa: F401
        except ImportError:
            self._missing("PyAudioWPatch")
            return
        try:
            import shazamio  # noqa: F401
        except ImportError:
            self._missing("shazamio")
            return
        _song_log("слушатель запущен")

        warned = False
        last_probe = 0.0
        last_check = 0.0
        next_try = 0.0
        fails = 0
        last_key = None
        pending = None      # (название, исполнитель, ключ): другой трек, который ждёт второго подтверждения
        while True:
            time.sleep(0.5)
            if not self.cfg.get("song_detect", True):
                continue
            now = time.monotonic()

            # поток ещё не открыт или устройство вывода сменили (наушники, колонки)
            if self._stream is None or now - last_probe > 10.0:
                last_probe = now
                try:
                    if self._stream is None or self._default_device_name() != self._device:
                        self._open()
                        warned = False
                except Exception as exc:  # noqa: BLE001
                    if not warned:
                        _song_log(f"не смог начать слушать звук системы: {exc!r}")
                        warned = True
                    continue

            if now - self.last_loud > SONG_QUIET_RESET:
                last_key = None     # долго была тишина — тот же трек можно объявить снова
                pending = None
                fails = 0
            if self.last_gap > last_check:
                # звук прерывался: возможно, начался другой трек — не ждём полный срок
                next_try = min(next_try, last_check + 10.0)
            if now < next_try:
                continue
            raw = self._take_window()
            if raw is None:
                continue

            last_check = time.monotonic()
            recheck = max(8.0, float(self.cfg.get("song_recheck_seconds", 25.0)))
            try:
                result = asyncio.run(self._recognize(self._mono_wav(raw)))
            except Exception as exc:  # noqa: BLE001
                _song_log(f"запрос к Shazam не удался: {exc!r}")
                next_try = time.monotonic() + 30.0
                continue

            track = result.get("track") if isinstance(result, dict) else None
            if not track:
                fails += 1
                next_try = time.monotonic() + (SONG_RETRY_SECONDS if fails < 3 else SONG_GIVEUP_SECONDS)
                if fails == 1:
                    _song_log("трек не узнан")
                continue
            fails = 0
            next_try = time.monotonic() + recheck
            title = str(track.get("title") or "").strip()
            artist = str(track.get("subtitle") or "").strip()
            key = str(track.get("key") or f"{artist}|{title}")
            if not title:
                continue
            if key == last_key:
                if pending is not None:
                    _song_log(f"случайный ответ отброшен: {pending[1]} — {pending[0]}")
                pending = None
                continue
            if last_key is not None:
                # трек уже объявлен, а Shazam назвал другой: часто это ошибка на неудачном куске
                # (тихое вступление, другая версия, посторонний звук). Меняем, только если
                # следующая проверка (через ~10 с) назовёт тот же новый трек.
                if pending is None or pending[2] != key:
                    pending = (title, artist, key)
                    _song_log(f"возможно, сменился трек: {artist} — {title}; проверяю ещё раз")
                    next_try = time.monotonic() + 10.0
                    continue
            pending = None
            last_key = key
            _song_log(f"узнал: {artist} — {title}")
            if self.is_playing():       # пока искали, музыку могли выключить
                self.sig.found.emit(title, artist)
