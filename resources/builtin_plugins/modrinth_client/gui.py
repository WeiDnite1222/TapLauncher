from typing import Iterable

from PySide6.QtCore import QDateTime, Qt, QTimeZone, Signal, Slot, QByteArray
from PySide6.QtGui import QIcon, QPixmap, QShowEvent
from PySide6.QtWidgets import QDialog, QVBoxLayout, QTabWidget, QWidget, QFormLayout, QComboBox, QLineEdit, QCheckBox, \
    QDateEdit, QTimeEdit, QDialogButtonBox, QHBoxLayout, QScrollArea, QPushButton, QFrame, QLabel, QStyle, QMessageBox

from core_lib.third_party.modrinth import PROJECT_TYPES
from manager.game import AvailableVersion
from manager.plugins import PluginContext
from manager.profile import ProfileDetail, ProfileEnvironment

from .client import ModrinthClient, ModrinthProjectSummary, ModrinthProjectVersion, ModrinthProjectCheckout


class ProjectItem(QWidget):
    def __init__(self, project: ModrinthProjectSummary,
                 no_mark: bool=False,
                 no_description: bool=False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.project = project

        layout = QHBoxLayout(self)
        self.icon_label = QLabel()

        # This will be replaced with the project icon
        # Get it via client.get_project_icon
        icon = self.style().standardIcon(QStyle.StandardPixmap.SP_FileIcon)

        self.icon_label.setPixmap(icon.pixmap(32, 32))

        title = QLabel(project.title)
        title.setTextFormat(Qt.TextFormat.PlainText)

        text_layout = QVBoxLayout()
        text_layout.addWidget(title)

        if not no_description:
            summary = QLabel(project.description)
            summary.setTextFormat(Qt.TextFormat.PlainText)
            summary.setWordWrap(True)
            text_layout.addWidget(summary)

        layout.addWidget(self.icon_label)
        layout.addLayout(text_layout, 1)
        if not no_mark:
            self.marked = QCheckBox()
            self.marked.setAccessibleDescription(project.title)
            layout.addWidget(self.marked)

    def set_icon(self, icon: QIcon | QPixmap):
        if not isinstance(icon, (QIcon, QPixmap)):
            raise ValueError("Invalid icon type")

        if isinstance(icon, QIcon):
            icon = icon.pixmap(32, 32)
        else:
            icon = icon.scaled(32, 32)

        self.icon_label.setPixmap(icon)

class ModrinthClientFilterDialog(QDialog):
    def __init__(self, client: "ModrinthClient",
                 parent=None,
                 ignore_filters: list[str] | None = None,
                 *, filters: dict[str, str | bool | int] | None = None):
        super().__init__(parent)
        self.client = client
        tr = self.tr
        self.setWindowTitle(tr("Apply filter to search result"))

        layout = QVBoxLayout(self)
        tabs = QTabWidget()
        general = QWidget()
        advanced = QWidget()
        general_form = QFormLayout(general)
        advanced_form = QFormLayout(advanced)
        tabs.addTab(general, tr("General"))
        tabs.addTab(advanced, tr("Advanced"))
        layout.addWidget(tabs)

        self._combos: dict[str, QComboBox] = {}
        self._inputs: dict[str, QLineEdit] = {}
        self._checkboxes: dict[str, QCheckBox] = {}
        self._timestamps: dict[str, tuple[QCheckBox, QDateEdit, QTimeEdit]] = {}

        # Apply filters
        filter_options = self.client.get_filter_options()
        for filter_id, option in filter_options.items():
            if filter_id in ignore_filters:
                continue

            label = option["label"]

            if option.get("checkbox", False):
                check_box = QCheckBox(tr(label))
                check_box.setTristate(True)
                check_box.setToolTip(tr("Mixed means any, checked means yes, and unchecked means no."))
                self._checkboxes[filter_id] = check_box
                general_form.addRow(check_box)
            elif "choices" in option:
                self._add_combo(
                    general_form, filter_id, label, option["choices"],
                    editable=option.get("editable", False),
                )

        advanced_filter_options = self.client.get_advanced_filter_options()
        for filter_id, option in advanced_filter_options.items():
            label = option["label"]

            if option.get("useTimestamp"):
                self._add_timestamp(advanced_form, filter_id, label)
                continue

            placeholder = option['placeholder']
            field = QLineEdit()
            field.setPlaceholderText(tr(placeholder) if placeholder else "")
            self._inputs[filter_id] = field
            advanced_form.addRow(tr(label), field)

        # Apply side filters (This may be useless and may be deleted in the future)
        side_filter_options = self.client.get_side_filter_options()
        for filter_id, option in side_filter_options.items():
            self._add_combo(advanced_form, filter_id, tr(option["label"]), option["choices"])

        self._restore_filters(filters or {})

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        )
        buttons.button(QDialogButtonBox.StandardButton.Ok).setText(tr("Apply"))
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.client.versions_updated.connect(self._update_version_choices)
        self.client.refresh_version_list()


    @Slot(list)
    def _update_version_choices(self, versions: list[AvailableVersion]) -> None:
        combo = self._combos["versions"]
        selected = combo.currentData()
        combo.clear()
        combo.addItem(self.tr("Any"), "")
        for version in versions:
            combo.addItem(self.tr(version.display_name), version.id)
        combo.setCurrentIndex(max(0, combo.findData(selected)))

    def _add_combo(
        self, form: QFormLayout, key: str, label: str,
        choices: Iterable[tuple[str, str]], *, editable: bool = False,
    ) -> None:
        combo = QComboBox()
        combo.setEditable(editable)

        if editable:
            combo.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
            combo.lineEdit().setPlaceholderText(self.tr("Any"))

        combo.addItem("" if editable else self.tr("Any"), "")
        for text, value in choices:
            combo.addItem(value if editable else self.tr(text), value)

        self._combos[key] = combo
        form.addRow(self.tr(label), combo)

    def _add_timestamp(self, form: QFormLayout, key: str, label: str) -> None:
        now = QDateTime.currentDateTimeUtc()
        date_edit = QDateEdit(now.date())
        date_edit.setDisplayFormat("yyyy-MM-dd")
        date_edit.setCalendarPopup(True)
        date_edit.setAccessibleName(self.tr("{label} date (UTC)").format(label=self.tr(label)))
        date_edit.setEnabled(False)
        time_edit = QTimeEdit(now.time())
        time_edit.setDisplayFormat("HH:mm:ss")
        time_edit.setAccessibleName(self.tr("{label} time (UTC)").format(label=self.tr(label)))
        time_edit.setEnabled(False)

        enabled = QCheckBox(self.tr("Use"))
        enabled.setAccessibleName(self.tr("Filter by {label}").format(label=self.tr(label)))
        enabled.toggled.connect(date_edit.setEnabled)
        enabled.toggled.connect(time_edit.setEnabled)

        row = QHBoxLayout()
        row.addWidget(enabled)
        row.addWidget(date_edit)
        row.addWidget(time_edit)
        form.addRow(self.tr("{label} (UTC)").format(label=self.tr(label)), row)
        self._timestamps[key] = enabled, date_edit, time_edit

    def _restore_filters(self, filters: dict[str, str | bool | int]) -> None:
        for key, combo in self._combos.items():
            value = filters.get(key, "")
            if combo.isEditable():
                combo.setEditText(str(value))
            else:
                index = combo.findData(value)
                if key == "versions" and value and index < 0:
                    # Keep the applied filter available while the worker loads its label.
                    combo.addItem(str(value), value)
                    index = combo.count() - 1
                combo.setCurrentIndex(max(0, index))
        for key, field in self._inputs.items():
            field.setText(str(filters.get(key, "")))

        states = {
            True: Qt.CheckState.Checked,
            False: Qt.CheckState.Unchecked,
        }
        for key, check_box in self._checkboxes.items():
            check_box.setCheckState(states.get(filters.get(key), Qt.CheckState.PartiallyChecked))

        utc = QTimeZone.utc()
        for key, (enabled, date_edit, time_edit) in self._timestamps.items():
            enabled.setChecked(False)
            try:
                seconds = int(str(filters.get(key, "")))
            except ValueError:
                continue
            minimum = QDateTime(date_edit.minimumDate(), time_edit.minimumTime(), utc)
            maximum = QDateTime(date_edit.maximumDate(), time_edit.maximumTime(), utc)
            if minimum.toSecsSinceEpoch() <= seconds <= maximum.toSecsSinceEpoch():
                timestamp = QDateTime.fromSecsSinceEpoch(seconds, utc)
                date_edit.setDate(timestamp.date())
                time_edit.setTime(timestamp.time())
                enabled.setChecked(True)

    def selected_filters(self) -> dict[str, str | bool | int]:
        filters: dict[str, str | bool | int] = {}
        for key, combo in self._combos.items():
            value = combo.currentText().strip() if combo.isEditable() else combo.currentData()
            if value:
                filters[key] = value

        for key, field in self._inputs.items():
            value = field.text().strip()
            if value:
                filters[key] = value

        for key, check_box in self._checkboxes.items():
            state = check_box.checkState()
            if state != Qt.CheckState.PartiallyChecked:
                filters[key] = state == Qt.CheckState.Checked

        utc = QTimeZone.utc()
        for key, (enabled, date_edit, time_edit) in self._timestamps.items():
            if enabled.isChecked():
                timestamp = QDateTime(date_edit.date(), time_edit.time(), utc)
                filters[key] = timestamp.toSecsSinceEpoch()

        return filters

