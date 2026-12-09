from PyQt6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPainterPath, QPen
from PyQt6.QtCore import QPointF, QRect, QRectF, Qt
from PyQt6.QtWidgets import QWidget


class MicLabel(QWidget):
    """Маленькая красная надпись «Работает микрофон» над головой питомца
    (пока включён режим прозрачности или переводчика и слушается микрофон)."""

    PAD_X = 7
    PAD_Y = 2

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.text = ""
        self.font_ = QFont("Segoe UI", 8)
        self.font_.setBold(True)
        self.set_text("")

    def set_text(self, text):
        self.text = text
        fm = QFontMetrics(self.font_)
        w = fm.horizontalAdvance(text) if text else 0
        self.resize(w + 2 * self.PAD_X + 14, fm.height() + 2 * self.PAD_Y + 2)
        self.update()

    def paintEvent(self, event):
        if not self.text:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setPen(QPen(QColor(210, 30, 30, 235), 1))
        p.setBrush(QColor(255, 255, 255, 225))
        p.drawRoundedRect(r, r.height() / 2.0, r.height() / 2.0)
        # красная точка-«запись»
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(220, 30, 30))
        p.drawEllipse(QPointF(self.PAD_X + 2, r.center().y()), 3, 3)
        p.setPen(QColor(210, 30, 30))
        p.setFont(self.font_)
        p.drawText(QRectF(self.PAD_X + 10, 0, self.width() - self.PAD_X - 10, self.height()),
                   int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft), self.text)
        p.end()


class TempBubble(QWidget):
    """Облачко над головой питомца."""

    PAD_X = 12
    PAD_Y = 8
    TAIL = 9

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.text = ""
        self.color = QColor(80, 80, 80)
        self.fill = QColor(255, 255, 255, 240)
        self.font_ = QFont("Segoe UI", 11)
        self.font_.setBold(True)

    def set_text(self, text, color, fill=None):
        self.text = text
        self.color = color
        self.fill = fill if fill is not None else QColor(255, 255, 255, 240)
        fm = QFontMetrics(self.font_)
        r = fm.boundingRect(QRect(0, 0, 400, 200), int(Qt.AlignmentFlag.AlignCenter), text)
        self.resize(r.width() + 2 * self.PAD_X + 4, r.height() + 2 * self.PAD_Y + self.TAIL + 4)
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
        p.setPen(QPen(self.color, 2))
        p.setBrush(self.fill)
        p.drawPath(path)
        p.setFont(self.font_)
        p.setPen(self.color)
        p.drawText(body, int(Qt.AlignmentFlag.AlignCenter), self.text)
        p.end()


class SongBubble(TempBubble):
    """Облачко с названием трека (обычное облачко, без кнопок)."""
