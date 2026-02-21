from __future__ import annotations

import keyring
from PySide6.QtCore import QSettings


_SERVICE_NAME = "focmech-earthscope-fdsnws"
_SETTINGS_ORG = "focmech"
_SETTINGS_APP = "focmech-gui"


def _settings() -> QSettings:
    return QSettings(_SETTINGS_ORG, _SETTINGS_APP)


def load_earthscope_credentials() -> tuple[str | None, str | None]:
    """Load EarthScope credentials.

    Username is stored in Qt settings (non-secret). Password is stored in keyring.
    """
    s = _settings()
    user = (s.value("earthscope/username", "") or "").strip()
    remember = bool(s.value("earthscope/remember", False))
    if not user:
        return (None, None)
    if not remember:
        return (user, None)

    try:
        password = keyring.get_password(_SERVICE_NAME, user)
    except Exception:
        # Keep username but degrade gracefully to session-only password entry.
        return (user, None)
    return (user, password)


def save_earthscope_credentials(user: str, password: str) -> None:
    s = _settings()
    # Store to keyring first so we don't mark remember=true on failure.
    keyring.set_password(_SERVICE_NAME, user, password)
    s.setValue("earthscope/username", user)
    s.setValue("earthscope/remember", True)


def clear_earthscope_credentials() -> None:
    user, _ = load_earthscope_credentials()
    s = _settings()
    s.setValue("earthscope/remember", False)
    if user:
        try:
            keyring.delete_password(_SERVICE_NAME, user)
        except Exception:
            # If it doesn't exist, or backend refuses, ignore.
            pass
