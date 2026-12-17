import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from manager.widgets import TranslationManager
from manager.game import ManifestManager, LaunchManager


@pytest.fixture
def manifests(tmp_path):
    translations = TranslationManager(Path(__file__).parents[1] / "resources/translations", "zh-TW")
    app = SimpleNamespace(work_dir=tmp_path, widget_manager=MagicMock(), logger=MagicMock(),
                          tr_text=translations.translate)
    return ManifestManager(app)


def write_manifest(manager, data):
    path = manager.get_specific_version_manifest_path(data["id"])
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2).encode("utf-8")
    path.write_bytes(payload)
    return path, payload


def answer(manager, accepted):
    def reply(request):
        request.result_queue.put(accepted)
        request.wait_event.set()
    manager.widget_mgr.signal.askyesno.emit.side_effect = reply


def test_missing_custom_manifest_restored_with_receipt_after_confirmation(manifests):
    parent = {"id": "26.3", "mainClass": "base.Main", "libraries": [{"name": "example:base:1"}]}
    child = {
        "id": "custom-loader", "inheritsFrom": "26.3", "mainClass": "loader.Main", "loader": "forge",
        "libraries": [{"name": "example:loader:1", "url": "https://example.com/"}],
        "forgeInstall": {"schema": 1, "loader": "forge", "outputs": [{"path": "generated.jar"}]},
    }
    write_manifest(manifests, parent)
    path, payload = write_manifest(manifests, child)
    assert manifests.resolve_manifest("custom-loader") is not None
    path.unlink()
    answer(manifests, True)

    resolved = manifests.resolve_manifest("custom-loader", allow_rebuild=True)

    assert resolved.version_id == "custom-loader"
    assert resolved.client_version_id == "26.3"
    assert resolved.manifest["forgeInstall"] == child["forgeInstall"]
    assert path.read_bytes() == payload
    manifests.widget_mgr.signal.askyesno.emit.assert_called_once()
    request = manifests.widget_mgr.signal.askyesno.emit.call_args.args[0]
    assert "重新建立" in request.message
    assert "custom-loader" in request.message
    assert request.details == str(path)


def test_missing_vanilla_download_starts_only_after_consent(manifests):
    data = {"id": "26.3", "mainClass": "base.Main"}
    events = []
    def reply(request):
        assert events == []
        events.append("approved")
        request.result_queue.put(True)
        request.wait_event.set()
    def fetch(version=None):
        assert events[0] == "approved"
        events.append(version)
        if version is None:
            return {"versions": [{"id": "26.3", "url": "https://example.com/version.json"}]}
        write_manifest(manifests, data)
        return data
    manifests.widget_mgr.signal.askyesno.emit.side_effect = reply
    manifests.get_cached_version_manifest = Mock(side_effect=fetch)
    result = manifests.resolve_manifest("26.3", allow_rebuild=True)
    assert result.manifest == data
    assert events == ["approved", None, "26.3"]


@pytest.mark.parametrize("response", [False, None])
def test_declining_rebuild_does_not_fetch_or_restore(manifests, response):
    path, _ = write_manifest(manifests, {"id": "test", "mainClass": "Main"})
    manifests.backup_version_manifest("test")
    path.unlink()
    answer(manifests, response)
    manifests.get_cached_version_manifest = Mock()
    assert manifests.resolve_manifest("test", allow_rebuild=True) is None
    assert not path.exists()
    manifests.get_cached_version_manifest.assert_not_called()


def test_confirmation_timeout_does_not_write(manifests, monkeypatch):
    monkeypatch.setattr("manager.game.AskForRequest.wait", lambda *args: False)
    assert manifests.resolve_manifest("test", allow_rebuild=True) is None
    assert not manifests.get_specific_version_manifest_path("test").exists()
    assert "逾時" in manifests.widget_mgr.signal.show_error_message.emit.call_args.args[0]


def test_existing_manifest_does_not_prompt(manifests):
    data = {"id": "test", "mainClass": "Main"}
    write_manifest(manifests, data)
    assert manifests.resolve_manifest("test", allow_rebuild=True).manifest == data
    manifests.widget_mgr.signal.askyesno.emit.assert_not_called()


