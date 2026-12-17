"""Live Maven checks: set RUN_LOADER_NETWORK_TESTS=1 and run pytest -s on this file."""

import os

import pytest

from core_lib.game.mod.forge_like import (
    FORGE_METADATA_URL,
    NEOFORGE_METADATA_URL,
    fetch_forge_versions,
    split_forge_like_version,
)


@pytest.mark.parametrize(("loader", "version", "expected"), [
    ("forge", "1.20.1-47.2.0", ("1.20.1", "47.2.0")),
    ("forge", "26.1-62.0.0", ("26.1", "62.0.0")),
    ("forge", "26.1.2-64.0.0", ("26.1.2", "64.0.0")),
    ("forge", "1.7.10-10.13.4.1614-1.7.10", ("1.7.10", "10.13.4.1614-1.7.10")),
    ("neoforge", "1.20.1-47.1.99", ("1.20.1", "47.1.99")),
    ("neoforge", "21.0.100-beta", ("1.21", "21.0.100-beta")),
    ("neoforge", "21.1.200", ("1.21.1", "21.1.200")),
    ("neoforge", "26.1.0.5-beta", ("26.1", "26.1.0.5-beta")),
    ("neoforge", "26.1.1.5-beta", ("26.1.1", "26.1.1.5-beta")),
    ("neoforge", "26.1.0.0-alpha.4+snapshot-1",
     ("26.1-snapshot-1", "26.1.0.0-alpha.4+snapshot-1")),
    ("neoforge", "0.25w14craftmine.3-beta",
     ("25w14craftmine", "0.25w14craftmine.3-beta")),
])
def test_split_known_loader_versions(loader, version, expected):
    assert split_forge_like_version(version, loader_name=loader) == expected


@pytest.mark.skipif(
    os.environ.get("RUN_LOADER_NETWORK_TESTS") != "1",
    reason="Set RUN_LOADER_NETWORK_TESTS=1 to query the live Maven repositories",
)
@pytest.mark.parametrize(("loader", "metadata_url", "known_versions"), [
    ("forge", FORGE_METADATA_URL, {"1.20.1-47.2.0": ("1.20.1", "47.2.0")}),
    ("neoforge", NEOFORGE_METADATA_URL, {
        "20.2.3-beta": ("1.20.2", "20.2.3-beta"),
        "26.1.0.5-beta": ("26.1", "26.1.0.5-beta"),
        "0.25w14craftmine.3-beta": ("25w14craftmine", "0.25w14craftmine.3-beta"),
    }),
])
def test_split_live_maven_versions(loader, metadata_url, known_versions):
    versions = fetch_forge_versions(metadata_url, timeout=30)
    assert versions, f"{loader}: empty Maven version list"
    failures = []
    parsed = {}

    for version in versions:
        try:
            result = split_forge_like_version(version, loader_name=loader)
            assert isinstance(result, tuple) and len(result) == 2, result
            minecraft_version, loader_version = result
            assert all(isinstance(value, str) and value.strip() for value in result), result
            if loader == "forge" or version.startswith("1."):
                assert f"{minecraft_version}-{loader_version}" == version, result
            else:
                assert loader_version == version, result
            parsed[version] = result
        except Exception as exc:
            failures.append(f"{version}: {type(exc).__name__}: {exc}")

    for version, expected in known_versions.items():
        if parsed.get(version) != expected:
            failures.append(f"{version}: expected {expected!r}, got {parsed.get(version)!r}")

    print(f"{loader}: checked {len(versions)} Maven versions")
    assert not failures, f"{loader} version failures:\n" + "\n".join(failures)
