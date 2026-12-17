"""Plain-text log viewer with severity colors and no HTML interpretation."""

import re
from collections.abc import Callable

from PySide6.QtGui import QColor, QPalette, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QPlainTextEdit, QWidget


class ColoredLogOutput(QPlainTextEdit):
    LEVELS = ("TRACE", "DEBUG", "INFO", "WARN", "ERROR", "FATAL")
    DARK_COLORS = {
        "TRACE": "#9299a5", "DEBUG": "#93a8c4", "INFO": "#8ed49f",
        "WARN": "#f2c66d", "ERROR": "#ff8585", "FATAL": "#f099d7",
    }
    LIGHT_COLORS = {
        "TRACE": "#616977", "DEBUG": "#405e91", "INFO": "#24713a",
        "WARN": "#946000", "ERROR": "#bc2424", "FATAL": "#952278",
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self._has_entries = False
        self._filter_controls: QWidget | None = None
        self._level_filters: dict[str, QCheckBox] = {}

    def add_level_filters(self, window, translate: Callable[[str], str]) -> None:
        controls_layout = getattr(window, "custom_controls_layout", None)
        if controls_layout is None or self._filter_controls is not None:
            return

        controls = QWidget()
        layout = QHBoxLayout(controls)
        layout.setContentsMargins(0, 0, 0, 0)

        def refresh_output() -> None:
            self.set_log_entries(window.lines)

        for level in self.LEVELS:
            checkbox = QCheckBox(translate(level))
            checkbox.setChecked(True)
            checkbox.toggled.connect(refresh_output)
            self._level_filters[level] = checkbox
            layout.addWidget(checkbox)

        controls_layout.addWidget(controls)
        self._filter_controls = controls
        self.destroyed.connect(controls.deleteLater)

    def retranslate_level_filters(self, translate: Callable[[str], str]) -> None:
        for level, checkbox in self._level_filters.items():
            checkbox.setText(translate(level))

    def remove_level_filters(self, window) -> None:
        controls = self._filter_controls
        if controls is None:
            return

        window.custom_controls_layout.removeWidget(controls)
        controls.hide()
        controls.deleteLater()
        self._filter_controls = None
        self._level_filters.clear()

    @staticmethod
    def _log_level(line_type: str, message: str) -> str:
        level = line_type.upper()
        if line_type in {"normal", "error"}:
            match = re.search(r"\[[^\]\n]*/(TRACE|DEBUG|INFO|WARN|WARNING|ERROR|FATAL)\]", message)
            if match is None:
                match = re.match(r"^(WARNING|WARN|ERROR|FATAL):", message)
            if match is not None:
                level = match.group(1)
        return "WARN" if level == "WARNING" else level

    def append_log_entry(self, line_type: str, message: str) -> None:
        level = self._log_level(line_type, message)
        checkbox = self._level_filters.get(level)
        if checkbox is not None and not checkbox.isChecked():
            return

        colors = (self.LIGHT_COLORS if self.palette().color(QPalette.ColorRole.Base).lightness() > 128
                  else self.DARK_COLORS)
        fmt = QTextCharFormat()
        fmt.setForeground(QColor(colors[level]) if level in colors else self.palette().color(QPalette.ColorRole.Text))
        fmt.setFontWeight(700 if level == "FATAL" else 400)
        scroll = self.verticalScrollBar()
        follow = scroll.value() >= scroll.maximum()
        cursor = QTextCursor(self.document())
        cursor.movePosition(QTextCursor.MoveOperation.End)
        cursor.beginEditBlock()
        if self._has_entries:
            cursor.insertBlock()
        cursor.insertText(message, fmt)
        cursor.endEditBlock()
        self._has_entries = True
        if follow:
            scroll.setValue(scroll.maximum())

    def set_log_entries(self, entries) -> None:
        self.clear()
        self._has_entries = False
        for line_type, message in entries:
            self.append_log_entry(line_type, message)
