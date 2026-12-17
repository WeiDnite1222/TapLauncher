import datetime
import logging
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from pydantic import BaseModel, Field
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication

from app import Launcher
from core_lib.game.account import Account, create_account, get_account_sample
from manager.account import AccountManager
from manager.game import GameManager, ManifestManager
from manager.plugins import PluginManager
from manager.profile import ProfileManager, CreateProfileRequest
from manager.settings import SettingsManager
from manager.settings_models import AccountSettings, AppearanceSettings, GeneralSettings, PluginSettings
from manager.widgets import WidgetManager


class APIHost(QObject):
    aboutToQuit = Signal()


@pytest.fixture
def api_host(tmp_path):
    qt_app = QApplication.instance() or QApplication([])
    host = APIHost()
    host.work_dir = tmp_path
    host.default_game_dir = tmp_path
    host.data_dir = tmp_path / "data"
    host.plugins_dir = tmp_path / "plugins"
    host.internal_plugins_dir = tmp_path / "builtin"
    host.logger = logging.getLogger(__name__)
    host.widget_manager = WidgetManager()
    host.settings_manager = SettingsManager(tmp_path / "settings.toml")
    for name, model in (("general", GeneralSettings), ("appearance", AppearanceSettings),
                        ("account", AccountSettings), ("plugins", PluginSettings)):
        host.settings_manager.register(name, model)
    host.settings_manager.load_defaults()
    host.profile_manager = ProfileManager(host, host.widget_manager)
    host.account_manager = AccountManager(host, host.widget_manager)
    host.game_manager = GameManager(host)
    host.main_window = SimpleNamespace(register_plugin_apis=lambda _manager: None)
    host.set_reloadable_toolbutton_icon = Mock()
    host.plugin_manager = PluginManager(host)
    Launcher.register_plugin_apis(host)
    yield host
    host.plugin_manager.shutdown_plugins()
    host.account_manager.stop_token_refresh_daemon()
    host.deleteLater()
    qt_app.processEvents()


def test_profile_api_queries_and_switches_real_profiles(api_host):
    host = api_host
    profile_id = host.profile_manager.create_profile(CreateProfileRequest("Demo", "1.21.9"))
    assert profile_id is not None
    get_api = host.plugin_manager.get_api
    assert get_api("launcher.profiles.contains")(profile_id)
    assert get_api("launcher.profiles.get")(profile_id).name == "Demo"
    assert [profile.id for profile in get_api("launcher.profiles.list")()] == [profile_id]
    assert get_api("launcher.profiles.set_current")(profile_id)
    assert get_api("launcher.profiles.current_id")() == profile_id
    assert get_api("launcher.profiles.reload")() == (True, None)
    assert get_api("launcher.profiles.set_current")(None)
    assert get_api("launcher.profiles.current_id")() is None


def test_account_api_returns_summaries_and_switches_selection(api_host):
    host = api_host
    manager = host.account_manager
    manager.accounts = get_account_sample()
    now = datetime.datetime.now(datetime.timezone.utc)
    create_account(Account("account-id", "Player", "dummy-access", "dummy-refresh", now, now), manager.accounts)
    manager._path = host.work_dir / "accounts.json"
    get_api = host.plugin_manager.get_api
    accounts = get_api("launcher.accounts.list")()
    assert len(accounts) == 1
    assert accounts[0].username == "Player"
    assert not hasattr(accounts[0], "access_token")
    assert not hasattr(accounts[0], "refresh_token")
    assert get_api("launcher.accounts.contains")("account-id")
    assert get_api("launcher.accounts.set_current")("account-id")
    assert get_api("launcher.accounts.current_id")() == "account-id"


