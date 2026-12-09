from . import i18n
import math
import os
import random
import tempfile
from PyQt6.QtWidgets import QApplication, QWidgetAction
from PyQt6.QtCore import QUrl, Qt
from .config import BASE_DIR, HAVE_AUDIO, HAVE_SOUND_EFFECT
from .sprites import _pose_log, find_sound
from .config import HAVE_AUDIO, HAVE_SOUND_EFFECT

if HAVE_AUDIO:
    from .config import QAudioOutput, QMediaPlayer

if HAVE_SOUND_EFFECT:
    from .config import QSoundEffect


MENU_BG = os.path.join(BASE_DIR, "menu_bg.png")
# Поля между краем «листа» (menu_bg.png) и кнопками, px: сверху, справа, снизу, слева.
# Кнопки не вылезают за лист, если поля побольше; хочешь кнопки ближе к краю листа — уменьши числа.
MENU_PAD = (44, 42, 48, 40)

# Звук при наведении на пункты меню: щелчок кнопки, программа создаёт его сама (_menu_click_wav).
# Громкость — та же, что у остальных звуков (sound_volume).
MENU_SOUND_NAME = "menu"
_MENU_SND = {"effect": None, "player": None, "out": None, "key": None, "cfg": None, "decoder": None, "action": None}


def set_menu_sound_cfg(cfg):
    """Запоминает настройки и заранее загружает звук меню, чтобы первое наведение не тормозило."""
    _MENU_SND["cfg"] = cfg
    try:
        _menu_sound_prepare()
    except Exception as exc:  # noqa: BLE001
        _pose_log("звук меню не загрузился: " + repr(exc))


def _menu_use_effect(path):
    effect = QSoundEffect(QApplication.instance())
    effect.setSource(QUrl.fromLocalFile(path))
    _MENU_SND["effect"] = effect


def _menu_use_player(path):
    app = QApplication.instance()
    _MENU_SND["out"] = QAudioOutput(app)
    _MENU_SND["player"] = QMediaPlayer(app)
    _MENU_SND["player"].setAudioOutput(_MENU_SND["out"])
    _MENU_SND["player"].setSource(QUrl.fromLocalFile(path))


def _menu_click_wav():
    """Синтезирует щелчок кнопки (45 мс, 16 бит, моно) во временный WAV и возвращает путь."""
    import wave
    rate = 44100
    rnd = random.Random(7)                       # щелчок всегда одинаковый
    samples, prev = [], 0.0
    for i in range(int(rate * 0.045)):
        t = i / rate
        noise = rnd.uniform(-1.0, 1.0)
        snap = (noise - prev) * 0.5 * math.exp(-t / 0.0009)        # сухой «тык» контакта
        prev = noise
        body = (0.55 * math.sin(math.tau * 2100 * t) * math.exp(-t / 0.0055)    # звонкая часть
                + 0.30 * math.sin(math.tau * 3900 * t) * math.exp(-t / 0.0025)  # блеск
                + 0.35 * math.sin(math.tau * 620 * t) * math.exp(-t / 0.0080))  # корпус
        fade = min(1.0, t / 0.0004, (0.045 - t) / 0.004)           # без треска по краям
        samples.append((snap * 0.6 + body) * max(0.0, fade))
    peak = max(abs(v) for v in samples) or 1.0
    data = b"".join(int(v / peak * 0.7 * 32767).to_bytes(2, "little", signed=True) for v in samples)
    path = os.path.join(tempfile.gettempdir(), "architectus_menu_click.wav")
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(data)
    return path


