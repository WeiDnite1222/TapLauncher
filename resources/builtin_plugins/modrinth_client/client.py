import json
from collections import deque
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Mapping, Any
from copy import deepcopy
from urllib.parse import urlencode
from datetime import datetime

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot, QUrl
from PySide6.QtNetwork import QNetworkAccessManager, QNetworkReply, QNetworkRequest

from TapLauncher import core, LAUNCHER_NAME, LAUNCHER_VERSION, MAIN_REPO_URL, AvailableVersion, PluginContext
from manager.profile import ProfileDetail, ProfileEnvironment

MAX_ICON_CACHE = 100


@dataclass(frozen=True, slots=True)
class ModrinthProjectVersion:
    version_id: str
    project_id: str
    name: str
    version_number: str
    game_versions: tuple[str, ...]
    loaders: tuple[str, ...]
    date_published: datetime
    version_type: str
    label: str


@dataclass(frozen=True, slots=True)
class ModrinthProjectCheckout:
    project_type: str | None
    project_id: str
    version_id: str


@dataclass(frozen=True, slots=True)
class ModrinthRequireEnvironment:
    required_loaders: tuple[str, ...]  # tuple[loader_name, ..]
    required_dependencies: tuple[tuple[str, str], ...]  # tuple[(project_id, version_id), ...]
    downloaded_files: tuple[Path, ...]


@dataclass(frozen=True, slots=True)
class ModrinthProjectSummary:
    project_id: str
    title: str
    description: str
    icon_url: str | None = None
    project_type: str | None = None
    compatible_versions: tuple[ModrinthProjectVersion, ...] | None = None

    @classmethod
    def from_search_hit(cls, hit: Mapping[str, Any]) -> "ModrinthProjectSummary":
        return cls(
            project_id=hit["project_id"],
            title=hit["title"],
            description=hit["description"],
            icon_url=hit.get("icon_url") or None,
            project_type=hit.get("project_type"),
        )


