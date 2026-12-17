import hashlib
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from resources.builtin_plugins.experimental_farm import entry
from resources.builtin_plugins.experimental_farm import log4j
from resources.builtin_plugins.experimental_farm.log4j import Log4jPlugin, LogParser


@pytest.fixture
def plugin(tmp_path):
    return Log4jPlugin(SimpleNamespace(data_dir=tmp_path, logger=Mock()))


def config_manifest(data=b'<Configuration><Appenders /></Configuration>'):
    return {"logging": {"client": {
        "type": "log4j2-xml", "argument": "-Dlog4j.configurationFile=${path}",
        "file": {"url": "https://example.invalid/client.xml", "id": "../client.xml",
                 "size": len(data), "sha1": hashlib.sha1(data).hexdigest()},
    }}}


def mock_download(monkeypatch, data):
    response = Mock()
    response.__enter__ = Mock(return_value=response)
    response.__exit__ = Mock(return_value=False)
    response.iter_content.return_value = [data]
    request = Mock(return_value=response)
    monkeypatch.setattr(log4j.requests, "get", request)
    return request


def test_configuration_download_cache_and_corruption_repair(plugin, monkeypatch):
    data = b'<Configuration><Appenders /></Configuration>'
    manifest = config_manifest(data)
    request = mock_download(monkeypatch, data)
    extras = plugin.extra_arguments(None, manifest)
    path = plugin.context.data_dir / "log_configs" / hashlib.sha1(data).hexdigest() / "client.xml"
    assert path.read_bytes() == data
    assert extras == {"jvm": [f"-Dlog4j.configurationFile={path.as_uri()}"], "game": []}
    assert plugin.extra_arguments(None, manifest) == extras
    assert request.call_count == 1
    path.write_bytes(b"x" * len(data))
    plugin.extra_arguments(None, manifest)
    assert path.read_bytes() == data
    assert request.call_count == 2
    assert request.call_args.kwargs["timeout"] == (10, 30)


@pytest.mark.parametrize("location, expected", [
    ("C:/Users/player/client.xml", "file:///C:/Users/player/client.xml"),
    ("C:/Users/Test Player/中文/client.xml", "file:///C:/Users/Test%20Player/%E4%B8%AD%E6%96%87/client.xml"),
])
def test_log4j_argument_uses_file_uri_for_windows_paths(plugin, monkeypatch, location, expected):
    from pathlib import Path

    path = Path(location)
    if not path.is_absolute():
        pytest.skip("Windows drive path regression requires Windows")
    monkeypatch.setattr(plugin, "_prepare_config", lambda _: path)
    assert plugin.extra_arguments(None, config_manifest()) == {
        "jvm": ["-Dlog4j.configurationFile=" + expected], "game": [],
    }


@pytest.mark.parametrize("data", [b"short", b"x" * 100, b"x" * 45])
def test_configuration_rejects_bad_size_or_hash(plugin, monkeypatch, data):
    mock_download(monkeypatch, data)
    with pytest.raises(ValueError):
        plugin.extra_arguments(None, config_manifest())
    assert not list(plugin.context.data_dir.rglob("client.xml"))


def test_download_failure_is_not_cached(plugin, monkeypatch):
    request = mock_download(monkeypatch, b"")
    request.side_effect = log4j.requests.Timeout("timeout")
    with pytest.raises(log4j.requests.Timeout):
        plugin.extra_arguments(None, config_manifest())
    assert not list(plugin.context.data_dir.rglob("client.xml"))


def test_missing_or_unsupported_logging_does_not_add_arguments(plugin, monkeypatch):
    request = mock_download(monkeypatch, b"")
    assert plugin.extra_arguments(None, {}) == {"jvm": [], "game": []}
    assert plugin.extra_arguments(None, {"logging": {"client": {"type": "other"}}}) == {"jvm": [], "game": []}
    request.assert_not_called()


