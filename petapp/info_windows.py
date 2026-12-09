import html as _html
import math
import webbrowser
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QLabel, QPlainTextEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget
from PyQt6.QtCore import QPointF, QRectF, Qt
from .config import APP_CONTACT, APP_COPYRIGHT, APP_NAME, APP_VERSION, REPO_URL, get_resource_path
from .i18n import T
from .terms import TERMS_TEXT


class TermsWindow(QWidget):
    """Окно «Условия использования и отказ от ответственности» (текст на языке интерфейса)."""

    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.WindowCloseButtonHint)
        self.setStyleSheet("QWidget { background: #f4f4f8; color: #1e1e2c; }"
                           "QPushButton { background: #3a4a8a; color: white; border: none; border-radius: 5px;"
                           " padding: 7px 26px; font: bold 10pt 'Segoe UI'; }"
                           "QPushButton:hover { background: #4d60b3; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        self.body = QTextBrowser(self)
        self.body.setOpenExternalLinks(False)
        self.body.setStyleSheet("QTextBrowser { background: white; border: 1px solid #c8c8d4; border-radius: 4px;"
                                " padding: 6px; font: 10pt 'Segoe UI'; }")
        lay.addWidget(self.body, 1)
        self.btn = QPushButton(self)
        self.btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn.clicked.connect(self.close)
        lay.addWidget(self.btn, 0, Qt.AlignmentFlag.AlignRight)
        self.resize(600, 640)

    def fill(self, lang):
        title, close_text, sections = TERMS_TEXT.get(lang) or TERMS_TEXT["ru"]
        self.setWindowTitle(title)
        self.btn.setText(close_text)
        parts = [f"<h2 style='margin-top:0'>{_html.escape(title)}</h2>"]
        for head, text in sections:
            parts.append(f"<p><b>{_html.escape(head)}</b><br>{_html.escape(text)}</p>")
        self.body.setHtml("".join(parts))
        self.body.verticalScrollBar().setValue(0)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:   # Esc закрывает только это окно, питомец остаётся
            self.close()
            return
        super().keyPressEvent(event)


class TextViewerWindow(QWidget):
    """Окно с прокручиваемым текстом из файла (LICENSE, THIRD_PARTY_NOTICES.txt)."""

    def __init__(self, title, filename):
        super().__init__()
        self.setWindowTitle(title)
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.WindowCloseButtonHint)
        self.setStyleSheet("QWidget { background: #f4f4f8; color: #1e1e2c; }"
                           "QPushButton { background: #3a4a8a; color: white; border: none; border-radius: 5px;"
                           " padding: 7px 26px; font: bold 10pt 'Segoe UI'; }"
                           "QPushButton:hover { background: #4d60b3; }")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(14, 14, 14, 12)
        view = QPlainTextEdit(self)
        view.setReadOnly(True)
        view.setLineWrapMode(QPlainTextEdit.LineWrapMode.WidgetWidth)
        view.setStyleSheet("QPlainTextEdit { background: white; border: 1px solid #c8c8d4; padding: 6px;"
                           " font: 9pt 'Consolas'; }")
        path = get_resource_path(filename)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                view.setPlainText(fh.read())
        except OSError:
            view.setPlainText(T("Файл не найден: {}", filename))
        lay.addWidget(view, 1)
        btn = QPushButton(T("Закрыть"), self)
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.clicked.connect(self.close)
        lay.addWidget(btn, 0, Qt.AlignmentFlag.AlignRight)
        self.resize(760, 640)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)


