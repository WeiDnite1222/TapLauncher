from copy import deepcopy

import pytest

from core_lib.common.exception import VersionDataKeyNotFoundException
from core_lib.game.version_info import find_useful_part_in_specific_version_manifest


@pytest.fixture
def legacy_manifest():
    return {
        "minecraftArguments": "--username ${auth_player_name}",
        "assetIndex": {"id": "legacy"},
        "downloads": {"client": {"url": "https://example.invalid/client.jar"}},
        "libraries": [{"name": "example:library:1"}],
        "mainClass": "net.minecraft.client.main.Main",
    }


@pytest.mark.parametrize("missing", [True, False])
@pytest.mark.parametrize("fallback", [None, {"component": "custom", "majorVersion": 17}])
def test_legacy_java_requirement_uses_fallback(legacy_manifest, missing, fallback):
    if not missing:
        legacy_manifest["javaVersion"] = None
    original = deepcopy(legacy_manifest)

    requirement = find_useful_part_in_specific_version_manifest(legacy_manifest, fallback)[3]

    assert requirement == (fallback or {"component": "jre-legacy", "majorVersion": 8})
    assert legacy_manifest == original


def test_explicit_java_requirement_is_preserved(legacy_manifest):
    legacy_manifest["javaVersion"] = {"component": "java-runtime-delta", "majorVersion": 21}
    assert find_useful_part_in_specific_version_manifest(legacy_manifest)[3] == legacy_manifest["javaVersion"]


def test_empty_java_requirement_still_reports_invalid_manifest(legacy_manifest):
    legacy_manifest["javaVersion"] = {}
    with pytest.raises(VersionDataKeyNotFoundException):
        find_useful_part_in_specific_version_manifest(legacy_manifest)