class CheckoutProjectDialog(QDialog):
    def __init__(self,client: ModrinthClient,
                 checkouts: list[ModrinthProjectSummary],
                 profile_env: ProfileEnvironment,
                 parent: QWidget | None=None):
        super().__init__(parent)
        self.client = client
        self.checkouts = checkouts
        self.profile_env = profile_env
        self.version_selectors: dict[str, QComboBox] = {}

        self.setWindowTitle("Checkout Project(s)")
        self.resize(400, 300)
        layout = QVBoxLayout(self)

        project_scroll = QScrollArea()
        project_scroll.setWidgetResizable(True)
        project_scroll.setFrameShape(QFrame.Shape.StyledPanel)

        project_list = QWidget()
        self.project_list_layout = QVBoxLayout(project_list)
        self.project_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        project_scroll.setWidget(project_list)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
        )
        self.apply_button = buttons.button(QDialogButtonBox.StandardButton.Ok)
        self.apply_button.setText("Apply")
        self.apply_button.setEnabled(False)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout.addWidget(project_scroll)
        layout.addWidget(buttons)

        self.client.project_icon_loaded.connect(self._update_project_icon)
        self.client.project_versions_completed.connect(self._update_project_versions)
        self.client.project_versions_failed.connect(self._show_version_error)
        self.load_projects()

    def load_projects(self):
        for project in self.checkouts:
            item = ProjectItem(project, no_mark=True, no_description=True)
            row = QWidget()
            layout = QVBoxLayout(row)
            layout.addWidget(item)

            # Create loading placeholder
            selector = QComboBox()
            selector.setAccessibleName(project.title)
            selector.setPlaceholderText(self.tr("Loading versions…"))
            selector.setEnabled(False)
            self.version_selectors[project.project_id] = selector
            layout.addWidget(selector)
            self.project_list_layout.addWidget(row)

            # Request project icon and versions
            if project.icon_url:
                self.client.request_project_icon.emit(project.icon_url)

            self.client.get_project_versions(project, self.profile_env)

    @Slot(object, str, object, int)
    def _update_project_versions(
        self, environment: ProfileEnvironment, project_id: str,
        versions: tuple[ModrinthProjectVersion, ...],
        default_index: int,
    ) -> None:
        if environment != self.profile_env or project_id not in self.version_selectors:
            return

        selector = self.version_selectors[project_id]
        selector.clear() # Cleanup placeholder
        selector.setToolTip("")
        selector.setPlaceholderText(self.tr("No compatible versions"))

        for version in versions:
            label = version.label
            selector.addItem(label, version.version_id)

        selector.setCurrentIndex(default_index)
        selector.setEnabled(bool(versions))
        self.apply_button.setEnabled(all(combo.count() for combo in self.version_selectors.values()))

    def generate_checkout(self) -> list[ModrinthProjectCheckout]:
        lst: list[ModrinthProjectCheckout] = []
        for project in self.checkouts:
            selector = self.version_selectors[project.project_id]

            if not selector:
                self.client.ctx.logger.warning("No selector found for project %s", project.project_id)
                continue

            checkout = ModrinthProjectCheckout(
                project_type=project.project_type,
                project_id=project.project_id,
                version_id=selector.currentData(),
            )
            lst.append(checkout)

        return lst

    @Slot(object, str, str)
    def _show_version_error(
        self, environment: ProfileEnvironment, project_id: str, message: str,
    ) -> None:
        if environment != self.profile_env or project_id not in self.version_selectors:
            return
        selector = self.version_selectors[project_id]
        selector.clear()
        selector.setPlaceholderText(self.tr("Unable to load versions"))
        selector.setToolTip(message)
        selector.setEnabled(False)
        self.apply_button.setEnabled(False)

    @Slot(str, bytes)
    def _update_project_icon(self, icon_url: str, data: bytes) -> None:
        pixmap = QPixmap()
        if not pixmap.loadFromData(QByteArray(data)):
            return

        for item in self.findChildren(ProjectItem):
            if item.project.icon_url == icon_url:
                item.set_icon(pixmap)

