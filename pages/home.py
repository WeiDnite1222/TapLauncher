from functools import partial
from html import escape
from pathlib import Path

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import (
    QColor,
    QKeyEvent,
    QMouseEvent,
    QPaintEvent,
    QPainter,
    QPainterPath,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core_lib.qt.widgets import WebImageTextBrowser

SECTIONS = {
    "Changelog": "icon.png",
    "Official News": "official.png",
    "Guide": "vanilla.png",
}


class SectionCard(QFrame):
    clicked = Signal()

    def __init__(self, title: str, background: QPixmap) -> None:
        super().__init__()
        self._background = background

        self.setObjectName("sectionCard")
        self.setMinimumHeight(135)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setWordWrap(True)
        self._label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._label.setStyleSheet("background: transparent; border: none; color: #ffffff;")
        self.set_title(title)

        font = self._label.font()
        font.setPointSize(18)
        font.setBold(True)
        self._label.setFont(font)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)

    def set_title(self, title: str) -> None:
        self._label.setText(title)
        self.setAccessibleName(title)

    def paintEvent(self, event: QPaintEvent) -> None:
        super().paintEvent(event)

        bounds = QRectF(self.rect())
        outline = QPainterPath()
        outline.addRoundedRect(bounds, 8, 8)

        with QPainter(self) as painter:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            painter.setClipPath(outline)
            painter.fillRect(bounds, QColor("#252525"))

            if not self._background.isNull():
                source = QRectF(self._background.rect())
                width_scale = bounds.width() / source.width()
                height_scale = bounds.height() / source.height()
                scale = max(width_scale, height_scale)
                target = QRectF(0, 0, source.width() * scale, source.height() * scale)
                target.moveCenter(bounds.center())

                painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
                painter.drawPixmap(target, self._background, source)

            painter.fillRect(bounds, QColor(0, 0, 0, 140))

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if (
            event.button() == Qt.MouseButton.LeftButton
            and self.rect().contains(event.position().toPoint())
        ):
            self.clicked.emit()

        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        activation_keys = (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space)
        if event.key() not in activation_keys:
            super().keyPressEvent(event)
            return

        if not event.isAutoRepeat():
            self.clicked.emit()
        event.accept()


class Homepage(QWidget):
    def __init__(self, app) -> None:
        super().__init__()
        self.app = app
        self.header_layout = QHBoxLayout()
        self.header_layout.setContentsMargins(0, 5, 5, 5)
        self.page_title = QLabel()
        self.page_title.setObjectName("pageTitle")
        self.header_layout.addWidget(self.page_title)

        self.pages = QStackedWidget()
        self.cards: dict[str, SectionCard] = {}
        self.articles: dict[str, WebImageTextBrowser] = {}

        layout = QVBoxLayout(self)
        layout.addLayout(self.header_layout)
        layout.addLayout(self._build_sections())
        layout.addWidget(self.pages, 1)

        self.app.i18n.language_changed.connect(self.retranslate_ui)
        self.retranslate_ui()
        self.show_section("Changelog")
        self.app.apply_qss("home.qss", self.setStyleSheet)

    def _build_sections(self) -> QHBoxLayout:
        card_layout = QHBoxLayout()
        app = QApplication.instance()

        for title, filename in SECTIONS.items():
            image_path = Path(app.icon_dir, filename)
            background = QPixmap(str(image_path))
            card = SectionCard(title, background)
            card.clicked.connect(partial(self.show_section, title))
            self.cards[title] = card
            card_layout.addWidget(card, 1)

            article = WebImageTextBrowser()
            article.setFrameShape(QFrame.Shape.NoFrame)
            article.setStyleSheet("QTextBrowser { background: transparent; border: none; }")
            article.viewport().setAutoFillBackground(False)
            article.setOpenLinks(False)
            self.articles[title] = article
            self.pages.addWidget(article)

        return card_layout

    def retranslate_ui(self) -> None:
        tr = self.app.tr_text
        self.page_title.setText(tr("Homepage"))

        for key, card in self.cards.items():
            title = tr(key)
            card.set_title(title)
            self.articles[key].setHtml(f"<h1>{escape(title)}</h1><p>Example Page</p>")

    @property
    def article(self):
        return self.pages.currentWidget()

    def show_section(self, name: str) -> None:
        self.pages.setCurrentWidget(self.articles[name])

        for section, card in self.cards.items():
            card.setProperty("selected", section == name)
            style = card.style()
            style.unpolish(card)
            style.polish(card)
            card.update()
