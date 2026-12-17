import time
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog

from core_lib.common.exception import LoaderUnsupportedSpecificVersion
from core_lib.game.mod import fabric, forge_like
from manager.widgets import TranslationManager
from pages.add_modded_version import AddModdedVersionDialog


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


def wait_until(qt_app, predicate):
    deadline = time.monotonic() + 3
    while not predicate() and time.monotonic() < deadline:
        qt_app.processEvents()
        QTest.qWait(2)
    assert predicate()


@pytest.fixture
def dialog(qt_app, monkeypatch):
    monkeypatch.setattr(AddModdedVersionDialog, "load_versions", lambda self: None)
    root = {"versions": [{"id": "26.3", "type": "release"}]}
    manifests = SimpleNamespace(
        get_cached_version_manifest=Mock(return_value={"id": "26.3"}),
        get_cached_custom_version_manifest=Mock(side_effect=lambda version, fetch_manifest_handler: fetch_manifest_handler(version)[0]),
    )
    i18n = TranslationManager(Path(__file__).parents[1] / "resources/translations", "zh-TW")
    app = SimpleNamespace(
        tr_text=i18n.translate, i18n=i18n, logger=Mock(), profile_manager=Mock(),
        game_manager=SimpleNamespace(manifest=manifests, game_file=SimpleNamespace(
            install_forge_like_version=Mock(return_value=({"id": "26.3"}, {"id": "installed-loader-id"})),
        )),
    )
    monkeypatch.setattr(fabric, "get_version_support_loader_list", Mock(return_value=[{"version": "0.20.1", "stable": True}]))
    monkeypatch.setattr(fabric, "get_loader_manifest_from_loader_data", Mock(return_value={
        "id": fabric.get_full_version_string("26.3", "0.20.1"), "inheritsFrom": "26.3",
        "type": "release", "mainClass": "fabric.Main",
        "libraries": [{"name": "net.fabricmc:fabric-loader:0.20.1"}],
        "arguments": {"jvm": ["-Dtest=true"]},
    }))
    monkeypatch.setattr(forge_like, "get_version_support_loader_list", Mock(side_effect=lambda version, **kwargs: (
        ["26.3.0.100"] if kwargs["loader_name"] == "neoforge" else ["26.3-66.1.0"]
    )))
    view = AddModdedVersionDialog(app)
    view._manifest_loaded(root, None)
    wait_until(qt_app, lambda: view.add_button.isEnabled())
    yield view
    if view._installer_dialog is not None:
        if hasattr(view._installer_dialog, "worker"):
            view._installer_dialog.worker.join(timeout=3)
        qt_app.processEvents()
        view._installer_dialog.close()
    view.close()


@pytest.mark.parametrize("loader,version,metadata_url", [
    ("forge", "26.3-66.1.0", forge_like.FORGE_METADATA_URL),
    ("neoforge", "26.3.0.100", forge_like.NEOFORGE_METADATA_URL),
])
def test_forge_like_versions_use_correct_metadata(dialog, qt_app, loader, version, metadata_url):
    assert [dialog.loader_dropdown.itemData(i) for i in range(3)] == ["fabric", "forge", "neoforge"]
    dialog.loader_dropdown.setCurrentIndex(dialog.loader_dropdown.findData(loader))
    wait_until(qt_app, lambda: dialog.add_button.isEnabled())
    assert dialog.loader_version_dropdown.currentData() == {"version": version}
    forge_like.get_version_support_loader_list.assert_called_with(
        "26.3", forge_metadata_url=metadata_url, loader_name=loader,
    )


@pytest.mark.parametrize("loader", ["forge", "neoforge"])
def test_install_adds_version_without_creating_profile(dialog, qt_app, loader):
    dialog.loader_dropdown.setCurrentIndex(dialog.loader_dropdown.findData(loader))
    wait_until(qt_app, lambda: dialog.add_button.isEnabled())
    created = Mock()
    dialog.version_created.connect(created)
    dialog.install_selected_version()
    assert dialog._installing
    assert not dialog.cancel_button.isEnabled()
    assert dialog._installer_dialog.profile_name is None
    wait_until(qt_app, lambda: not dialog._installing)
    assert dialog.result() == QDialog.DialogCode.Accepted
    created.assert_called_once_with("installed-loader-id")
    dialog.app.profile_manager.create_profile.assert_not_called()
    kwargs = dialog.app.game_manager.game_file.install_forge_like_version.call_args.kwargs
    assert kwargs["loader_name"] == loader
    assert kwargs["minecraft_version"] == "26.3"


