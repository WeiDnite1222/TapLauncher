from TapLauncher import PluginContext, core
from .client import ModrinthClient
from .gui import ModrinthClientPage

def setup(context: PluginContext) -> None:
    plugin_dir = context.plugin_dir
    translations = plugin_dir / "translations"

    translator = core.BaseTranslationManager(
        translations
    )
    tr = translator.translate

    client = ModrinthClient(context)
    page = ModrinthClientPage(context, client)

    # Register page
    add_page = context.get_api("launcher.manage_profile_page.add_page")
    subscribe = context.get_api("launcher.manage_profile_page.subscribe_profile")
    context.on_cleanup(subscribe(page.profile_changed))
    context.on_cleanup(add_page("Modrinth", page))

    context.logger.info("Modrinth Client plugin loaded")
