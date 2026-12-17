import hashlib
import io
import json
import os
import shutil
import subprocess
import zipfile
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from core_lib.common.exception import LoaderInstallError
from core_lib.game.mod import forge_like
from core_lib.game.mod.mod_core import merge_manifest


def jar_bytes(manifest="Manifest-Version: 1.0\r\nMain-Class: example.Pro\r\n cessor\r\n\r\n"):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF", manifest)
        archive.writestr("payload.txt", "test payload")
    return stream.getvalue()


def write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(payload)
    return path


@pytest.fixture
def installation(tmp_path):
    root = tmp_path / "minecraft root"
    libs = root / "libraries"
    extracted = tmp_path / "extracted"
    write(extracted / "data/client.lzma", b"patch")
    java = write(tmp_path / "java.exe", b"mock executable")
    client = write(root / "versions/26.3/26.3.jar", jar_bytes())
    installer = write(tmp_path / "installer.jar", jar_bytes())
    write(libs / "tools/processor/1/processor-1.jar", jar_bytes())
    write(libs / "tools/dependency/1/dependency-1.jar", jar_bytes())
    payload = jar_bytes("Manifest-Version: 1.0\r\n\r\n")
    expected = hashlib.sha1(payload).hexdigest()
    output = libs / "test/patched/1/patched-1.jar"
    processor = {
        "sides": ["client"], "jar": "tools:processor:1",
        "classpath": ["tools:dependency:1", "tools:processor:1"],
        "args": ["--clean", "{MINECRAFT_JAR}", "--output", "{PATCHED}", "--apply", "{BINPATCH}"],
        "outputs": {"{PATCHED}": "{PATCHED_SHA}"},
    }
    plan = forge_like.LoaderInstallPlan(
        loader_name="forge", loader_version="26.3-66.1.0", minecraft_version="26.3",
        version_manifest={
            "id": "test-forge", "inheritsFrom": "26.3", "mainClass": "test.Main",
            "libraries": [{"name": "test:patched:1", "ignoreMissingURL": True, "downloads": {"artifact": {
                "url": "", "path": "test/patched/1/patched-1.jar", "sha1": expected,
                "size": len(payload),
            }}}],
        },
        installer_path=installer, extracted_dir=extracted,
        install_profile={"data": {
            "PATCHED": {"client": "[test:patched:1]"},
            "PATCHED_SHA": {"client": f"'{expected}'"},
            "BINPATCH": {"client": "/data/client.lzma"},
        }, "processors": [{"sides": ["server"], "jar": "missing:server:1"}, processor]},
    )
    return SimpleNamespace(plan=plan, root=root, libs=libs, java=java, client=client,
                           output=output, payload=payload, expected=expected, processor=processor)


def run(installation, **kwargs):
    forge_like.run_processors(
        installation.plan, installation.libs, java_path=installation.java,
        minecraft_jar=installation.client, minecraft_root=installation.root, **kwargs,
    )


def successful_process(monkeypatch, installation):
    def execute(command, **kwargs):
        output = command[command.index("--output") + 1]
        write(type(installation.output)(output), installation.payload)
        return subprocess.CompletedProcess(command, 0, "processor succeeded", "")
    mock = Mock(side_effect=execute)
    monkeypatch.setattr(forge_like.subprocess, "run", mock)
    return mock


def test_client_processor_command_and_saved_receipt(monkeypatch, installation):
    assert not forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)
    execute = successful_process(monkeypatch, installation)
    progress = Mock()
    run(installation, progress_callback=progress, timeout=60)
    command = execute.call_args.args[0]
    assert command[:2] == [str(installation.java), "-cp"]
    assert command[2].split(os.pathsep) == [
        str(installation.libs / "tools/processor/1/processor-1.jar"),
        str(installation.libs / "tools/dependency/1/dependency-1.jar"),
    ]
    assert command[3] == "example.Processor"
    assert command[command.index("--clean") + 1] == str(installation.client)
    assert command[command.index("--apply") + 1] == str(installation.plan.extracted_dir / "data/client.lzma")
    assert execute.call_args.kwargs["cwd"] == installation.root
    assert execute.call_args.kwargs["timeout"] == 60
    assert "shell" not in execute.call_args.kwargs
    progress.assert_called_once()
    assert progress.call_args.args[1] == 100
    # JSON round trip: launch checks need no plan, JVM, installer or temporary data.
    manifest = json.loads(json.dumps(installation.plan.version_manifest))
    installation.plan.extracted_dir = installation.root / "no-longer-present"
    assert forge_like.check_forge_dependencies(manifest, installation.libs)
    installation.output.write_bytes(b"corrupt")
    assert not forge_like.check_forge_dependencies(manifest, installation.libs)


