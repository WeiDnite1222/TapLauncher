import hashlib
import importlib.util
import sys
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt, QByteArray, QBuffer, QIODevice
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import QApplication

from resources.builtin_plugins.modrinth_client import client

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "test_modrinth_plugin", ROOT / "launcherDir/plugins/modrinth/__init__.py",
    submodule_search_locations=[str(ROOT / "launcherDir/plugins/modrinth")],
)
PACKAGE = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = PACKAGE
SPEC.loader.exec_module(PACKAGE)
from test_modrinth_plugin import client as api
from test_modrinth_plugin import page as api_page
from test_modrinth_plugin.page import ModrinthDialog


def mod_file(name, data=b"mod"):
    return api.ModFile(name, "v1", name + ".jar", "https://cdn.modrinth.com/" + name,
                       "sha512", hashlib.sha512(data).hexdigest(), len(data))


@pytest.mark.parametrize("failure", [None, "corrupt", "cancel"])
def test_parallel_install_verifies_all_before_commit(tmp_path, monkeypatch, failure):
    client = client.ModrinthClient()
    barrier = Barrier(2)
    progress = []

    class Response:
        status_code = 200

        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def raise_for_status(self):
            pass

        def iter_content(self, _size):
            # Both transfers must start before either can finish.
            barrier.wait(timeout=5)
            if failure == "cancel":
                client.cancel.set()
            yield b"bad" if failure == "corrupt" else b"mod"

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            pass

        def get(self, *_args, **_kwargs):
            return Response()

    monkeypatch.setattr(api.requests, "Session", Session)
    files = [mod_file("one"), mod_file("two")]
    try:
        if failure:
            with pytest.raises(api.Cancelled if failure == "cancel" else ValueError):
                client.install(files, tmp_path)
            assert list(tmp_path.iterdir()) == []
        else:
            assert client.install(files, tmp_path, lambda done, total, name: progress.append((done, total))) == 2
            assert (tmp_path / "one.jar").read_bytes() == b"mod"
            assert (tmp_path / "two.jar").read_bytes() == b"mod"
            assert progress[-1] == (6, 6)
            assert progress == sorted(progress)
            assert client.install(files, tmp_path) == 2  # Existing verified files need no request.
    finally:
        client.close()


def test_batch_plan_deduplicates_dependencies_and_rejects_conflicts(monkeypatch):
    client = client.ModrinthClient()
    shared, first, second = mod_file("shared"), mod_file("one"), mod_file("two")
    monkeypatch.setattr(client, "plan", lambda version, *_: [shared, version])
    try:
        assert client.plan_many([first, second], "1.21", "fabric") == [shared, first, second]
        conflicting = api.ModFile("shared", "v2", "shared-new.jar", shared.url,
                                  shared.algorithm, shared.digest, shared.size)
        with pytest.raises(ValueError, match="Conflicting"):
            client.plan_many([first, conflicting], "1.21", "fabric")
        colliding = api.ModFile("other", "v1", "ONE.jar", first.url,
                                first.algorithm, first.digest, first.size)
        with pytest.raises(ValueError, match="same filename"):
            client.plan_many([first, colliding], "1.21", "fabric")
    finally:
        client.close()


@pytest.fixture
def page(tmp_path):
    app = QApplication.instance() or QApplication([])
    apis = {
        "launcher.app.tr_text": lambda text, **values: text.format(**values),
        "launcher.app.paths": lambda: {"work_dir": tmp_path, "default_game_dir": tmp_path},
    }
    widget = ModrinthDialog(SimpleNamespace(get_api=apis.__getitem__))
    widget.environment = ("1.21", "fabric")
    widget.profile = SimpleNamespace(game_dir=None)
    yield widget
    widget.cleanup()
    app.aboutToQuit.disconnect(widget.cleanup)
    widget.deleteLater()
    app.processEvents()


def test_selection_survives_pagination_and_icon_updates(page, monkeypatch):
    monkeypatch.setattr(page, "run_job", lambda *_: None)
    hit = {"project_id": "one", "title": "One", "description": "Summary"}
    result = {"hits": [hit], "total_hits": 21}
    page.job_finished(page.epoch, "search", result, None)
    page.results.item(0).setCheckState(Qt.CheckState.Checked)
    page.results.setCurrentRow(0)
    version = {"id": "v1", "project_id": "one"}
    page.job_finished(page.epoch, "versions", ([version], {"body": "# Full description\n\nDetails"}), None)
    assert "Full description" in page.description.toPlainText()
    page.versions.setCurrentIndex(0)
    page.version_changed()
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.red)
    page.results.item(0).setIcon(QIcon(pixmap))
    assert page.selected_mods == {"one": version}
    page.search(20)
    page.job_finished(page.epoch, "search", {"hits": [], "total_hits": 21}, None)
    assert page.selected_mods == {"one": version}
    page.search(0)
    page.job_finished(page.epoch, "search", result, None)
    assert page.results.item(0).checkState() == Qt.CheckState.Checked
    assert page.install_button.isEnabled()
    page.set_profile(None)
    assert page.selected_mods == {}


