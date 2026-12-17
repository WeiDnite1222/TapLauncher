from copy import deepcopy

import pytest

from core_lib.common.exception import LoaderInstallError
from core_lib.game.mod.forge_like import LoaderInstallPlan, collect_install_dependencies


@pytest.fixture
def plan(tmp_path):
    return LoaderInstallPlan(
        loader_name="forge", loader_version="1.20.1-47.2.0", minecraft_version="1.20.1",
        version_manifest={"libraries": []}, installer_path=tmp_path / "installer.jar",
        extracted_dir=tmp_path / "extracted",
    )


def library(**overrides):
    artifact = {
        "url": "https://example.com/lib.jar", "path": "example/lib/1/lib-1.jar", "sha1": "A" * 40,
    }
    artifact.update(overrides)
    return {"name": "example:lib:1", "downloads": {"artifact": artifact}}


def test_valid_dependencies_from_both_manifests(plan, tmp_path):
    plan.version_manifest["libraries"] = [library()]
    plan.install_profile = {"libraries": [library(
        path="other/lib.jar", url="http://example.com:8080/lib.jar?signature=abc", sha1=None,
    )]}
    original = deepcopy(plan)
    root = tmp_path / "libraries"
    files = collect_install_dependencies(plan, root)
    assert len(files) == 2
    assert files[0].path == root / "example/lib/1/lib-1.jar"
    assert files[0].expected_sha1 == "a" * 40
    assert files[1].expected_sha1 is None
    assert files[1].url.endswith("?signature=abc")
    assert plan == original
    assert not root.exists()


@pytest.mark.parametrize("repository,expected_url", [
    (None, "https://libraries.minecraft.net/example/lib/1/lib-1.jar"),
    ("https://maven.minecraftforge.net/", "https://maven.minecraftforge.net/example/lib/1/lib-1.jar"),
])
def test_legacy_maven_dependencies_are_normalized(plan, tmp_path, repository, expected_url):
    entry = {"name": "example:lib:1"}
    if repository is not None:
        entry["url"] = repository
    plan.version_manifest["libraries"] = [entry]
    original = deepcopy(plan)
    files = collect_install_dependencies(plan, tmp_path / "libraries")
    assert len(files) == 1
    assert files[0].url == expected_url
    assert files[0].path == tmp_path / "libraries/example/lib/1/lib-1.jar"
    assert plan == original


@pytest.mark.parametrize("url", [
    None, "", 123, "file:///tmp/lib.jar", "ftp://example.com/lib.jar", "https:///lib.jar",
    "https://user:password@example.com/lib.jar", "https://example.com/lib.jar#fragment",
    " https://example.com/lib.jar", "https://example.com/a\nb.jar",
    "https://example.com\\lib.jar", "https://example.com:bad/lib.jar",
    "https://example.com:65536/lib.jar", "https://example.com:0/lib.jar",
])
def test_invalid_url_rejected(plan, tmp_path, url):
    plan.version_manifest["libraries"] = [library(url=url)]
    with pytest.raises(LoaderInstallError) as caught:
        collect_install_dependencies(plan, tmp_path / "libraries")
    assert caught.value.__cause__ is not None
    assert "example:lib:1" in str(caught.value)


@pytest.mark.parametrize("sha1", ["", "a" * 39, "a" * 41, "g" * 40, " " + "a" * 40, 123, False])
def test_invalid_sha1_rejected(plan, tmp_path, sha1):
    plan.version_manifest["libraries"] = [library(sha1=sha1)]
    with pytest.raises(LoaderInstallError, match="SHA-1"):
        collect_install_dependencies(plan, tmp_path / "libraries")


@pytest.mark.parametrize("path", [
    None, "", 123, "/outside.jar", "../outside.jar", "a/../../outside.jar",
    "C:/outside.jar", "C:outside.jar", "\\\\server\\share\\outside.jar",
    "..\\outside.jar", "a.jar:stream", "a//b.jar", "a/./b.jar", "a./b.jar",
    "a\nb.jar", "NUL.jar", "a/COM1.jar",
])
def test_invalid_path_rejected(plan, tmp_path, path):
    plan.version_manifest["libraries"] = [library(path=path)]
    root = tmp_path / "libraries"
    with pytest.raises(LoaderInstallError):
        collect_install_dependencies(plan, root)
    assert not root.exists()


@pytest.mark.parametrize("libraries", [None, []])
def test_missing_profile_and_empty_libraries(plan, tmp_path, libraries):
    plan.version_manifest["libraries"] = libraries
    assert collect_install_dependencies(plan, tmp_path / "libraries") == []


@pytest.mark.parametrize("field", ["ignoreMissingUrl", "ignoreMissingURL"])
def test_generated_artifacts_are_skipped(plan, tmp_path, field):
    plan.version_manifest["libraries"] = [{"name": "example:generated:1", field: True}]
    assert collect_install_dependencies(plan, tmp_path / "libraries") == []


@pytest.mark.parametrize("value", [None, "false", 1])
def test_invalid_ignore_flag_rejected(plan, tmp_path, value):
    entry = library()
    entry["ignoreMissingUrl"] = value
    plan.version_manifest["libraries"] = [entry]
    with pytest.raises(LoaderInstallError, match="boolean"):
        collect_install_dependencies(plan, tmp_path / "libraries")


@pytest.mark.parametrize("entry", [None, {}, {"downloads": None}, {"downloads": {"artifact": None}}])
def test_malformed_library_rejected(plan, tmp_path, entry):
    plan.version_manifest["libraries"] = [entry]
    with pytest.raises(LoaderInstallError):
        collect_install_dependencies(plan, tmp_path / "libraries")


def test_deduplicates_path_and_keeps_available_sha1(plan, tmp_path):
    plan.version_manifest["libraries"] = [library(sha1=None)]
    plan.install_profile = {"libraries": [library()]}
    files = collect_install_dependencies(plan, tmp_path / "libraries")
    assert len(files) == 1
    assert files[0].expected_sha1 == "a" * 40


@pytest.mark.parametrize("overrides", [{"sha1": "b" * 40}, {"url": "https://other.example/lib.jar"}])
def test_conflicting_destinations_rejected(plan, tmp_path, overrides):
    plan.version_manifest["libraries"] = [library(), library(**overrides)]
    with pytest.raises(LoaderInstallError, match="Conflicting"):
        collect_install_dependencies(plan, tmp_path / "libraries")


def test_existing_directory_is_not_a_download_file(plan, tmp_path):
    root = tmp_path / "libraries"
    (root / "existing.jar").mkdir(parents=True)
    plan.version_manifest["libraries"] = [library(path="existing.jar")]
    with pytest.raises(LoaderInstallError, match="not a file"):
        collect_install_dependencies(plan, root)


def test_symlink_parent_cannot_redirect_download(plan, tmp_path):
    root = tmp_path / "libraries"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    try:
        (root / "linked").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    plan.version_manifest["libraries"] = [library(path="linked/lib.jar")]
    with pytest.raises(LoaderInstallError, match="link"):
        collect_install_dependencies(plan, root)
    assert not list(outside.iterdir())