def _write_footstep_wav(path):
    """Синтезирует звук шага (140 мс, 16 бит, моно): глухой удар стопы о пол + шорох подошвы,
    и пишет его в указанный файл."""
    import wave
    rate = 44100
    rnd = random.Random(1)                        # шаг всегда одинаковый
    dur = 0.14
    n = int(rate * dur)
    samples, prev_noise = [], 0.0
    for i in range(n):
        t = i / rate
        thump = (0.9 * math.sin(math.tau * 95 * t) * math.exp(-t / 0.028)     # удар пятки
                 + 0.5 * math.sin(math.tau * 60 * t) * math.exp(-t / 0.045))  # низкий корпус
        noise = rnd.uniform(-1.0, 1.0)
        scuff = (noise * 0.6 + prev_noise * 0.4) * math.exp(-t / 0.012)       # трение подошвы
        prev_noise = noise
        fade_in = min(1.0, t / 0.002)
        fade_out = min(1.0, (dur - t) / 0.02)
        env = fade_in * fade_out                  # без щелчков по краям
        samples.append((thump * 0.8 + scuff * 0.35) * env)
    peak = max(abs(v) for v in samples) or 1.0
    data = b"".join(
        int(max(-1.0, min(1.0, v / peak)) * 0.85 * 32767).to_bytes(2, "little", signed=True)
        for v in samples
    )
    with wave.open(path, "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(rate)
        f.writeframes(data)


def _ensure_footstep_file(log=None):
    """Если в папке frames (ходьба) ещё нет ни одного аудиофайла — кладёт туда синтезированный
    звук шага напрямую, рядом с PNG-кадрами. Дальше он подхватывается той же find_sound(),
    что и обычный файл, добавленный вручную: отдельного пути в загрузке звуков не нужно."""
    folder = os.path.join(BASE_DIR, "frames")
    if find_sound(folder):
        return
    path = os.path.join(folder, "_shag_auto.wav")
    try:
        os.makedirs(folder, exist_ok=True)
        if not os.path.exists(path):
            _write_footstep_wav(path)
        if log:
            log(f"[звук walk] создан автоматически: {path}")
    except OSError as exc:
        if log:
            log(f"[звук walk] не удалось создать {path}: {exc!r}")


def _menu_sound_prepare():
    """Создаёт и загружает щелчок меню один раз за запуск (файл sound/menu.* не нужен)."""
    if not HAVE_AUDIO or _MENU_SND["key"] is not None:
        return
    path = _menu_click_wav()
    if HAVE_SOUND_EFFECT:
        _menu_use_effect(path)
    else:
        _menu_use_player(path)
    _MENU_SND["key"] = path


def _menu_hover_sound(action):
    """Пункт меню под мышью / выбран стрелками: проиграть звук меню с начала."""
    try:
        if not HAVE_AUDIO or action is None or action.isSeparator() or not action.isEnabled():
            return
        if isinstance(action, QWidgetAction):                 # ползунок громкости и т.п. — без звука
            return
        cfg = _MENU_SND["cfg"] or {}
        if not cfg.get("sound_enabled", True):
            return
        if action == _MENU_SND["action"]:                     # та же кнопка — мышь просто водят по ней
            return
        _MENU_SND["action"] = action
        volume = max(0.0, min(1.0, float(cfg.get("sound_volume", 0.8))))
        effect = _MENU_SND["effect"]
        if effect is not None:
            effect.setVolume(volume)
            effect.play()
            return
        player = _MENU_SND["player"]
        if player is None:
            return
        _MENU_SND["out"].setVolume(volume)
        player.setPosition(0)                                 # без stop(): он и давал задержки
        if player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
            player.play()
    except Exception:  # noqa: BLE001
        pass


def _menu_sound_reset():
    """Открылось новое меню (не подменю): забываем прошлую кнопку."""
    if QApplication.activePopupWidget() is None:
        _MENU_SND["action"] = None


def _style_classic_menu(menu):
    """Обычная тема: стандартное чёрное окошко с кнопками (как было в самом начале)."""
    menu.setStyleSheet("""
        QMenu {
            background-color: #1b1b1b;
            color: #f2f2f2;
            border: 1px solid #5a5a5a;
            padding: 3px;
            font: 10pt "Segoe UI";
        }
        QMenu::item {
            padding: 6px 26px 6px 22px;
            background: transparent;
        }
        QMenu::item:selected {
            background-color: #3c3c3c;
        }
        QMenu::item:disabled {
            color: #8c8c8c;
        }
        QMenu::indicator {
            width: 12px;
            height: 12px;
            margin-left: 5px;
            border: 1px solid #777;
            border-radius: 2px;
            background: #2a2a2a;
        }
        QMenu::indicator:checked {
            background: #4aa3ff;
            border: 1px solid #9fd0ff;
        }
        QMenu::separator {
            height: 1px;
            background: #555;
            margin: 4px 6px;
        }
    """)


def _style_blueprint_menu(menu):
    """Меню по ПКМ: тема «чертёж» (menu_bg.png рядом с main.py) или обычная тёмная (см. MENU_THEME)."""
    if not menu.property("hover_snd"):                      # звук при наведении — для меню и всех подменю
        menu.setProperty("hover_snd", True)
        menu.hovered.connect(_menu_hover_sound)
        menu.aboutToShow.connect(_menu_sound_reset)
    if i18n.MENU_THEME == "classic":
        _style_classic_menu(menu)
        return
    if not os.path.isfile(MENU_BG):
        return
    # без рамки и без системной тени, прозрачный фон -> видна только картинка
    menu.setWindowFlags(menu.windowFlags()
                        | Qt.WindowType.FramelessWindowHint
                        | Qt.WindowType.NoDropShadowWindowHint)
    menu.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
    url = MENU_BG.replace("\\", "/")
    menu.setStyleSheet(f"""
        QMenu {{
            border-image: url("{url}") 0 0 0 0 stretch stretch;
            background: transparent;
            /* отступы, чтобы пункты были внутри сетки, а не на загнутых краях */
            padding: {MENU_PAD[0]}px {MENU_PAD[1]}px {MENU_PAD[2]}px {MENU_PAD[3]}px;
        }}
        /* каждый пункт — прямоугольная кнопка в стиле чертежа */
        QMenu::item {{
            color: white;
            font: bold 9pt "Consolas";
            padding: 5px 22px 5px 12px;
            margin: 3px 6px;
            background: rgba(8, 28, 70, 215);
            border: 1px solid rgba(255, 255, 255, 200);
            border-radius: 4px;
        }}
        QMenu::item:selected {{
            background: rgba(20, 70, 160, 235);
            border: 2px solid white;
            padding: 4px 21px 4px 11px;
        }}
        QMenu::item:pressed {{
            background: rgba(4, 18, 50, 245);
        }}
        /* неактивные пункты (подпись громкости) — просто текст, без кнопки */
        QMenu::item:disabled {{
            color: rgba(255, 255, 255, 190);
            background: transparent;
            border: 1px solid transparent;
            margin: 1px 6px;
        }}
        QMenu::right-arrow {{
            width: 8px;
            height: 8px;
            margin-right: 8px;
        }}
        QMenu::separator {{
            height: 1px;
            background: rgba(255, 255, 255, 150);
            margin: 6px 4px;
        }}
    """)
