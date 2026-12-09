import ctypes
import os
import queue
import re
import sys
import threading
import time
from PyQt6.QtWidgets import QApplication, QToolTip
from PyQt6.QtGui import QCursor
from PyQt6.QtCore import QMimeData, QPoint, QRect, QTimer, QUrl
from ctypes import wintypes
from .config import BASE_DIR, IS_WINDOWS, save_config
from .winhooks import FIX_BUBBLE_SECONDS, SHOT_PENDING_SECONDS, SHOT_PROMPT_SECONDS, ShotOverlay, ShotPrompt, _KeyHook, _SEL_SKIP_CLASSES, _ShotMouseHook, _is_text_target, _send_ctrl_c, _send_ctrl_v, _send_enter, _send_replace, _send_text, _switch_layout
from .typofix import (
    FIX_CLEAR,
    FIX_SHOW,
    SEL_MAX_CHARS,
    TypoTracker,
    _model,
    convert_keys,
    convert_text,
    judge_selection,
    selection_lang,
)
from .typo_windows import FixBubble
from .i18n import T
from .sprites import _pose_log
from .sketch import make_sticker_webp, tg_add_sticker
from .config import IS_WINDOWS

if IS_WINDOWS:
    from .winhooks import _u32


class PetToolsMixin:
    # ----------------------------------------------- скриншот по колёсику мыши
    def _shot_init(self):
        """Колёсико мыши в любом окне -> выделить область -> скриншот. Потом, как только
        кликнешь в поле ввода, рядом с курсором спросит «Вставить скриншот?».
        Выключить: screenshot_tool = false в pet_config.json."""
        self._shot_img = None            # готовый скриншот или стикер, ждёт вставки (QImage)
        self._shot_is_sticker = False    # это стикер (PNG без фона), а не скриншот
        self._sticker_path = ""          # файл последнего стикера
        self._shot_time = 0.0
        self._shot_busy = False          # открыт оверлей выделения
        self._shot_overlay = None
        self._shot_deadline = 0.0
        self._shot_target_sticker = None  # стикер, в который предлагаем вставить рисунок (а не Ctrl+V в чужое окно)
        self._shot_hook = None
        self._shot_prompt = ShotPrompt()
        self._shot_prompt.yes_clicked.connect(self._shot_yes)
        self._shot_prompt.no_clicked.connect(self._shot_no)
        shots_on = bool(self.cfg.get("screenshot_tool", True))
        if not IS_WINDOWS or not (shots_on or self.cfg.get("sticker_tool", True)):
            return
        self._shot_hook = _ShotMouseHook()      # нужен и стикерам: слышит клик в поле ввода
        self._shot_hook.swallow = bool(self.cfg.get("screenshot_swallow_middle", True)) and shots_on
        self._shot_hook.start()
        self._shot_timer = QTimer(self)
        self._shot_timer.setInterval(30)
        self._shot_timer.timeout.connect(self._shot_poll)
        self._shot_timer.start()

    def _shot_poll(self):
        hook = self._shot_hook
        if hook is None:
            return
        while True:
            try:
                kind, x, y = hook.events.get_nowait()
            except queue.Empty:
                break
            try:
                if kind == "mid":
                    if self.cfg.get("screenshot_tool", True):
                        self._shot_start(x, y)
                elif kind == "l" and self._shot_img is not None and not self._shot_busy:
                    lx, ly = self._to_logical(x, y)
                    if self._shot_prompt.isVisible() and self._shot_prompt.geometry().contains(int(lx), int(ly)):
                        continue     # клик по самому вопросу
                    QTimer.singleShot(130, lambda x=x, y=y: self._shot_after_click(x, y))
            except Exception:  # noqa: BLE001
                import traceback
                _pose_log("ОШИБКА в _shot_poll:\n" + traceback.format_exc())
        now = time.monotonic()
        if self._shot_prompt.isVisible() and now > self._shot_deadline:
            self._shot_prompt.hide()     # не ответили — вопрос пропадает, скриншот остаётся
        if self._shot_img is not None and now - self._shot_time > SHOT_PENDING_SECONDS:
            self._shot_img = None
            self._shot_prompt.hide()

    def _shot_start(self, x, y):
        if self._shot_busy:              # колёсико во время выделения — отмена
            if self._shot_overlay is not None:
                self._shot_overlay.cancel()
            return
        was_prompt = self._shot_prompt.isVisible()
        self._shot_prompt.hide()
        if was_prompt:
            QApplication.processEvents()
            time.sleep(0.03)             # чтобы вопрос не попал на снимок
        lx, ly = self._to_logical(x, y)
        screen = QApplication.screenAt(QPoint(int(lx), int(ly))) or QApplication.primaryScreen()
        bg = screen.grabWindow(0)        # экран «замораживается» в этот момент
        self._shot_busy = True
        ov = ShotOverlay(screen, bg)
        ov.done.connect(self._shot_done)
        self._shot_overlay = ov
        ov.show()
        ov.raise_()
        ov.activateWindow()
        ov.setFocus()

    def _shot_done(self, img):
        self._shot_busy = False
        self._shot_overlay = None
        if img is None or img.isNull():
            return
        self._shot_is_sticker = False
        self._shot_img = img
        self._shot_time = time.monotonic()
        QToolTip.showText(QCursor.pos(), T("Скриншот готов — кликните в поле ввода, чтобы вставить"),
                          None, QRect(), 2800)

    def _shot_after_click(self, x, y):
        """Через мгновение после левого клика: если попали в поле ввода — спрашиваем."""
        if self._shot_img is None or self._shot_busy:
            return
        tgt = getattr(self, "_shot_target_sticker", None)
        if tgt is not None:
            lx0, ly0 = self._to_logical(x, y)
            if tgt.geometry().contains(int(lx0), int(ly0)):
                return                   # клик внутри стикера — вопрос про этот стикер остаётся
            self._shot_target_sticker = None
        if not _is_text_target(x, y):
            self._shot_prompt.hide()
            return
        pr = self._shot_prompt
        pr.set_image(self._shot_img, T("Вставить стикер?") if self._shot_is_sticker else "")
        lx, ly = self._to_logical(x, y)
        screen = QApplication.screenAt(QPoint(int(lx), int(ly))) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        px, py = lx + 16.0, ly + 22.0
        if py + pr.height() > area.bottom():
            py = ly - pr.height() - 14.0           # снизу нет места — над курсором
        px = max(area.left(), min(area.right() - pr.width(), px))
        py = max(area.top(), py)
        pr.move(int(round(px)), int(round(py)))
        self._shot_deadline = time.monotonic() + SHOT_PROMPT_SECONDS
        if not pr.isVisible():
            pr.show()
        pr.raise_()

    def _shot_offer_for_sticker(self, st):
        """Двойной клик по стикеру (открылось поле для текста): если рисунок из нотатки ждёт вставки — спросить."""
        if self._shot_img is None or self._shot_busy or not self._shot_is_sticker:
            return
        pr = self._shot_prompt
        pr.set_image(self._shot_img, T("Вставить стикер?"))
        g = st.geometry()
        screen = QApplication.screenAt(g.center()) or QApplication.primaryScreen()
        area = screen.availableGeometry()
        px = g.x() + (g.width() - pr.width()) / 2.0
        py = g.y() - pr.height() - 8.0
        if py < area.top():
            py = g.bottom() + 8.0
        px = max(area.left(), min(area.right() - pr.width(), px))
        py = max(area.top(), min(area.bottom() - pr.height(), py))
        pr.move(int(round(px)), int(round(py)))
        self._shot_target_sticker = st
        self._shot_deadline = time.monotonic() + SHOT_PROMPT_SECONDS
        if not pr.isVisible():
            pr.show()
        pr.raise_()

    def _shot_no(self):
        self._shot_target_sticker = None
        self._shot_prompt.hide()
        self._shot_img = None            # «Нет» — скриншот забываем

    def _shot_yes(self):
        """«Да»: кладём картинку в буфер, жмём Ctrl+V в том окне, куда кликнули, а
        прежнее содержимое буфера обмена через пару секунд возвращаем на место."""
        self._shot_prompt.hide()
        tgt = getattr(self, "_shot_target_sticker", None)
        self._shot_target_sticker = None
        if tgt is not None:               # спрашивали про стикер на экране — вставляем рисунок прямо в него
            img, self._shot_img = self._shot_img, None
            path = self._sticker_path
            if img is not None and path and os.path.isfile(path):
                try:
                    tgt.insert_image(path)
                except Exception as exc:  # noqa: BLE001
                    _pose_log("вставка рисунка в стикер: " + repr(exc))
            return
        img, self._shot_img = self._shot_img, None
        if img is None:
            return
        cb = QApplication.clipboard()
        saved = None
        try:
            md = cb.mimeData()
            if md is not None and md.formats():
                saved = QMimeData()
                for fmt in md.formats():
                    saved.setData(fmt, md.data(fmt))
        except Exception:  # noqa: BLE001
            saved = None
        sfile = (self._sticker_webp or self._sticker_path) if self._shot_is_sticker else ""
        mode = str(self.cfg.get("sticker_paste_mode", "file")).lower()
        if sfile and mode in ("file", "both"):
            # файл .webp: Telegram принимает его как стикер, прозрачность сохраняется
            md_new = QMimeData()
            md_new.setUrls([QUrl.fromLocalFile(sfile)])
            if mode == "both":
                md_new.setImageData(img)
            cb.setMimeData(md_new)
        else:
            cb.setImage(img)
        QTimer.singleShot(120, _send_ctrl_v)

        def restore():
            try:
                cur = cb.mimeData()
                if saved is not None and cur is not None and (cur.hasImage() or cur.hasUrls()):
                    cb.setMimeData(saved)
            except Exception:  # noqa: BLE001
                pass
        if saved is not None:
            QTimer.singleShot(2000, restore)

    # ------------------------------------------------ неправильная раскладка
    def _fix_init(self):
        """Как в Punto Switcher: если слово набрано не на той раскладке — спрашиваем
        «Перевести?». Выключить: layout_fix = false в pet_config.json."""
        self.fix_bubble = FixBubble()
        self.fix_bubble.yes_clicked.connect(self._fix_yes)
        self.fix_bubble.no_clicked.connect(self._fix_no)
        self._fix_tracker = TypoTracker()
        self._fix_deadline = 0.0
        self._fix_hook = None
        self._sel_pending = None    # (окно, раскладка текста, текст, исправленный текст) — вопрос про выделенное
        self._sel_token = 0
        if not IS_WINDOWS or not self.cfg.get("layout_fix", True):
            return
        _model("ru")   # заранее собираем «словарь», чтобы первое слово не тормозило
        _model("en")
        self._fix_hook = _KeyHook()
        self._fix_hook.start()
        self._fix_timer = QTimer(self)
        self._fix_timer.setInterval(30)
        self._fix_timer.timeout.connect(self._fix_poll)
        self._fix_timer.start()

    def _fix_poll(self):
        """Разбирает всё, что хук успел услышать, и показывает/прячет вопрос."""
        hook = self._fix_hook
        if hook is None:
            return
        tr = self._fix_tracker
        while True:
            try:
                ev = hook.events.get_nowait()
            except queue.Empty:
                break
            if ev[0] == "enter":
                # Enter проглочен хуком: первый Enter = «Да». Если исправлять уже нечего — отдаём его окну
                if not (self.fix_bubble.isVisible() and tr.active and self._fix_yes(drain=False)):
                    _send_enter()
            elif ev[0] == "k":
                _, vk, shift, caps, mods, hwnd, pid, layout = ev
                if pid == os.getpid():
                    continue   # печатают в окне самого питомца — не вмешиваемся
                if self._sel_pending is not None:      # начали печатать — выделенное уже неактуально
                    self._sel_pending = None
                    self._fix_hide()
                lang = "ru" if layout == 0x0419 else ("en" if (layout & 0xFF) == 0x09 else None)
                res = tr.feed(vk, shift, caps, mods, hwnd, lang)
                if res == FIX_SHOW:
                    self._fix_show()
                elif res == FIX_CLEAR:
                    self._fix_hide()
            elif ev[0] == "sel":
                self._sel_start(ev[1], ev[2])
            else:
                lx, ly = self._to_logical(ev[1], ev[2])
                if self.fix_bubble.isVisible() and self.fix_bubble.geometry().contains(int(lx), int(ly)):
                    continue   # клик по самому вопросу — не сбрасываем
                if self._sel_pending is not None:      # клик в другое место — выделение снято
                    self._sel_pending = None
                    self._fix_hide()
                if tr.reset():   # клик мышью: курсор мог уехать, старый набор больше не годится
                    self._fix_hide()
        if self.fix_bubble.isVisible() and time.monotonic() > self._fix_deadline:
            if self._sel_pending is not None:
                self._sel_pending = None    # про выделенное не ответили — просто пропадает
            else:
                tr.mute()      # не ответили — вопрос пропадает и до конца строки не повторяется
            self._fix_hide()

    def _fix_show(self):
        if self._game_block:
            self._fix_hide()
            return
        tr = self._fix_tracker
        span = tr.pending_keys()
        if not span or tr.lang is None:
            self._fix_hide()
            return
        other = "ru" if tr.lang == "en" else "en"
        self.fix_bubble.set_phrase(convert_keys(span, other).strip())
        self._fix_deadline = time.monotonic() + FIX_BUBBLE_SECONDS
        if self._fix_hook is not None:
            self._fix_hook.swallow_hwnd = tr.hwnd            # теперь первый Enter в этом окне = «Да»
        self._place_fix_bubble()
        if not self.fix_bubble.isVisible():
            self.fix_bubble.show()

    def _fix_hide(self):
        if self._fix_hook is not None:
            self._fix_hook.swallow_hwnd = 0                  # Enter снова идёт в программу как обычно
        self.fix_bubble.hide()

    def _fix_no(self):
        if self._sel_pending is not None:
            self._sel_pending = None
        else:
            self._fix_tracker.mute()
        self._fix_hide()

    def _fix_yes(self, drain=True):
        """«Да» (кнопка или первый Enter): стираем набранную кашу в том окне, где печатали,
        печатаем её же на нужной раскладке и переключаем раскладку окна.
        Возвращает True, если текст исправлен."""
        if self._sel_pending is not None:
            return self._sel_yes()
        if drain:
            self._fix_poll()   # сначала разбираем всё, что набрано до клика
        tr = self._fix_tracker
        span = tr.pending_keys()
        hwnd, lang = tr.hwnd, tr.lang
        self._fix_hide()
        if not span or not hwnd or lang is None:
            return False
        if _u32.GetForegroundWindow() != hwnd:
            _u32.SetForegroundWindow(hwnd)
            time.sleep(0.08)
            if _u32.GetForegroundWindow() != hwnd:
                tr.reset()
                return False
        for vk in (0x11, 0x12, 0x5B, 0x5C):   # Ctrl/Alt/Win зажаты — Backspace сделает не то
            if _u32.GetAsyncKeyState(vk) & 0x8000:
                tr.reset()
                return False
        other = "ru" if lang == "en" else "en"
        _send_replace(len(span), convert_keys(span, other))
        _switch_layout(hwnd, other)
        tr.reset()
        return True

    # ---- выделил кусок текста мышью → «Перевести выделенное?» ----
    def _sel_start(self, x, y):
        """Закончили выделять мышью (протянули или двойной клик). Проверяем, что это поле ввода
        в чужом окне, и чуть погодя читаем выделенное."""
        if not self.cfg.get("selection_fix", True) or self._game_block:
            return
        lx, ly = self._to_logical(x, y)
        if self.fix_bubble.isVisible() and self.fix_bubble.geometry().contains(int(lx), int(ly)):
            return
        hwnd = int(_u32.GetForegroundWindow() or 0)
        if not hwnd:
            return
        pid = wintypes.DWORD(0)
        _u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if int(pid.value) == os.getpid():
            return
        buf = ctypes.create_unicode_buffer(256)
        _u32.GetClassNameW(hwnd, buf, 256)
        if buf.value in _SEL_SKIP_CLASSES:
            return
        if not _is_text_target(x, y):
            return
        self._sel_token += 1
        tok = self._sel_token
        QTimer.singleShot(160, lambda: self._sel_copy(tok, hwnd))

    def _sel_copy(self, tok, hwnd):
        if tok != self._sel_token or int(_u32.GetForegroundWindow() or 0) != hwnd:
            return
        for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C):   # зажат Shift/Ctrl/Alt/Win — Ctrl+C превратится в другое сочетание
            if _u32.GetAsyncKeyState(vk) & 0x8000:
                return
        cb = QApplication.clipboard()
        saved = None
        try:
            md = cb.mimeData()
            if md is not None and md.formats():
                saved = QMimeData()
                for fmt in md.formats():
                    saved.setData(fmt, md.data(fmt))
        except Exception:  # noqa: BLE001
            saved = None
        try:
            cb.clear()
        except Exception:  # noqa: BLE001
            return
        _send_ctrl_c()
        self._sel_wait(tok, hwnd, saved, 0)

    def _sel_wait(self, tok, hwnd, saved, tries):
        cb = QApplication.clipboard()
        text = ""
        try:
            md = cb.mimeData()
            if md is not None and md.hasText():
                text = md.text()
        except Exception:  # noqa: BLE001
            text = ""
        if not text and tries < 8 and tok == self._sel_token:
            QTimer.singleShot(40, lambda: self._sel_wait(tok, hwnd, saved, tries + 1))
            return
        try:                      # прежний буфер обмена — на место
            if saved is not None:
                cb.setMimeData(saved)
        except Exception:  # noqa: BLE001
            pass
        if tok != self._sel_token or not text.strip() or len(text) > SEL_MAX_CHARS:
            return
        if int(_u32.GetForegroundWindow() or 0) != hwnd:
            return
        lang = selection_lang(text)
        if lang is None:
            return
        if not judge_selection(text, lang, bool(self.cfg.get("selection_fix_always", False))):
            return
        conv = convert_text(text, lang)
        self._fix_tracker.reset()
        self._sel_pending = (hwnd, lang, text, conv)
        lines = conv.strip().splitlines() or [conv.strip()]
        shown = lines[0] + (" …" if len(lines) > 1 else "")
        self.fix_bubble.set_phrase(shown, "Перевести выделенное?")
        self._fix_deadline = time.monotonic() + FIX_BUBBLE_SECONDS
        if self._fix_hook is not None:
            self._fix_hook.swallow_hwnd = 0                  # Enter тут не «Да»: он заменил бы выделение переносом
        self._place_fix_bubble()
        if not self.fix_bubble.isVisible():
            self.fix_bubble.show()

    def _sel_yes(self):
        """«Да» про выделенное: печатаем исправленный текст поверх выделения и переключаем раскладку."""
        hwnd, lang, _text, conv = self._sel_pending
        self._sel_pending = None
        self._fix_hide()
        if _u32.GetForegroundWindow() != hwnd:
            _u32.SetForegroundWindow(hwnd)
            time.sleep(0.08)
            if _u32.GetForegroundWindow() != hwnd:
                return False
        for vk in (0x10, 0x11, 0x12, 0x5B, 0x5C):
            if _u32.GetAsyncKeyState(vk) & 0x8000:
                return False
        _send_text(conv)
        _switch_layout(hwnd, "ru" if lang == "en" else "en")
        self._fix_tracker.reset()
        return True

    def _place_fix_bubble(self):
        """Над головой, выше всех остальных окошек."""
        b = self.fix_bubble
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05 - self._mic_offset()
        bx = self._foot_x() - b.width() / 2.0
        by = head_y - b.height()
        for other in (self.bubble, self.timer_bubble, self.alert_bubble, self.dl_bubble,
                      self.song_bubble, self.trim_panel, self.sketch_panel):
            if other.isVisible():
                by -= other.height() + 4
        if self.sketch_panel.isVisible():
            by -= self.note_title.height()
        bx = max(self.screen_left, min(self.screen_right - b.width(), bx))
        by = max(self.screen_top, by)
        b.move(int(round(bx)), int(round(by)))

    # ------------------------------------------------ стикер: рисуем и сохраняем в PNG
    def _place_sketch_panel(self):
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05
        pw, ph = self.sketch_panel.width(), self.sketch_panel.height()
        bx = self._foot_x() - pw / 2.0
        by = head_y - ph
        for other in (self.bubble, self.timer_bubble, self.alert_bubble, self.dl_bubble,
                      self.song_bubble):
            if other.isVisible():
                by -= other.height() + 4
        bx = max(self.screen_left, min(self.screen_right - pw, bx))
        by = max(self.screen_top, by)
        self.sketch_panel.move(int(round(bx)), int(round(by)))
        nt = self.note_title
        ny = max(self.screen_top, by - nt.height() + 4)
        nt.move(int(round(bx + (pw - nt.width()) / 2.0)), int(round(ny)))

    def _sketch_open(self):
        if self._game_block:
            return
        if self.trim_open:
            if self._trim_busy:
                return
            self._trim_close()            # рамка обрезки и дощечка вместе не нужны
        self.sketch_panel.clear()
        self._idle_enter()
        self.trim_open = True             # питомец встаёт и ждёт (поза ожидания из папки idle)
        self.frame_idx["walk"] = 0
        self._place_sketch_panel()
        self.sketch_panel.show()
        self.sketch_panel.raise_()
        self.note_title.show()
        self.note_title.raise_()

    def _tg_upload(self):
        """Если в конфиге есть токен бота и ID — добавляем стикер в личный набор Telegram."""
        token = str(self.cfg.get("tg_bot_token", "")).strip()
        uid = str(self.cfg.get("tg_user_id", "")).strip()
        name = re.sub(r"[^A-Za-z0-9_]", "", str(self.cfg.get("tg_set_name", "pet_stickers"))) or "pet_stickers"
        if not (token and uid and self._sticker_webp):
            return
        path = self._sticker_webp
        QToolTip.showText(QCursor.pos(), T("Добавляю стикер в набор Telegram…"), None, QRect(), 3000)

        def work():
            ok, msg = tg_add_sticker(token, uid, name, path)
            self._tg_signal.done.emit(ok, msg)
        threading.Thread(target=work, daemon=True).start()

    def _tg_done(self, ok, msg):
        if ok:
            text = T("Стикер в наборе — открой панель стикеров в Telegram (он первый)")
        else:
            text = T("Не добавился в Telegram: {}", msg)
            _pose_log("стикер -> Telegram: " + msg)
        QToolTip.showText(QCursor.pos(), text, None, QRect(), 5000)

    def _sketch_style(self):
        """Выбрали цвет или толщину — запоминаем в конфиге."""
        self.cfg["sticker_pen"] = float(self.sketch_panel.pen_w)
        self.cfg["sticker_color"] = self.sketch_panel.pen_color.name()
        self.cfg["sticker_bg"] = self.sketch_panel.bg_color.name()
        self.cfg["sticker_png"] = bool(self.sketch_panel.png_mode)
        save_config(self.cfg)

    def _sketch_close(self):
        self.sketch_panel.hide()
        self.note_title.hide()
        self.sketch_panel.clear()
        if not self.trim_panel.isVisible():
            self.trim_open = False
            self._idle_leave()

    # ------------------------------------------------ двойной клик: выбор «Заметка» / «Стикер»
    def _place_mode_picker(self):
        head_y = self._feet_y() - float(self.cfg["body_height"]) * 1.05
        pw, ph = self.mode_picker.width(), self.mode_picker.height()
        bx = self._foot_x() - pw / 2.0
        by = head_y - ph
        for other in (self.bubble, self.timer_bubble, self.alert_bubble, self.dl_bubble,
                      self.song_bubble):
            if other.isVisible():
                by -= other.height() + 4
        bx = max(self.screen_left, min(self.screen_right - pw, bx))
        by = max(self.screen_top, by)
        self.mode_picker.move(int(round(bx)), int(round(by)))

    def _mode_picker_open(self):
        if self._game_block:
            return
        if self.trim_open:
            if self._trim_busy:
                return
            self._trim_close()
        self._idle_enter()
        self.trim_open = True             # питомец стоит на месте, пока выбираешь
        self.frame_idx["walk"] = 0
        self._place_mode_picker()
        self.mode_picker.show()
        self.mode_picker.raise_()

    def _mode_picker_close(self):
        self.mode_picker.hide()
        if not self.trim_panel.isVisible() and not self.sketch_panel.isVisible():
            self.trim_open = False
            self._idle_leave()

    def _mode_chosen(self, kind):
        if kind == "note":
            self.mode_picker.hide()
            self.trim_open = False        # дальше всё как раньше: _sketch_open сам поставит питомца в ожидание
            self._sketch_open()
        else:
            self._mode_picker_close()
            self._spawn_sticker_note()

    def _spawn_image_sticker(self, path, pos):
        """Рисунок из нотатки (PNG без фона) — в стикер из sticker.py."""
        try:
            if BASE_DIR not in sys.path:
                sys.path.insert(0, BASE_DIR)
            import sticker as _stk
            _stk.create_image_sticker(path, QPoint(pos.x(), pos.y()))
        except Exception as exc:  # noqa: BLE001
            _pose_log("рисунок в стикер (sticker.py): " + repr(exc))

    def _spawn_sticker_note(self):
        """Стикер из sticker.py (лежит рядом с main.py) — отдельное окошко-стикер на рабочем столе."""
        try:
            if BASE_DIR not in sys.path:
                sys.path.insert(0, BASE_DIR)
            import sticker as _stk
            st = _stk.StylishSquareSticker(
                title="ИНФО-СТИКЕР",
                body=getattr(_stk, "DEFAULT_STICKER_TEXT", "ERUBLAZEPRO"),
                spawn_centered=True,
            )
            st.show_with_animation()
        except Exception as exc:  # noqa: BLE001
            _pose_log("стикер (sticker.py): " + repr(exc))
            QToolTip.showText(QCursor.pos(), T("Не получилось открыть стикер: {}", str(exc)), None, QRect(), 4000)

    def _sketch_ok(self):
        """«Ок»: рисунок без фона -> PNG в папке stickers; дальше ждёт клика в поле ввода."""
        img = self.sketch_panel.result_image()
        self._sketch_close()
        if img is None or img.isNull():
            return                         # ничего не нарисовали — просто закрываем
        self._sticker_path = ""
        try:
            folder = os.path.join(BASE_DIR, "stickers")
            os.makedirs(folder, exist_ok=True)
            path = os.path.join(folder, time.strftime("sticker_%Y%m%d_%H%M%S") + ".png")
            if img.save(path, "PNG"):
                self._sticker_path = path
            self._sticker_webp = ""
            wpath = path[:-4] + ".webp"
            if make_sticker_webp(img, wpath, 8 if self.sketch_panel.png_mode else 0):
                self._sticker_webp = wpath
        except Exception:  # noqa: BLE001
            pass
        self._shot_img = img
        self._shot_is_sticker = True
        self._shot_time = time.monotonic()
        note = ".webp" if self._sticker_webp else ".png (WebP не получился: pip install pillow)"
        QToolTip.showText(QCursor.pos(), T("Стикер готов — кликните в поле ввода, чтобы вставить") + "\n" + note,
                          None, QRect(), 3500)
        self._tg_upload()
