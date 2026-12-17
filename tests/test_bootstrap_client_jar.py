from copy import deepcopy

import pytest

from core_lib.game.argument import ArgumentMappings, generate_launch_command


@pytest.mark.parametrize("ignore_value,expected", [
    ("asm,neoforge-,${version_name}.jar", "asm,neoforge-,neoforge-21.1.1.jar,1.21.1.jar"),
    ("asm,1.21.1.jar", "asm,1.21.1.jar"),
    ("asm,1.21.", "asm,1.21."),
    ("", "1.21.1.jar"),
])
def test_bootstrap_ignores_actual_inherited_client_jar(ignore_value, expected):
    arguments = {"jvm": ["-DignoreList=" + ignore_value], "game": ["--version", "${version_name}"]}
    original = deepcopy(arguments)
    maps = ArgumentMappings(
        version_name="neoforge-21.1.1", client_jar_name="1.21.1.jar",
        classpath="libs.jar;versions/1.21.1/1.21.1.jar", natives_directory="natives",
    )
    command = generate_launch_command(maps, "cpw.mods.bootstraplauncher.BootstrapLauncher", "java", arguments)
    assert "-DignoreList=" + expected in command
    assert command[-2:] == ["--version", "neoforge-21.1.1"]
    assert command[command.index("-cp") + 1] == maps.classpath
    assert arguments == original


@pytest.mark.parametrize("main_class", ["net.minecraft.client.main.Main", "net.minecraft.launchwrapper.Launch",
                                        "net.fabricmc.loader.impl.launch.knot.KnotClient"])
def test_launchers_without_ignore_list_keep_client_on_classpath(main_class):
    maps = ArgumentMappings(client_jar_name="1.21.1.jar", classpath="client.jar", natives_directory="natives")
    command = generate_launch_command(maps, main_class, "java", {"game": ["--demo"]})
    assert command[command.index("-cp") + 1] == "client.jar"
    assert not any(arg.startswith("-DignoreList=") for arg in command)


def test_client_filename_is_optional_for_existing_callers():
    command = generate_launch_command(
        ArgumentMappings(classpath="client.jar", natives_directory="natives"), "Main", "java",
        {"jvm": ["-DignoreList=asm"], "game": ["--demo"]},
    )
    assert "-DignoreList=asm" in command