def test_missing_inherited_parent_can_be_rebuilt(manifests):
    parent = {"id": "base", "mainClass": "base.Main", "libraries": [{"name": "example:base:1"}]}
    path, _ = write_manifest(manifests, parent)
    manifests.backup_version_manifest("base")
    path.unlink()
    write_manifest(manifests, {
        "id": "child", "inheritsFrom": "base", "mainClass": "child.Main",
        "libraries": [{"name": "example:child:1", "url": "https://example.com/"}],
    })
    answer(manifests, True)
    assert manifests.resolve_manifest("child", allow_rebuild=True).client_version_id == "base"
    manifests.widget_mgr.signal.askyesno.emit.assert_called_once()


def test_unidentifiable_custom_manifest_does_not_fetch_as_vanilla(manifests):
    answer(manifests, True)
    manifests.get_cached_version_manifest = Mock(return_value={"versions": []})
    assert manifests.resolve_manifest("my-custom-version", allow_rebuild=True) is None
    manifests.get_cached_version_manifest.assert_called_once_with()
    assert "重新安裝" in manifests.widget_mgr.signal.show_error_message.emit.call_args.args[0]


def test_invalid_backup_falls_back_to_known_vanilla(manifests):
    backup = manifests._get_manifest_backup_path("26.3")
    backup.parent.mkdir(parents=True)
    backup.write_text('{"id":"wrong-version"}', encoding="utf-8")
    answer(manifests, True)
    data = {"id": "26.3", "mainClass": "Main"}
    manifests.get_cached_version_manifest = Mock(side_effect=[
        {"versions": [{"id": "26.3", "url": "https://example.com"}]}, data,
    ])
    assert manifests.resolve_manifest("26.3", allow_rebuild=True).manifest == data


def test_preserves_official_manifest_bytes_and_sha1(manifests):
    data = {"id": "test", "mainClass": "Main"}
    path, payload = write_manifest(manifests, data)
    expected = hashlib.sha1(payload).hexdigest()
    assert manifests._read_cached_version_manifest("test", sha1=expected) == data
    path.unlink()
    answer(manifests, True)
    assert manifests.rebuild_missing_version_manifest("test") == data
    assert path.read_bytes() == payload
    assert hashlib.sha1(path.read_bytes()).hexdigest() == expected


def test_file_created_while_prompt_is_open_is_preserved(manifests):
    old = {"id": "test", "mainClass": "Old"}
    path, _ = write_manifest(manifests, old)
    manifests.backup_version_manifest("test")
    path.unlink()
    updated = {"id": "test", "mainClass": "Updated"}
    def reply(request):
        write_manifest(manifests, updated)
        request.result_queue.put(True)
        request.wait_event.set()
    manifests.widget_mgr.signal.askyesno.emit.side_effect = reply
    assert manifests.rebuild_missing_version_manifest("test") == updated
    assert json.loads(path.read_text(encoding="utf-8")) == updated


def test_existing_invalid_file_is_not_silently_replaced(manifests):
    path, _ = write_manifest(manifests, {"id": "test", "mainClass": "Main"})
    manifests.backup_version_manifest("test")
    path.write_bytes(b"broken")
    assert manifests.resolve_manifest("test", allow_rebuild=True) is None
    assert path.read_bytes() == b"broken"
    manifests.widget_mgr.signal.askyesno.emit.assert_not_called()


def test_launch_enables_manifest_rebuild_prompt():
    manifest_manager = SimpleNamespace(resolve_version_alias=Mock(return_value="test"), resolve_manifest=Mock(return_value=None))
    launcher = SimpleNamespace(manifest_mgr=manifest_manager, profile_mgr=Mock(), profile_failed=Mock())
    profile = SimpleNamespace(version_id="test", profile_id="profile-1")
    result = LaunchManager.launch(launcher, profile)
    assert not result.success
    manifest_manager.resolve_manifest.assert_called_once_with("test", allow_rebuild=True)
