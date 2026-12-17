import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from core_lib.common.common import FileObject, download_file
from core_lib.common.exception import HashMismatchException
from core_lib.game.library_core import download_libraries
from manager.settings import SettingsManager
from manager.settings_models import GameSettings


class DownloadHashSettingsTests(unittest.TestCase):
    def test_game_settings_page_loads_values(self):
        import os
        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from PySide6.QtWidgets import QApplication
        from pages.settings import SettingsPage
        qt_app = QApplication.instance() or QApplication([])
        owner = MagicMock()
        owner.app.tr_text.side_effect = lambda text: text
        owner.settings.get.return_value = GameSettings(verify_hash_on_download=False)
        page = SettingsPage._create_game_page(owner)
        self.assertFalse(owner.verify_hash_on_download.isChecked())
        self.assertTrue(owner.verify_hash_on_launch.isChecked())
        owner.verify_hash_on_download.setChecked(True)
        owner._mark_settings_dirty.assert_called_once()
        page.close()

    def test_download_verification_and_atomic_replacement(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "library.jar"
            path.write_bytes(b"original")
            file = FileObject(path, url="https://example.invalid/library.jar", sha1="0" * 40)
            response = MagicMock()
            response.headers = {"content-length": "7"}
            response.iter_content.return_value = [b"changed"]
            response.__enter__.return_value = response
            with patch("core_lib.common.common.requests.get", return_value=response):
                with self.assertRaises(HashMismatchException):
                    download_file(file)
                self.assertEqual(path.read_bytes(), b"original")
                download_file(file, verify_hash=False)
                self.assertEqual(path.read_bytes(), b"changed")

    def test_existing_library_respects_setting(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "library.jar").write_bytes(b"changed")
            artifacts = [{"name": "example:library:1", "path": "library.jar",
                          "url": "https://example.invalid/library.jar",
                          "sha1": hashlib.sha1(b"expected").hexdigest()}]
            with patch("core_lib.game.library_core.download_multiple_files", return_value=([], [])) as download:
                download_libraries(artifacts, root, verify_hash=False)
                self.assertEqual(download.call_args.args[0], [])
                download_libraries(artifacts, root, verify_hash=True)
                self.assertEqual(len(download.call_args.args[0]), 1)

    def test_settings_round_trip(self):
        with tempfile.TemporaryDirectory() as directory:
            settings = SettingsManager(Path(directory) / "settings.toml")
            settings.register("game", GameSettings)
            settings.set("game", {"verify_hash_on_download": False})
            settings.save()
            settings.load()
            self.assertFalse(settings.get("game", GameSettings).verify_hash_on_download)
            self.assertTrue(settings.get("game", GameSettings).verify_hash_on_launch)
