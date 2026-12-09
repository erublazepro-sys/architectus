"""Объёмная 3D-карточка с подробной информацией: наклоняется вслед за мышкой."""
import html as _html

from PyQt6.QtCore import QPoint, QPointF, QRect, QRectF, QTimer, Qt
from PyQt6.QtGui import (QBrush, QColor, QCursor, QLinearGradient, QPainter, QPainterPath, QPen,
                         QPixmap, QRadialGradient, QTextCharFormat, QTextCursor, QTransform)
from PyQt6.QtWidgets import (QApplication, QFrame, QGraphicsPathItem, QGraphicsScene, QGraphicsView,
                             QLabel, QTextBrowser, QWidget)

from .i18n import T
from .transparency import NEON_DATE_COLOR, transp_article_html

MAX_TILT = 9.0      # наибольший наклон, градусы
DEPTH = 9           # "толщина" карты, пиксели
MARGIN = 40         # прозрачный запас вокруг карты для наклона и тени

# Мигание дат в статье: подсветка-маркер под датами включается и выключается.
BLINK_DATES = True      # False — даты просто яркие, без мигания
BLINK_MS = 600          # как часто переключается, миллисекунды (больше число — спокойнее)
BLINK_COLOR = "#ffe66d" # цвет подсветки под датой в «включённом» состоянии
BLINK_MAX = 300         # сколько дат в статье мигает (остальные просто яркие)


