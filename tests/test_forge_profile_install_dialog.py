import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox

from manager.widgets import TranslationManager
from pages.create_profile import CreateProfilePage
from pages.forge_profile_install_dialog import ForgeProfileInstallDialog, INSTALL_STAGES


@pytest.fixture(scope="module")
def qt_app():
    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture
def app(qt_app, tmp_path):
    i18n = TranslationManager(Path(__file__).parents[1] / "resources/translations", "zh-TW")
    return SimpleNamespace(
        tr_text=i18n.translate, i18n=i18n, logger=Mock(), icon_dir=tmp_path,
        get_icon=lambda path: QIcon(), widget_manager=Mock(),
        game_manager=SimpleNamespace(manifest=Mock(), game_file=SimpleNamespace(
            install_forge_like_version=Mock(return_value=(
                {"type": "release"}, {"id": "26.3-forge-66.1.0"},
            )),
        )),
        profile_manager=SimpleNamespace(
            create_profile=Mock(return_value="profile-1"), set_current_profile=Mock(return_value=True),
        ),
    )


def dialog_for(app, **kwargs):
    return ForgeProfileInstallDialog(app, "forge", "26.3", "26.3-66.1.0", "My profile", **kwargs)


def drain_worker(dialog, qt_app):
    dialog.worker.join(timeout=3)
    assert not dialog.worker.is_alive()
    qt_app.processEvents()


def test_worker_installation_and_gui_thread_profile_creation(app, qt_app):
    gui_thread = threading.get_ident()
    install_threads = []
    create_threads = []

    def install(**kwargs):
        install_threads.append(threading.get_ident())
        kwargs["status_callback"]("running installer processors")
        kwargs["progress_callback"]("Processor 1/1", 75)
        return {"type": "release"}, {"id": "actual-installed-id"}

    def create(request):
        create_threads.append(threading.get_ident())
        assert request.version_id == "actual-installed-id"
        assert request.version_type == "release"
        return "profile-1"

    app.game_manager.game_file.install_forge_like_version.side_effect = install
    app.profile_manager.create_profile.side_effect = create
    dialog = dialog_for(app, switch_to_current=True)
    completed = Mock()
    dialog.completed.connect(completed)
    dialog.start()
    drain_worker(dialog, qt_app)
    assert install_threads[0] != gui_thread
    assert create_threads == [gui_thread]
    assert not dialog.is_running
    assert dialog.close_button.isEnabled()
    assert dialog.progress_bar.value() == 100
    assert "profile-1" in dialog.status_label.text()
    assert "套用載入器修補" in dialog.details.toPlainText()
    app.profile_manager.set_current_profile.assert_called_once_with("profile-1")
    completed.assert_called_once_with(True)
    dialog.close()


@pytest.mark.parametrize("isolated", [False, True])
@pytest.mark.parametrize("accepted", [False, True])
def test_create_page_asks_for_profile_info(app, qt_app, monkeypatch, tmp_path, isolated, accepted):
    monkeypatch.setattr(CreateProfilePage, "init_all", lambda self: None)
    app.work_dir = tmp_path
    page = CreateProfilePage(app)
    handler = Mock()
    page.loader_list["Don't Install"]["profileCreateHandler"] = handler
    page.mod_loader_dropdown.addItem("Don't Install")
    item = page.DisplayListItem(display_text="26.3", raw_value="26.3")
    page.version_list.addItem(item)
    page.version_list.setCurrentItem(item)

    def answer(dialog):
        assert dialog.profile_name_input.text() == "Minecraft 26.3"
        dialog.profile_name_input.setText("  My profile  ")
        dialog.use_profile_isolation.setChecked(isolated)
        return QDialog.DialogCode.Accepted if accepted else QDialog.DialogCode.Rejected

    monkeypatch.setattr(CreateProfilePage.AskProfileInfoDialog, "exec", answer)
    page.create_profile()
    if accepted:
        handler.assert_called_once()
        assert handler.call_args.args == ("My profile", "26.3", None)
        directory = handler.call_args.kwargs["profile_dir"]
        if isolated:
            assert directory.parent == (tmp_path / "profiles").resolve()
            assert len(directory.name) == 32
        else:
            assert directory is None
    else:
        handler.assert_not_called()
    page.close()


def test_profile_info_requires_a_name(qt_app):
    dialog = CreateProfilePage.AskProfileInfoDialog("Create Profile", "Minecraft")
    buttons = dialog.findChild(QDialogButtonBox)
    dialog.profile_name_input.setText("  ")
    assert not buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
    dialog.profile_name_input.setText("Test")
    assert buttons.button(QDialogButtonBox.StandardButton.Ok).isEnabled()
    buttons.button(QDialogButtonBox.StandardButton.Cancel).click()
    assert dialog.result() == QDialog.DialogCode.Rejected


