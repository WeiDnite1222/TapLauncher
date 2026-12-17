import json
import zipfile

from core_lib.game.mod import forge_like


def test_legacy_installer_normalizes_remote_libraries_and_verifies_embedded_forge(tmp_path):
    version = "1.7.10-10.13.4.1614-1.7.10"
    coordinate = "net.minecraftforge:forge:" + version
    filename = "forge-" + version + "-universal.jar"
    extracted = tmp_path / "extracted"
    extracted.mkdir()
    profile = {
        "install": {"path": coordinate, "filePath": filename},
        "versionInfo": {
            "id": "1.7.10-Forge10.13.4.1614-1.7.10", "inheritsFrom": "1.7.10",
            "mainClass": "net.minecraft.launchwrapper.Launch",
            "minecraftArguments": "--tweakClass cpw.mods.fml.common.launcher.FMLTweaker",
            "libraries": [
                {"name": coordinate, "url": forge_like.FORGE_MAVEN_URL},
                {"name": "net.minecraft:launchwrapper:1.12", "serverreq": True},
                {"name": "org.ow2.asm:asm-all:5.0.3", "serverreq": True},
                {"name": "com.typesafe:config:1.2.1", "url": forge_like.FORGE_MAVEN_URL},
            ],
        },
    }
    (extracted / "install_profile.json").write_text(json.dumps(profile), encoding="utf-8")
    with zipfile.ZipFile(extracted / filename, "w") as archive:
        archive.writestr("cpw/mods/fml/Loader.class", b"fixture")

    plan = forge_like.parse_installer_metadata(
        extracted, installer_path=tmp_path / "installer.jar", loader_version=version,
    )
    forge_like.add_missing_url_flag_to_generated_after_install_libraries(plan)
    libraries = plan.version_manifest["libraries"]
    assert libraries[0]["ignoreMissingURL"] is True
    assert all(not entry.get("ignoreMissingURL") for entry in libraries[1:])
    assert plan.install_profile["versionInfo"] == profile["versionInfo"]
    root = tmp_path / "libraries"
    copied = forge_like.copy_embedded_artifacts(plan, root)
    assert copied == [root / "net/minecraftforge/forge" / version / ("forge-" + version + ".jar")]
    files = forge_like.collect_install_dependencies(plan, root)
    assert len(files) == 3
    assert files[0].url == "https://libraries.minecraft.net/net/minecraft/launchwrapper/1.12/launchwrapper-1.12.jar"
    assert files[1].url == "https://libraries.minecraft.net/org/ow2/asm/asm-all/5.0.3/asm-all-5.0.3.jar"
    assert files[2].url == "https://maven.minecraftforge.net/com/typesafe/config/1.2.1/config-1.2.1.jar"

    forge_like.run_processors(
        plan, root, java_path=tmp_path / "unused-java.exe", minecraft_jar=tmp_path / "client.jar",
        minecraft_root=tmp_path,
    )
    assert forge_like.check_forge_dependencies(plan.version_manifest, root)
    assert len(plan.version_manifest["forgeInstall"]["outputs"]) == 1
    copied[0].unlink()
    assert not forge_like.check_forge_dependencies(plan.version_manifest, root)