def test_batch_uses_chosen_and_latest_compatible_versions(page, monkeypatch):
    chosen, latest = {"id": "chosen"}, {"id": "latest"}
    page.selected_mods = {"one": chosen, "two": None}
    operations = []
    monkeypatch.setattr(page, "run_job", lambda kind, operation: operations.append((kind, operation)))
    page.prepare_install()
    calls = []
    client = SimpleNamespace(
        versions=lambda *args: [latest],
        plan_many=lambda *args: calls.append(args) or ["plan"],
    )
    assert operations[0][0] == "plan"
    assert operations[0][1](client, page.epoch) == ["plan"]
    assert calls == [([chosen, latest], "1.21", "fabric")]


def test_navigation_commits_only_successful_pages_and_preserves_query(page, monkeypatch):
    operations = []
    monkeypatch.setattr(page, "run_job", lambda kind, operation: operations.append((kind, operation)))
    calls = []
    client = SimpleNamespace(search=lambda *args: calls.append(args))
    first = {"project_id": "one", "title": "One"}
    second = {"project_id": "two", "title": "Two"}
    page.query_edit.setText("original")
    page.update_controls()
    page.search_button.click()
    operations[-1][1](client, page.epoch)
    assert calls[-1] == ("original", "1.21", "fabric", 0)
    page.job_finished(page.epoch, "search", {"hits": [first], "total_hits": 41}, None)
    page.results.item(0).setCheckState(Qt.CheckState.Checked)
    page.results.setCurrentRow(0)
    page.job_finished(page.epoch, "versions", ([{"id": "v1"}], {}), None)
    page.version_changed()
    page.next_button.click()
    operations[-1][1](client, page.epoch)
    assert calls[-1][-1] == 20
    assert page.offset == 0
    page.job_finished(page.epoch, "search", None, ValueError("network failed"))
    assert page.results.item(0).data(Qt.ItemDataRole.UserRole) == first
    assert page.offset == 0
    assert "Page 1" in page.page_label.text()
    page.next_button.click()
    page.job_finished(page.epoch, "search", {"hits": [second], "total_hits": 41}, None)
    assert page.offset == 20
    assert page.results.count() == 1
    assert page.results.item(0).data(Qt.ItemDataRole.UserRole) == second
    assert page.selected_mods == {"one": {"id": "v1"}}
    assert page.project is None
    assert page.versions.count() == 0
    page.query_edit.setText("edited but not searched")
    page.previous_button.click()
    operations[-1][1](client, page.epoch)
    assert calls[-1] == ("original", "1.21", "fabric", 0)
    page.job_finished(page.epoch, "search", {"hits": [first], "total_hits": 41}, None)
    assert page.results.item(0).checkState() == Qt.CheckState.Checked
    assert not page.previous_button.isEnabled()
    page.next_button.click()
    page.job_finished(page.epoch, "search", {"hits": [second], "total_hits": 21}, None)
    assert not page.next_button.isEnabled()


def test_late_icon_updates_current_results_and_details(page, monkeypatch):
    monkeypatch.setattr(page, "run_job", lambda *_: None)
    monkeypatch.setattr(page, "load_icon", lambda *_: None)
    url = "https://cdn.modrinth.com/icon.png"
    hit = {"project_id": "one", "title": "One", "icon_url": url}
    page.job_finished(page.epoch, "search", {"hits": [hit]}, None)
    page.results.setCurrentRow(0)
    pixmap = QPixmap(16, 16)
    pixmap.fill(Qt.GlobalColor.red)
    data = QByteArray()
    buffer = QBuffer(data)
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    assert pixmap.save(buffer, "PNG")
    deleted = []
    reply = SimpleNamespace(
        property=lambda _: url, error=lambda: api_page.QNetworkReply.NetworkError.NoError,
        readAll=lambda: data, deleteLater=lambda: deleted.append(True),
    )
    page.icon_finished(reply)
    assert url in page.icon_cache
    assert page.project_icon.pixmap().toImage().pixelColor(0, 0).name() == "#ff0000"
    assert deleted == [True]


def test_close_cancels_work_and_ignores_late_completions_after_reopening(page):
    page.show()
    old_epoch = page.epoch
    page.busy = True
    page.pending_search = (20, "query")
    page.reject()
    assert page.cancel.is_set()
    assert not page.isVisible()
    assert not page.closed
    assert not page.busy
    assert page.pending_search is None
    page.show()
    page.busy = True  # A new operation can be active when the old worker finishes.
    page.job_finished(old_epoch, "search", {"hits": [], "total_hits": 99}, None)
    assert page.busy
    assert page.total_hits == 0
    assert page.isVisible()