@pytest.mark.parametrize("loader", ["vanilla", "fabric", "quilt"])
def test_profile_handlers_save_selected_directory(app, qt_app, monkeypatch, tmp_path, loader):
    monkeypatch.setattr(CreateProfilePage, "init_all", lambda self: None)
    page = CreateProfilePage(app)
    page.manifest_mgr.get_cached_version_manifest.return_value = {"id": "26.3", "type": "release"}
    if loader != "vanilla":
        version_id = f"26.3-{loader}-1.0"
        monkeypatch.setattr(f"pages.create_profile.{loader}.get_full_version_string", Mock(return_value=version_id))
        page.manifest_mgr.get_cached_custom_version_manifest.return_value = {
            "id": version_id, "inheritsFrom": "26.3", "type": "release",
        }
        monkeypatch.setattr("pages.create_profile.find_useful_part_in_mod_version_manifest", lambda data: data)
    directory = tmp_path / "isolated-profile"
    getattr(page, f"handle_{loader}_profile_create")("My profile", "26.3", "1.0", profile_dir=directory)
    app.profile_manager.create_profile.assert_called_once()
    assert app.profile_manager.create_profile.call_args.args[0].game_dir == directory
    page.close()


def test_failure_retains_localized_stage_and_details(app, qt_app):
    def install(**kwargs):
        kwargs["status_callback"]("running installer processors")
        kwargs["error_callback"]("running installer processors", "Traceback\nProcessor exited with code 7\nmissing patch")
        return None, None
    app.game_manager.game_file.install_forge_like_version.side_effect = install
    dialog = dialog_for(app)
    completed = Mock()
    dialog.completed.connect(completed)
    dialog.start()
    drain_worker(dialog, qt_app)
    assert "安裝失敗" in dialog.status_label.text()
    assert "套用載入器修補" in dialog.status_label.text()
    assert "code 7" in dialog.details.toPlainText()
    assert "missing patch" in dialog.details.toPlainText()
    assert dialog.close_button.isEnabled()
    app.profile_manager.create_profile.assert_not_called()
    completed.assert_called_once_with(False)
    dialog._progress_changed("late event", 100)
    assert "安裝失敗" in dialog.status_label.text()
    dialog.close()


@pytest.mark.parametrize("failure", ["empty-result", "exception", "profile-failure"])
def test_other_failures_are_visible(app, qt_app, failure):
    if failure == "empty-result":
        app.game_manager.game_file.install_forge_like_version.return_value = (None, None)
    elif failure == "exception":
        app.game_manager.game_file.install_forge_like_version.side_effect = RuntimeError("network interrupted")
    else:
        app.profile_manager.create_profile.return_value = None
    dialog = dialog_for(app)
    dialog.start()
    drain_worker(dialog, qt_app)
    assert not dialog.is_running
    assert "失敗" in dialog.status_label.text()
    assert dialog.details.toPlainText()
    assert dialog.close_button.isEnabled()
    dialog.close()


def test_unknown_duration_and_stage_progress(app, qt_app):
    dialog = dialog_for(app)
    dialog._stage_changed("preparing Java runtime")
    assert dialog.progress_bar.maximum() == 0
    dialog._progress_changed("java-runtime.zip", 130)
    assert dialog.progress_bar.value() == 100
    assert "java-runtime.zip" in dialog.item_label.text()
    dialog._stage_changed("verifying installed artifacts")
    assert dialog.progress_bar.maximum() == 0
    assert dialog.item_label.text() == ""
    dialog.reject()
    assert dialog.is_running
    assert not dialog.close_button.isEnabled()
    dialog._failed("", "test complete")
    dialog.close()


def test_dialog_remains_responsive_during_install(app, qt_app):
    release = threading.Event()
    entered = threading.Event()
    def install(**kwargs):
        kwargs["status_callback"]("preparing Java runtime")
        entered.set()
        assert release.wait(3)
        return {"type": "release"}, {"id": "installed-version"}
    app.game_manager.game_file.install_forge_like_version.side_effect = install
    dialog = dialog_for(app)
    dialog.open()
    dialog.start()
    try:
        assert entered.wait(2)
        qt_app.processEvents()
        assert dialog.isVisible()
        assert "Java" in dialog.status_label.text()
        dialog.close()
        assert dialog.isVisible()
    finally:
        release.set()
        drain_worker(dialog, qt_app)
        dialog.close()


@pytest.mark.parametrize("loader", ["forge", "neoforge"])
def test_create_page_uses_one_background_dialog(app, qt_app, monkeypatch, tmp_path, loader):
    monkeypatch.setattr(CreateProfilePage, "init_all", lambda self: None)
    page = CreateProfilePage(app)
    handler = getattr(page, f"handle_{loader}_profile_create")
    profile_dir = tmp_path / "isolated-profile"
    handler("My profile", "26.3", "full-loader-version", profile_dir=profile_dir)
    first = page._forge_install_dialog
    assert not page.create_profile_button.isEnabled()
    handler("Another profile", "26.3", "full-loader-version")
    assert page._forge_install_dialog is first
    qt_app.processEvents()  # Run the queued start after the dialog opens.
    drain_worker(first, qt_app)
    assert app.profile_manager.create_profile.call_args.args[0].game_dir == profile_dir
    assert page.create_profile_button.isEnabled()
    app.game_manager.game_file.install_forge_like_version.assert_called_once()
    kwargs = app.game_manager.game_file.install_forge_like_version.call_args.kwargs
    assert kwargs["loader_name"] == loader
    assert callable(kwargs["progress_callback"])
    assert callable(kwargs["status_callback"])
    assert callable(kwargs["error_callback"])
    first.close()
    page.close()


def test_installation_stage_catalogs_are_translated(app):
    for source in INSTALL_STAGES.values():
        assert app.tr_text(source) != source
