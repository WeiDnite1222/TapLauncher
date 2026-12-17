import json
from pathlib import Path
from string import Formatter

import pytest
from requests import Response
from requests.exceptions import HTTPError

import core_lib
from core_lib.common.exception import AccountException, AuthenticationException
from core_lib.game.authentication import auth_exception_handler
from core_lib.common.i18n import translate
from manager.widgets import TranslationManager

CATALOG_DIR = Path(__file__).parents[1] / "resources" / "translations"


def test_empty_catalog_uses_english_source_strings(tmp_path):
    (tmp_path / "zh-TW.json").write_text("{}", encoding="utf-8")
    translations = TranslationManager(tmp_path, "zh-TW")

    assert translations.language == "zh-TW"
    assert translations.translate("Settings") == "Settings"
    assert translations.translate("Version: {version}", version="1.0") == "Version: 1.0"


def test_catalog_translation_and_unknown_language_fallback(tmp_path):
    (tmp_path / "zh-TW.json").write_text(
        json.dumps({"Settings": "設定"}), encoding="utf-8"
    )
    translations = TranslationManager(tmp_path, "zh-TW")
    assert translations.translate("Settings") == "設定"

    translations.set_language("unsupported")
    assert translations.language == "en"
    assert translations.translate("Settings") == "Settings"


def test_bundled_catalogs_have_matching_english_entries():
    english = json.loads((CATALOG_DIR / "en.json").read_text(encoding="utf-8"))
    traditional_chinese = json.loads(
        (CATALOG_DIR / "zh-TW.json").read_text(encoding="utf-8")
    )

    assert english
    assert set(traditional_chinese) == set(english)
    assert traditional_chinese["Settings"] == "設定"
    untranslated_names = {"English", "Fabric", "Minecraft Launcher"}
    assert {
        key
        for key, value in traditional_chinese.items()
        if key == value
    } == untranslated_names

    formatter = Formatter()
    for key, translated in traditional_chinese.items():
        if isinstance(translated, dict):
            assert translated.keys() == english[key].keys(), key
            continue

        source_fields = {
            field for _, field, _, _ in formatter.parse(key) if field is not None
        }
        translated_fields = {
            field
            for _, field, _, _ in formatter.parse(translated)
            if field is not None
        }
        assert translated_fields == source_fields, key


def test_core_translation_formats_values_after_lookup_and_switches_language(tmp_path, monkeypatch):
    monkeypatch.setattr(core_lib, "translations", {})
    (tmp_path / "zh-TW.json").write_text(
        json.dumps({
            "Account {account_id} already exists.": "已存在的帳號：{account_id}",
            "An error occurred while processing account data.": "處理帳號資料時發生錯誤。",
        }),
        encoding="utf-8",
    )
    manager = TranslationManager(tmp_path, "zh-TW", use_for_core=True)

    template = "Account {account_id} already exists."
    assert translate(template, account_id="{raw}") == "已存在的帳號：{raw}"
    assert AccountException().user_message == "處理帳號資料時發生錯誤。"

    manager.set_language("en")
    assert translate(template, account_id="{raw}") == "Account {raw} already exists."
    assert AccountException().user_message == "An error occurred while processing account data."


def test_core_authentication_keeps_http_status_and_server_message(monkeypatch):
    monkeypatch.setattr(core_lib, "translations", {})
    TranslationManager(CATALOG_DIR, "zh-TW", use_for_core=True)
    response = Response()
    response.status_code = 401
    response._content = b'{"Message": "Session {expired}"}'

    def fail_request():
        raise HTTPError("server response", response=response)

    assert auth_exception_handler(lambda: "success") == "success"
    with pytest.raises(AuthenticationException) as caught:
        auth_exception_handler(fail_request, stage="Requesting a Microsoft sign-in code")

    assert "請求 Microsoft 登入代碼失敗（HTTP 401）" in caught.value.user_message
    assert "請重新登入" in caught.value.user_message
    assert "Session {expired}" in caught.value.user_message
