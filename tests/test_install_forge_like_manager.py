import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from core_lib.common.common import FileObject
from core_lib.common.exception import LoaderInstallError, VersionManifestSaveException
from core_lib.game.mod.forge_like import LoaderInstallPlan
from manager import game


@pytest.fixture
def installation(tmp_path, monkeypatch):
    app = SimpleNamespace(work_dir=tmp_path, widget_manager=MagicMock(), logger=MagicMock())
    manifests = game.ManifestManager(app)
    vanilla = {
        "id": "26.3", "mainClass": "vanilla.Main", "javaVersion": {"majorVersion": 25},
        "libraries": [{"name": "example:vanilla:1"}],
        "arguments": {"game": ["--version", "${version_name}"], "jvm": []},
    }
    manifests.get_cached_version_manifest = Mock(return_value=vanilla)
    java = SimpleNamespace(ensure_runtime=Mock(return_value=SimpleNamespace(executable=tmp_path / "java.exe")))
    manager = game.GameFileManager(app, manifests, java)
    manager.download_client = Mock(return_value=True)
    manager.redownload_files = Mock(return_value=(True, []))
    contexts = []

    def prepare(loader, version, temporary, **kwargs):
        assert temporary.is_dir()
        plan = LoaderInstallPlan(
            loader_name=loader, loader_version=version, minecraft_version="26.3",
            version_manifest={
                "id": f"{loader}-test", "inheritsFrom": "26.3", "mainClass": "loader.Main",
                "libraries": [{"name": "example:loader:1", "url": "https://example.com/"}],
                "arguments": {"game": [], "jvm": []},
            }, installer_path=temporary / "installer.jar", extracted_dir=temporary / "extracted",
        )
        contexts.append(plan)
        return plan

    def run(plan, *args, **kwargs):
        assert plan.installer_path.parent.is_dir()
        plan.version_manifest["forgeInstall"] = {
            "schema": 1, "versionId": plan.version_id, "outputs": [],
        }

    monkeypatch.setattr(game.forge_like, "prepare_installer", Mock(side_effect=prepare))
    monkeypatch.setattr(game.forge_like, "copy_embedded_artifacts", Mock())
    monkeypatch.setattr(game.forge_like, "collect_install_dependencies", Mock(return_value=[]))
    monkeypatch.setattr(game.forge_like, "run_processors", Mock(side_effect=run))
    monkeypatch.setattr(game.forge_like, "check_forge_dependencies", Mock(return_value=True))
    monkeypatch.setattr(game, "check_core_file_exists_and_verify", Mock(return_value=True))
    monkeypatch.setattr(game, "download_core_file", Mock())
    monkeypatch.setattr(game, "download_multiple_files", Mock(return_value=([], [])))
    return SimpleNamespace(app=app, manifests=manifests, manager=manager, java=java,
                           vanilla=vanilla, contexts=contexts, root=tmp_path)


def install(state, loader="forge", **kwargs):
    vanilla, manifest = state.manager.install_forge_like_version(loader, "26.3", "26.3-66.1.0", **kwargs)
    assert (vanilla is None) == (manifest is None)
    return manifest


@pytest.mark.parametrize("loader", ["forge", "neoforge"])
def test_success_saves_and_returns_raw_loader_manifest(installation, loader):
    result = install(installation, loader)
    path = installation.manifests.get_specific_version_manifest_path(f"{loader}-test")
    assert json.loads(path.read_text(encoding="utf-8")) == result
    assert result["loader"] == loader
    assert result["forgeInstall"]["versionId"] == f"{loader}-test"
    assert [lib["name"] for lib in result["libraries"]] == ["example:loader:1"]
    assert "javaVersion" not in result  # Save the child, not the merged manifest.
    assert installation.java.ensure_runtime.call_args.args[0]["javaVersion"] == {"majorVersion": 25}
    assert not installation.contexts[0].installer_path.parent.exists()
    installation.app.widget_manager.download_signal.finished.emit.assert_called_once()
    installation.app.widget_manager.download_signal.failed.emit.assert_not_called()
    installation.app.widget_manager.signal.show_error_message.emit.assert_not_called()


def test_external_progress_callback_is_forwarded(installation):
    callback = Mock()
    assert install(installation, progress_callback=callback) is not None
    assert game.forge_like.prepare_installer.call_args.kwargs["progress_callback"] is callback
    assert game.forge_like.run_processors.call_args.kwargs["progress_callback"] is callback
    installation.app.widget_manager.download_signal.started.emit.assert_not_called()


