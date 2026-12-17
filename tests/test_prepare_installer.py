import io
import hashlib
import json
import stat
import zipfile
from unittest.mock import MagicMock, Mock

import pytest

from core_lib.common.exception import LoaderInstallError
from core_lib.game.mod import forge_like


def installer_bytes(minecraft="1.20.1", extra_entries=(), with_profile=True):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as archive:
        if not any(name == "version.json" for name, _ in extra_entries):
            archive.writestr("version.json", json.dumps({
                "id": "loader-test", "mainClass": "example.Main", "inheritsFrom": minecraft,
                "libraries": [{"name": "example:generated:1"}],
            }))
        if with_profile:
            archive.writestr("install_profile.json", json.dumps({"minecraft": minecraft}))
        for name, content in extra_entries:
            archive.writestr(name, content)
    return output.getvalue()


def fake_download(monkeypatch, payload):
    def download(file, **kwargs):
        file.path.write_bytes(payload)
        if kwargs.get("progress_callback"):
            kwargs["progress_callback"](file.name, 100.0)
        return file

    mock = Mock(side_effect=download)
    monkeypatch.setattr(forge_like, "download_file", mock)
    return mock


@pytest.mark.parametrize("loader,version,minecraft,repository,group,artifact", [
    ("forge", "1.20.1-47.2.0", "1.20.1", forge_like.FORGE_MAVEN_URL,
     "net/minecraftforge", "forge"),
    ("neoforge", "26.1.0.5-beta", "26.1", forge_like.NEOFORGE_MAVEN_URL + "releases/",
     "net/neoforged", "neoforge"),
    ("neoforge", "1.20.1-47.1.99", "1.20.1", forge_like.NEOFORGE_MAVEN_URL + "releases/",
     "net/neoforged", "forge"),
    ("neoforge", "0.25w14craftmine.3-beta", "25w14craftmine",
     forge_like.NEOFORGE_MAVEN_URL + "releases/", "net/neoforged", "neoforge"),
])
def test_prepare_uses_loader_repository_and_preserves_files(
    monkeypatch, tmp_path, loader, version, minecraft, repository, group, artifact,
):
    download = fake_download(monkeypatch, installer_bytes(minecraft))
    callback = Mock()
    plan = forge_like.prepare_installer(
        loader, version, tmp_path / "work", minecraft_version=minecraft,
        progress_callback=callback, expected_sha1="expected-hash",
    )
    file = download.call_args.args[0]
    assert file.url == f"{repository}{group}/{artifact}/{version}/{artifact}-{version}-installer.jar"
    assert file.expected_sha1 == "expected-hash"
    callback.assert_called_once_with("installer.jar", 100.0)
    assert plan.loader_version == version
    assert plan.minecraft_version == minecraft
    assert plan.installer_path.is_file()
    assert (plan.extracted_dir / "version.json").is_file()
    assert plan.version_manifest["libraries"][0]["ignoreMissingURL"] is True


def test_repeated_preparations_are_isolated(monkeypatch, tmp_path):
    fake_download(monkeypatch, installer_bytes(with_profile=False))
    first = forge_like.prepare_installer("forge", "1.20.1-47.2.0", tmp_path, minecraft_version="1.20.1")
    (first.extracted_dir / "stale.txt").write_text("keep", encoding="utf-8")
    second = forge_like.prepare_installer("forge", "1.20.1-47.2.0", tmp_path, minecraft_version="1.20.1")
    assert first.installer_path != second.installer_path
    assert first.installer_path.is_file()
    assert not (second.extracted_dir / "stale.txt").exists()
    assert second.install_profile is None


def test_repository_override(monkeypatch, tmp_path):
    download = fake_download(monkeypatch, installer_bytes("26.1"))
    forge_like.prepare_installer(
        "neoforge", "26.1.0.5-beta", tmp_path, minecraft_version="26.1",
        maven_url="https://mirror.example/releases/",
    )
    assert download.call_args.args[0].url.startswith("https://mirror.example/releases/net/neoforged/neoforge/")


