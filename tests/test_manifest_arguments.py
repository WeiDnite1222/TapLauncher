from copy import deepcopy
import json
import shlex
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from core_lib.game.argument import ArgumentMappings, generate_launch_command
from core_lib.game.mod.mod_core import merge_manifest
from manager.game import ManifestManager


def manifest(version_id, **fields):
    return {
        "id": version_id, "mainClass": "net.minecraft.launchwrapper.Launch",
        "libraries": [{"name": "example:library:1", "url": "https://example.invalid/"}],
        **fields,
    }


@pytest.mark.parametrize("parent_modern", [False, True])
@pytest.mark.parametrize("child_jvm", [False, True])
def test_legacy_forge_replaces_game_arguments_and_preserves_jvm(parent_modern, child_jvm):
    vanilla_args = '--username ${auth_player_name} --versionType ${version_type}'
    forge_args = (
        '--username ${auth_player_name} --versionType Forge '
        '--tweakClass net.minecraftforge.fml.common.launcher.FMLTweaker '
        '--gameDir "C:/Minecraft Profiles/Test"'
    )
    parent = manifest("vanilla", minecraftArguments=vanilla_args)
    if parent_modern:
        parent["arguments"] = {"game": shlex.split(vanilla_args), "jvm": ["-Dparent=true"]}
    child = manifest("forge", inheritsFrom="vanilla", minecraftArguments=forge_args)
    if child_jvm:
        child["arguments"] = {"jvm": ["-Dchild=true"]}
    original = deepcopy((parent, child))

    merged = merge_manifest(parent, child)

    assert merged["arguments"]["game"] == shlex.split(forge_args)
    assert merged["arguments"]["jvm"] == (
        (["-Dparent=true"] if parent_modern else []) + (["-Dchild=true"] if child_jvm else [])
    )
    assert "minecraftArguments" not in merged
    assert (parent, child) == original


def test_modern_arguments_extend_legacy_parent_and_preserve_repeated_options():
    parent = manifest("vanilla", minecraftArguments="--username ${auth_player_name}")
    conditional = {"rules": [{"action": "allow", "features": {"is_demo_user": True}}], "value": "--demo"}
    child = manifest("forge", arguments={
        "game": ["--tweakClass", "first.Tweaker", "--tweakClass", "second.Tweaker", conditional],
        "jvm": ["--add-opens", "java.base/java.lang=ALL-UNNAMED",
                "--add-opens", "java.base/java.util=ALL-UNNAMED"],
    })
    merged = merge_manifest(parent, child)
    assert merged["arguments"]["game"] == ["--username", "${auth_player_name}"] + child["arguments"]["game"]
    assert merged["arguments"]["jvm"] == child["arguments"]["jvm"]


def test_missing_child_arguments_inherits_parent_and_modern_game_takes_precedence():
    parent = manifest("vanilla", minecraftArguments="--username Player")
    assert merge_manifest(parent, manifest("child"))["arguments"]["game"] == ["--username", "Player"]
    child = manifest("child", minecraftArguments="--obsolete old", arguments={"game": ["--modern"]})
    assert merge_manifest(parent, child)["arguments"]["game"] == ["--username", "Player", "--modern"]


def test_launch_command_from_resolved_legacy_forge_has_no_duplicate_options(tmp_path):
    app = SimpleNamespace(work_dir=tmp_path, widget_manager=MagicMock(), logger=MagicMock())
    manager = ManifestManager(app)
    parent = manifest("vanilla", minecraftArguments="--username ${auth_player_name} --versionType release")
    child = manifest("forge", inheritsFrom="vanilla", minecraftArguments=(
        "--username ${auth_player_name} --versionType Forge "
        "--tweakClass net.minecraftforge.fml.common.launcher.FMLTweaker"
    ))
    for data in (parent, child):
        path = manager.get_specific_version_manifest_path(data["id"])
        path.parent.mkdir(parents=True)
        path.write_text(json.dumps(data), encoding="utf-8")

    # LaunchManager uses this same resolution and command-generation path.
    resolved = manager.resolve_manifest("forge")
    assert resolved is not None
    command = generate_launch_command(
        ArgumentMappings(player_name="Player", classpath="game.jar", natives_directory="natives"),
        resolved.manifest["mainClass"], "java", resolved.manifest["arguments"],
    )
    for option in ("--username", "--versionType", "--tweakClass"):
        assert command.count(option) == 1
    assert command[command.index("--versionType") + 1] == "Forge"
    assert command[command.index("--username") + 1] == "Player"