class _Face(QWidget):
    """Лицевая сторона карты: заголовок, статья и крестик. За шапку можно перетащить."""
    PAD = 18

    def __init__(self, card, title, short, detail, url):
        super().__init__()
        self.card = card
        W, H, PAD = card.W, card.H, self.PAD
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.resize(W, H)
        self._drag = None

        lbl_title = QLabel(title, self)
        lbl_title.setWordWrap(True)
        lbl_title.setStyleSheet("color:#e8132e; font: bold 13pt 'Segoe UI'; background:transparent;")
        lbl_title.setFixedWidth(W - 2 * PAD - 28)
        lbl_title.adjustSize()
        lbl_title.move(PAD, PAD - 4)
        y = PAD - 4 + lbl_title.height() + 2
        if short:
            lbl_short = QLabel(short, self)
            lbl_short.setWordWrap(True)
            lbl_short.setStyleSheet("color:#6e6e7d; font: italic 9pt 'Segoe UI'; background:transparent;")
            lbl_short.setFixedWidth(W - 2 * PAD)
            lbl_short.adjustSize()
            lbl_short.move(PAD, y)
            y += lbl_short.height() + 2
        self.head = y + 8

        self.body = QTextBrowser(self)
        self.body.setOpenExternalLinks(True)
        self.body.setFrameShape(QTextBrowser.Shape.NoFrame)
        self.body.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.body.viewport().setAutoFillBackground(False)
        self.body.setStyleSheet(
            "QTextBrowser { background: transparent; color: #28283a; font: 10pt 'Segoe UI'; }"
            "QScrollBar:vertical { background: transparent; width: 8px; margin: 2px; }"
            "QScrollBar::handle:vertical { background: #c8c8d2; border-radius: 3px; min-height: 30px; }"
            "QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }"
            "QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: none; }")
        self.body.document().setDefaultStyleSheet(
            "p { margin: 0 0 8px 0; line-height: 135%; }"
            "h3 { color: #e8132e; font-size: 12pt; margin: 12px 0 6px 0; }"
            "h4 { color: #e8132e; font-size: 10.5pt; margin: 10px 0 4px 0; }")
        body_html = transp_article_html(detail, rich=(url != "calc")) or f"<p>{_html.escape(detail)}</p>"
        if url == "calc":
            pass   # расчёт — без подписи внизу
        elif url:
            body_html += (f'<p style="margin-top:14px"><a href="{_html.escape(url, quote=True)}" '
                          f'style="color:#2864d2">{T("Открыть в Википедии ↗")}</a>'
                          f' <span style="color:#9a9aa8">· Wikipedia, </span>'
                          f'<a href="https://creativecommons.org/licenses/by-sa/4.0/" '
                          f'style="color:#2864d2">CC BY-SA 4.0</a></p>')
        self.body.setHtml(body_html)
        self.body.setGeometry(PAD - 4, self.head, W - 2 * PAD + 8, H - self.head - PAD + 4)
        self.r_close = QRect(W - PAD - 18, PAD - 6, 22, 22)
        self._blink_ranges = []
        self._blink_on = False
        self._blink_applied = []       # какие даты сейчас подсвечены
        if BLINK_DATES and url != "calc":
            try:
                self.body.document().setUndoRedoEnabled(False)
                self._blink_ranges = self._find_date_ranges()[:BLINK_MAX]
                if self._blink_ranges:
                    self._blink_timer = QTimer(self)
                    self._blink_timer.timeout.connect(self._blink)
                    self._blink_timer.start(BLINK_MS)
            except Exception:  # noqa: BLE001 — не получилось: даты останутся яркими, но не мигают
                self._blink_ranges = []

    def _find_date_ranges(self):
        """Где в тексте даты: куски текста цвета NEON_DATE_COLOR -> [(позиция, длина)]."""
        want = NEON_DATE_COLOR.lower()
        doc = self.body.document()
        found = []
        try:
            block = doc.begin()
            while block.isValid():
                it = block.begin()
                while not it.atEnd():
                    frag = it.fragment()
                    if frag.isValid() and frag.charFormat().foreground().color().name().lower() == want:
                        found.append((frag.position(), frag.length()))
                    it += 1
                block = block.next()
            return found
        except Exception:  # noqa: BLE001 — запасной путь: просмотр по символам (первые 30 000)
            found = []
            cur = QTextCursor(doc)
            run_start = None
            total = min(doc.characterCount(), 30000)
            for i in range(total + 1):
                is_date = False
                if i < total:
                    cur.setPosition(i + 1)
                    is_date = cur.charFormat().foreground().color().name().lower() == want
                if is_date and run_start is None:
                    run_start = i
                elif not is_date and run_start is not None:
                    found.append((run_start, i - run_start))
                    run_start = None
            return found

    def _visible_blink_ranges(self):
        """Только те даты, что сейчас видны на экране: подсветка сотен невидимых дат заставляла
        Qt заново раскладывать всю статью и давала рывки."""
        vp = self.body.viewport()
        first = self.body.cursorForPosition(QPoint(0, 0)).position()
        last = self.body.cursorForPosition(QPoint(vp.width(), vp.height())).position()
        return [(pos, length) for pos, length in self._blink_ranges if pos + length >= first and pos <= last]

    def _blink(self):
        """Переключает подсветку под видимыми датами. Меняется только оформление: прокрутка и выделение
        не сбиваются. Пока окно тащат, не мигает."""
        if self.card._dragging():
            return
        self._blink_on = not self._blink_on
        off = QTextCharFormat()
        off.setBackground(QBrush(Qt.BrushStyle.NoBrush))
        on = QTextCharFormat()
        on.setBackground(QBrush(QColor(BLINK_COLOR)))
        cur = QTextCursor(self.body.document())
        cur.beginEditBlock()
        for pos, length in self._blink_applied:          # снять старую подсветку
            cur.setPosition(pos)
            cur.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
            cur.mergeCharFormat(off)
        self._blink_applied = []
        if self._blink_on:
            for pos, length in self._visible_blink_ranges():
                cur.setPosition(pos)
                cur.setPosition(pos + length, QTextCursor.MoveMode.KeepAnchor)
                cur.mergeCharFormat(on)
                self._blink_applied.append((pos, length))
        cur.endEditBlock()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        g = QLinearGradient(0, 0, self.width(), self.height())
        g.setColorAt(0.0, QColor(255, 255, 255))
        g.setColorAt(1.0, QColor(232, 235, 245))
        p.setBrush(g)
        p.setPen(QPen(QColor(205, 208, 222), 1))
        p.drawRoundedRect(r, 14, 14)
        p.setPen(QPen(QColor(222, 224, 234), 1))
        p.drawLine(QPointF(self.PAD, self.head - 4), QPointF(self.width() - self.PAD, self.head - 4))
        c = QRectF(self.r_close).adjusted(5, 5, -5, -5)
        p.setPen(QPen(QColor(120, 120, 130), 2))
        p.drawLine(c.topLeft(), c.bottomRight())
        p.drawLine(c.topRight(), c.bottomLeft())

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        if self.r_close.contains(e.position().toPoint()):
            self.card.close()
            return
        # системное перетаскивание окна — то же самое, что тащить окно за системный заголовок.
        # Ручной self.card.move() на каждый mouseMoveEvent не поспевает за прозрачной
        # перерисовкой окна и дёргается; startSystemMove() отдаёт перемещение ОС, плавно.
        wh = self.card.windowHandle()
        if wh is not None and wh.startSystemMove():
            self._drag = True
        else:
            self._drag = e.globalPosition().toPoint() - self.card.pos()   # запасной вариант

    def mouseMoveEvent(self, e):
        if isinstance(self._drag, QPoint):
            self.card.move(e.globalPosition().toPoint() - self._drag)

    def mouseReleaseEvent(self, e):
        self._drag = None


