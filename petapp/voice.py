import queue
import threading
import time
from PyQt6.QtCore import QObject, pyqtSignal
from array import array
from .config import HAVE_AUDIO, IS_WINDOWS
from .i18n import T
from .transparency import TRANSLATE_LANG_BY_CODE, _PhraseCutter, _transp_log, gtranslate
from .config import HAVE_AUDIO

if HAVE_AUDIO:
    from .config import QAudioOutput, QMediaPlayer


# ----------------------------------------------------------------------------
# Режим переводчика: слушает микрофон и звук системы, распознаёт речь на выбранном
# языке и сразу переводит её на другой — окошко показывает только перевод.
# Нужны библиотеки:  pip install SpeechRecognition PyAudioWPatch
# Перевод — бесплатный Google Translate обычным HTTP-запросом (см. gtranslate выше),
# без ключа и без библиотек. Распознавание речи — бесплатный сервис Google (нужен
# интернет). Звук и текст на диск не пишутся.
# ----------------------------------------------------------------------------
class _TranslateSignal(QObject):
    result = pyqtSignal(str, str)   # распознанный оригинал, перевод
    notice = pyqtSignal(str)        # сообщение для облачка (например, не стоит библиотека)


class TranslateListener:
    """Слушает микрофон и звук системы, режет на фразы (см. _PhraseCutter), распознаёт
    речь на языке translate_from и сразу переводит её на translate_to. Всё в фоновых
    потоках, наружу — только сигналы _TranslateSignal."""

    def __init__(self, cfg, signal, own_busy):
        self.cfg = cfg
        self.sig = signal
        self.own_busy = own_busy
        self.active = False
        self._gen = 0
        self._phrases = queue.Queue(maxsize=12)
        self._pa = None
        self._streams = []
        self._workers_started = False
        self.from_code = "ru"
        self.to_code = "en"
        self._last_text = ""
        self._last_time = 0.0

    def set_langs(self, from_code, to_code):
        self.from_code = from_code
        self.to_code = to_code
        self._last_text = ""   # сменили языки — не считаем это повтором прошлой фразы

    def start(self, from_code, to_code):
        self.from_code, self.to_code = from_code, to_code
        if self.active:
            return
        try:
            import speech_recognition  # noqa: F401
        except ImportError:
            self.sig.notice.emit(T("Режиму переводчика нужна библиотека:\n")
                                 + "pip install SpeechRecognition")
            return
        try:
            import pyaudiowpatch  # noqa: F401
        except ImportError:
            self.sig.notice.emit(T("Режиму переводчика нужна библиотека:\n")
                                 + "pip install PyAudioWPatch")
            return
        self.active = True
        self._gen += 1
        self._last_text = ""
        if not self._workers_started:
            self._workers_started = True
            threading.Thread(target=self._recognize_loop, daemon=True).start()
        threading.Thread(target=self._open_streams, args=(self._gen,), daemon=True).start()

    def stop(self):
        self.active = False
        self._gen += 1
        self._close()
        try:
            while True:
                self._phrases.get_nowait()
        except queue.Empty:
            pass

    def _close(self):
        for st in self._streams:
            try:
                st.stop_stream()
                st.close()
            except Exception:  # noqa: BLE001
                pass
        self._streams = []
        if self._pa is not None:
            try:
                self._pa.terminate()
            except Exception:  # noqa: BLE001
                pass
        self._pa = None

    # ---- захват звука
    def _make_callback(self, channels, cutter, gen, is_loopback):
        def cb(in_data, frame_count, time_info, status):
            import pyaudiowpatch as pyaudio
            if gen != self._gen or not self.active:
                return (None, pyaudio.paComplete)
            try:
                if is_loopback and self.own_busy():
                    mono = bytes(len(in_data) // max(1, channels))   # свои звуки питомца не слушаем
                elif channels > 1:
                    a = array("h")
                    a.frombytes(in_data)
                    mono = a[0::channels].tobytes()
                else:
                    mono = in_data
                cutter.feed(mono, frame_count / float(cutter.rate))
            except Exception:  # noqa: BLE001
                pass
            return (None, pyaudio.paContinue)
        return cb

    def _push_phrase(self, data, rate):
        try:
            self._phrases.put_nowait((data, rate))
        except queue.Full:
            pass   # не успеваем распознавать — старое важнее не задерживать

    def _open_streams(self, gen):
        import pyaudiowpatch as pyaudio
        pa = pyaudio.PyAudio()
        self._pa = pa
        opened = []
        if self.cfg.get("translate_mic", True):
            try:
                dev = pa.get_default_input_device_info()
                rate = int(dev["defaultSampleRate"])
                cut = _PhraseCutter(rate, float(self.cfg.get("translate_mic_rms", 300)),
                                    self._push_phrase)
                st = pa.open(format=pyaudio.paInt16, channels=1, rate=rate, input=True,
                             input_device_index=dev["index"], frames_per_buffer=max(256, rate // 10),
                             stream_callback=self._make_callback(1, cut, gen, False))
                self._streams.append(st)
                opened.append(T("микрофон"))
                _transp_log(f"переводчик: микрофон {dev['name']} ({rate} Гц)")
            except Exception as exc:  # noqa: BLE001
                _transp_log(f"переводчик: микрофон не открылся: {exc}")
        if self.cfg.get("translate_system", True) and IS_WINDOWS:
            try:
                host = pa.get_host_api_info_by_type(pyaudio.paWASAPI)
                spk = pa.get_device_info_by_index(host["defaultOutputDevice"])
                if not spk.get("isLoopbackDevice"):
                    for lb in pa.get_loopback_device_info_generator():
                        if spk["name"] in lb["name"]:
                            spk = lb
                            break
                    else:
                        raise RuntimeError("нет loopback-устройства")
                rate = int(spk["defaultSampleRate"])
                ch = max(1, int(spk["maxInputChannels"]))
                cut = _PhraseCutter(rate, float(self.cfg.get("translate_system_rms", 120)),
                                    self._push_phrase)
                st = pa.open(format=pyaudio.paInt16, channels=ch, rate=rate, input=True,
                             input_device_index=spk["index"], frames_per_buffer=max(256, rate // 10),
                             stream_callback=self._make_callback(ch, cut, gen, True))
                self._streams.append(st)
                opened.append(T("звук компьютера"))
                _transp_log(f"переводчик: звук системы {spk['name']} ({rate} Гц, каналов {ch})")
            except Exception as exc:  # noqa: BLE001
                _transp_log(f"переводчик: звук системы не открылся: {exc}")
        if gen != self._gen:
            self._close()
            return
        if not opened:
            self.sig.notice.emit(T("Не получилось открыть ни микрофон,\nни звук компьютера"))

    # ---- распознавание речи + перевод
    def _recognize_loop(self):
        import speech_recognition as sr
        rec = sr.Recognizer()
        while True:
            data, rate = self._phrases.get()
            if not self.active:
                continue
            speech_lang = TRANSLATE_LANG_BY_CODE.get(self.from_code, ("", "", "ru-RU"))[2]
            try:
                text = rec.recognize_google(sr.AudioData(data, rate, 2), language=speech_lang)
            except sr.UnknownValueError:
                continue
            except Exception as exc:  # noqa: BLE001
                _transp_log(f"переводчик: распознавание: {exc}")
                time.sleep(1.0)
                continue
            if not self.active or not text:
                continue
            now = time.monotonic()
            if text == self._last_text and now - self._last_time < 4.0:
                continue   # та же фраза подряд — не переводим второй раз
            self._last_text = text
            self._last_time = now
            try:
                translated = gtranslate(text, self.from_code, self.to_code)
            except Exception as exc:  # noqa: BLE001
                _transp_log(f"переводчик: перевод не удался: {exc}")
                continue
            if self.active and translated:
                self.sig.result.emit(text, translated)