@pytest.mark.parametrize("stage", ["prepare", "runtime", "copy", "collect", "download", "processors", "verify", "save"])
def test_stage_errors_are_reported_and_preserve_previous_manifest(installation, monkeypatch, stage):
    path = installation.manifests.get_specific_version_manifest_path("forge-test")
    path.parent.mkdir(parents=True)
    old = b'{"id":"previous-manifest"}'
    path.write_bytes(old)
    failure = LoaderInstallError("test failure")
    targets = {
        "prepare": game.forge_like.prepare_installer,
        "runtime": installation.java.ensure_runtime,
        "copy": game.forge_like.copy_embedded_artifacts,
        "collect": game.forge_like.collect_install_dependencies,
        "download": game.download_multiple_files,
        "processors": game.forge_like.run_processors,
    }
    if stage in targets:
        targets[stage].side_effect = failure
    elif stage == "verify":
        game.forge_like.check_forge_dependencies.return_value = False
    else:
        monkeypatch.setattr(game, "save_version_manifest", Mock(side_effect=VersionManifestSaveException("test save failure")))
    assert install(installation) is None
    assert path.read_bytes() == old
    installation.app.logger.exception.assert_called_once()
    installation.app.widget_manager.signal.show_error_message.emit.assert_called_once()
    installation.app.widget_manager.download_signal.failed.emit.assert_called_once()
    installation.app.widget_manager.download_signal.finished.emit.assert_not_called()
    if installation.contexts:
        assert not installation.contexts[0].installer_path.parent.exists()


def test_missing_vanilla_returns_none(installation):
    installation.manifests.get_cached_version_manifest.return_value = None
    assert install(installation) is None
    game.forge_like.prepare_installer.assert_not_called()


def test_client_download_failure_does_not_save(installation):
    game.check_core_file_exists_and_verify.return_value = False
    game.download_core_file.side_effect = LoaderInstallError("Client download failed")
    assert install(installation) is None
    assert game.download_core_file.call_args.args == (
        installation.vanilla, installation.root / "versions/26.3/26.3.jar",
    )
    assert game.download_core_file.call_args.kwargs["raise_for_null_hash"] is True
    game.forge_like.run_processors.assert_not_called()
    assert not installation.manifests.get_specific_version_manifest_path("forge-test").exists()


@pytest.mark.parametrize("retry_succeeds", [False, True])
def test_dependency_retries_control_publication(installation, retry_succeeds):
    failed = FileObject(installation.root / "libraries/a.jar", url="https://example.com/a.jar")
    game.download_multiple_files.return_value = ([failed], [])
    installation.manager.redownload_files.return_value = (
        retry_succeeds, [] if retry_succeeds else [failed],
    )
    result = install(installation)
    assert (result is not None) == retry_succeeds
    installation.manager.redownload_files.assert_called_once_with([failed])
    assert installation.manifests.get_specific_version_manifest_path("forge-test").exists() == retry_succeeds


@pytest.mark.parametrize("destination", [None, "../outside.json"])
def test_invalid_save_destination_is_reported(installation, destination):
    installation.manifests.get_specific_version_manifest_path = Mock(return_value=destination)
    assert install(installation) is None
    assert "saving the loader manifest" in installation.app.widget_manager.signal.show_error_message.emit.call_args.args[0]


def test_invalid_loader_id_cannot_escape_versions_directory(installation):
    original = game.forge_like.prepare_installer.side_effect
    def prepare(*args, **kwargs):
        plan = original(*args, **kwargs)
        plan.version_manifest["id"] = "../outside"
        return plan
    game.forge_like.prepare_installer.side_effect = prepare
    assert install(installation) is None
    game.forge_like.run_processors.assert_not_called()
    assert "Invalid loader version ID" in installation.app.widget_manager.signal.show_error_message.emit.call_args.args[0]


def test_custom_status_and_error_callbacks(installation):
    status = Mock()
    failed = Mock()
    progress = Mock()
    game.forge_like.run_processors.side_effect = LoaderInstallError("Detailed processor failure")
    assert install(installation, progress_callback=progress, status_callback=status, error_callback=failed) is None
    assert status.call_args.args == ("running installer processors",)
    stage, details = failed.call_args.args
    assert stage == "running installer processors"
    assert "Traceback" in details
    assert "Detailed processor failure" in details
    installation.app.widget_manager.signal.show_error_message.emit.assert_not_called()
    installation.app.widget_manager.download_signal.started.emit.assert_not_called()


def test_custom_client_progress_stays_in_installation_task(installation):
    game.check_core_file_exists_and_verify.return_value = False
    progress = Mock()
    status = Mock()
    assert install(installation, progress_callback=progress, status_callback=status) is not None
    assert game.download_core_file.call_args.kwargs["progress_callback"] is progress
    assert status.call_args.args == ("saving the loader manifest",)
    installation.manager.download_client.assert_not_called()