def event(message="hello", level="INFO"):
    return (f'<log4j:Event logger="Minecraft" timestamp="0" level="{level}" thread="Render thread">'
            f'<log4j:Message><![CDATA[{message}]]></log4j:Message></log4j:Event>')


def test_legacy_xml_multiline_cdata_throwable_and_raw_text():
    parser = LogParser("stdout")
    lines = [
        '<log4j:Event logger="Minecraft" timestamp="0" level="ERROR" thread="Render thread">',
        '<log4j:Message><![CDATA[first',
        'literal </log4j:Event> & <tag>]]></log4j:Message>',
        '<log4j:Throwable><![CDATA[java.lang.Exception: test\n at game.Main]]></log4j:Throwable>',
        '</log4j:Event>',
    ]
    for line in lines[:-1]:
        assert parser.feed(line) == []
    entries = parser.feed(lines[-1])
    assert len(entries) == 1
    level, message = entries[0]
    assert level == "ERROR"
    assert "[Render thread/ERROR] [Minecraft] first\nliteral </log4j:Event> & <tag>" in message
    assert "java.lang.Exception: test\n at game.Main" in message
    assert parser.feed("a plain mod message") == [("normal", "a plain mod message")]
    assert parser.feed(None) == []


def test_multiple_events_and_surrounding_plain_output():
    parser = LogParser("stdout")
    entries = parser.feed("prefix " + event("one") + event("two", "WARN") + "suffix")
    assert [level for level, _ in entries] == ["normal", "INFO", "WARN", "normal"]
    assert entries[0][1] == "prefix "
    assert entries[-1][1] == "suffix"


def test_modern_namespace_and_escaped_message():
    entries = LogParser("stdout").feed(
        '<Event xmlns="http://logging.apache.org/log4j/2.0/events" '
        'loggerName="Game" level="WARN" thread="main" timeMillis="bad">'
        '<Message>one &amp; two</Message></Event>',
    )
    assert entries == [("WARN", "[main/WARN] [Game] one & two")]


def test_invalid_and_incomplete_events_fall_back_to_raw():
    parser = LogParser("stderr")
    broken = '<log4j:Event level="ERROR"><bad></log4j:Event>'
    assert parser.feed(broken) == [("error", broken)]
    assert parser.feed('<log4j:Event level="ERROR">') == []
    assert parser.feed("unfinished") == []
    assert parser.feed(None) == [("error", '<log4j:Event level="ERROR">'), ("error", "unfinished")]
    assert parser.feed("after EOF") == [("error", "after EOF")]


def test_pending_buffer_is_bounded(monkeypatch):
    monkeypatch.setattr(log4j, "MAX_EVENT_CHARS", 32)
    parser = LogParser("stdout")
    raw = '<log4j:Event>' + 'x' * 40
    assert parser.feed(raw) == [("normal", raw)]
    assert parser.pending == ""
    assert parser.feed(event())[0][0] == "INFO"


def test_window_and_stream_state_are_isolated_and_cleanup_flushes(plugin):
    class Window:
        def __init__(self):
            self._append_output = Mock()

    first, second = Window(), Window()
    start = '<log4j:Event><log4j:Message>'
    assert plugin.output(first, "stdout", start) == []
    assert plugin.output(second, "stdout", event("second"))[0][0] == "INFO"
    assert plugin.output(first, "stderr", "diagnostic") == [("error", "diagnostic")]
    assert plugin.output(first, "stderr", None) == []
    plugin.cleanup()
    first._append_output.assert_called_once_with("normal", start)
    second._append_output.assert_not_called()
    assert not plugin.parsers


def test_entry_registers_hooks_with_cleanup():
    context = SimpleNamespace(on_cleanup=Mock(), override_api=Mock(), logger=Mock())
    entry(context)
    assert [call.args[0] for call in context.override_api.call_args_list] == [
        "launcher.game.launch.extra_arguments", "launcher.process_log.output", "launcher.process_log.create_widget",
    ]
    context.on_cleanup.assert_called_once()
