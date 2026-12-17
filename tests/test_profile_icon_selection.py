import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication, QLabel, QLineEdit
from pages.manage_profile import ManageProfilePage
from manager.profile import _profile_icon
from core_lib.qt.hack import prepare_profile_icon, data_url_to_qt_image


class ProfileIconSelectionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_selection_is_staged_and_cancel_or_invalid_preserves_it(self):
        owner = SimpleNamespace(
            selected_profile_id="profile", profile_manager=MagicMock(),
            widget_manager=MagicMock(), app=SimpleNamespace(tr_text=lambda text: text),
            icon_edit=QLineEdit(), profile_icon=QLabel(),
        )
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "icon.png"
            image = QImage(128, 128, QImage.Format.Format_ARGB32)
            image.fill(0xffff0000)
            self.assertTrue(image.save(str(path)))
            with patch("pages.manage_profile.QFileDialog.getOpenFileName", return_value=(str(path), "")):
                ManageProfilePage._replace_icon(owner)
            value = owner.icon_edit.text()
            self.assertTrue(value.startswith("data:image/png;base64,"))
            self.assertFalse(owner.profile_icon.pixmap().isNull())
            self.assertFalse(_profile_icon(value, Path(directory)).isNull())
            self.assertFalse(_profile_icon(str(path), Path(directory)).isNull())
            owner.profile_manager.update_profile.assert_not_called()
            with patch("pages.manage_profile.QFileDialog.getOpenFileName", return_value=("", "")):
                ManageProfilePage._replace_icon(owner)
            self.assertEqual(owner.icon_edit.text(), value)
            path.write_text("not an image")
            with patch("pages.manage_profile.QFileDialog.getOpenFileName", return_value=(str(path), "")):
                ManageProfilePage._replace_icon(owner)
            self.assertEqual(owner.icon_edit.text(), value)
            owner.widget_manager.signal.show_error_message.emit.assert_called_once()

    def test_size_rules(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "icon.png"
            for width, height in ((64, 64), (127, 127), (128, 256), (256, 128)):
                image = QImage(width, height, QImage.Format.Format_ARGB32)
                image.fill(0xffff0000)
                image.save(str(path))
                with self.assertRaises(ValueError):
                    prepare_profile_icon(path)
            for size in (128, 256, 512):
                image = QImage(size, size, QImage.Format.Format_ARGB32)
                image.fill(0x80ff0000)
                image.save(str(path))
                value, resized = prepare_profile_icon(path)
                decoded = data_url_to_qt_image(value)
                self.assertEqual((decoded.width(), decoded.height()), (128, 128))
                self.assertEqual(resized, size > 128)
                self.assertTrue(decoded.hasAlphaChannel())
