import datetime
import logging
from unittest.mock import Mock

import pytest
from PySide6.QtCore import QByteArray, QBuffer, QIODevice, QEventLoop, QTimer, QObject
from PySide6.QtGui import QImage
from PySide6.QtWidgets import QApplication

from core_lib.common.common import bytes_to_data_url
from core_lib.game.account import Account, create_account, get_account_sample
from manager import account as account_module
from manager.account import AccountManager
from manager.settings_models import AccountSettings
from manager.widgets import WidgetManager
from pages.account import AccountPage


def avatar_bytes(color):
    image = QImage(32, 32, QImage.Format.Format_RGB32)
    image.fill(color)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "PNG")
    return bytes(data)


@pytest.fixture
def avatar_manager():
    qt_app = QApplication.instance() or QApplication([])
    # Use a QObject parent, as in the real application.
    app = QObject()
    app.logger = logging.getLogger(__name__)
    app.settings_manager = Mock()
    app.settings_manager.get.return_value = AccountSettings()
    app.widget_manager = WidgetManager()
    app.tr_text = lambda text: text
    manager = AccountManager(app, app.widget_manager)
    app.account_manager = manager
    manager.accounts = get_account_sample()
    now = datetime.datetime.now(datetime.timezone.utc)
    create_account(Account(
        "id", "login-name", "token", "refresh", now, now,
        minecraft_name="MinecraftPlayer", avatar=bytes_to_data_url(avatar_bytes("red")),
    ), manager.accounts)
    manager.save = Mock(return_value=True)
    yield manager
    for thread, _worker in list(manager._head_jobs.values()):
        thread.quit()
        assert thread.wait(3000)
    qt_app.processEvents()


def finish_download(manager):
    loop = QEventLoop()
    timer = QTimer()
    timer.setSingleShot(True)
    timer.timeout.connect(loop.quit)
    for thread, _worker in manager._head_jobs.values():
        thread.finished.connect(loop.quit)
    timer.start(3000)
    loop.exec()
    assert not manager._head_jobs, "Avatar download did not finish"


def test_automatic_request_keeps_cached_avatar(avatar_manager, monkeypatch):
    download = Mock()
    monkeypatch.setattr(account_module, "get_minecraft_head", download)
    assert not avatar_manager.request_account_head("id", "MinecraftPlayer")
    download.assert_not_called()


@pytest.mark.parametrize("cached", [True, False])
def test_download_replaces_cache_and_rejects_duplicate_jobs(avatar_manager, monkeypatch, cached):
    manager = avatar_manager
    if not cached:
        manager.accounts["accounts"]["id"]["avatar"] = ""
    new_image = avatar_bytes("blue")
    download = Mock(return_value=new_image)
    monkeypatch.setattr(account_module, "get_minecraft_head", download)
    updated = Mock()
    manager.head_signal.updated.connect(updated)

    assert manager.request_account_head("id", "MinecraftPlayer", force=cached)
    assert not manager.request_account_head("id", "MinecraftPlayer", force=True)
    finish_download(manager)

    download.assert_called_once_with("MinecraftPlayer", size=32)
    assert manager.get_account("id").avatar == bytes_to_data_url(new_image)
    manager.save.assert_called_once()
    updated.assert_called_once_with("id")


def test_failed_refresh_preserves_cached_avatar(avatar_manager, monkeypatch):
    manager = avatar_manager
    old_avatar = manager.get_account("id").avatar
    monkeypatch.setattr(account_module, "get_minecraft_head", Mock(return_value=b"invalid image"))
    failed = Mock()
    manager.head_signal.failed.connect(failed)

    assert manager.request_account_head("id", "MinecraftPlayer", force=True)
    finish_download(manager)

    assert manager.get_account("id").avatar == old_avatar
    manager.save.assert_not_called()
    assert failed.call_args.args[0] == "id"


@pytest.mark.parametrize("minecraft_name, expected", [("MinecraftPlayer", "MinecraftPlayer"), ("", "login-name")])
def test_refresh_button_forces_request_with_minecraft_name(avatar_manager, monkeypatch, minecraft_name, expected):
    manager = avatar_manager
    manager.accounts["accounts"]["id"]["minecraftProfile"]["name"] = minecraft_name
    request = Mock()
    monkeypatch.setattr(manager, "request_account_head", request)
    page = AccountPage(manager.app)
    page.refresh_avatar_cache_button.click()
    request.assert_called_once_with("id", expected, 32, force=True)
    page.close()
    page.deleteLater()
