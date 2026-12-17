import json
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock

import pytest

from core_lib.game.mod.mod_core import detect_loader_name
from manager.game import ManifestManager
from pages.create_profile import CreateProfilePage


@pytest.mark.parametrize("metadata,expected", [
    ({"loader": "fabric"}, "fabric"),
    ({"loader": "neoforge", "forgeInstall": {"loader": "forge"}}, "neoforge"),
    ({"forgeInstall": {"loader": "forge"}}, "forge"),
    ({}, None),
    ({"loader": {}, "forgeInstall": []}, None),
])
def test_loader_identity_comes_only_from_metadata(metadata, expected):
    manifest = {
        "id": "forge-fabric-neoforge",
        "libraries": [{"name": "net.minecraftforge:forge:1.0"}],
        **metadata,
    }
    assert detect_loader_name(manifest) == expected


@pytest.mark.parametrize("metadata,expected", [
    ({"loader": "fabric"}, "fabric"),
    ({"loader": "neoforge"}, "neoforge"),
    ({"forgeInstall": {"loader": "forge"}}, "forge"),
    ({"loader": "custom-plugin"}, "custom-plugin"),
    ({}, None),
])
@pytest.mark.parametrize("with_markers", [True, False])
def test_resolve_inheritance_without_guessing_loader(tmp_path, metadata, expected, with_markers):
    app = SimpleNamespace(work_dir=tmp_path, widget_manager=MagicMock(), logger=MagicMock())
    manager = ManifestManager(app)
    parent = {
        "id": "vanilla", "mainClass": "vanilla.Main",
        "libraries": [{"name": "example:base:1"}],
        "arguments": {"game": ["--parent"], "jvm": []},
    }
    child = {
        "id": "custom-version", "inheritsFrom": "vanilla", "mainClass": "child.Main",
        # Multiple loader markers must not override explicit identity or block resolution.
        "libraries": [
            {"name": "net.minecraftforge:forge:1"},
            {"name": "net.fabricmc:fabric-loader:1"},
        ],
        "arguments": {"game": ["--child"], "jvm": []},
        **metadata,
    }
    if not with_markers:
        child["libraries"] = [{"name": "example:custom:1"}]
    for library in parent["libraries"] + child["libraries"]:
        library["url"] = "https://example.invalid/maven/"
    for manifest in (parent, child):
        path = manager.get_specific_version_manifest_path(manifest["id"])
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(manifest), encoding="utf-8")

    result = manager.resolve_manifest("custom-version")

    assert result is not None, app.widget_manager.signal.show_error_message.emit.call_args_list
    assert result.client_version_id == "vanilla"
    assert result.manifest["mainClass"] == "child.Main"
    assert result.manifest["arguments"]["game"] == ["--parent", "--child"]
    assert result.manifest.get("loader") == expected
    assert len(result.manifest["libraries"]) == (3 if with_markers else 2)
    app.widget_manager.signal.show_error_message.emit.assert_not_called()


def test_create_fabric_profile_records_identity_before_caching(monkeypatch):
    manifest = {"id": "fabric-test", "inheritsFrom": "vanilla", "type": "release"}
    monkeypatch.setattr("pages.create_profile.fabric.get_full_version_string", Mock(return_value="fabric-test"))
    monkeypatch.setattr("pages.create_profile.fabric.get_loader_manifest_from_loader_data",
                        Mock(return_value=manifest))
    monkeypatch.setattr("pages.create_profile.find_useful_part_in_mod_version_manifest", lambda data: data)

    def cache(version_id, fetch_manifest_handler):
        data, sha1 = fetch_manifest_handler(version_id)
        assert data["loader"] == "fabric"
        assert sha1 is None
        return data

    page = SimpleNamespace(app=MagicMock(), widget_mgr=MagicMock(), manifest_mgr=MagicMock())
    page.manifest_mgr.get_cached_custom_version_manifest.side_effect = cache
    CreateProfilePage.handle_fabric_profile_create(page, "Test", "vanilla", "1.0")
    page.app.profile_manager.create_profile.assert_called_once()
