from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from core_lib.common.exception import LoaderUnsupportedSpecificVersion, VersionManifestFetchException
from core_lib.game.mod import fabric, forge_like, quilt
from manager.widgets import TranslationManager
from pages.add_modded_version import AddModdedVersionDialog
from pages.create_profile import CreateProfilePage


@pytest.mark.parametrize("module", [fabric, quilt])
@pytest.mark.parametrize("status", [400, 404])
def test_fabric_unsupported_http_status(monkeypatch, status, module):
    response = Mock(status_code=status)
    response.raise_for_status.side_effect = requests.HTTPError(response=response)
    monkeypatch.setattr(fabric.requests, "get", Mock(return_value=response))
    with pytest.raises(LoaderUnsupportedSpecificVersion) as caught:
        module.get_version_support_loader_list("test-version")
    assert caught.value.loader_name == module.__name__.rsplit(".", 1)[-1]
    assert caught.value.target_version == "test-version"
    assert isinstance(caught.value.__cause__, requests.HTTPError)


def test_fabric_server_failure_is_not_unsupported(monkeypatch):
    response = Mock(status_code=500)
    response.raise_for_status.side_effect = requests.HTTPError(response=response)
    monkeypatch.setattr(fabric.requests, "get", Mock(return_value=response))
    with pytest.raises(VersionManifestFetchException):
        fabric.get_version_support_loader_list("test-version")


@pytest.mark.parametrize("module", [fabric, quilt])
def test_fabric_empty_loader_list(monkeypatch, module):
    response = Mock()
    response.json.return_value = []
    monkeypatch.setattr(fabric.requests, "get", Mock(return_value=response))
    with pytest.raises(LoaderUnsupportedSpecificVersion) as caught:
        module.get_version_support_loader_list("test-version")
    assert caught.value.loader_name == module.__name__.rsplit(".", 1)[-1]
    assert caught.value.target_version == "test-version"


@pytest.mark.parametrize("loader,versions", [
    ("forge", ["1.20.1-47.2.0"]), ("neoforge", ["21.1.200"]),
])
def test_forge_like_no_matching_version(monkeypatch, loader, versions):
    monkeypatch.setattr(forge_like, "fetch_forge_versions", Mock(return_value=versions))
    with pytest.raises(LoaderUnsupportedSpecificVersion) as caught:
        forge_like.get_version_support_loader_list("test-version", loader_name=loader)
    assert caught.value.loader_name == loader
    assert caught.value.target_version == "test-version"


def translations(language):
    return TranslationManager(Path(__file__).parents[1] / "resources/translations", language)


@pytest.mark.parametrize("loader,display", [
    ("fabric", "Fabric"), ("quilt", "Quilt"), ("forge", "Forge"), ("neoforge", "NeoForge"),
])
@pytest.mark.parametrize("language", ["en", "zh-TW"])
def test_dialog_translates_structured_error(loader, display, language):
    i18n = translations(language)
    dialog = SimpleNamespace(app=SimpleNamespace(tr_text=i18n.translate))
    error = LoaderUnsupportedSpecificVersion(loader, "test-version")
    expected = (
        f"{display} 不支援 Minecraft test-version。" if language == "zh-TW"
        else f"{display} does not support Minecraft test-version."
    )
    assert AddModdedVersionDialog._error_text(dialog, error) == expected


@pytest.mark.parametrize("loader,display", [
    ("fabric", "Fabric"), ("quilt", "Quilt"), ("forge", "Forge"), ("neoforge", "NeoForge"),
])
def test_create_profile_catches_and_translates(monkeypatch, loader, display):
    i18n = translations("zh-TW")
    error = LoaderUnsupportedSpecificVersion(loader, "test-version")
    module = {"fabric": fabric, "quilt": quilt}.get(loader, forge_like)
    monkeypatch.setattr(module, "get_version_support_loader_list", Mock(side_effect=error))

    def select_version(request):
        request.result_queue.put("test-version")
        request.wait_event.set()

    emit = Mock()
    page = SimpleNamespace(
        app=SimpleNamespace(tr_text=i18n.translate),
        signals=SimpleNamespace(
            clean_list=Mock(), get_selected_item=SimpleNamespace(emit=select_version),
        ),
        widget_mgr=SimpleNamespace(signal=SimpleNamespace(
            show_error_message=SimpleNamespace(emit=emit),
        )),
        GetSelectedItem=CreateProfilePage.GetSelectedItem,
        mod_loader_version_list=object(), version_list=object(),
    )
    getattr(CreateProfilePage, f"load_{loader}_version_list")(page)
    emit.assert_called_once_with(f"{display} 不支援 Minecraft test-version。")
