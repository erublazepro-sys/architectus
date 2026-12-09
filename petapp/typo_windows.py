from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtCore import QPointF, QRect, QRectF, Qt, pyqtSignal
from PyQt6.QtWidgets import QWidget
from .i18n import T


class FixBubble(QWidget):
    """Вопрос над головой питомца: «Перевести?» и кнопки «Да» / «Нет»."""
    yes_clicked = pyqtSignal()
    no_clicked = pyqtSignal()

    TITLE = "Не та раскладка. Перевести? (Enter — да)"
    PAD = 12
    TAIL = 9
    BTN_W = 64
    BTN_H = 28
    GAP = 10
    MAX_TEXT_W = 300

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus   # клик по кнопке не уводит фокус из окна, где печатал
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.font_t = QFont("Segoe UI", 9)
        self.font_p = QFont("Segoe UI", 11)
        self.font_p.setBold(True)
        self.font_b = QFont("Segoe UI", 10)
        self.font_b.setBold(True)
        self.phrase = ""
        self._yes = QRectF()
        self._no = QRectF()
        self.set_phrase("")

    def set_phrase(self, phrase, title=None):
        self._title = title if title is not None else self.TITLE
        fm_t = QFontMetrics(self.font_t)
        fm_p = QFontMetrics(self.font_p)
        self.phrase = fm_p.elidedText(phrase, Qt.TextElideMode.ElideRight, self.MAX_TEXT_W)
        text_w = max(fm_t.horizontalAdvance(T(self._title)), fm_p.horizontalAdvance(self.phrase),
                     2 * self.BTN_W + self.GAP)
        w = text_w + 2 * self.PAD + 4
        body_h = self.PAD + fm_t.height() + 4 + fm_p.height() + 10 + self.BTN_H + self.PAD
        self.resize(int(w), int(body_h + self.TAIL + 4))
        btn_y = 2 + body_h - self.PAD - self.BTN_H
        x0 = (w - (2 * self.BTN_W + self.GAP)) / 2.0
        self._yes = QRectF(x0, btn_y, self.BTN_W, self.BTN_H)
        self._no = QRectF(x0 + self.BTN_W + self.GAP, btn_y, self.BTN_W, self.BTN_H)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        body = QRectF(2, 2, w - 4, h - 4 - self.TAIL)
        path = QPainterPath()
        path.addRoundedRect(body, 10, 10)
        tail = QPainterPath()
        cx = w / 2.0
        tail.moveTo(cx - 8, body.bottom() - 1)
        tail.lineTo(cx, body.bottom() + self.TAIL)
        tail.lineTo(cx + 8, body.bottom() - 1)
        tail.closeSubpath()
        path = path.united(tail)
        p.setPen(QPen(QColor(90, 90, 90), 2))
        p.setBrush(QColor(255, 255, 255, 245))
        p.drawPath(path)

        fm_t = QFontMetrics(self.font_t)
        fm_p = QFontMetrics(self.font_p)
        y = body.top() + self.PAD
        p.setFont(self.font_t)
        p.setPen(QColor(110, 110, 110))
        p.drawText(QRectF(body.left(), y, body.width(), fm_t.height()),
                   int(Qt.AlignmentFlag.AlignCenter), T(self._title))
        y += fm_t.height() + 4
        p.setFont(self.font_p)
        p.setPen(QColor(40, 40, 40))
        p.drawText(QRectF(body.left(), y, body.width(), fm_p.height()),
                   int(Qt.AlignmentFlag.AlignCenter), self.phrase)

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