def test_fabric_manifest_flow_still_works(dialog, qt_app):
    created = Mock()
    dialog.version_created.connect(created)
    dialog.install_selected_version()
    wait_until(qt_app, lambda: not dialog._installing)
    created.assert_called_once_with(fabric.get_full_version_string("26.3", "0.20.1"))
    dialog.app.game_manager.game_file.install_forge_like_version.assert_not_called()
    dialog.app.profile_manager.create_profile.assert_not_called()
    dialog.manifest_manager.get_cached_custom_version_manifest.assert_called_once()


def test_failed_install_restores_controls_and_keeps_error_details(dialog, qt_app):
    def fail(**kwargs):
        kwargs["error_callback"]("running installer processors", "Processor failed with code 5")
        return None, None
    dialog.app.game_manager.game_file.install_forge_like_version.side_effect = fail
    dialog.loader_dropdown.setCurrentIndex(dialog.loader_dropdown.findData("neoforge"))
    wait_until(qt_app, lambda: dialog.add_button.isEnabled())
    created = Mock()
    dialog.version_created.connect(created)
    dialog.install_selected_version()
    wait_until(qt_app, lambda: not dialog._installing)
    assert dialog.loader_dropdown.isEnabled()
    assert dialog.add_button.isEnabled()
    assert dialog.cancel_button.isEnabled()
    assert "重試" in dialog.status_label.text()
    assert "code 5" in dialog._installer_dialog.details.toPlainText()
    created.assert_not_called()
    dialog.app.profile_manager.create_profile.assert_not_called()
    dialog._installer_dialog.close()
    dialog.app.game_manager.game_file.install_forge_like_version.side_effect = None
    dialog.install_selected_version()
    wait_until(qt_app, lambda: not dialog._installing)
    created.assert_called_once_with("installed-loader-id")
    dialog.app.profile_manager.create_profile.assert_not_called()


def test_unsupported_neoforge_version_is_translated(dialog, qt_app):
    forge_like.get_version_support_loader_list.side_effect = LoaderUnsupportedSpecificVersion("neoforge", "26.3")
    dialog.loader_dropdown.setCurrentIndex(dialog.loader_dropdown.findData("neoforge"))
    wait_until(qt_app, lambda: "不支援" in dialog.status_label.text())
    assert "NeoForge 不支援 Minecraft 26.3" in dialog.status_label.text()
    assert not dialog.add_button.isEnabled()


def test_obsolete_loader_response_is_ignored(dialog, qt_app):
    dialog.loader_dropdown.setCurrentIndex(dialog.loader_dropdown.findData("forge"))
    wait_until(qt_app, lambda: dialog.add_button.isEnabled())
    current_id = dialog._loader_request_id
    expected = dialog.loader_version_dropdown.currentData()
    dialog._loader_versions_loaded(current_id, "fabric", "26.3", [{"version": "stale"}], None)
    dialog._loader_versions_loaded(current_id - 1, "forge", "26.3", [{"version": "stale"}], None)
    assert dialog.loader_version_dropdown.currentData() == expected


def test_empty_version_list_cannot_be_installed(dialog, qt_app):
    forge_like.get_version_support_loader_list.side_effect = None
    forge_like.get_version_support_loader_list.return_value = []
    dialog.loader_dropdown.setCurrentIndex(dialog.loader_dropdown.findData("forge"))
    wait_until(qt_app, lambda: dialog.refresh_button.isEnabled())
    assert dialog.loader_version_dropdown.count() == 0
    assert not dialog.add_button.isEnabled()
    assert "沒有可用" in dialog.status_label.text()