class ModrinthClient(QObject):
    versions_updated = Signal(list)
    _version_load_finished = Signal(object)

    search_failed = Signal(str)  # error_message
    search_completed = Signal(object, int)  # ModrinthProjectSummary

    request_project_icon = Signal(str)  # icon_url
    project_icon_loaded = Signal(str, bytes)  # icon_url, icon_data

    project_versions_completed = Signal(object, str, object, int)
    project_versions_failed = Signal(object, str, str)

    request_checkout = Signal(object, object)  # list[ModrinthProjectCheckout], ProfileEnvironment

    def __init__(self, ctx: PluginContext, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self._versions: list[AvailableVersion] = []
        self._loading_versions = False
        self._version_load_finished.connect(
            self._apply_version_list, Qt.ConnectionType.QueuedConnection,
        )
        self.request_project_icon.connect(self.get_project_icon)
        self.request_checkout.connect(self.start_process_project)

        self.icon_cache: core.LimitedDict = core.LimitedDict(MAX_ICON_CACHE)

        # Use qt to handle network requests
        self._network = QNetworkAccessManager(self)
        self._search_reply: QNetworkReply | None = None
        self._pending_icon_urls: set[str] = set()

        self.user_agent = f"{LAUNCHER_NAME}(ModrinthClient)/{LAUNCHER_VERSION}+{ctx.version} ({MAIN_REPO_URL})"

        # Current profile data
        self._profile_env: ProfileEnvironment | None = None

    def set_profile(self, profile: ProfileDetail | None) -> None:
        self._profile_env = None
        if profile is None:
            return

        try:
            get_profile_dir = self.ctx.get_api("launcher.profiles.profile_dir")
            profile_dir = get_profile_dir(profile.id)
        except Exception:
            self.ctx.logger.exception("Unable to resolve profile dir for %s", profile.id)
            return

        try:
            get_environment = self.ctx.get_api("launcher.game.versions.get_environment")
            client_version, loader = get_environment(profile.version_id)

            self._profile_env = ProfileEnvironment(profile_id=profile.id,
                                                   version_id=client_version,
                                                   loader=loader, profile_dir=profile_dir)
        except Exception:
            self.ctx.logger.exception("Unable to resolve environment for %s", profile.version_id)

    @property
    def profile_environment(self) -> ProfileEnvironment | None:
        return self._profile_env

    def get_version_list(self) -> list[AvailableVersion]:
        return self._versions.copy()

    def refresh_version_list(self) -> None:
        if self._loading_versions:
            return

        self._loading_versions = True
        QThreadPool.globalInstance().start(QRunnable.create(self._load_version_list))

    def _load_version_list(self) -> None:
        try:
            get_versions = self.ctx.get_api("launcher.game.versions.list")
            versions = get_versions(vanilla_only=True, show_latest_version_id=True)
        except Exception:
            self.ctx.logger.exception("Unable to load Minecraft versions for Modrinth")
            versions = None

        self._version_load_finished.emit(versions)

    @Slot(object)
    def _apply_version_list(self, versions: list[AvailableVersion] | None) -> None:
        self._loading_versions = False
        if versions is not None:
            self._versions = versions
            self.versions_updated.emit(self.get_version_list())

    def get_filter_options(self):
        options = deepcopy(core.FILTER_OPTIONS)
        options["versions"]["choices"] = tuple(
            (version.display_name, version.id) for version in self._versions
        )
        return options

    @staticmethod
    def get_advanced_filter_options():
        options = deepcopy(core.FILTER_ADVANCED_OPTIONS)
        return options

    @staticmethod
    def get_side_filter_options():
        options = deepcopy(core.FILTER_SIDE_OPTIONS_LEGACY)
        return options

    #
    # Modrinth API Handler
    #
    def search(self, query: str, filters: dict[str, str | bool | int], *, offset: int = 0) -> None:
        effective = filters.copy()
        loader = None
        if self._profile_env is not None:
            minecraft = self._profile_env.version_id
            loader = self._profile_env.loader
            effective["versions"] = minecraft

        facets = []
        for key, value in effective.items():
            encoded = str(value).lower() if isinstance(value, bool) else str(value)
            facets.append([f"{key}:{encoded}"])

        if loader and effective.get("project_type") == "mod":
            facets.append([f"categories:{loader.lower()}"])

        url, params = core.build_search_projects(query, facets=facets or None, offset=offset)
        request = QNetworkRequest(QUrl.fromEncoded(f"{url}?{urlencode(params)}".encode()))
        request.setRawHeader(b"User-Agent", self.user_agent.encode())
        request.setTransferTimeout(15_000)

        previous = self._search_reply
        reply = self._network.get(request)
        self._search_reply = reply
        reply.finished.connect(lambda: self._finish_search(reply))

        if previous is not None:
            previous.abort()

    def _finish_search(self, reply: QNetworkReply) -> None:
        try:
            if reply is not self._search_reply:
                return

            self._search_reply = None
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.search_failed.emit(reply.errorString())
                return

            payload = json.loads(bytes(reply.readAll()))
            projects = [
                ModrinthProjectSummary.from_search_hit(hit) for hit in payload["hits"]
            ]
            total_hits = int(payload["total_hits"])
        except (ValueError, KeyError, TypeError) as exc:
            self.search_failed.emit(str(exc))
        else:
            self.search_completed.emit(projects, total_hits)
        finally:
            reply.deleteLater()

    def get_project_icon(self, icon_url: str) -> None:
        if not icon_url or icon_url in self._pending_icon_urls:
            return

        if icon_url in self.icon_cache:  # Use cached icon if available
            self.project_icon_loaded.emit(icon_url, self.icon_cache[icon_url])
            return

        request = QNetworkRequest(QUrl.fromEncoded(icon_url.encode()))
        request.setRawHeader(b"User-Agent", self.user_agent.encode())
        request.setTransferTimeout(15_000)

        reply = self._network.get(request)
        self._pending_icon_urls.add(icon_url)
        reply.finished.connect(lambda: self._finish_project_icon(icon_url, reply))

    def _finish_project_icon(self, icon_url: str, reply: QNetworkReply) -> None:
        self._pending_icon_urls.discard(icon_url)
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.ctx.logger.warning("Failed to download project icon %s: %s", icon_url, reply.errorString())
                return

            icon_data = bytes(reply.readAll())
            self.icon_cache[icon_url] = icon_data
            self.project_icon_loaded.emit(icon_url, icon_data)
        finally:
            reply.deleteLater()

    def get_project_versions(
            self, project: ModrinthProjectSummary, environment: ProfileEnvironment,
    ) -> None:
        url, params = core.build_list_version(project.project_id)
        params["game_versions"] = json.dumps([environment.version_id])
        loader = environment.loader if project.project_type == "mod" else None
        if loader:
            params["loaders"] = json.dumps([loader.lower()])

        request = QNetworkRequest(
            QUrl.fromEncoded(f"{url}?{urlencode(params)}".encode())
        )
        request.setRawHeader(b"User-Agent", self.user_agent.encode())
        request.setTransferTimeout(15_000)

        reply = self._network.get(request)
        reply.finished.connect(
            lambda: self._finish_project_versions(environment, project.project_id, reply)
        )

    def _finish_project_versions(
            self, environment: ProfileEnvironment, project_id: str, reply: QNetworkReply,
    ) -> None:
        try:
            if reply.error() != QNetworkReply.NetworkError.NoError:
                self.project_versions_failed.emit(environment, project_id, reply.errorString())
                return

            payload = json.loads(bytes(reply.readAll()))

            # Find newest release
            versions = []
            self.ctx.logger.debug(f"Received {len(payload)} versions for project {project_id}")
            for i, version in enumerate(payload):
                v = ModrinthProjectVersion(
                    version_id=version["id"],
                    project_id=version["project_id"],
                    name=version["name"],
                    version_number=version["version_number"],
                    game_versions=tuple(version["game_versions"]),
                    loaders=tuple(version["loaders"]),
                    date_published=datetime.fromisoformat(
                        version["date_published"].replace("Z", "+00:00")
                    ),
                    version_type=version["version_type"],
                    label=f"{version['version_number']}" + (
                        f" {version['version_type']}" if version["version_type"] != "release" else ""),
                )
                versions.append(v)

            versions.sort(key=lambda version: version.date_published, reverse=True)
            default_index = next(
                (i for i, v in enumerate(versions)
                 if v.version_type == "release"),
                0 if versions else -1,
            )
            self.project_versions_completed.emit(environment, project_id,
                                                 tuple(versions), default_index)
        except (ValueError, KeyError, TypeError) as exc:
            self.project_versions_failed.emit(environment, project_id, str(exc))
        finally:
            reply.deleteLater()

    def start_process_project(self, checkouts: list[ModrinthProjectCheckout],
                              environment: ProfileEnvironment) -> None:
        if not checkouts or environment != self.profile_environment:
            return

        self._start_install_job(tuple(checkouts), environment)

    def fetch_project_data(self, project: ModrinthProjectCheckout):
        return core.get_specific_version(project.version_id, headers={
            "User-Agent": self.user_agent
        })


    def resolve_mod_dependency_version(self, project_id: str, environment: ProfileEnvironment) -> str:
        # Resolve mod version that most compatible with the environment (prefer to select newer version)
        if not environment.loader:
            raise ValueError("Mod dependency should have a loader")

        loader = environment.loader.lower()
        versions = core.list_version(
            project_id,
            headers={"User-Agent": self.user_agent},
        )
        compatible = [
            version for version in versions
            if environment.version_id in version["game_versions"]
               and loader in version["loaders"]
        ]
        if not compatible:
            raise ValueError(
                "Dependency {project_id} has no compatible version for "
                f"Minecraft {environment.version_id} / {loader}"
            )

        releases = [v for v in compatible if v["version_type"] == "release"]
        selected = max(
            releases or compatible,
            key=lambda v: datetime.fromisoformat(
                v["date_published"].replace("Z", "+00:00")
            ),
        )
        return selected["id"]

    def restore_mod(self, downloaded_files: tuple[Path, ...]) -> None:
        for path in downloaded_files:
            path.unlink(missing_ok=True)

    def _start_install_job(self, checkouts: tuple[ModrinthProjectCheckout],
                           environment: ProfileEnvironment) -> None:
        processors = {
            "mod": self.process_mod,
        }
        restore_processors = {
            "mod": self.restore_mod,
        }
        max_depth = 10
        pending = deque((checkout, 0) for checkout in checkouts)
        processed: dict[str, tuple[ModrinthProjectCheckout, ModrinthRequireEnvironment]] = {}

        while pending:
            # Pop up newest item until all dependencies and project are processed
            checkout, depth = pending.popleft()

            # Avoid multiple versions for a single project
            previous: tuple[ModrinthProjectCheckout, ModrinthRequireEnvironment] | None = processed.get(checkout.project_id)
            previous_checkout, previous_result = None, None
            if previous is not None:
                previous_checkout: ModrinthProjectCheckout = previous[0]
                previous_result: ModrinthRequireEnvironment = previous[1]

                if previous_checkout.version_id == checkout.version_id:
                    continue

                resolved = self.resolve_mod_dependency_version(checkout.project_id, environment)

                if not resolved:
                    raise ValueError(
                        "An project conflict has found: "
                        "Multiple versions required for a single project"
                    )

                self.ctx.logger.debug(f"Resolved version conflict for {checkout.project_id} to {resolved}")

                if previous_checkout.version_id == resolved:
                    continue

                # Download the resolved version
                checkout = replace(checkout, version_id=resolved)

            # Prevent dependency hell
            if depth > max_depth:
                raise ValueError(
                    f"Dependence {checkout.project_id} excluded max depth {max_depth}."
                )

            # Get project processor
            processor = processors.get(checkout.project_type)
            if processor is None:
                self.ctx.logger.warning(f"Project {checkout.project_id} with type \"{checkout.project_type}\" is unsupported.")
                continue

            data = self.fetch_project_data(checkout)
            required_env = processor(checkout, data, environment)

            # Rollback previous files if a conflict occurs
            if previous is not None and previous_result is not None:
                current_files = set(required_env.downloaded_files)
                obsolete_files = tuple(
                    path for path in previous_result.downloaded_files if path not in current_files
                )
                restore_processors[previous_checkout.project_type](obsolete_files)

            processed[checkout.project_id] = (checkout, required_env)

            # Append project dependencies to pending
            for project_id, version_id in required_env.required_dependencies:
                if not version_id:
                    version_id = self.resolve_mod_dependency_version(project_id, environment)

                pending.append((
                    ModrinthProjectCheckout(
                        project_type="mod",
                        project_id=project_id,
                        version_id=version_id,
                    ),
                    depth + 1,
                ))

    def process_mod(self, project: ModrinthProjectCheckout, data: dict[str, Any],
                    environment: ProfileEnvironment) -> ModrinthRequireEnvironment:
        # Collect required game versions, loaders, and dependencies
        support_game_versions: list[str] | None = data.get("game_versions")
        if not support_game_versions:
            raise ValueError("Mod does not support any game versions")

        support_loaders: list[str] = data.get("loaders", [])
        if not support_loaders:
            raise ValueError("Mod does not support any loaders")

        required_loaders = tuple(support_loaders)
        data_version = data.get('id')
        if not data_version:
            raise ValueError("Mod does not have a version ID")

        if data_version != project.version_id:
            raise ValueError("Mod version ID does not match the requested version ID")

        dependencies = data.get('dependencies', [])
        required_dependencies = []
        if dependencies:
            for dep in dependencies:
                if dep.get("dependency_type") != "required": # ignore non-required dependencies
                    # because download all files cause the game crash
                    continue

                project_id = dep.get('project_id')
                version_id = dep.get('version_id')

                if not project_id:
                    raise KeyError(
                        "Required dependency project ID is missing for current project: {}".format(project.project_id)
                    )

                if not version_id:
                    self.ctx.logger.warning(
                        "Required dependency version ID is missing for project: {}".format(project.project_id)
                    )

                required_dependencies.append((
                    project_id,
                    version_id,
                ))

        # Only download necessary files (must be jar)
        jar_files = [
            file for file in data.get("files", ())
            if (file.get("filename") or "").lower().endswith(".jar")
        ]
        files = [file for file in jar_files if file.get("primary")] or jar_files
        if len(files) != 1:
            raise ValueError(f"Mod {project.project_id} does not have a unique installable JAR")

        downloaded_files = []
        for f in files:
            name = f.get("filename")

            # Filter out invalid file names
            if not name:
                raise ValueError("Mod file name is missing")

            if name in {".", ".."} or any(char in name for char in "/\\:"):
                raise ValueError(f"Invalid mod file name: {name}")

            path = environment.profile_dir / "mods" / name
            expected_hash = f.get("hashes", {}).get("sha1")

            if not expected_hash:
                self.ctx.logger.warning("Mod file hash is missing for file: {}".format(name))

            url = f.get("url")

            if not url:
                raise KeyError("Mod file URL is missing")

            item = core.FileObject(
                path,
                url=url,
                sha1=expected_hash
            )
            core.download_file(item)

            if expected_hash and not item.verify_sha1():
                raise core.HashMismatchException(
                    "sha1",
                    item.sha1,
                    expected_hash,
                    path
                )

            downloaded_files.append(path)
            self.ctx.logger.info("Downloaded mod file \"{}\" to: {}".format(name, path))

        return ModrinthRequireEnvironment(
            required_loaders=required_loaders,
            required_dependencies=tuple(required_dependencies),
            downloaded_files=tuple(downloaded_files),
        )
