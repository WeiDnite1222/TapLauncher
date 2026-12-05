"""Platform-specific requirements checked before loading Qt."""

import platform

from packaging.version import Version


def check_pyside6_version():
    if platform.system() != "Darwin":
        return

    macos_version = platform.mac_ver()[0]
    if not macos_version or Version(macos_version) < Version("27"):
        return

    import PySide6

    if Version(PySide6.__version__) < Version("6.12.0"):
        raise RuntimeError(
            f"macOS {macos_version} requires PySide6 >= 6.12.0 "
            f"(installed: {PySide6.__version__}). Upgrade PySide6 before continuing."
        )


if __name__ == "__main__":
    check_pyside6_version()
