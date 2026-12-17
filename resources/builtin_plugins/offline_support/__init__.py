from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable

from PySide6.QtWidgets import QInputDialog, QPushButton

from TapLauncher import PluginContext, core, AccountSummary, CreateAccountRequest

MSA_ACCOUNT_TYPE = "msa"
OFFLINE_ACCOUNT_TYPE = "offline"


def has_msa_account(accounts: Iterable[AccountSummary]) -> bool:
    return any(account.account_type.casefold() == MSA_ACCOUNT_TYPE for account in accounts)


def build_offline_account_request(username: str) -> CreateAccountRequest:
    account_id = uuid.uuid4().hex
    return CreateAccountRequest(
        account_id=account_id,
        username=username,
        account_type=OFFLINE_ACCOUNT_TYPE,
        access_token=account_id,
        refresh_token=account_id,
        access_token_expires_at=OFFLINE_ACCOUNT_TYPE,
        refresh_token_expires_at=OFFLINE_ACCOUNT_TYPE,
        avatar="",
        minecraft_uuid=account_id,
        minecraft_name=username,
        user_properties=[],
        xuid=None,
    )


def create_add_offline_handler(
    account_manager,
    context: PluginContext,
    tr: Callable[..., str] = str.format,
) -> Callable[[], None]:
    def add_offline() -> None:
        if not has_msa_account(account_manager.list_accounts()):
            # User must have a legal copy of the Minecraft to download game resources.
            context.show_error(tr("Add a Microsoft account before creating an offline account."))
            return

        username, accepted = QInputDialog.getText(
            None,
            tr("Add Offline Account"),
            tr("Account Name"),
        )
        username = username.strip()
        if not accepted:
            return
        if not username:
            context.show_error(tr("Offline account name cannot be empty."))
            return

        account_id = account_manager.create_account(build_offline_account_request(username))
        if account_id:
            context.show_info(tr("Offline account {username} created", username=username))

    return add_offline


def setup(context: PluginContext) -> None:
    get_current_language = context.get_api("launcher.app.get_current_language")
    translator = core.BaseTranslationManager(
        context.plugin_dir / "translations",
        get_current_language(),
    )
    tr = translator.translate

    # Get apis that provided by accoutn manager
    account_manager = context.get_instance("account_manager")
    account_page = context.get_instance("main_window.account_page")
    if not callable(getattr(account_manager, "list_accounts", None)) or not callable(
        getattr(account_manager, "create_account", None)
    ):
        context.logger.error(tr("AccountManager not found"))
        return

    add_offline = create_add_offline_handler(account_manager, context, tr)
    context.patch.set("main_window.account_page", "add_offline", add_offline)

    add_offline_button = QPushButton(tr("Add Offline Account"), account_page)
    account_page.right_layout.insertWidget(
        max(0, account_page.right_layout.count() - 1),
        add_offline_button,
    )
    add_offline_button.clicked.connect(add_offline)
    context.on_cleanup(add_offline_button.deleteLater)

    def apply_new_language(language: str) -> None:
        translator.set_language(language)
        add_offline_button.setText(tr("Add Offline Account"))

    launcher_i18n = context.get_instance("i18n")
    if launcher_i18n:
        launcher_i18n.language_changed.connect(apply_new_language)
        context.on_cleanup(lambda: launcher_i18n.language_changed.disconnect(apply_new_language))
