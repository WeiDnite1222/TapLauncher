import logging
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from packaging.specifiers import SpecifierSet
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication, QScrollArea, QWidget, QLabel, QDialog

from manager.game import AvailableVersion
from manager.plugins import Plugin, PluginManager
from manager.profile import ProfileDetail
from manager.widgets import WidgetManager, TranslationManager
from pages.manage_profile import ManageProfilePage
from window import LauncherMainWindow


class Profiles(QObject):
    profiles_changed = Signal()

    def __init__(self):
        super().__init__()
        self.profiles = {}

    def list_profiles(self):
        return list(self.profiles.values())

    def get_profile(self, profile_id):
        return self.profiles.get(profile_id)

    def get_current_profile_id(self):
        return None


@pytest.fixture
def manage_page(tmp_path):
    qt_app = QApplication.instance() or QApplication([])
    root = Path(__file__).resolve().parents[1]
    i18n = TranslationManager(root / "resources/translations", "en")
    app = SimpleNamespace(
        profile_manager=Profiles(), i18n=i18n, tr_text=i18n.translate,
        icon_dir=root / "resources/icons", default_game_dir=tmp_path,
        widget_manager=WidgetManager(), data_dir=tmp_path / "data",
        logger=logging.getLogger(__name__), aboutToQuit=Mock(),
        game_manager=SimpleNamespace(manifest=SimpleNamespace(
            list_available_profile_versions=lambda: [AvailableVersion("1.21", "Minecraft 1.21", "release", "vanilla")],
        )),
        apply_qss=lambda path, callback: callback((root / "resources/styles" / path).read_text(encoding="utf-8")),
    )
    page = ManageProfilePage(app)
    yield page
    page.close()
    page.deleteLater()
    qt_app.processEvents()


def test_added_tab_is_visible_without_manual_reload(manage_page):
    page = manage_page
    extra = QScrollArea()
    extra.setWidget(QLabel("Plugin content"))

    cleanup = page.add_page("Plugin tab", extra)

    assert page.profile_tabs.count() == 2
    page.profile_tabs.setCurrentWidget(extra)
    page.show()
    QApplication.processEvents()
    assert extra.isVisible()
    assert extra.widget().isVisible()
    cleanup()
    assert page.profile_tabs.count() == 1
    assert page.profile_tabs.currentWidget() is page.options_scroll


def test_sync_preserves_tab_order_selection_and_unsaved_text(manage_page):
    page = manage_page
    first, second = QScrollArea(), QScrollArea()
    page.add_page("First", first)
    page.add_page("Second", second)
    page.profile_tabs.setCurrentWidget(first)
    page.name_edit.setText("Unsaved text")

    page.load_profile_page_for_tabs()
    page.load_profile_page_for_tabs()

    assert page.profile_tabs.count() == 3
    assert [page.profile_tabs.widget(i) for i in range(3)] == [page.options_scroll, first, second]
    assert page.profile_tabs.currentWidget() is first
    assert page.name_edit.text() == "Unsaved text"


def test_language_change_updates_tab_title_without_switching_tabs(manage_page):
    page = manage_page
    extra = QScrollArea()
    page.add_page("Plugin tab", extra)
    page.profile_tabs.setCurrentWidget(extra)

    page.app.i18n.set_language("zh-TW")

    assert page.profile_tabs.tabText(0) == "設定檔設定"
    assert page.profile_tabs.currentWidget() is extra
    assert page.profile_tabs.count() == 2


@pytest.mark.parametrize("name", ["", "   ", None])
def test_invalid_name_does_not_register_tab(manage_page, name):
    extra = QScrollArea()
    with pytest.raises(ValueError, match="Invalid page name"):
        manage_page.add_page(name, extra)
    assert manage_page.profile_tabs.count() == 1
    extra.deleteLater()


def test_duplicate_names_and_widgets_are_rejected(manage_page):
    page = manage_page
    extra, duplicate = QScrollArea(), QScrollArea()
    page.add_page("Plugin tab", extra)
    with pytest.raises(ValueError, match="name already exists"):
        page.add_page("Plugin tab", duplicate)
    with pytest.raises(ValueError, match="already registered"):
        page.add_page("Different name", extra)
    with pytest.raises(ValueError, match="QScrollArea"):
        page.add_page("Widget", QWidget())
    assert page.profile_tabs.count() == 2
    duplicate.deleteLater()


def test_stale_cleanup_cannot_remove_replacement_tab(manage_page):
    page = manage_page
    old_cleanup = page.add_page("Plugin tab", QScrollArea())
    old_cleanup()
    old_cleanup()
    replacement = QScrollArea()
    page.add_page("Plugin tab", replacement)

    old_cleanup()

    assert page.profile_tabs.indexOf(replacement) == 1
    assert page.remove_page("Plugin tab")
    assert not page.remove_page("Plugin tab")
    with pytest.raises(ValueError, match="cannot be removed"):
        page.remove_page("Profile settings")
    assert page.profile_tabs.currentWidget() is page.options_scroll


def test_profile_refresh_does_not_switch_away_from_plugin_tab(manage_page):
    page = manage_page
    extra = QScrollArea()
    page.add_page("Plugin tab", extra)
    page.profile_tabs.setCurrentWidget(extra)
    page.profile_manager.profiles["example"] = ProfileDetail(
        display_name="Example", id="example", name="Example", version_id="1.21",
        version_type="release", icon="", last_used=None, game_dir=None,
        java_args="", resolution=None, created=datetime.now(timezone.utc),
    )

    page.profile_manager.profiles_changed.emit()

    assert page.profile_tabs.currentWidget() is extra
    assert page.selected_profile_id == "example"
    assert page.name_edit.text() == "Example"
    assert not page.editor.isHidden()