def test_settings_api_returns_detached_snapshot_and_current_sections(api_host):
    class ExtraSettings(BaseModel):
        tags: list[str] = Field(default_factory=lambda: ["original"])

    api_host.settings_manager.register("extra", ExtraSettings)
    api_host.settings_manager.set("extra", ExtraSettings())
    get_api = api_host.plugin_manager.get_api
    assert "extra" in get_api("launcher.settings.sections")()
    snapshot = get_api("launcher.settings.get")("extra")
    snapshot["tags"].append("changed")
    assert api_host.settings_manager.get("extra").tags == ["original"]
    assert get_api("launcher.settings.choices")("general", "language") == ("en", "zh-TW")
    with pytest.raises(KeyError):
        get_api("launcher.settings.get")("unknown")


def test_game_api_queries_versions_runtimes_and_running_state(api_host, monkeypatch):
    monkeypatch.setattr(ManifestManager, "get_cached_version_manifest", lambda self: {
        "versions": [{"id": "1.21.9", "type": "release"}],
    })
    get_api = api_host.plugin_manager.get_api
    assert "1.21.9" in [version.id for version in get_api("launcher.game.versions.list")()]
    assert get_api("launcher.game.java.list")() == []
    assert not get_api("launcher.game.is_profile_running")("profile-id")
    api_host.game_manager.launch.launching_profiles.add("profile-id")
    assert get_api("launcher.game.is_profile_running")("profile-id")


def test_notification_apis_emit_existing_signals(api_host):
    signal = api_host.widget_manager.signal
    received = []
    signal.show_info_message.connect(lambda message: received.append(("info", message)))
    signal.show_warning_message.connect(lambda message: received.append(("warning", message)))
    signal.show_error_message.connect(lambda message: received.append(("error", message)))
    for kind in ("info", "warning", "error"):
        api_host.plugin_manager.get_api(f"launcher.ui.show_{kind}")("message")
    assert received == [("info", "message"), ("warning", "message"), ("error", "message")]


def test_registry_discovery_and_duplicate_registration(api_host):
    manager = api_host.plugin_manager
    names = manager.get_api("launcher.apis.list")()
    assert names == tuple(sorted(names))
    assert {"launcher.profiles.list", "launcher.accounts.list", "launcher.game.versions.list",
            "launcher.settings.get", "launcher.ui.show_info"}.issubset(names)
    manager.register_api("example.echo", lambda value: value)
    assert "example.echo" in manager.get_api("launcher.apis.list")()
    assert manager.get_api("example.echo")("hello") == "hello"
    with pytest.raises(ValueError, match="already registered"):
        manager.register_api("example.echo", lambda: None)
    with pytest.raises(LookupError, match="not available"):
        manager.get_api("example.missing")


@pytest.mark.parametrize("name, callback, error", [
    (None, lambda: None, TypeError),
    ("", lambda: None, ValueError),
    (" invalid ", lambda: None, ValueError),
    ("example.invalid", None, TypeError),
])
def test_registry_rejects_invalid_registration(api_host, name, callback, error):
    with pytest.raises(error):
        api_host.plugin_manager.register_api(name, callback)


def test_plugin_entry_can_query_registered_manager_api(api_host):
    host = api_host
    plugin_dir = host.plugins_dir / "example"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "plugin.toml").write_text(
        'group = "net.test"\nid = "api-test"\nversion = "1.0.0"\n'
        'api_version = ">=0.0.1"\nentrypoint = "main.py:entry"\n', encoding="utf-8",
    )
    (plugin_dir / "main.py").write_text(
        'def entry(context):\n'
        '    get_settings = context.get_api("launcher.settings.get")\n'
        '    context.show_info(get_settings("general")["language"])\n', encoding="utf-8",
    )
    received = []
    host.widget_manager.signal.show_info_message.connect(received.append)
    host.plugin_manager.load_plugins()
    assert host.plugin_manager.enable_plugin(host.plugin_manager.plugins[0])
    assert received == ["[net.test:api-test] zh-TW"]