def test_declared_hash_outputs_allow_cache_hit(monkeypatch, installation):
    write(installation.output, installation.payload)
    execute = Mock()
    monkeypatch.setattr(forge_like.subprocess, "run", execute)
    run(installation)
    execute.assert_not_called()
    assert forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)


def test_neoforge_without_outputs_or_manifest_generated_library(monkeypatch, installation):
    installation.plan.loader_name = "neoforge"
    installation.processor.pop("outputs")
    installation.plan.version_manifest["libraries"] = []
    installation.plan.install_profile["data"].pop("PATCHED_SHA")
    successful_process(monkeypatch, installation)
    run(installation)
    receipt = installation.plan.version_manifest["forgeInstall"]
    assert receipt["outputs"][0]["path"] == "test/patched/1/patched-1.jar"
    assert receipt["outputs"][0]["sha1"] == installation.expected
    assert forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)
    installation.output.unlink()
    assert not forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)


@pytest.mark.parametrize("failure", ["exit", "missing-output", "wrong-hash", "timeout"])
def test_processor_failures_do_not_publish_receipt(monkeypatch, installation, failure):
    installation.plan.version_manifest["forgeInstall"] = {"old": "receipt"}
    def execute(command, **kwargs):
        if failure == "timeout":
            raise subprocess.TimeoutExpired(command, 1)
        if failure == "wrong-hash":
            write(installation.output, jar_bytes())
        return subprocess.CompletedProcess(command, 1 if failure == "exit" else 0, "", "test failure")
    monkeypatch.setattr(forge_like.subprocess, "run", execute)
    with pytest.raises(LoaderInstallError) as caught:
        run(installation)
    assert caught.value.__cause__ is not None
    assert "forgeInstall" not in installation.plan.version_manifest


@pytest.mark.parametrize("failure", ["missing-tool", "invalid-main", "missing-client", "unknown-token", "bad-hash", "escape-output"])
def test_invalid_processor_inputs_fail_before_execution(monkeypatch, installation, failure):
    if failure == "missing-tool":
        (installation.libs / "tools/dependency/1/dependency-1.jar").unlink()
    elif failure == "invalid-main":
        write(installation.libs / "tools/processor/1/processor-1.jar", jar_bytes("Manifest-Version: 1.0\r\n\r\n"))
    elif failure == "missing-client":
        installation.client.unlink()
    elif failure == "unknown-token":
        installation.processor["args"].append("{UNKNOWN}")
    elif failure == "bad-hash":
        installation.processor["outputs"] = {"{PATCHED}": "'not-a-sha1'"}
    else:
        installation.processor["outputs"] = {"{ROOT}/../escape.jar": "{PATCHED_SHA}"}
    execute = Mock()
    monkeypatch.setattr(forge_like.subprocess, "run", execute)
    with pytest.raises(LoaderInstallError):
        run(installation)
    execute.assert_not_called()


def test_variables_resolve_data_and_protect_builtins(installation):
    installation.plan.install_profile["data"].update({
        "SIDE": {"client": "'server'"}, "MCP_VERSION": {"client": "'26.3-1'"},
        "UNUSED_OUTPUT": {"client": "[test:future:1]"},
    })
    variables = forge_like.build_processor_variables(
        installation.plan, installation.libs, minecraft_jar=installation.client,
        minecraft_root=installation.root,
    )
    assert variables["SIDE"] == "client"
    assert variables["MCP_VERSION"] == "26.3-1"
    assert variables["PATCHED_SHA"] == installation.expected
    assert variables["UNUSED_OUTPUT"] == str(installation.libs / "test/future/1/future-1.jar")
    assert not (installation.libs / "test/future").exists()


@pytest.mark.parametrize("literal", ["[not-an-artifact]", "literal {braces}"])
def test_resolved_literals_are_not_interpreted_again(installation, literal):
    installation.plan.install_profile["data"]["LITERAL"] = {"client": f"'{literal}'"}
    variables = forge_like.build_processor_variables(
        installation.plan, installation.libs, minecraft_jar=installation.client,
        minecraft_root=installation.root,
    )
    assert forge_like.resolve_processor_value(
        "{LITERAL}", variables=variables, libraries_dir=installation.libs,
    ) == literal


@pytest.mark.parametrize("value", ["/../escape", "/missing.lzma", "C:/outside.lzma"])
def test_bad_data_resource(installation, value):
    installation.plan.install_profile["data"]["BINPATCH"]["client"] = value
    with pytest.raises((LoaderInstallError, ValueError)):
        forge_like.build_processor_variables(
            installation.plan, installation.libs, minecraft_jar=installation.client,
            minecraft_root=installation.root,
        )


