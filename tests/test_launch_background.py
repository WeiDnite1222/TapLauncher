import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication
from pages.settings import SettingsPage
from pages.launch_profile import LaunchProfilePage
from manager.settings import SettingsManager
from manager.settings_models import AppearanceSettings


class LaunchBackgroundTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.qt = QApplication.instance() or QApplication([])

    def test_import_persist_and_fallback(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "source.png"
            image = QImage(20, 10, QImage.Format.Format_ARGB32)
            image.fill(0xffff0000)
            image.save(str(source))
            owner = SimpleNamespace(
                app=SimpleNamespace(work_dir=root, tr_text=lambda text: text),
                launch_background="", _update_background_preview=MagicMock(),
                _mark_settings_dirty=MagicMock(),
            )
            with patch("pages.settings.QFileDialog.getOpenFileName", return_value=(str(source), "")):
                SettingsPage._choose_launch_background(owner)
            stored = Path(owner.launch_background)
            self.assertEqual(stored.parent, root / "backgrounds")
            self.assertTrue(stored.is_file())
            source.unlink()
            settings = SettingsManager(root / "settings.toml")
            settings.register("appearance", AppearanceSettings)
            settings.set("appearance", {"launch_background": str(stored)})
            settings.save()
            settings.load()
            self.assertEqual(settings.get("appearance", AppearanceSettings).launch_background, str(stored))
            frame = LaunchProfilePage.ProfileBackgroundFrame(stored)
            frame.set_background(str(stored), source)
            self.assertEqual(frame.background.size(), image.size())
            frame.set_background(root / "missing.png", stored)
            self.assertEqual(frame.background.size(), image.size())
            with patch("pages.settings.QFileDialog.getOpenFileName", return_value=("", "")):
                SettingsPage._choose_launch_background(owner)
            self.assertEqual(owner.launch_background, str(stored))
            SettingsPage._reset_launch_background(owner)
            self.assertEqual(owner.launch_background, "")
            frame.close()