class TranslateWindow(QWidget):
    """Окошко режима переводчика: сверху два языка («с» / «на») и кнопка «поменять
    местами» между ними, снизу — текст последнего перевода. Крестик выключает весь
    режим (так же, как повторный выбор в меню по ПКМ)."""
    swap_clicked = pyqtSignal()
    close_clicked = pyqtSignal()
    lang_clicked = pyqtSignal(str)   # "from" или "to" — какой язык нажали

    W = 320
    PAD = 14
    TAIL = 9
    HEAD_H = 46
    MIN_TEXT_H = 50
    BOX_W = 124
    BOX_H = 26

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setMouseTracking(True)
        self.from_name = "Русский"
        self.to_name = "English"
        self.text = T("Слушаю…")
        self.listening = True
        self.font_lang = QFont("Segoe UI", 9)
        self.font_lang.setBold(True)
        self.font_txt = QFont("Segoe UI", 12)
        self._text_h = self.MIN_TEXT_H
        self._from_r = QRectF()
        self._to_r = QRectF()
        self._swap_r = QRectF()
        self._close_r = QRectF()
        self._text_r = QRectF()
        self._hover = None
        self._relayout()

    def _relayout(self):
        fm = QFontMetrics(self.font_txt)
        rect = fm.boundingRect(QRect(0, 0, self.W - 2 * self.PAD, 600),
                               int(Qt.TextFlag.TextWordWrap), self.text)
        self._text_h = max(self.MIN_TEXT_H, rect.height() + 16)
        body_h = self.HEAD_H + self._text_h
        self.resize(self.W + 6, body_h + self.TAIL + 8)
        self._from_r = QRectF(self.PAD + 2, 12, self.BOX_W, self.BOX_H)
        self._to_r = QRectF(self.W - self.PAD - 2 - self.BOX_W, 12, self.BOX_W, self.BOX_H)
        self._swap_r = QRectF(self.W / 2.0 - 13, 11, 26, 26)
        self._close_r = QRectF(self.W - 24, 8, 16, 16)
        self._text_r = QRectF(self.PAD, self.HEAD_H, self.W - 2 * self.PAD, self._text_h - 10)
        self.update()

    def set_langs(self, from_name, to_name):
        self.from_name, self.to_name = from_name, to_name
        self.update()

    def set_text(self, text, listening=False):
        self.text = text or T("Слушаю…")
        self.listening = listening
        self._relayout()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        body = QRectF(2, 2, w - 4, h - 4 - self.TAIL)
        path = QPainterPath()
        path.addRoundedRect(body, 14, 14)
        tail = QPainterPath()
        cx = w / 2.0
        tail.moveTo(cx - 8, body.bottom() - 1)
        tail.lineTo(cx, body.bottom() + self.TAIL)
        tail.lineTo(cx + 8, body.bottom() - 1)
        tail.closeSubpath()
        path = path.united(tail)
        p.setPen(QPen(QColor(90, 90, 90), 2))
        p.setBrush(QColor(255, 255, 255, 250))
        p.drawPath(path)

        # две кнопки языков — выпадающие списки со стрелочкой ▾
        p.setFont(self.font_lang)
        for key, r, name in (("from", self._from_r, self.from_name), ("to", self._to_r, self.to_name)):
            hot = self._hover == key
            p.setPen(QPen(QColor(45, 120, 230) if hot else QColor(205, 210, 222), 1))
            p.setBrush(QColor(226, 234, 250) if hot else QColor(238, 241, 247))
            p.drawRoundedRect(r, 12, 12)
            p.setPen(QColor(40, 40, 60))
            p.drawText(r.adjusted(10, 0, -22, 0),
                       int(Qt.AlignmentFlag.AlignCenter), name)
            # стрелочка вниз справа: подсказка, что тут можно выбрать язык
            ax, ay = r.right() - 15, r.center().y()
            p.setPen(QPen(QColor(45, 120, 230) if hot else QColor(90, 95, 115), 2,
                          Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
            p.drawLine(QPointF(ax - 4, ay - 2), QPointF(ax, ay + 2))
            p.drawLine(QPointF(ax, ay + 2), QPointF(ax + 4, ay - 2))

        # стрелка «поменять местами»
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(45, 120, 230))
        p.drawEllipse(self._swap_r)
        r = self._swap_r.adjusted(6, 6, -6, -6)
        cy = r.center().y()
        p.setPen(QPen(QColor(255, 255, 255), 2))
        p.drawLine(QPointF(r.left(), cy - 2), QPointF(r.right(), cy - 2))
        p.drawLine(QPointF(r.right() - 5, cy - 7), QPointF(r.right(), cy - 2))
        p.drawLine(QPointF(r.left(), cy + 2), QPointF(r.right(), cy + 2))
        p.drawLine(QPointF(r.left() + 5, cy + 7), QPointF(r.left(), cy + 2))

        # крестик
        c = self._close_r.adjusted(3, 3, -3, -3)
        p.setPen(QPen(QColor(150, 150, 160), 2))
        p.drawLine(c.topLeft(), c.bottomRight())
        p.drawLine(c.topRight(), c.bottomLeft())

        # текст перевода
        p.setFont(self.font_txt)
        p.setPen(QColor(160, 160, 170) if self.listening else QColor(40, 40, 40))
        p.drawText(self._text_r, int(Qt.AlignmentFlag.AlignLeft) | int(Qt.AlignmentFlag.AlignTop)
                   | int(Qt.TextFlag.TextWordWrap), self.text)
        p.end()

    def _hot(self, pos):
        if self._close_r.adjusted(-6, -6, 6, 6).contains(pos):
            return "close"
        if self._swap_r.contains(pos):
            return "swap"
        if self._from_r.contains(pos):
            return "from"
        if self._to_r.contains(pos):
            return "to"
        return None

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        hit = self._hot(event.position())
        if hit == "close":
            self.close_clicked.emit()
        elif hit == "swap":
            self.swap_clicked.emit()
        elif hit in ("from", "to"):
            self.lang_clicked.emit(hit)

    def mouseMoveEvent(self, event):
        hit = self._hot(event.position())
        self.setCursor(Qt.CursorShape.PointingHandCursor if hit else Qt.CursorShape.ArrowCursor)
        hover = hit if hit in ("from", "to") else None
        if hover != self._hover:
            self._hover = hover
            self.update()

    def leaveEvent(self, event):
        if self._hover is not None:
            self._hover = None
            self.update()