def test_no_profile_or_processors_needs_no_java(monkeypatch, installation):
    installation.plan.install_profile = None
    write(installation.output, installation.payload)
    installation.java.unlink()
    execute = Mock()
    monkeypatch.setattr(forge_like.subprocess, "run", execute)
    run(installation)
    execute.assert_not_called()
    assert forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)


def test_legacy_without_receipt_uses_generated_library_hash(installation):
    assert not forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)
    write(installation.output, installation.payload)
    assert forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)
    installation.plan.version_manifest["libraries"][0]["downloads"]["artifact"]["sha1"] = "invalid"
    assert not forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)


@pytest.mark.parametrize("change", ["wrong-version", "wrong-minecraft", "bad-schema", "bad-path", "bad-size", "bad-hash"])
def test_stale_or_malformed_receipt_requires_reinstall(monkeypatch, installation, change):
    successful_process(monkeypatch, installation)
    run(installation)
    receipt = installation.plan.version_manifest["forgeInstall"]
    if change == "wrong-version":
        receipt["versionId"] = "other-version"
    elif change == "wrong-minecraft":
        receipt["minecraftVersion"] = "1.20.1"
    elif change == "bad-schema":
        receipt["schema"] = 999
    elif change == "bad-path":
        receipt["outputs"][0]["path"] = "../outside.jar"
    elif change == "bad-size":
        receipt["outputs"][0]["size"] = 1
    else:
        receipt["outputs"][0]["sha1"] = "invalid"
    assert not forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)


def test_missing_downloadable_libraries_do_not_trigger_installer(monkeypatch, installation):
    successful_process(monkeypatch, installation)
    run(installation)
    installation.plan.version_manifest["libraries"].append({
        "name": "example:downloadable:1", "url": "https://example.com/",
    })
    assert forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)


def test_receipt_survives_manifest_merge(monkeypatch, installation):
    successful_process(monkeypatch, installation)
    run(installation)
    parent = {"id": "26.3", "libraries": [{"name": "example:vanilla:1"}]}
    merged = merge_manifest(parent, installation.plan.version_manifest)
    assert forge_like.check_forge_dependencies(merged, installation.libs)
    assert merged["forgeInstall"] == installation.plan.version_manifest["forgeInstall"]
    assert merged["forgeInstall"] is not installation.plan.version_manifest["forgeInstall"]


def test_runs_a_real_java_processor(installation, tmp_path):
    """Exercise command construction and execution with an actual tiny Java JAR."""
    javac = shutil.which("javac")
    if javac is None:
        pytest.skip("No Java compiler available")
    java = type(tmp_path)(javac).with_name("java.exe" if os.name == "nt" else "java")
    if not java.is_file():
        pytest.skip("No matching Java runtime available")
    source = tmp_path / "SmokeProcessor.java"
    source.write_text(
        'import java.nio.file.*;\n'
        'public class SmokeProcessor {\n'
        '  public static void main(String[] args) throws Exception {\n'
        '    for (int i = 0; i < args.length - 1; i++) {\n'
        '      if (args[i].equals("--output"))\n'
        '        Files.writeString(Path.of(args[i + 1]), "processor-result");\n'
        '    }\n'
        '  }\n'
        '}\n', encoding="utf-8",
    )
    subprocess.run([javac, str(source)], check=True, capture_output=True, timeout=30)
    tool = installation.libs / "tools/processor/1/processor-1.jar"
    with zipfile.ZipFile(tool, "w") as archive:
        archive.writestr("META-INF/MANIFEST.MF", "Manifest-Version: 1.0\r\nMain-Class: SmokeProcessor\r\n\r\n")
        archive.write(source.with_suffix(".class"), "SmokeProcessor.class")
    expected = hashlib.sha1(b"processor-result").hexdigest()
    installation.java = java
    installation.processor["classpath"] = []
    installation.plan.install_profile["data"]["PATCHED"]["client"] = "[test:patched:1@bin]"
    installation.plan.install_profile["data"]["PATCHED_SHA"]["client"] = f"'{expected}'"
    installation.plan.version_manifest["libraries"][0]["downloads"]["artifact"].update({
        "path": "test/patched/1/patched-1.bin", "sha1": expected, "size": len(b"processor-result"),
    })
    run(installation, timeout=30)
    output = installation.libs / "test/patched/1/patched-1.bin"
    assert output.read_bytes() == b"processor-result"
    assert forge_like.check_forge_dependencies(installation.plan.version_manifest, installation.libs)
