from pathlib import Path
from unittest.mock import Mock

import pytest

from core_lib.common.exception import LoaderInstallError
from core_lib.game.mod import forge_like


@pytest.fixture
def plan(tmp_path):
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    return forge_like.LoaderInstallPlan(
        loader_name="forge", loader_version="1.7.10-10.13.0.1208",
        minecraft_version="1.7.10", version_manifest={"id": "test"},
        installer_path=tmp_path / "installer.jar", extracted_dir=extracted,
    )


def write(path, content=b"artifact"):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return path


def test_copies_both_trees_and_root_files(plan, tmp_path):
    write(plan.extracted_dir / "maven/example/lib/1/lib-1.jar")
    write(plan.extracted_dir / "libraries/example/data/1/data-1.zip", b"data")
    write(plan.extracted_dir / "maven/root.jar", b"root")
    write(plan.extracted_dir / "data/client.lzma", b"patch")
    write(plan.extracted_dir / "version.json", b"{}")
    output = tmp_path / "new/libraries"

    copied = forge_like.copy_embedded_artifacts(plan, output)

    assert set(copied) == {
        output / "example/lib/1/lib-1.jar", output / "example/data/1/data-1.zip",
        output / "root.jar",
    }
    assert (output / "root.jar").read_bytes() == b"root"
    assert not (output / "data").exists()
    assert not (output / "version.json").exists()


def test_no_embedded_artifacts_is_valid(plan, tmp_path):
    assert forge_like.copy_embedded_artifacts(plan, tmp_path / "libraries") == []


def test_legacy_artifact_uses_declared_coordinate(plan, tmp_path):
    write(plan.extracted_dir / "forge-universal.jar", b"legacy")
    plan.install_profile = {"install": {
        "filePath": "forge-universal.jar",
        "path": "net.minecraftforge:forge:1.7.10-test:universal",
    }}
    output = tmp_path / "libraries"
    copied = forge_like.copy_embedded_artifacts(plan, output)
    assert copied == [output / "net/minecraftforge/forge/1.7.10-test/forge-1.7.10-test-universal.jar"]
    assert copied[0].read_bytes() == b"legacy"


def test_identical_duplicates_and_repeated_copy_are_skipped(plan, tmp_path, monkeypatch):
    write(plan.extracted_dir / "maven/example/a.jar")
    write(plan.extracted_dir / "libraries/example/a.jar")
    output = tmp_path / "libraries"
    assert forge_like.copy_embedded_artifacts(plan, output) == [output / "example/a.jar"]
    copy = Mock()
    monkeypatch.setattr(forge_like.shutil, "copy2", copy)
    assert forge_like.copy_embedded_artifacts(plan, output) == []
    copy.assert_not_called()


def test_conflicting_sources_fail_before_any_copy(plan, tmp_path):
    write(plan.extracted_dir / "maven/a.jar", b"first")
    write(plan.extracted_dir / "maven/z.jar", b"one")
    write(plan.extracted_dir / "libraries/z.jar", b"two")
    output = tmp_path / "libraries"
    with pytest.raises(LoaderInstallError, match="Conflicting embedded artifacts"):
        forge_like.copy_embedded_artifacts(plan, output)
    assert not output.exists()


def test_existing_different_file_is_repaired(plan, tmp_path):
    write(plan.extracted_dir / "maven/a.jar", b"correct")
    output = tmp_path / "libraries"
    write(output / "a.jar", b"broken")
    assert forge_like.copy_embedded_artifacts(plan, output) == [output / "a.jar"]
    assert (output / "a.jar").read_bytes() == b"correct"
    assert list(output.iterdir()) == [output / "a.jar"]


def test_copy_failure_keeps_existing_file_and_removes_temporary(plan, tmp_path, monkeypatch):
    source = write(plan.extracted_dir / "maven/a.jar", b"new")
    output = tmp_path / "libraries"
    destination = write(output / "a.jar", b"old")
    failure = OSError("copy interrupted")

    def fail_copy(src, dest):
        Path(dest).write_bytes(b"partial")
        raise failure

    monkeypatch.setattr(forge_like.shutil, "copy2", fail_copy)
    with pytest.raises(LoaderInstallError, match="copy interrupted") as caught:
        forge_like.copy_embedded_artifacts(plan, output)
    assert caught.value.__cause__ is failure
    assert str(source) in str(caught.value)
    assert str(destination) in str(caught.value)
    assert destination.read_bytes() == b"old"
    assert list(output.iterdir()) == [destination]


@pytest.mark.parametrize("legacy,pattern", [
    ({"filePath": "missing.jar", "path": "example:lib:1"}, "missing"),
    ({"filePath": "../outside.jar", "path": "example:lib:1"}, "Invalid artifact path"),
    ({"filePath": "/outside.jar", "path": "example:lib:1"}, "Invalid artifact path"),
    ({"filePath": "legacy.jar", "path": "example:lib:../../escape"}, "Invalid legacy Maven"),
    ({"filePath": "legacy.jar"}, "requires filePath and path"),
    (None, "must be an object"),
])
def test_invalid_legacy_metadata(plan, tmp_path, legacy, pattern):
    write(plan.extracted_dir / "legacy.jar")
    plan.install_profile = {"install": legacy}
    with pytest.raises(LoaderInstallError, match=pattern):
        forge_like.copy_embedded_artifacts(plan, tmp_path / "libraries")


def test_overlapping_roots_are_rejected(plan):
    with pytest.raises(LoaderInstallError, match="must not overlap"):
        forge_like.copy_embedded_artifacts(plan, plan.extracted_dir / "output")


@pytest.mark.parametrize("location", ["source-root", "source-file", "destination-root", "destination-parent"])
def test_links_are_rejected(plan, tmp_path, location):
    outside = tmp_path / "outside"
    outside.mkdir()
    write(outside / "artifact.jar", b"outside")
    output = tmp_path / "libraries"
    write(plan.extracted_dir / "maven/example/artifact.jar")
    try:
        if location == "source-root":
            link = tmp_path / "extracted-link"
            link.symlink_to(plan.extracted_dir, target_is_directory=True)
            plan.extracted_dir = link
        elif location == "source-file":
            (plan.extracted_dir / "maven/link.jar").symlink_to(outside / "artifact.jar")
        elif location == "destination-root":
            output.symlink_to(outside, target_is_directory=True)
        else:
            output.mkdir()
            (output / "example").symlink_to(outside, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    with pytest.raises(LoaderInstallError, match="link"):
        forge_like.copy_embedded_artifacts(plan, output)
    assert (outside / "artifact.jar").read_bytes() == b"outside"