def test_startup_restores_plugins_after_profile_and_account_data():
    loaded = set()
    def restore_plugins():
        assert loaded == {"profiles", "accounts"}
        loaded.add("plugins")
    host = SimpleNamespace(
        profile_manager=SimpleNamespace(profile_load=SimpleNamespace(emit=lambda: loaded.add("profiles"))),
        account_manager=SimpleNamespace(account_load=SimpleNamespace(emit=lambda: loaded.add("accounts"))),
        plugin_manager=SimpleNamespace(signals=SimpleNamespace(
            load_plugins=SimpleNamespace(emit=restore_plugins),
        )),
        main_window=Mock(), exec_=Mock(),
    )

    Launcher.exec(host)

    assert loaded == {"profiles", "accounts", "plugins"}
    host.exec_.assert_called_once()


def test_launch_worker_uses_wheel_hook_and_reports_failures(api_host):
    from manager.game import LaunchResult

    manager = api_host.game_manager.launch
    profile = SimpleNamespace(profile_id="wheel-profile")
    result = LaunchResult(error_message="plugin handled launch")
    callback = Mock(return_value=result)
    restore = api_host.plugin_manager.override_api("launcher.game.launch", callback)
    received = []
    manager.signal.finished.connect(lambda profile, result: received.append(result))
    thread = manager.start_launch_task(profile)
    thread.join(timeout=2)
    QApplication.processEvents()
    callback.assert_called_once_with(profile)
    assert received == [result]
    assert not manager.is_profile_running(profile.profile_id)
    # The normal launch path may have already cleared this profile on failure.
    manager.profile_failed(profile.profile_id)

    callback.side_effect = RuntimeError("broken hook")
    thread = manager.start_launch_task(profile)
    thread.join(timeout=2)
    QApplication.processEvents()
    assert not manager.is_profile_running(profile.profile_id)
    assert "broken hook" in received[-1].error_message
    restore()


def test_launch_extra_arguments_keep_defaults_and_use_correct_positions(api_host):
    from core_lib.game.argument import ArgumentMappings

    manager = api_host.game_manager.launch
    profile = SimpleNamespace(profile_id="wheel-profile")
    manifest = {"logging": {"client": {}}}
    kwargs = dict(
        arg_maps=ArgumentMappings(classpath="game.jar", natives_directory="natives"),
        main_class="game.Main", java_path="java",
        full_args={"default-user-jvm": ["-Xmx2G"], "jvm": [], "game": ["--demo"]},
    )
    original = manager.generate_command(profile, manifest, **kwargs)
    callback = Mock(return_value={"jvm": ["-Dlog4j.configurationFile=C:/with spaces/client.xml"],
                                  "game": ["--server", "localhost"]})
    restore = api_host.plugin_manager.override_api("launcher.game.launch.extra_arguments", callback)
    command = manager.generate_command(profile, manifest, **kwargs)
    callback.assert_called_once_with(profile, manifest)
    assert "-Xmx2G" in command
    assert command.index(callback.return_value["jvm"][0]) < command.index("game.Main")
    assert command[-3:] == ["--demo", "--server", "localhost"]
    restore()
    assert manager.generate_command(profile, manifest, **kwargs) == original


@pytest.mark.parametrize("extras", [None, {"jvm": "-Xmx2G", "game": []}, {"jvm": [1], "game": []}])
def test_launch_extra_arguments_reject_invalid_plugin_results(api_host, extras):
    restore = api_host.plugin_manager.override_api(
        "launcher.game.launch.extra_arguments", lambda *_: extras,
    )
    try:
        with pytest.raises(TypeError, match="arguments"):
            api_host.game_manager.launch.generate_command(None, {})
    finally:
        restore()


def make_log_window(host, stdout="", stderr=""):
    import io
    from pages.process_log import ProcessLogWindow

    host.tr_text = lambda text, **kwargs: text.format(**kwargs)
    host.apply_qss = lambda *_: None
    process = SimpleNamespace(pid=123, stdout=io.StringIO(stdout), stderr=io.StringIO(stderr),
                              wait=lambda: 0)
    window = ProcessLogWindow(host, process, "wheel-profile")
    window._waiter.join(timeout=2)
    QApplication.processEvents()
    return window


