"""Non-sensitive local readiness inventory: never reads credentials or browser profiles."""
import importlib.metadata
import platform
import sys

from .transport import REAL_TRANSPORT_RELEASED


def _version(package):
    try:
        return importlib.metadata.version(package)
    except importlib.metadata.PackageNotFoundError:
        return None


def doctor():
    return {
        "status": "LOCAL_INVENTORY_ONLY",
        "python": platform.python_version(),
        "platform": platform.system(),
        "python_supported": sys.version_info >= (3, 11),
        "packages": {name: _version(name) for name in ("playwright", "keyring")},
        "real_transport_released": REAL_TRANSPORT_RELEASED,
        "os_isolation": "NOT_RUN",
        "credential_permissions": "NOT_RUN",
        "provider_access": "NOT_RUN",
        "production": "BLOCKED",
        "live_write_allowed": False,
    }
