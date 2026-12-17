from copy import deepcopy

import pytest

from core_lib.game import library, library_core
from core_lib.game.libraryx import normalize_library_to_common_struct
from core_lib.game.mod.mod_core import merge_manifest


@pytest.fixture(autouse=True)
def windows_platform(monkeypatch):
    for module in (library, library_core):
        monkeypatch.setattr(module, "get_platform_info", lambda: ("windows", "amd64", "10.0"))
        monkeypatch.setattr(module, "get_natives_platform_info", lambda: ("windows", "windows", "x86_64"))


def speech_library():
    return {
        "name": "com.mojang:text2speech:1.10.3",
        "downloads": {
            "artifact": {"path": "speech.jar", "url": "https://example.invalid/speech.jar"},
            "classifiers": {"natives-windows": {
                "path": "speech-native.jar", "url": "https://example.invalid/speech-native.jar",
            }},
        },
        "natives": {"windows": "natives-windows"},
    }


def version(libraries):
    return {
        "id": "vanilla", "mainClass": "Main", "assetIndex": {"id": "test"},
        "downloads": {"client": {}}, "arguments": {"game": ["--demo"]},
        "libraries": libraries,
    }


@pytest.mark.parametrize("merged", [False, True])
def test_mixed_library_download_check_classpath_and_natives(tmp_path, merged):
    speech = speech_library()
    # Mojang 1.12.2 lists both the Java-only entry and a mixed native entry.
    java_only = deepcopy(speech)
    java_only.pop("natives")
    java_only["downloads"].pop("classifiers")
    manifest = version([java_only, speech]) if merged else version([speech])
    if merged:
        manifest = merge_manifest(manifest, version([{
            "name": "example:forge:1", "downloads": {"artifact": {
                "path": "forge.jar", "url": "https://example.invalid/forge.jar",
            }},
        }]))
        (tmp_path / "forge.jar").touch()

    artifacts = library_core.collect_library_artifacts(manifest)
    assert "speech.jar" in [item["path"] for item in artifacts]
    assert "speech-native.jar" not in [item["path"] for item in artifacts]
    assert library_core.check_libraries_exists_and_verify(manifest, tmp_path) == [tmp_path / "speech.jar"]
    with pytest.raises(FileNotFoundError, match="text2speech"):
        library_core.generate_classpath(manifest, tmp_path, tmp_path / "client.jar")

    (tmp_path / "speech.jar").touch()
    assert library_core.check_libraries_exists_and_verify(manifest, tmp_path) == []
    classpath = library_core.generate_classpath(manifest, tmp_path, tmp_path / "client.jar").split(";")
    assert classpath.count((tmp_path / "speech.jar").as_posix()) == 1
    assert (tmp_path / "speech-native.jar").as_posix() not in classpath
    assert [item["path"] for item in library_core.collect_native_artifacts(manifest)] == ["speech-native.jar"]


@pytest.mark.parametrize("classified", [False, True])
def test_native_only_libraries_are_excluded_from_java_classpath(tmp_path, classified):
    native = speech_library()
    if classified:
        native = {"name": "example:native:1:natives-windows", "downloads": {"artifact": {
            "path": "native.jar", "url": "https://example.invalid/native.jar",
        }}}
    else:
        native["downloads"].pop("artifact")
        assert "artifact" not in normalize_library_to_common_struct(native)["downloads"]
    java = {"name": "example:java:1", "downloads": {"artifact": {
        "path": "java.jar", "url": "https://example.invalid/java.jar",
    }}}
    manifest = version([native, java])
    assert [item["path"] for item in library_core.collect_library_artifacts(manifest)] == ["java.jar"]
    assert library_core.check_libraries_exists_and_verify(manifest, tmp_path) == [tmp_path / "java.jar"]
    (tmp_path / "java.jar").touch()
    assert library_core.generate_classpath(manifest, tmp_path, tmp_path / "client.jar").split(";") == [
        (tmp_path / "java.jar").as_posix(), (tmp_path / "client.jar").as_posix(),
    ]
