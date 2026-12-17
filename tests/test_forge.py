import json

import pytest

from core_lib.game.mod.forge_like import (
    add_missing_url_flag_to_generated_after_install_libraries,
    get_installer_coordinate,
    get_installer_url,
    parse_installer_metadata,
)


def write_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


@pytest.fixture
def manifest():
    return {"id": "forge-test", "mainClass": "example.Main", "inheritsFrom": "1.20.1"}


def parse(directory, **kwargs):
    return parse_installer_metadata(
        directory, installer_path=directory / "installer.jar",
        loader_version="1.20.1-47.2.0", **kwargs,
    )


def test_installer_url():
    assert get_installer_coordinate(" 1.20.1-47.2.0 ") == (
        "net.minecraftforge:forge:1.20.1-47.2.0:installer"
    )
    expected = (
        "https://maven.minecraftforge.net/net/minecraftforge/forge/"
        "1.20.1-47.2.0/forge-1.20.1-47.2.0-installer.jar"
    )
    assert get_installer_url("1.20.1-47.2.0") == expected
    assert get_installer_url("1.20.1-47.2.0", "https://maven.minecraftforge.net") == expected


def test_profile_resource_path_and_display_name(tmp_path, manifest):
    write_json(tmp_path / "metadata/version.json", manifest)
    write_json(tmp_path / "install_profile.json", {
        "json": "/metadata/version.json", "profile": "Forge Display Name",
        "minecraft": "1.20.1", "processors": [],
    })
    plan = parse(tmp_path)
    assert plan.loader_name == "forge"
    assert plan.version_id == "forge-test"
    assert plan.install_profile["processors"] == []


def test_missing_install_profile(tmp_path, manifest):
    write_json(tmp_path / "version.json", manifest)
    plan = parse(tmp_path)
    assert plan.install_profile is None
    assert plan.minecraft_version == "1.20.1"


def test_legacy_version_info(tmp_path, manifest):
    manifest.pop("inheritsFrom")
    write_json(tmp_path / "install_profile.json", {
        "versionInfo": manifest, "minecraft": "1.20.1",
    })
    assert parse(tmp_path).version_manifest["inheritsFrom"] == "1.20.1"


def test_conflicting_minecraft_version(tmp_path, manifest):
    write_json(tmp_path / "version.json", manifest)
    write_json(tmp_path / "install_profile.json", {"minecraft": "1.21"})
    with pytest.raises(ValueError, match="different Minecraft versions"):
        parse(tmp_path)


@pytest.mark.parametrize("contents", ["{", "[]", "null"])
def test_invalid_profile_is_not_treated_as_missing(tmp_path, contents):
    (tmp_path / "install_profile.json").write_text(contents, encoding="utf-8")
    with pytest.raises(ValueError):
        parse(tmp_path)


def test_missing_launch_metadata(tmp_path):
    with pytest.raises(ValueError, match="Unsupported installer"):
        parse(tmp_path)


def test_resource_cannot_escape_extracted_directory(tmp_path):
    write_json(tmp_path / "install_profile.json", {"json": "../outside.json"})
    with pytest.raises(ValueError, match="escapes"):
        parse(tmp_path)


@pytest.mark.parametrize("with_profile", [False, True])
def test_mark_url_less_libraries_in_both_manifests(tmp_path, manifest, with_profile):
    from copy import deepcopy

    libraries = [
        {"name": "example:generated:1", "downloads": {"artifact": {"url": ""}}},
        {"name": "example:embedded:1", "downloads": None},
        {"name": "example:missing:1"},
        {"name": "example:null-artifact:1", "downloads": {"artifact": None}},
        {"name": "example:repo:1", "url": "https://example.com/maven/"},
        {"name": "example:remote:1", "downloads": {
            "artifact": {"url": "https://example.com/remote.jar"},
        }},
    ]
    manifest["libraries"] = libraries
    write_json(tmp_path / "version.json", manifest)
    if with_profile:
        write_json(tmp_path / "install_profile.json", {"libraries": libraries})
    plan = parse(tmp_path)
    original = deepcopy(plan.version_manifest["libraries"])

    add_missing_url_flag_to_generated_after_install_libraries(plan)
    add_missing_url_flag_to_generated_after_install_libraries(plan)

    for source in (plan.version_manifest, plan.install_profile):
        if source is None:
            continue
        for index, library in enumerate(source["libraries"]):
            expected = deepcopy(original[index])
            if index < 4:
                expected["ignoreMissingURL"] = True
            assert library == expected


def test_missing_library_flag_is_consumed_by_manifest_merge(tmp_path, manifest):
    from core_lib.game.mod.mod_core import merge_necessary_dependencies

    manifest["libraries"] = [{"name": "example:generated:1"}]
    write_json(tmp_path / "version.json", manifest)
    plan = parse(tmp_path)
    add_missing_url_flag_to_generated_after_install_libraries(plan)

    merged = merge_necessary_dependencies([], plan.version_manifest["libraries"])
    assert merged[0]["ignoreMissingURL"] is True
    assert merged[0]["downloads"]["artifact"]["path"] == (
        "example/generated/1/generated-1.jar"
    )
    assert not merged[0]["downloads"]["artifact"].get("url")


def test_missing_library_lists(tmp_path, manifest):
    write_json(tmp_path / "version.json", manifest)
    write_json(tmp_path / "install_profile.json", {"libraries": None})
    plan = parse(tmp_path)
    add_missing_url_flag_to_generated_after_install_libraries(plan)
    assert "libraries" not in plan.version_manifest
    assert plan.install_profile["libraries"] is None
