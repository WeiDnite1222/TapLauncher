import logging
import typing

import requests
from PySide6.QtCore import QUrl
from PySide6.QtGui import QTextDocument, QTextCursor, QImage, Qt
from PySide6.QtWidgets import QPushButton, QLabel, QTextBrowser

from core_lib.common.python import is_valid_url

logger = logging.getLogger("Launcher.CoreLib")

WEB_IMAGE_SCHEMES = ("http", "https")

class ItemButton(QPushButton):
    """Expose button states on child labels for reliable QSS color rules."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.toggled.connect(
            lambda checked: self._set_label_state("itemChecked", checked)
        )

    def _set_label_state(self, name: str, active: bool) -> None:
        for label in self.findChildren(QLabel):
            label.setProperty(name, active)
            label.style().unpolish(label)
            label.style().polish(label)
            label.update()

    def enterEvent(self, event):
        super().enterEvent(event)
        self._set_label_state("itemHovered", True)

    def leaveEvent(self, event):
        super().leaveEvent(event)
        self._set_label_state("itemHovered", False)

class WebImageTextBrowser(QTextBrowser):
    def __init__(self, session: requests.Session | None=None):
        super().__init__()
        self.r_session: requests.Session | None = session

    def setHtml(self, text: str) -> None:
        super().setHtml(text)
        # Images are inline by default. Give each image its own text block.
        document = self.document()
        image_positions = []
        block = document.begin()
        while block.isValid():
            iterator = block.begin()
            while not iterator.atEnd():
                fragment = iterator.fragment()
                if fragment.isValid() and fragment.charFormat().isImageFormat():
                    image_positions.extend(
                        range(fragment.position(), fragment.position() + fragment.length())
                    )
                iterator += 1
            block = block.next()

        cursor = QTextCursor(document)
        cursor.beginEditBlock()
        # Work backwards so inserted blocks do not shift pending positions.
        for position in reversed(image_positions):
            cursor.setPosition(position + 1)
            if not cursor.atBlockEnd():
                cursor.insertBlock()
            cursor.setPosition(position)
            if not cursor.atBlockStart():
                cursor.insertBlock()
        cursor.endEditBlock()

    def loadResource(self, resource_type: int, url: QUrl | str, /) -> typing.Any:
        if isinstance(url, str) and not is_valid_url(url, allowed_schemes=WEB_IMAGE_SCHEMES):
            return super().loadResource(resource_type, url)

        if isinstance(url, QUrl) and url.scheme() not in WEB_IMAGE_SCHEMES:
            return super().loadResource(resource_type, url)

        if resource_type == QTextDocument.ResourceType.ImageResource:
            try:
                url_string = url if isinstance(url, str) else url.toString()
                response = requests.get(url_string, timeout=5)
                if response.status_code == 200:
                    image = QImage()
                    if image.loadFromData(response.content):
                        max_width = 600
                        if image.width() > max_width:
                            image = image.scaledToWidth(
                                max_width,
                                Qt.TransformationMode.SmoothTransformation,
                            )
                        return image
            except Exception as e:
                logger.error(f"Unable to load image: {e}")

        return super().loadResource(resource_type, url)
