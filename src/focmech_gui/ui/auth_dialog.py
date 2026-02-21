from __future__ import annotations

from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QLineEdit,
    QMessageBox,
    QWidget,
)

from focmech_gui.infra.credentials import (
    load_earthscope_credentials,
    save_earthscope_credentials,
)


class AuthDialog(QDialog):
    """EarthScope credential dialog.

    - Default: session-only
    - Optional: store in OS keychain via keyring
    """

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("EarthScope Authentication")

        self._user = QLineEdit()
        self._user.setPlaceholderText("FDSNWS username")
        self._password = QLineEdit()
        self._password.setEchoMode(QLineEdit.Password)
        self._password.setPlaceholderText("FDSNWS password")
        self._remember = QCheckBox("Remember in OS keychain")

        existing_user, existing_password = load_earthscope_credentials()
        if existing_user:
            self._user.setText(existing_user)
        if existing_password:
            self._password.setText(existing_password)
            self._remember.setChecked(True)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QFormLayout(self)
        layout.addRow("FDSNWS username", self._user)
        layout.addRow("FDSNWS password", self._password)
        layout.addRow("", self._remember)
        layout.addRow(buttons)

    @property
    def user(self) -> str | None:
        txt = self._user.text().strip()
        return txt or None

    @property
    def password(self) -> str | None:
        txt = self._password.text().strip()
        return txt or None

    def _on_accept(self) -> None:
        # Session-only is allowed; username/password can be blank.
        if self._remember.isChecked():
            if not self.user or not self.password:
                QMessageBox.warning(
                    self,
                    "Missing credentials",
                    "To remember credentials, both username and password are required.",
                )
                return
            try:
                save_earthscope_credentials(self.user, self.password)
            except Exception as e:  # noqa: BLE001
                QMessageBox.warning(
                    self,
                    "Could not save",
                    "Unable to store credentials in keychain; credentials will be used for this session only.\n"
                    f"{type(e).__name__}: {e}",
                )
        self.accept()
