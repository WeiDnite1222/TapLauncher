from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from core_lib.common.exception import VersionManifestFetchException
from core_lib.game.mod import fabric, quilt, forge_like
from pages.create_profile import CreateProfilePage


@pytest.mark.parametrize("fetch", [fabric.fetch_fabric_versions, quilt.fetch_quilt_versions])
@pytest.mark.parametrize("wrapped", [True, False])
def test_fetch_game_versions(monkeypatch, fetch, wrapped):
    versions = [{"version": "1.21.1", "stable": True}]
    response = Mock()
    response.json.return_value = {"game": versions} if wrapped else versions
    monkeypatch.setattr(fabric.requests, "get", Mock(return_value=response))

    assert fetch("https://example.test/versions", timeout=3) == versions
    fabric.requests.get.assert_called_once_with("https://example.test/versions", timeout=3)
    response.raise_for_status.assert_called_once()


@pytest.mark.parametrize("data", [None, "invalid", {}, {"versions": []},
                                       {"game": []}, {"game": {}},
                                       {"game": [None]}, {"game": [{}]}])
def test_invalid_version_response(monkeypatch, data):
    response = Mock()
    response.json.return_value = data
    monkeypatch.setattr(fabric.requests, "get", Mock(return_value=response))
    with pytest.raises(VersionManifestFetchException):
        fabric.fetch_fabric_versions()


def test_fetch_http_failure(monkeypatch):
    response = Mock(status_code=500)
    response.raise_for_status.side_effect = requests.HTTPError(response=response)
    monkeypatch.setattr(fabric.requests, "get", Mock(return_value=response))
    with pytest.raises(VersionManifestFetchException, match="500"):
        fabric.fetch_fabric_versions()
    response.json.assert_not_called()


def test_quilt_loaders_are_newest_first(monkeypatch):
    response = Mock()
    response.json.return_value = [
        {"loader": {"version": "0.20.0-beta.9"}},
        {"loader": {"version": "0.29.0"}},
        {"loader": {"version": "0.30.0-beta.1"}},
        {"loader": {"version": "0.30.0"}},
    ]
    monkeypatch.setattr(fabric.requests, "get", Mock(return_value=response))
    assert [loader["version"] for loader in quilt.get_version_support_loader_list("1.21.1")] == [
        "0.30.0", "0.30.0-beta.1", "0.29.0", "0.20.0-beta.9",
    ]
    fabric.requests.get.assert_called_once_with(
        quilt.QUILT_META_LOADER_VERSION_ENDPOINT.format("1.21.1"), timeout=5,
    )


@pytest.mark.parametrize("data", [None, {}, "invalid"])
def test_invalid_loader_list_is_a_fetch_error(monkeypatch, data):
    response = Mock()
    response.json.return_value = data
    monkeypatch.setattr(fabric.requests, "get", Mock(return_value=response))
    with pytest.raises(VersionManifestFetchException):
        quilt.get_version_support_loader_list("1.21.1")


@pytest.mark.parametrize("loader", ["fabric", "quilt", "forge", "neoforge"])
@pytest.mark.parametrize("timed_out", [True, False])
def test_loader_fetch_stops_without_selected_version(monkeypatch, loader, timed_out):
    module = {"fabric": fabric, "quilt": quilt}.get(loader, forge_like)
    fetch = Mock()
    monkeypatch.setattr(module, "get_version_support_loader_list", fetch)
    request = Mock()
    request.wait.return_value = not timed_out
    request.result.return_value = None
    error, warning = Mock(), Mock()
    page = SimpleNamespace(
        app=SimpleNamespace(tr_text=lambda text: text),
        signals=SimpleNamespace(clean_list=Mock(), get_selected_item=Mock()),
        widget_mgr=SimpleNamespace(signal=SimpleNamespace(
            show_error_message=error, show_warning_message=warning,
        )),
        GetSelectedItem=Mock(return_value=request),
        mod_loader_version_list=object(), version_list=object(),
    )

    getattr(CreateProfilePage, f"load_{loader}_version_list")(page)

    fetch.assert_not_called()
    if timed_out:
        error.emit.assert_called_once_with("Timeout while waiting for selected version.")
        request.result.assert_not_called()
        warning.emit.assert_not_called()
    else:
        warning.emit.assert_called_once_with("No version selected.")
        error.emit.assert_not_called()