class InfoCard(QGraphicsView):
    """Окно с полной статьёй в виде объёмной карты. Колёсиком листается, закрывается крестиком."""
    W = 420
    H = 480

    def __init__(self, title, short, detail, url):
        super().__init__()
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
                            | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        w, h = self.W + 2 * MARGIN, self.H + 2 * MARGIN
        self.setFixedSize(w, h)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setStyleSheet("background: transparent;")
        self.viewport().setAutoFillBackground(False)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing
                            | QPainter.RenderHint.SmoothPixmapTransform)
        scene = QGraphicsScene(0, 0, w, h, self)
        self.setScene(scene)

        self.face = _Face(self, title, short, detail, url)
        self.proxy = scene.addWidget(self.face)
        # блик поверх карты; мышь проходит сквозь него
        self.glare = QGraphicsPathItem()
        self.glare.setPen(QPen(Qt.PenStyle.NoPen))
        self.glare.setAcceptedMouseButtons(Qt.MouseButton.NoButton)
        self.glare.setZValue(1)
        scene.addItem(self.glare)

        self._outline = QPainterPath()
        self._outline.addRoundedRect(QRectF(0, 0, self.W, self.H), 14, 14)
        self._rdrag = None             # перетаскивание правой кнопкой: смещение курсора от угла окна
        self._bg_cache = None          # готовая картинка тени и толщины карты
        self._tx = self._ty = 0.0      # куда смотрит мышка, -1..1
        self._lift = 0.0               # 0 — мышки нет, 1 — мышка над картой
        self._apply()
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick)
        self._timer.start(16)

    def _dragging(self):
        return self.face._drag is not None or self._rdrag is not None

    def _tick(self):
        if self.face._drag is not None and not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            self.face._drag = None      # системный drag уже закончился, а mouseReleaseEvent не пришёл
        if self._rdrag is not None and not (QApplication.mouseButtons() & Qt.MouseButton.RightButton):
            self._rdrag = None          # правую отпустили, а событие отпускания не пришло
        if self._rdrag is not None:
            # окно двигаем раз в кадр по свежей позиции курсора, а не на каждое событие мыши:
            # так очередь перемещений не копится и нет рывков
            want = QCursor.pos() - self._rdrag
            if want != self.pos():
                self.move(want)
        if self._dragging():
            if self._tx or self._ty or self._lift:      # при перетаскивании сразу выпрямляем карту
                self._tx = self._ty = self._lift = 0.0
                self._apply()
            return
        pos = self.mapFromGlobal(QCursor.pos()) - QPoint(MARGIN, MARGIN)
        over = 0 <= pos.x() <= self.W and 0 <= pos.y() <= self.H
        gx = pos.x() / self.W * 2 - 1 if over else 0.0
        gy = pos.y() / self.H * 2 - 1 if over else 0.0
        goal = (gx, gy, 1.0 if over else 0.0)
        now = (self._tx, self._ty, self._lift)
        if all(abs(a - b) < 0.002 for a, b in zip(goal, now)):
            return
        self._tx, self._ty, self._lift = (b + (a - b) * 0.14 for a, b in zip(goal, now))
        self._apply()

    # Правая кнопка в любом месте окна (текст, шапка, поля вокруг карты) двигает окно.
    # Ловим её на уровне окна, до того как событие дойдёт до статьи, поэтому текст не мешает.
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton:
            self._rdrag = e.globalPosition().toPoint() - self.pos()
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self._rdrag is not None:
            if e.buttons() & Qt.MouseButton.RightButton:
                e.accept()              # окно двигает _tick по позиции курсора
                return
            self._rdrag = None
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.RightButton and self._rdrag is not None:
            self._rdrag = None
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def contextMenuEvent(self, e):
        e.accept()                      # без контекстного меню статьи по правому клику

    def _apply(self):
        t = QTransform()
        t.translate(MARGIN + self.W / 2, MARGIN + self.H / 2)
        t.rotate(-self._tx * MAX_TILT, Qt.Axis.YAxis)
        t.rotate(self._ty * MAX_TILT, Qt.Axis.XAxis)
        k = 1.0 + 0.015 * self._lift      # карта чуть приподнимается
        t.scale(k, k)
        t.translate(-self.W / 2, -self.H / 2)
        self._shape = t.map(self._outline)
        self.proxy.setTransform(t)

        spot = QPointF(self.W * (0.5 - 0.45 * self._tx), self.H * (0.5 - 0.45 * self._ty))
        g = QRadialGradient(spot, self.W * 0.8)
        g.setColorAt(0.0, QColor(255, 255, 255, int(70 * self._lift)))
        g.setColorAt(0.45, QColor(150, 190, 255, int(28 * self._lift)))
        g.setColorAt(1.0, QColor(150, 190, 255, 0))
        self.glare.setBrush(g)
        self.glare.setPath(self._outline)
        self.glare.setTransform(t)
        self.viewport().update()

    def drawBackground(self, p, rect):
        """Тень и толщину рисуем в картинку один раз и перерисовываем, только когда меняется наклон:
        раньше десятки полупрозрачных контуров рисовались заново при каждом обновлении окна."""
        key = (round(self._tx, 3), round(self._ty, 3), round(self._lift, 3))
        dpr = self.devicePixelRatioF()
        if self._bg_cache is None or self._bg_cache[0] != key or self._bg_cache[1] != dpr:
            pm = QPixmap(int(self.width() * dpr), int(self.height() * dpr))
            pm.setDevicePixelRatio(dpr)
            pm.fill(Qt.GlobalColor.transparent)
            q = QPainter(pm)
            self._paint_back(q)
            q.end()
            self._bg_cache = (key, dpr, pm)
        p.drawPixmap(0, 0, self._bg_cache[2])

    def _paint_back(self, p):
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        dx, dy = self._tx * DEPTH * 0.7, self._ty * DEPTH * 0.7
        # мягкая тень уходит в сторону, противоположную наклону
        for i in range(5, 0, -1):
            p.setBrush(QColor(0, 0, 0, 14))
            shadow = self._shape.translated(dx * 1.6 + 6, dy * 1.6 + 12 + 6 * self._lift)
            for off in ((i * 1.6, i * 1.6), (-i * 1.6, i * 1.6), (0, i * 2.4)):
                p.drawPath(shadow.translated(*off))
        # боковая грань: стопка слоёв даёт толщину
        for i in range(DEPTH, 0, -1):
            f = i / DEPTH
            p.setBrush(QColor(int(185 - 75 * f), int(190 - 75 * f), int(215 - 70 * f)))
            p.drawPath(self._shape.translated(dx * f + 2 * f, dy * f + 5 * f))