class AboutLicenseWindow(QWidget):
    """Окно «О программе / Лицензия»: название, версия, автор, GPL-уведомление, ссылка на репозиторий,
    кнопки «Текст лицензии (GPL-3.0)» и «Сторонние компоненты (Third-Party)»."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle(T("О программе / Лицензия"))
        self.setWindowFlags(Qt.WindowType.Window | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.WindowCloseButtonHint)
        self.setStyleSheet("QWidget { background: #f4f4f8; color: #1e1e2c; }"
                           "QPushButton { background: #3a4a8a; color: white; border: none; border-radius: 5px;"
                           " padding: 7px 18px; font: bold 10pt 'Segoe UI'; }"
                           "QPushButton:hover { background: #4d60b3; }")
        self._viewers = {}
        lay = QVBoxLayout(self)
        lay.setContentsMargins(18, 16, 18, 14)
        lay.setSpacing(8)
        head = QLabel("<span style='font-size:17pt;font-weight:bold'>%s</span><br>%s"
                      % (_html.escape(APP_NAME), _html.escape(T("Версия {}", APP_VERSION))), self)
        head.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(head)
        lay.addWidget(QLabel(_html.escape(APP_COPYRIGHT) + (("  ·  " + _html.escape(APP_CONTACT)) if APP_CONTACT else ""), self))
        notice = QLabel(T("Эта программа — свободное ПО: вы можете распространять и изменять её на условиях "
                          "GNU GPL версии 3 или (на ваше усмотрение) любой более поздней. Программа распространяется "
                          "БЕЗ КАКИХ-ЛИБО ГАРАНТИЙ. Оплата за сборку — это оплата за упаковку и поддержку, "
                          "а не за права на исходный код."), self)
        notice.setWordWrap(True)
        lay.addWidget(notice)
        link = QLabel("%s<a href=\"%s\">%s</a>" % (_html.escape(T("Исходный код: ")),
                                                    _html.escape(REPO_URL), _html.escape(REPO_URL)), self)
        link.setTextFormat(Qt.TextFormat.RichText)
        link.setOpenExternalLinks(False)
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        link.linkActivated.connect(lambda _u: webbrowser.open(REPO_URL))
        lay.addWidget(link)
        lay.addSpacing(6)
        b1 = QPushButton(T("Текст лицензии (GPL-3.0)"), self)
        b1.clicked.connect(lambda: self._open("LICENSE", T("Текст лицензии (GPL-3.0)")))
        b2 = QPushButton(T("Сторонние компоненты (Third-Party)"), self)
        b2.clicked.connect(lambda: self._open("THIRD_PARTY_NOTICES.txt", T("Сторонние компоненты (Third-Party)")))
        b3 = QPushButton(T("Условия использования"), self)
        b3.clicked.connect(self._terms)
        for b in (b1, b2, b3):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            lay.addWidget(b)
        close = QPushButton(T("Закрыть"), self)
        close.clicked.connect(self.close)
        lay.addWidget(close, 0, Qt.AlignmentFlag.AlignRight)
        self.resize(520, 340)
        self.terms_cb = None

    def _terms(self):
        if self.terms_cb is not None:
            self.terms_cb()

    def _open(self, filename, title):
        w = self._viewers.get(filename)
        if w is None:
            w = TextViewerWindow(title, filename)
            self._viewers[filename] = w
        w.show()
        w.raise_()
        w.activateWindow()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)


class PunchingBag(QWidget):
    """Маленькая боксёрская груша на цепи. Висит там, куда питомец бьёт кулаком
    (пока открыто меню по ПКМ), и качается от каждого удара. Мышь пропускает насквозь."""
    PIVOT_Y = 14          # где в окошке точка подвеса (сверху — место под крепление)
    MAX_ANGLE = 0.62      # дальше этого угла груша не качается (рад)
    PERIOD = 1.05         # период качания, секунд
    DAMPING = 1.8         # как быстро затухает качание
    HIT_OMEGA = 1.6       # «сила» одного удара (рад/с): меньше — груша качается слабее

    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.theta = 0.0      # угол отклонения (рад); плюс — низ груши уходит влево, минус — вправо
        self.omega = 0.0      # скорость качания
        self.squash = 0.0     # «вмятина» от удара, быстро затухает
        self.face = 1
        self.bw = 28.0
        self.bh = 50.0
        self.chain = 36.0
        self.L = 61.0
        self.set_size(100.0, 1.0)

    def set_size(self, body_h, scale=1.0):
        """Размер груши — от роста питомца (body_h), чтобы выглядела соразмерно."""
        k = max(0.3, float(scale))
        self.bh = body_h * 0.50 * k
        self.bw = body_h * 0.27 * k
        self.chain = body_h * 0.34 * k
        self.L = self.chain + self.bh / 2.0
        half = self.L * math.sin(self.MAX_ANGLE) + self.bw / 2.0 + 14.0
        self.resize(int(math.ceil(2 * half)), int(math.ceil(self.PIVOT_Y + self.chain + self.bh + 18)))

    def reset(self):
        self.theta = self.omega = self.squash = 0.0

    def hit(self, strength=1.0):
        """Удар кулаком: груша отлетает от питомца и качается."""
        self.omega -= self.face * self.HIT_OMEGA * max(0.2, min(1.3, strength))   # питомец смотрит вправо (face=1) — груша уходит вправо
        self.squash = 1.0

    def step(self, dt):
        moving = abs(self.theta) > 1e-4 or abs(self.omega) > 1e-3 or self.squash > 0.01
        if not moving:
            self.theta = self.omega = self.squash = 0.0
            return
        k = (2.0 * math.pi / self.PERIOD) ** 2
        n = max(1, int(dt / 0.008))
        h = dt / n
        for _ in range(n):
            self.omega += (-k * math.sin(self.theta) - self.DAMPING * self.omega) * h
            self.theta += self.omega * h
            if abs(self.theta) > self.MAX_ANGLE:
                self.theta = math.copysign(self.MAX_ANGLE, self.theta)
                self.omega *= -0.3
        self.squash *= math.exp(-dt * 9.0)
        self.update()

    # ---------------------------------------------------------------- рисование
    @staticmethod
    def _band(path_w, y_a, y_b, curve):
        """Пояс вокруг «цилиндра»: верх и низ чуть выгнуты вниз, как при взгляде сбоку-сверху."""
        path = QPainterPath()
        path.moveTo(-path_w, y_a)
        path.quadTo(0, y_a + curve, path_w, y_a)
        path.lineTo(path_w, y_b)
        path.quadTo(0, y_b + curve, -path_w, y_b)
        path.closeSubpath()
        return path

    def _draw_bracket(self, p):
        """Крепление под потолок: металлическая планка с болтами и вертлюг (кольцо)."""
        cx = self.width() / 2.0
        y = float(self.PIVOT_Y)
        plate = QRectF(cx - 12, y - 11, 24, 7)
        g = QLinearGradient(0, plate.top(), 0, plate.bottom())
        g.setColorAt(0.0, QColor(190, 197, 206))
        g.setColorAt(1.0, QColor(96, 104, 114))
        p.setPen(QPen(QColor(40, 44, 50), 1.2))
        p.setBrush(g)
        p.drawRoundedRect(plate, 2.5, 2.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(50, 55, 62))
        for bx in (cx - 8.0, cx + 8.0):                     # болты
            p.drawEllipse(QPointF(bx, plate.center().y()), 1.3, 1.3)
        p.setPen(QPen(QColor(40, 44, 50), 3.0))             # вертлюг
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, y - 1.0), 3.4, 3.4)
        p.setPen(QPen(QColor(180, 188, 198), 1.5))
        p.drawEllipse(QPointF(cx, y - 1.0), 3.4, 3.4)

    def _draw_chain(self, p):
        """Цепь от точки подвеса вниз: звенья по очереди «анфас» и «ребром»."""
        step = 7.0
        n = max(2, int(self.chain / step))
        step = self.chain / n
        for i in range(n):
            cy = i * step + step / 2.0
            if i % 2 == 0:
                rect = QRectF(-3.0, cy - step * 0.62, 6.0, step * 1.24)
            else:
                rect = QRectF(-1.3, cy - step * 0.62, 2.6, step * 1.24)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(38, 42, 48), 3.0))
            p.drawRoundedRect(rect, 2.4, 2.4)
            p.setPen(QPen(QColor(176, 184, 194), 1.5))
            p.drawRoundedRect(rect, 2.4, 2.4)
            p.setPen(QPen(QColor(255, 255, 255, 130), 0.8))
            p.drawLine(QPointF(rect.left() + 0.6, rect.top() + 2.5), QPointF(rect.left() + 0.6, rect.center().y()))

    def _draw_bag(self, p):
        bw, chain = self.bw, self.chain
        y0 = chain + 5.0
        hh = self.bh - 5.0
        y1 = y0 + hh
        half = bw / 2.0
        # ремни от кольца к верхней части груши
        p.setBrush(Qt.BrushStyle.NoBrush)
        for sx in (-1.0, 1.0):
            p.setPen(QPen(QColor(18, 18, 20), 3.2))
            p.drawLine(QPointF(0, chain), QPointF(sx * half * 0.78, y0 + 2.0))
            p.setPen(QPen(QColor(70, 70, 76), 1.6))
            p.drawLine(QPointF(0, chain), QPointF(sx * half * 0.78, y0 + 2.0))
        p.setPen(QPen(QColor(38, 42, 48), 3.0))
        p.setBrush(QColor(150, 158, 168))
        p.drawEllipse(QPointF(0, chain), 2.8, 2.8)          # кольцо, где сходятся ремни

        p.save()
        sq = self.squash
        p.translate(0, y0 + hh / 2.0)
        p.scale(1.0 - 0.07 * sq, 1.0 + 0.035 * sq)
        p.translate(0, -(y0 + hh / 2.0))

        body = QPainterPath()
        body.addRoundedRect(QRectF(-half, y0, bw, hh), half * 0.72, half * 0.72)
        curve = bw * 0.10

        # кожа: красная, с бликом слева (свет сверху-слева)
        g = QLinearGradient(-half, 0, half, 0)
        g.setColorAt(0.00, QColor(92, 10, 16))
        g.setColorAt(0.20, QColor(168, 20, 28))
        g.setColorAt(0.38, QColor(238, 58, 66))
        g.setColorAt(0.58, QColor(210, 34, 42))
        g.setColorAt(0.82, QColor(136, 14, 22))
        g.setColorAt(1.00, QColor(66, 8, 12))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(g)
        p.drawPath(body)

        p.setClipPath(body)
        # чёрные пояса сверху и снизу
        gb = QLinearGradient(-half, 0, half, 0)
        gb.setColorAt(0.0, QColor(10, 10, 12))
        gb.setColorAt(0.4, QColor(58, 58, 64))
        gb.setColorAt(1.0, QColor(8, 8, 10))
        p.setBrush(gb)
        p.drawPath(self._band(half + 1, y0 - 2, y0 + hh * 0.17, curve))
        p.drawPath(self._band(half + 1, y1 - hh * 0.10, y1 + 2, curve))
        # белый пояс посередине с золотыми кантами
        gw = QLinearGradient(-half, 0, half, 0)
        gw.setColorAt(0.0, QColor(170, 165, 150))
        gw.setColorAt(0.35, QColor(255, 252, 242))
        gw.setColorAt(0.7, QColor(222, 216, 200))
        gw.setColorAt(1.0, QColor(140, 134, 120))
        p.setBrush(gw)
        mid_a, mid_b = y0 + hh * 0.43, y0 + hh * 0.60
        p.drawPath(self._band(half + 1, mid_a, mid_b, curve))
        # надпись на белом поясе
        if bw >= 18:
            f = QFont("Arial Black", 1)
            f.setPixelSize(max(5, int((mid_b - mid_a) * 0.74)))
            f.setBold(True)
            p.setFont(f)
            p.setPen(QColor(190, 22, 30))
            p.drawText(QRectF(-half, mid_a + curve * 0.55, bw, mid_b - mid_a),
                       int(Qt.AlignmentFlag.AlignCenter), "BOX")
        # золотая строчка (шов) по краям поясов
        p.setBrush(Qt.BrushStyle.NoBrush)
        seam = QPen(QColor(255, 214, 120, 235), 0.9)
        seam.setDashPattern([2.2, 1.8])
        p.setPen(seam)
        for yy in (y0 + hh * 0.17, y1 - hh * 0.10, mid_a, mid_b):
            sp = QPainterPath()
            sp.moveTo(-half, yy)
            sp.quadTo(0, yy + curve, half, yy)
            p.drawPath(sp)

        # объём: тень к низу и мягкий блик
        gs = QLinearGradient(0, y0, 0, y1)
        gs.setColorAt(0.0, QColor(0, 0, 0, 0))
        gs.setColorAt(0.65, QColor(0, 0, 0, 0))
        gs.setColorAt(1.0, QColor(0, 0, 0, 95))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(gs)
        p.drawPath(body)
        gh = QLinearGradient(-half * 0.62, 0, -half * 0.12, 0)
        gh.setColorAt(0.0, QColor(255, 255, 255, 0))
        gh.setColorAt(0.5, QColor(255, 255, 255, 120))
        gh.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(gh)
        p.drawRoundedRect(QRectF(-half * 0.62, y0 + hh * 0.20, half * 0.50, hh * 0.62), half * 0.2, half * 0.2)
        p.setClipping(False)
        # контур
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(36, 4, 8), 1.6))
        p.drawPath(body)
        p.restore()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        self._draw_bracket(p)
        p.translate(self.width() / 2.0, float(self.PIVOT_Y) - 1.0)
        p.rotate(math.degrees(self.theta))
        self._draw_chain(p)
        self._draw_bag(p)
        p.end()
