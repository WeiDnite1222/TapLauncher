from pathlib import Path
from html import escape
import sys

from PySide6 import QtWidgets
from PySide6.QtCore import QSize, Signal, QTimer
from PySide6.QtGui import QIcon, Qt, QPixmap, QAction
from PySide6.QtWidgets import QApplication, QMainWindow, QLabel, QVBoxLayout, QWidget, QToolButton, \
    QStackedWidget
from PySide6.QtCore import Slot, QThread
from PySide6.QtWidgets import QMessageBox, QFileDialog, QInputDialog

from core_lib.qt import messagebox
from core_lib.qt.progress_dialog import ProgressDialog
from core_lib.qt.messagebox import ask_yes_no_with_plain_text
from constant import MAIN_REPO_URL, LAUNCHER_VERSION, LAUNCHER_NAME, LAUNCHER_DESCRIPTION
from manager.settings_models import PageBarSettings
from manager.widgets import AskForRequest, SelectPathRequest
from pages.account import AccountPage
from pages.create_profile  import CreateProfilePage
from pages.home import Homepage
from pages.launch_profile import LaunchProfilePage
from pages.manage_profile import ManageProfilePage
from pages.test import TestPage
from pages.settings import SettingsPage

class PageButton(QToolButton):
    def __init__(self, button_id: str, parent=None):
        super().__init__(parent)
        self.button_id = button_id
        self.page = None
        self.setCheckable(True)
        self.setAutoExclusive(True)


class ToolBar(QtWidgets.QToolBar):
    PageButton = PageButton
    position_changed = Signal()

    def __init__(self, app: QApplication, parent=None):
        super(ToolBar, self).__init__(parent)
        self.app = app
        self.spacer = QWidget()
        self.orientationChanged.connect(self._update_widget_size)

        self.buttons: dict[str, PageButton] = {}
        self._position_timer = QTimer(self)
        self._position_timer.setSingleShot(True)
        self._position_timer.timeout.connect(self.position_changed.emit)

    def moveEvent(self, event):
        super().moveEvent(event)
        if hasattr(self, "_position_timer"):
            self._position_timer.start(0)

    def _update_widget_size(self, orientation):
        vertical = orientation == Qt.Orientation.Vertical

        if vertical:
            self.spacer.setSizePolicy(
                    QtWidgets.QSizePolicy.Policy.Preferred,
                    QtWidgets.QSizePolicy.Policy.Expanding,
                )
        else:
            self.spacer.setSizePolicy(
                QtWidgets.QSizePolicy.Policy.Expanding,
                QtWidgets.QSizePolicy.Policy.Preferred,
            )

        for button in self.buttons.values():
            button.setToolTip(button.text().strip())
            button.setMinimumSize(0, 0)
            button.setMaximumSize(16777215, 16777215)
            if vertical and not button.icon().isNull():
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonIconOnly
                )
                button.setFixedSize(60, 60)
                continue

            button.setMinimumSize(0, 0)
            button.setMaximumSize(16777215, 16777215)

            if not button.icon().isNull() and not button.text():
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonIconOnly
                )
                button.setFixedSize(60, 60)
            elif button.icon().isNull():
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonTextOnly
                )
                button.setFixedWidth(150)
            else:
                button.setToolButtonStyle(
                    Qt.ToolButtonStyle.ToolButtonTextBesideIcon
                )
                button.setMinimumWidth(60)

    def add_button(self, button_id: str, text=None,icon: QIcon=None) -> PageButton:
        if not isinstance(button_id, str) or not button_id.strip():
            raise ValueError("Button id must be a non-empty string")
        if button_id in self.buttons:
            raise ValueError(f"Button id {button_id} already exists")

        button = self.PageButton(button_id, self)

        if text:
            text = " "+text
            button.setText(text)
        # else:
        #     button.setText("\u00a0")

        if icon:
            button.setIcon(icon)
            button.setIconSize(QSize(32, 32))

        if text:
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            )
        else:
            button.setToolButtonStyle(
                Qt.ToolButtonStyle.ToolButtonIconOnly
            )

        button.setAutoRaise(True)
        button.setFixedHeight(60)
        self.buttons[button_id] = button

        return button

    def remove_button(self, button: PageButton):
        if self.buttons.get(button.button_id) is button:
            del self.buttons[button.button_id]
        for action in self.actions():
            if self.widgetForAction(action) is button:
                self.removeAction(action)
                action.deleteLater()
        button.hide()
        button.deleteLater()

    def update_all(self):
        self._update_widget_size(self.orientation())
        self.update()

    def is_button_id_exist(self, button_id: str) -> bool:
        return button_id in self.buttons

    def focus_button(self, button_id: str):
        if not self.is_button_id_exist(button_id):
            return

        self.buttons[button_id].click()
        self.buttons[button_id].setFocus()