def test_process_output_hook_buffers_multiline_and_flushes_each_window(api_host):
    from weakref import WeakKeyDictionary

    buffers = WeakKeyDictionary()
    calls = []

    def parse(window, source, text):
        from PySide6.QtCore import QThread

        assert QThread.currentThread() == window.thread()
        calls.append((window, source, text))
        pending = buffers.setdefault(window, {"stdout": [], "stderr": []})[source]
        if text is not None:
            pending.append(text)
            return []
        return [("INFO", "|".join(pending))] if pending else []

    restore = api_host.plugin_manager.override_api("launcher.process_log.output", parse)
    first = make_log_window(api_host, "first\nsecond\n", "raw diagnostic\n")
    second = make_log_window(api_host, "another\n")
    try:
        assert ("INFO", "first|second") in first.lines
        assert ("INFO", "another") in second.lines
        assert first.last_error_message == "raw diagnostic"
        assert list(first._stderr_lines) == ["raw diagnostic"]
        assert all((window, source, None) in calls
                   for window in (first, second) for source in ("stdout", "stderr"))
        assert first.log_output.toPlainText().splitlines() == [text for _, text in first.lines]
        restore()
        first._process_output("stdout", "restored")
        assert first.lines[-1] == ("normal", "restored")
    finally:
        restore()
        first.close()
        second.close()


@pytest.mark.parametrize("invalid", [None, [("INFO", 1)], "invalid", RuntimeError("broken parser")])
def test_process_output_hook_failure_falls_back_to_raw_output(api_host, invalid):
    def parse(*_):
        if isinstance(invalid, Exception):
            raise invalid
        return invalid

    restore = api_host.plugin_manager.override_api("launcher.process_log.output", parse)
    window = make_log_window(api_host, "raw stdout\n", "raw stderr\n")
    try:
        assert ("normal", "raw stdout") in window.lines
        assert ("error", "raw stderr") in window.lines
    finally:
        restore()
        window.close()


@pytest.mark.parametrize("fail_entry", [False, True])
def test_wheel_context_restores_launch_and_output_hooks_on_cleanup(api_host, fail_entry):
    plugin_dir = api_host.plugins_dir / "hooks"
    plugin_dir.mkdir(parents=True)
    (plugin_dir / "plugin.toml").write_text(
        'group = "net.test"\nid = "hooks"\nversion = "1.0.0"\n'
        'api_version = ">=0.0.1"\nentrypoint = "main.py:entry"\n', encoding="utf-8",
    )
    (plugin_dir / "main.py").write_text(
        'def entry(context):\n'
        '    context.override_api("launcher.game.launch.extra_arguments",\n'
        '        lambda profile, manifest: {"jvm": ["-Dplugin=true"], "game": []})\n'
        '    context.override_api("launcher.process_log.output",\n'
        '        lambda window, source, text: [] if text is None else [("INFO", text.upper())])\n'
        + ('    raise RuntimeError("entry failed")\n' if fail_entry else ''),
        encoding="utf-8",
    )
    manager = api_host.plugin_manager
    manager.load_plugins()
    plugin = manager.plugins[0]
    assert manager.enable_plugin(plugin) is not fail_entry
    window = make_log_window(api_host, "before\n")
    try:
        if not fail_entry:
            assert ("INFO", "BEFORE") in window.lines
            assert manager.get_api("launcher.game.launch.extra_arguments")(None, {})["jvm"] == ["-Dplugin=true"]
            assert manager.disable_plugin(plugin)
        assert manager.get_api("launcher.game.launch.extra_arguments")(None, {}) == {"jvm": [], "game": []}
        window._process_output("stdout", "after")
        assert window.lines[-1] == ("normal", "after")
    finally:
        window.close()