def test_window_registers_tab_api_and_plugin_cleanup_removes_tab(manage_page):
    page = manage_page
    manager = PluginManager(page.app)
    window = SimpleNamespace(toolbar=SimpleNamespace(add_button=Mock()), manage_profile_page=page)
    for name in ("plugin_add_page", "plugin_replace_homepage", "plugin_confirm",
                 "plugin_prompt_text", "plugin_select_file", "plugin_select_directory"):
        setattr(window, name, Mock())
    LauncherMainWindow.register_plugin_apis(window, manager)
    plugin = Plugin("tabs", "Tabs", "net.test", "1.0.0", SpecifierSet(">=0.0.1"),
                    "main.py:entry", page.app.default_game_dir)
    def entry(context):
        add_page = context.get_api("launcher.manage_profile_page.add_page")
        context.on_cleanup(add_page("Plugin tab", QScrollArea()))
    plugin.entry = entry
    manager.plugins.append(plugin)
    try:
        assert manager.enable_plugin(plugin)
        assert page.profile_tabs.count() == 2
        assert manager.disable_plugin(plugin)
        assert page.profile_tabs.count() == 1
        assert manager.enable_plugin(plugin)
        assert page.profile_tabs.count() == 2
    finally:
        manager.shutdown_plugins()
    assert page.profile_tabs.count() == 1


def test_plugin_action_cleanup_disconnects_and_is_idempotent(manage_page):
    callback = Mock()
    cleanup = manage_page.add_plugin_action("Example", callback)
    button = manage_page.plugin_actions.itemAt(0).widget()
    button.click()
    callback.assert_called_once_with()
    cleanup()
    cleanup()
    assert manage_page.plugin_actions.count() == 1
    button.click()
    callback.assert_called_once_with()


def test_profile_subscription_tracks_editor_and_disconnects(manage_page):
    page = manage_page
    received = []
    cleanup = page.subscribe_profile(received.append)
    assert received == [None]
    detail = ProfileDetail(
        display_name="Example", id="example", name="Example", version_id="1.21",
        version_type="release", icon="", last_used=None, game_dir=None,
        java_args="", resolution=None, created=datetime.now(timezone.utc),
    )
    page.profile_manager.profiles[detail.id] = detail
    page.profile_manager.profiles_changed.emit()
    assert received[-1] == detail
    page.profile_manager.profiles.clear()
    page.profile_manager.profiles_changed.emit()
    assert received[-1] is None
    cleanup()
    cleanup()
    count = len(received)
    page.selected_profile_changed.emit(detail)
    assert len(received) == count


def test_modrinth_loads_tracks_profiles_and_cleans_up(manage_page, tmp_path):
    page = manage_page
    manager = PluginManager(page.app)
    page.register_plugin_apis(manager)
    manager.register_api("launcher.app.tr_text", page.app.tr_text)
    manager.register_api("launcher.app.paths", lambda: {
        "work_dir": tmp_path, "default_game_dir": tmp_path / "game",
    })
    version_dir = tmp_path / "versions" / "fabric-test"
    version_dir.mkdir(parents=True)
    (version_dir / "fabric-test.json").write_text(
        '{"inheritsFrom": "1.21", "libraries": [{"name": "net.fabricmc:fabric-loader:0.16"}]}',
        encoding="utf-8",
    )
    detail = ProfileDetail(
        display_name="Fabric", id="fabric", name="Fabric", version_id="fabric-test",
        version_type="custom", icon="", last_used=None, game_dir=None,
        java_args="", resolution=None, created=datetime.now(timezone.utc),
    )
    page.profile_manager.profiles[detail.id] = detail
    page.profile_manager.profiles_changed.emit()
    plugin_dir = Path(__file__).resolve().parents[1] / "launcherDir" / "plugins" / "modrinth"
    plugin = manager._load_plugin_config(plugin_dir)
    assert plugin is not None
    assert manager._init_plugin_entry(plugin)
    manager.plugins.append(plugin)
    try:
        for _ in range(2):
            assert manager.enable_plugin(plugin)
            assert page.profile_tabs.count() == 1
            assert page.plugin_actions.count() == 2  # Button and trailing stretch.
            button = page.plugin_actions.itemAt(0).widget()
            assert button.text() == "Modrinth"
            button.click()
            modrinth = next(widget for widget in QApplication.topLevelWidgets()
                            if isinstance(widget, QDialog) and widget.windowTitle() == "Modrinth"
                            and not widget.closed)
            assert modrinth.isVisible()
            modrinth.reject()
            assert not modrinth.isVisible()
            assert not modrinth.closed
            button.click()
            assert modrinth.isVisible()
            assert modrinth.profile == detail
            assert modrinth.environment == ("1.21", "fabric")
            assert modrinth.mods_dir() == tmp_path / "game" / "mods"
            assert modrinth.search_button.isEnabled()
            page.profile_manager.profiles.clear()
            page.profile_manager.profiles_changed.emit()
            assert modrinth.profile is None
            assert not modrinth.search_button.isEnabled()
            page.profile_manager.profiles[detail.id] = detail
            page.profile_manager.profiles_changed.emit()
            assert modrinth.environment == ("1.21", "fabric")
            old_epoch = modrinth.epoch
            assert manager.disable_plugin(plugin)
            assert page.profile_tabs.count() == 1
            assert page.plugin_actions.count() == 1
            assert modrinth.cancel.is_set()
            assert modrinth.closed
            assert not modrinth.isVisible()
            # A late installation plan cannot open a dialog after disable.
            modrinth.job_finished(old_epoch, "plan", [], None)
    finally:
        manager.shutdown_plugins()