@pytest.mark.parametrize("payload,expected", [
    (b"not a ZIP", "extract installer"),
    (installer_bytes().replace(b"example.Main", b"example.Fail", 1), "Bad CRC"),
    (installer_bytes("1.21"), "Expected Minecraft version"),
    (installer_bytes(extra_entries=[("version.json", "[]")]), "must contain an object"),
])
def test_failed_preparation_cleans_only_its_workspace(monkeypatch, tmp_path, payload, expected):
    fake_download(monkeypatch, payload)
    sentinel = tmp_path / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")
    with pytest.raises(LoaderInstallError, match=expected) as caught:
        forge_like.prepare_installer("forge", "1.20.1-47.2.0", tmp_path, minecraft_version="1.20.1")
    assert caught.value.__cause__ is not None
    assert list(tmp_path.iterdir()) == [sentinel]


@pytest.mark.parametrize("entry", ["../escape.txt", "/absolute.txt", "C:/escape.txt", "..\\escape.txt"])
def test_rejects_unsafe_zip_paths(monkeypatch, tmp_path, entry):
    fake_download(monkeypatch, installer_bytes(extra_entries=[(entry, "unsafe")]))
    with pytest.raises(LoaderInstallError, match="Unsafe installer archive entry"):
        forge_like.prepare_installer("forge", "1.20.1-47.2.0", tmp_path, minecraft_version="1.20.1")
    assert not list(tmp_path.iterdir())


def test_rejects_zip_symlinks(monkeypatch, tmp_path):
    link = zipfile.ZipInfo("link")
    link.create_system = 3
    link.external_attr = (stat.S_IFLNK | 0o777) << 16
    fake_download(monkeypatch, installer_bytes(extra_entries=[(link, "../outside")]))
    with pytest.raises(LoaderInstallError, match="Unsafe installer archive entry"):
        forge_like.prepare_installer("forge", "1.20.1-47.2.0", tmp_path, minecraft_version="1.20.1")


def test_download_failure_preserves_cause(monkeypatch, tmp_path):
    failure = OSError("connection failed")
    monkeypatch.setattr(forge_like, "download_file", Mock(side_effect=failure))
    with pytest.raises(LoaderInstallError, match="download installer") as caught:
        forge_like.prepare_installer("forge", "1.20.1-47.2.0", tmp_path, minecraft_version="1.20.1")
    assert caught.value.__cause__ is failure
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("loader,version", [("fabric", "1"), ("forge", "../escape"), ("forge", "")])
def test_invalid_input_fails_before_download(monkeypatch, tmp_path, loader, version):
    download = fake_download(monkeypatch, installer_bytes())
    with pytest.raises(LoaderInstallError, match="validate installer request"):
        forge_like.prepare_installer(loader, version, tmp_path, minecraft_version="1.20.1")
    download.assert_not_called()
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("valid_hash", [True, False])
def test_installer_hash_with_real_downloader(monkeypatch, tmp_path, valid_hash):
    payload = installer_bytes()
    response = MagicMock()
    response.__enter__.return_value = response
    response.headers = {"content-length": str(len(payload))}
    response.iter_content.return_value = [payload]
    # Keep download_file real, replace only its HTTP transport.
    monkeypatch.setattr(forge_like.requests, "get", Mock(return_value=response))
    expected = hashlib.sha1(payload).hexdigest() if valid_hash else "0" * 40
    if valid_hash:
        plan = forge_like.prepare_installer(
            "forge", "1.20.1-47.2.0", tmp_path,
            minecraft_version="1.20.1", expected_sha1=expected,
        )
        assert plan.installer_path.read_bytes() == payload
    else:
        with pytest.raises(LoaderInstallError, match="download installer"):
            forge_like.prepare_installer(
                "forge", "1.20.1-47.2.0", tmp_path,
                minecraft_version="1.20.1", expected_sha1=expected,
            )
        assert not list(tmp_path.iterdir())