def test_builtin_log4j_plugin_loads_parses_and_flushes_on_disable(api_host):
    from pathlib import Path
    from resources.builtin_plugins.experimental_farm.log_widget import ColoredLogOutput

    api_host.internal_plugins_dir = Path(__file__).resolve().parents[1] / "resources" / "builtin_plugins"
    manager = api_host.plugin_manager
    manager.load_plugins()
    plugin = next(plugin for plugin in manager.plugins if plugin.id == "experimentalfarm")
    assert manager.enable_plugin(plugin)
    window = make_log_window(api_host,
        '<log4j:Event level="WARN" thread="main" logger="Game">\n'
        '<log4j:Message><![CDATA[hello]]></log4j:Message>\n'
        '</log4j:Event>\nplain mod text\n',
    )
    try:
        # Wheel loads the plugin under its own package name.
        assert type(window.log_output).__name__ == ColoredLogOutput.__name__
        assert ("WARN", "[main/WARN] [Game] hello") in window.lines
        assert ("normal", "plain mod text") in window.lines
        window._process_output("stdout", '<log4j:Event>')
        assert manager.disable_plugin(plugin)
        assert type(window.log_output).__name__ == "QPlainTextEdit"
        assert window.lines[-1] == ("normal", '<log4j:Event>')
        window._process_output("stdout", "restored")
        assert window.lines[-1] == ("normal", "restored")
    finally:
        window.close()


def test_colored_widget_preserves_text_colors_and_trimming(api_host):
    from resources.builtin_plugins.experimental_farm.log_widget import ColoredLogOutput

    window = make_log_window(api_host)
    widget = ColoredLogOutput(window)
    window.set_output_widget(widget)

    def color_at(text):
        cursor = widget.document().find(text)
        assert not cursor.isNull()
        return cursor.charFormat().foreground().color()

    try:
        window._append_output("INFO", "info message")
        window._append_output("WARN", "warning message")
        window._append_output("ERROR", "<b>literal</b>\nstack trace")
        info, warning, error = (color_at(text) for text in ("info message", "warning message", "stack trace"))
        assert len({info.name(), warning.name(), error.name()}) == 3
        assert "<b>literal</b>\nstack trace" in widget.toPlainText()
        assert color_at("<b>literal</b>") == error
        window._append_output("normal", "plain text")
        assert color_at("plain text") != error

        # Rebuild after trimming must retain severity formatting.
        window.MAX_LOG_LINES = len(window.lines)
        window.LOG_TRIM_LINES = 1
        window._append_output("FATAL", "fatal message")
        assert color_at("warning message") == warning
        assert color_at("stack trace") == error
        assert widget.toPlainText() == "\n".join(text for _, text in window.lines)
        window.MAX_LOG_LINES = 100_000
        replacement = window.log_output.__class__(window)
        window.set_output_widget(replacement)
        assert replacement.toPlainText() == "\n".join(text for _, text in window.lines)
    finally:
        window.close()


def test_widget_hook_failure_keeps_default_and_readonly(api_host):
    restore = api_host.plugin_manager.override_api("launcher.process_log.create_widget", lambda _: None)
    window = make_log_window(api_host, "still visible\n")
    try:
        assert type(window.log_output).__name__ == "QPlainTextEdit"
        assert window.log_output.isReadOnly()
        assert ("normal", "still visible") in window.lines
    finally:
        restore()
        window.close()


def test_enabling_log4j_upgrades_existing_window_and_cleanup_restores_it(api_host):
    from pathlib import Path

    window = make_log_window(api_host, "before plugin\n")
    api_host.internal_plugins_dir = Path(__file__).resolve().parents[1] / "resources" / "builtin_plugins"
    manager = api_host.plugin_manager
    manager.load_plugins()
    plugin = next(plugin for plugin in manager.plugins if plugin.id == "experimentalfarm")
    try:
        assert manager.enable_plugin(plugin)
        window._process_output("stdout", "new output")
        assert type(window.log_output).__name__ == "ColoredLogOutput"
        assert "before plugin" in window.log_output.toPlainText()
        assert manager.disable_plugin(plugin)
        assert type(window.log_output).__name__ == "QPlainTextEdit"
        assert "new output" in window.log_output.toPlainText()
    finally:
        window.close()