class LauncherMainWindow(QMainWindow):
    def __init__(self, / ,app, parent: QWidget | None=None):
        super(LauncherMainWindow, self).__init__(parent)
        self.app = app
        self.widget_manager = app.widget_manager
        self.game_manager = app.game_manager

        # Main layout
        self.central = QStackedWidget()
        self.toolbar = ToolBar(self.app, self)

        # center message (will be deleted if launcher finished development)
        content = """Still digging!"""
        message = ("If you find an issue, you can report it in the main repository. "
                   "Suggestions are always welcome!")
        self.icon_label = QLabel()
        self.icon_label.setObjectName("icon_label")
        self.dev_info_box = QLabel(self.app.tr_text(content))
        self.dev_info_box.setObjectName("dev_info_box")
        self.dev_info_2 = QLabel(self.app.tr_text(message))
        self.dev_info_2.setObjectName("dev_info_message")
        self.version_label = QLabel(self.app.tr_text(
            "Current version: {version}", version=self.app.launcher_version
        ))
        self.version_label.setObjectName("version_label")
        self.repo_url_label = QLabel(
            f'<a href="{MAIN_REPO_URL}">{self.app.tr_text("Main repo")}</a>'
        )
        self.repo_url_label.setObjectName("repo_url_label")
        self.repo_url_label.setOpenExternalLinks(True)

        if Path(self.app.resources_dir, "pictures", "in_progress.png").exists():
            image = QPixmap(Path(self.app.resources_dir, "pictures", "in_progress.png"))
            self.icon_label.setPixmap(image.scaled(300, 300))
        else:
            self.icon_label.setText(self.app.tr_text("Ouch. The icon is missing."))

        # Dialog
        self.download_dialog = ProgressDialog(self)
        self.app.apply_qss(Path("progress_dialog.qss"), self.download_dialog.setStyleSheet)
        self.download_dialog.setWindowTitle(self.app.tr_text("Downloads"))

        # Homepage
        if not self.app.debug:
            self.home_page = QWidget()
            self.home_layout = QVBoxLayout(self.home_page)
            self.home_layout.addStretch()
            self.home_layout.addWidget(self.icon_label, alignment=Qt.AlignmentFlag.AlignCenter)
            self.home_layout.addWidget(self.dev_info_box, alignment=Qt.AlignmentFlag.AlignHCenter)
            self.home_layout.addWidget(self.dev_info_2, alignment=Qt.AlignmentFlag.AlignHCenter)
            self.home_layout.addWidget(self.version_label, alignment=Qt.AlignmentFlag.AlignHCenter)
            self.home_layout.addWidget(self.repo_url_label, alignment=Qt.AlignmentFlag.AlignHCenter)
            self.home_layout.addStretch()
        else:
            self.home_page = Homepage(app=self.app)

        if self.app.debug:
            # test page
            self.test_page = TestPage(
                app=self.app,
                parent=self,
                widget_manager=self.app.widget_manager
            )

        self.launch_profile_page = LaunchProfilePage(
            app=self.app,
            parent=self,
        )

        # Account page
        self.account_page = AccountPage(self.app, self)

        # Profile page
        self.create_profile_page = CreateProfilePage(self.app, self)

        # Profile management page
        self.manage_profile_page = ManageProfilePage(self.app, self)

        # Settings page
        self.settings_page = SettingsPage(self.app, self)

        # Add page
        self.central.addWidget(self.home_page)
        if self.app.debug:
            self.central.addWidget(self.test_page)
        self.central.addWidget(self.account_page)
        self.central.addWidget(self.settings_page)
        self.central.addWidget(self.create_profile_page)
        self.central.addWidget(self.manage_profile_page)
        self.central.addWidget(self.launch_profile_page)

        # Bind toolbar and center widget
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, self.toolbar)
        self.setCentralWidget(self.central)

        # Apply qss
        self.app.apply_qss(Path("toolbar.qss"), self.toolbar.setStyleSheet)

        # Toolbar

        # Test Window btn
        if self.app.debug:
            self.open_test_page = self.toolbar.add_button("launcher.pagebutton.tests"," Tests")
            self.app.set_reloadable_toolbutton_icon(
                self.open_test_page,
                Path(self.app.icon_dir, "debug.png"),
            )
            self.open_test_page.setObjectName("open_test_page")

        # Launch profile btn
        self.open_launch_profile_page = self.toolbar.add_button("launcher.pagebutton.launch_profile", "Launch Profile",
                                                                icon=self.app.get_icon(Path(self.app.icon_dir, "profile_default.png"), True))

        # Home btn
        self.home_button = self.toolbar.add_button("launcher.pagebutton.home"," Home")
        self.app.set_reloadable_toolbutton_icon(
            self.home_button,
            Path(self.app.icon_dir, "home.png"),
        )

        # Settings btn (will be moved to the bottom of the toolbar)
        self.open_settings_page = self.toolbar.add_button("launcher.pagebutton.settings"," Settings")
        self.app.set_reloadable_toolbutton_icon(
            self.open_settings_page,
            Path(self.app.icon_dir, "settings.png"),
        )

        # Account btn (will be moved to the bottom (or last one item) of the toolbar
        self.open_account_page = self.toolbar.add_button("launcher.pagebutton.account"," Accounts", icon=self.app.get_icon(Path(self.app.icon_dir, "head.png"), True))
        self.account_page.set_related_button(self.open_account_page) # AccountPage require this to set button icon to
        # current account's avatar

        # Profile btn
        self.open_create_profile_page = self.toolbar.add_button("launcher.pagebutton.create_profile","Create Profile")
        self.app.set_reloadable_toolbutton_icon(
            self.open_create_profile_page,
            Path(self.app.icon_dir, "add.png"),
        )

        # manage profile
        self.open_manage_profile_page = self.toolbar.add_button(
            "launcher.pagebutton.manage_profile",
            " Manage Profiles",
            icon=self.app.get_icon(Path(self.app.icon_dir, "profile_edit.png"), True),
        )

        # Bind tool buttons
        self.toolbar.addWidget(self.home_button)
        if self.app.debug:
            self.toolbar.addWidget(self.open_test_page)
        self.toolbar.addWidget(self.open_create_profile_page)
        self.toolbar.addWidget(self.open_launch_profile_page)
        self.toolbar.addWidget(self.open_manage_profile_page)
        self.toolbar.setMovable(True)
        self.toolbar.setFloatable(False)
        self.toolbar.setAllowedAreas(Qt.ToolBarArea.AllToolBarAreas)

        self.toolbar.addWidget(self.toolbar.spacer)
        self.toolbar.addSeparator()
        self.toolbar.addWidget(self.open_settings_page)
        self.toolbar.addWidget(self.open_account_page)

        # Bind page-related button click event
        self.bind_page_button(self.home_button, self.home_page)

        if self.app.debug:
            self.bind_page_button(self.open_test_page, self.test_page)

        self.bind_page_button(self.open_launch_profile_page, self.launch_profile_page)
        self.bind_page_button(self.open_settings_page, self.settings_page)
        self.bind_page_button(self.open_account_page, self.account_page)
        self.bind_page_button(self.open_create_profile_page, self.create_profile_page)
        self.bind_page_button(self.open_manage_profile_page, self.manage_profile_page)

        # Apply page bar settings
        self.apply_page_bar_settings()
        self.apply_stacked_page()
        self.toolbar.position_changed.connect(self.save_page_bar_position)

        # Bind signal event
        self.bind_event()

        self.app.i18n.language_changed.connect(self.retranslate_ui)
        self.retranslate_ui()

    def retranslate_ui(self, *_args):
        tr = self.app.tr_text
        self.dev_info_box.setText(tr("Still digging!"))
        self.dev_info_2.setText(tr(
            "If you find an issue, you can report it in the main repository. "
            "Suggestions are always welcome!"
        ))
        self.version_label.setText(
            tr("Current version: {version}", version=self.app.launcher_version)
        )
        self.repo_url_label.setText(
            f'<a href="{MAIN_REPO_URL}">{tr("Main repo")}</a>'
        )
        self.home_button.setText(" " + tr("Home"))
        self.open_launch_profile_page.setText(" " + tr("Launch Profile"))
        self.open_settings_page.setText(" " + tr("Settings"))
        self.open_account_page.setText(" " + tr("Accounts"))
        self.open_create_profile_page.setText(" " + tr("Create Profile"))
        self.open_manage_profile_page.setText(" " + tr("Manage Profiles"))
        if self.app.debug:
            self.open_test_page.setText(" " + tr("Tests"))
        self.toolbar.update_all()

    @Slot(object)
    def ask_request(self, context: AskForRequest):
        if not context.use_plain_text:
            msg = QMessageBox.question(
                self,
                context.title,
                context.message,
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            result = msg == QMessageBox.StandardButton.Yes
        else:
            result = ask_yes_no_with_plain_text(
                self,
                context.title,
                context.message,
                context.details,
            )

        if result:
            context.result_queue.put(True)
        else:
            context.result_queue.put(False)

        context.wait_event.set()

    @Slot(object)
    def ask_for_path(self, context: SelectPathRequest):
        path, _ = QFileDialog.getOpenFileName(
            self,
            context.title,
            "",
            context.filter,
        )

        context.result_queue.put(path)

        context.wait_event.set()

    @Slot(dict)
    def show_and_print_error(self, context: dict):
        error = context.get("error", None)
        title = context.get("title", self.app.tr_text("Error"))
        message = context.get("message", self.app.tr_text("No content"))

        if isinstance(error, list):
            self.app.logger.error("".join(error))
        elif isinstance(error, str):
            self.app.logger.error(error)
        elif isinstance(error, Exception):
            self.app.logger.exception(error)

        messagebox.error(
            self,
            title,
            message=message
        )

    @Slot(object)
    def enable_widget(self, widget):
        widget.setEnabled(True)

    @Slot(object)
    def disable_widget(self, widget):
        widget.setDisabled(True)

    @Slot(str)
    def show_error(self, message):
        messagebox.error(self, self.app.tr_text("Error"), message=message)

    @Slot(str)
    def show_warning(self, widget):
        messagebox.warning(self, self.app.tr_text("Warning"), message=widget)

    @Slot(str)
    def show_info(self, widget):
        messagebox.info(self, self.app.tr_text("Info"), message=widget)

    @Slot(dict)
    def show_plain_error_text(self, data):
        message = data.get("message")
        content = data.get("content")
        messagebox.error_with_plain_text(
            self,
            self.app.tr_text("Error"),
            message=message,
            content=content,
        )

    def set_current_page(self, page: QWidget, related_button: PageButton, *, persist=True):
        if self.central.indexOf(page) < 0:
            raise ValueError("Page is not registered")
        self.central.setCurrentWidget(page)
        related_button.setChecked(True)
        related_button.setFocus()
        if not persist:
            return
        self._pending_page_button = None

        try:
            settings = self.app.settings_manager.get("page-bar", PageBarSettings).model_dump()
            settings["last_focused_page"] = related_button.button_id
            self.app.settings_manager.set("page-bar", settings)
            self.app.settings_manager.save()
        except Exception as e:
            self.app.logger.exception(e)

    def bind_event(self):
        download_signal = self.widget_manager.download_signal
        widget_signal = self.widget_manager.signal

        download_signal.started.connect(
            self.download_dialog.add_task,
            Qt.ConnectionType.QueuedConnection,
        )
        download_signal.progress.connect(
            self.download_dialog.update_task,
            Qt.ConnectionType.QueuedConnection,
        )
        download_signal.finished.connect(
            self.download_dialog.finish_task,
            Qt.ConnectionType.QueuedConnection,
        )
        download_signal.failed.connect(
            self.download_dialog.fail_task,
            Qt.ConnectionType.QueuedConnection,
        )
        download_signal.removed.connect(
            self.download_dialog.remove_task,
            Qt.ConnectionType.QueuedConnection,
        )

        widget_signal.show_error_message.connect(
            self.show_error,
            Qt.ConnectionType.QueuedConnection,
        )
        
        widget_signal.show_warning_message.connect(
            self.show_warning,
            Qt.ConnectionType.QueuedConnection,
        )

        widget_signal.show_info_message.connect(
            self.show_info,
            Qt.ConnectionType.QueuedConnection,
        )

        widget_signal.show_plain_error_text.connect(
            self.show_plain_error_text,
            Qt.ConnectionType.QueuedConnection,
        )

        widget_signal.show_and_print_error_message.connect(
            self.show_and_print_error,
            Qt.ConnectionType.QueuedConnection,
        )

        widget_signal.enable_widget.connect(
            self.enable_widget,
            Qt.ConnectionType.QueuedConnection,
        )

        widget_signal.disable_widget.connect(
            self.disable_widget,
            Qt.ConnectionType.QueuedConnection,
        )

        widget_signal.askyesno.connect(
            self.ask_request
        )

        widget_signal.ask_for_path.connect(
            self.ask_for_path
        )

        self.add_mac_os_about_menu()

    def add_mac_os_about_menu(self) -> None:
        if sys.platform != "darwin" or hasattr(self, "_mac_os_about_dialog"):
            return

        tr = self.app.tr_text
        title = f"{tr('About')} {LAUNCHER_NAME}"
        version = escape(tr("Version: {version}", version=LAUNCHER_VERSION))
        description = escape(LAUNCHER_DESCRIPTION.strip()).replace("\n", "<br>")

        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setTextFormat(Qt.TextFormat.RichText)

        dialog.setText(
            f"<b>{escape(LAUNCHER_NAME)}</b><br>{version}<br><br>"
            f'{description}<br><br><a href="{escape(MAIN_REPO_URL)}">'
            f"{escape(tr('Main repo'))}</a>"
        )
        dialog.setStandardButtons(QMessageBox.StandardButton.Ok)
        dialog.setWindowModality(Qt.WindowModality.NonModal)

        # Add app icon to dialog
        icon_path = self.app.icon_dir / "apple-app-icon-default.png"
        if not icon_path.is_file():
            icon_path = self.app.icon_path
        icon = QIcon(str(icon_path))
        if not icon.isNull():
            dialog.setWindowIcon(icon)
            dialog.setIconPixmap(icon.pixmap(QSize(128, 128)))
        self._mac_os_about_dialog = dialog

        def show_about() -> None:
            dialog.show()
            dialog.raise_()
            dialog.activateWindow()

        menu_bar = self.menuBar()
        menu_bar.setNativeMenuBar(True)
        help_menu = menu_bar.addMenu(tr("About"))
        about_action = QAction(title, self)
        about_action.setMenuRole(QAction.MenuRole.AboutRole)
        about_action.triggered.connect(show_about)
        help_menu.addAction(about_action)

    def register_plugin_apis(self, plugin_manager):
        plugin_manager.register_api("launcher.window.add_page_button", self.plugin_add_page)
        plugin_manager.register_api("launcher.window.add_toolbar_button", self.toolbar.add_button)
        plugin_manager.register_api("launcher.window.add_page", self.plugin_add_page)
        plugin_manager.register_api("launcher.window.replace_homepage", self.plugin_replace_homepage)
        plugin_manager.register_api("launcher.ui.confirm", self.plugin_confirm)
        plugin_manager.register_api("launcher.ui.prompt_text", self.plugin_prompt_text)
        plugin_manager.register_api("launcher.ui.select_file", self.plugin_select_file)
        plugin_manager.register_api("launcher.ui.select_directory", self.plugin_select_directory)
        self.manage_profile_page.register_plugin_apis(plugin_manager)

    def plugin_replace_homepage(self, page: QWidget):
        self._check_plugin_gui_thread()
        if self.central.indexOf(page) >= 0:
            raise ValueError("Homepage must be a new widget.")
        if not hasattr(self, "_plugin_homepages"):
            self._original_homepage = self.home_page
            self._plugin_homepages = []
        previous = self.home_page
        self.central.addWidget(page)
        self._plugin_homepages.append(page)
        self.home_page = page
        if self.central.currentWidget() is previous:
            self.central.setCurrentWidget(page)
        removed = False

        def restore():
            nonlocal removed
            self._check_plugin_gui_thread()
            if removed:
                return
            removed = True
            self._plugin_homepages.remove(page)
            self.home_page = (self._plugin_homepages[-1] if self._plugin_homepages
                              else self._original_homepage)
            if self.central.currentWidget() is page:
                self.central.setCurrentWidget(self.home_page)
            self.central.removeWidget(page)
            page.hide()
            page.deleteLater()

        return restore

    def plugin_add_page(self, button_id: str, title: str, page: QWidget, icon: QIcon = None):
        self._check_plugin_gui_thread()
        if self.central.indexOf(page) >= 0:
            raise ValueError("Page is already registered")
        button = self.toolbar.add_button(button_id, title, icon)
        button.setToolTip(title)
        self.central.addWidget(page)
        spacer_action = next(
            action for action in self.toolbar.actions()
            if self.toolbar.widgetForAction(action) is self.toolbar.spacer
        )
        self.toolbar.insertWidget(spacer_action, button)
        self.bind_page_button(button, page)
        self.toolbar.update_all()
        if getattr(self, "_pending_page_button", None) == button_id:
            self.set_current_page(page, button, persist=False)
            self._pending_page_button = None
        removed = False

        def remove():
            nonlocal removed
            self._check_plugin_gui_thread()

            if removed:
                return

            removed = True
            if self.central.currentWidget() is page:
                self.set_current_page(self.home_page, self.home_button)

            self.central.removeWidget(page)
            page.hide()
            self.toolbar.remove_button(button)
            page.deleteLater()

        return remove

    def _check_plugin_gui_thread(self):
        if QThread.currentThread() != self.thread():
            raise RuntimeError("Plugin GUI APIs must be called on the GUI thread.")

    def plugin_confirm(self, title: str, message: str) -> bool:
        self._check_plugin_gui_thread()
        dialog = QMessageBox(self)
        try:
            dialog.setWindowTitle(title)
            dialog.setTextFormat(Qt.TextFormat.PlainText)
            dialog.setText(message)
            dialog.setIcon(QMessageBox.Icon.Question)
            dialog.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            dialog.setDefaultButton(QMessageBox.StandardButton.No)
            return dialog.exec() == QMessageBox.StandardButton.Yes
        finally:
            dialog.deleteLater()

    def plugin_prompt_text(self, title: str, label: str, text: str = "") -> str | None:
        self._check_plugin_gui_thread()
        value, accepted = QInputDialog.getText(self, title, label, text=text)
        return value if accepted else None

    def plugin_select_file(self, title: str, directory: str = "", file_filter: str = "") -> Path | None:
        self._check_plugin_gui_thread()
        filename, _ = QFileDialog.getOpenFileName(self, title, directory, file_filter)
        return Path(filename) if filename else None

    def plugin_select_directory(self, title: str, directory: str = "") -> Path | None:
        self._check_plugin_gui_thread()
        selected = QFileDialog.getExistingDirectory(self, title, directory)
        return Path(selected) if selected else None

    def apply_page_bar_settings(self):
        """
        Apply page bar settings. (Such as page bar position)
        :return:
        """
        settings = self.app.settings_manager.get("page-bar", PageBarSettings)
        self.addToolBar(self.page_bar_areas[settings.page_bar_position], self.toolbar)
        self.toolbar.update_all()

    def apply_stacked_page(self):
        """
        Apply page bar settings. (Such as change focus page to last focused page)
        :return:
        """
        settings = self.app.settings_manager.get("page-bar", PageBarSettings)
        last_focused_page = settings.last_focused_page
        focus_button = self.home_button
        if settings.focus_at_after_restart:
            focus_button = self.toolbar.buttons.get(last_focused_page,
                                             self.home_button)

        self._pending_page_button = focus_button
        self.set_current_page(focus_button.page, focus_button, persist=False)

    page_bar_areas = {
        "left": Qt.ToolBarArea.LeftToolBarArea,
        "right": Qt.ToolBarArea.RightToolBarArea,
        "top": Qt.ToolBarArea.TopToolBarArea,
        "bottom": Qt.ToolBarArea.BottomToolBarArea,
    }

    def save_page_bar_position(self):
        if self.toolbar.isFloating():
            return
        area = self.toolBarArea(self.toolbar)
        position = next((name for name, value in self.page_bar_areas.items() if value == area), None)
        if position is None:
            return
        try:
            settings = self.app.settings_manager.get("page-bar", PageBarSettings).model_dump()
            if settings["page_bar_position"] == position:
                return
            settings["page_bar_position"] = position
            self.app.settings_manager.set("page-bar", settings)
            self.app.settings_manager.save()
        except Exception as error:
            self.app.logger.exception(error)

    def bind_page_button(self, button: PageButton, page: QWidget):
        button.page = page
        button.clicked.connect(lambda: self.set_current_page(
            self.home_page if button is self.home_button else button.page, button
        ))