class ModrinthClientPage(QWidget):
    filter_requested = Signal()
    checkout_requested = Signal(list)

    def __init__(self, ctx: PluginContext, client: ModrinthClient):
        super().__init__()
        self.client = client
        self.ctx = ctx
        tr = self.tr

        self._profile: ProfileDetail | None = None
        self.search_filters: dict[str, str | bool | int] = {}
        self._marked_projects: dict[str, ModrinthProjectSummary] = {}

        layout = QVBoxLayout(self)

        search_controls = QHBoxLayout()

        self.project_type_combo = QComboBox()
        filter_options = self.client.get_filter_options()

        # Make project type can select outside the filter dialog
        if "project_type" in filter_options.keys():
            value = filter_options["project_type"]
            editable = value.get("editable", False)
            for text, value in value["choices"]:
                self.project_type_combo.addItem(value if editable else self.tr(text), value)

            # pop it up to prevent duplicate
            filter_options.pop("project_type")
        else:
            self.ctx.logger.warning("Project type filter not found in filter options")

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText(tr("Type a mod name here"))
        self.search_input.setAccessibleName(tr("Project name"))
        self.search_button = QPushButton(tr("Search"))
        self.filter_button = QPushButton(tr("Filter"))
        search_controls.addWidget(self.project_type_combo)
        search_controls.addWidget(self.search_input, 1)
        search_controls.addWidget(self.search_button)
        search_controls.addWidget(self.filter_button)
        layout.addLayout(search_controls)

        project_scroll = QScrollArea()
        project_scroll.setWidgetResizable(True)
        project_scroll.setFrameShape(QFrame.Shape.StyledPanel)

        project_list = QWidget()
        self.project_list_layout = QVBoxLayout(project_list)
        self.project_list_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.project_checks: dict[str, QCheckBox] = {}
        project_scroll.setWidget(project_list)
        layout.addWidget(project_scroll, 1)

        actions = QHBoxLayout()
        self.previous_page_button = QPushButton("<")
        self.checkout_button = QPushButton(tr("Checkout marked project(s)"))
        self.discard_button = QPushButton(tr("Discard project(s)"))
        self.next_page_button = QPushButton(">")
        actions.addStretch()
        actions.addWidget(self.previous_page_button)
        actions.addWidget(self.discard_button, 1)
        actions.addWidget(self.checkout_button, 1)
        actions.addWidget(self.next_page_button)
        layout.addLayout(actions)

        # Page control
        self._page_size = 10
        self._offset = 0
        self._total_hits = 0
        self._active_query = ""
        self._active_filters: dict[str, str | bool | int] = {}
        self._pending_search: tuple[str, dict[str, str | bool | int], int] | None = None # query, filters, offset

        # Event handlers
        self.project_type_combo.currentIndexChanged.connect(lambda _: self._apply_filters())
        self.search_button.clicked.connect(self._request_search)
        self.search_input.returnPressed.connect(self._request_search)
        self.filter_button.clicked.connect(self.filter_requested.emit)
        self.filter_requested.connect(self._open_filter_dialog)
        self.checkout_button.clicked.connect(self._start_checkout_dialog)
        self.discard_button.clicked.connect(self._discard_marks)

        self._update_mark_actions()

        self.client.search_completed.connect(self._update_search_results)
        self.client.project_icon_loaded.connect(self._update_project_icon)
        self.client.search_failed.connect(self._handle_search_failure)

        self.previous_page_button.clicked.connect(lambda: self._change_page(-1))
        self.next_page_button.clicked.connect(lambda: self._change_page(1))
        self._update_page_buttons()

    def _update_project_icon(self, icon_url: str, data: bytes) -> None:
        pixmap = QPixmap()
        if not pixmap.loadFromData(QByteArray(data)):
            self.ctx.logger.warning("Failed to decode project icon: %s", icon_url)
            return

        # Apply to related project
        layout = self.project_list_layout
        for index in range(layout.count()):
            widget = layout.itemAt(index).widget()
            if isinstance(widget, ProjectItem) and widget.project.icon_url == icon_url:
                widget.set_icon(pixmap)

    def _update_search_results(self, projects: list[ModrinthProjectSummary], total_hits: int) -> None:
        if self._pending_search is None:
            return

        self._active_query, self._active_filters, self._offset = self._pending_search
        self._pending_search = None
        self._total_hits = total_hits

        self._clean_projects()
        for project in projects:
            self._add_project(project)
            if project.icon_url:
                self.client.request_project_icon.emit(project.icon_url)

        self._update_page_buttons()
        self._update_mark_actions()

    def _handle_search_failure(self, message: str) -> None:
        self._pending_search = None
        self._update_page_buttons()
        self.ctx.show_error(message)

    def _clean_projects(self, layout=None):
        layout = layout if layout else self.project_list_layout
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()
            elif item.layout() is not None:
                self._clean_projects(item.layout())

        self.project_checks.clear()

    def _add_project(
        self, project: ModrinthProjectSummary,
    ) -> None:
        item = ProjectItem(project)

        if project.project_id in self._marked_projects:
            self._marked_projects[project.project_id] = project
            item.marked.setChecked(True)

        item.marked.toggled.connect(lambda checked: self._set_project_marked(project, checked))
        self.project_checks[project.project_id] = item.marked
        self.project_list_layout.addWidget(item)

    def _set_project_marked(self, project: ModrinthProjectSummary, checked: bool) -> None:
        if checked:
            self._marked_projects[project.project_id] = project
        else:
            self._marked_projects.pop(project.project_id, None)

        self._update_mark_actions()

    def _open_filter_dialog(self) -> None:
        dialog = ModrinthClientFilterDialog(self.client, self,
                                            filters=self.search_filters,
                                            ignore_filters=["project_type"]) # ignore it because it already in client page
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.accepted.connect(lambda: self._apply_filters(dialog))
        dialog.open()

    def _apply_filters(self, dialog: ModrinthClientFilterDialog | None=None) -> None:
        # Apply project type filter
        selected_project_type = self.project_type_combo.currentData()
        search_filters = dialog.selected_filters() if dialog else self.search_filters

        # Update search filters if is called by project type combo changed event
        if selected_project_type:
            search_filters["project_type"] = selected_project_type

        self.search_filters = search_filters
        self.ctx.logger.debug("Filters applied: %s", self.search_filters)

        # Disable project type combo if "all project type" filter is selected
        should_enable = "all_project_types" not in search_filters
        self.project_type_combo.setEnabled(should_enable)
        self.project_type_combo.setToolTip(
            "Project type filter is disabled when 'All project types' is selected." if not should_enable else ""
        )

        # Update search list if search filters are changed
        if len(search_filters) > 0:
            self._request_search()

    def _request_search(self) -> None:
        filters = self.search_filters.copy()
        project_type = self.project_type_combo.currentData()

        # Make loader auto filter working (only when "project_type" is selected)
        if project_type and "all_project_types" not in filters:
            filters["project_type"] = project_type

        self._search_page(self.search_input.text().strip(), filters, 0)

    def _request_checkout(self) -> None:
        self.checkout_requested.emit(list(self._marked_projects))

    def _start_checkout_dialog(self) -> None:
        checkouts = list(self._marked_projects.values())
        if not checkouts:
            return

        environment = self.client.profile_environment
        if environment is None:
            self.ctx.show_error(self.tr("Unable to resolve the selected profile."))
            return

        dialog = CheckoutProjectDialog(self.client, checkouts, environment, self)
        dialog.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        dialog.accepted.connect(lambda: self._start_checkout(dialog))
        dialog.open()

    def _start_checkout(self, dialog: CheckoutProjectDialog | None):
        if not isinstance(dialog, CheckoutProjectDialog):
            return

        checkouts = dialog.generate_checkout()
        if not checkouts:
            return

        self.client.request_checkout.emit(checkouts, self.client.profile_environment)

    def _discard_marks(self) -> None:
        if QMessageBox.question(
                self, self.tr("Discard Marks"), self.tr("Clear all marked projects?"),
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
        ) != QMessageBox.StandardButton.Yes:
            return

        self._marked_projects.clear()
        for checkbox in self.project_checks.values():
            checkbox.setChecked(False)
        self._update_mark_actions()

    def _update_mark_actions(self) -> None:
        has_marks = bool(self._marked_projects)
        self.checkout_button.setEnabled(has_marks)
        self.discard_button.setEnabled(has_marks)

    def _change_page(self, direction: int) -> None:
        offset = self._offset + direction * self._page_size
        if self._pending_search is None and 0 <= offset < self._total_hits:
            self._search_page(self._active_query, self._active_filters, offset)

    def _search_page(
            self, query: str, filters: dict[str, str | bool | int], offset: int,
    ) -> None:
        self._pending_search = (query, filters.copy(), offset)
        self._update_page_buttons()
        self.client.search(query, filters, offset=offset)

    def _update_page_buttons(self) -> None:
        ready = self._pending_search is None
        self.previous_page_button.setEnabled(ready and self._offset > 0)
        self.next_page_button.setEnabled(
            ready and self._offset + self._page_size < self._total_hits
        )

    def profile_changed(self, profile: ProfileDetail | None) -> None:
        self._profile = profile
        if self.isVisible():
            self._refresh_profile_search()

            # Also reset checkouts
            self._marked_projects.clear()

    def _refresh_profile_search(self) -> None:
        self.client.set_profile(self._profile)
        self._request_search()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        self._refresh_profile_search()
