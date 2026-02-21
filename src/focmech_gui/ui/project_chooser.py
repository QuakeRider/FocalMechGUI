from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from focmech_gui.services.project_loader import (
    ProjectContext,
    create_new_project,
    load_existing_project,
)


class ProjectChooserDialog(QDialog):
    """Startup dialog: New project vs open existing."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("FocMech GUI - Select Project")
        self._ctx: ProjectContext | None = None

        layout = QVBoxLayout(self)
        layout.addWidget(
            QLabel(
                "Create a new project (choose an output directory and event catalog)\n"
                "or open an existing project directory."
            )
        )

        btn_row = QWidget()
        btn_layout = QHBoxLayout(btn_row)
        btn_layout.setContentsMargins(0, 0, 0, 0)

        self._new_btn = QPushButton("Create New Project")
        self._new_btn.clicked.connect(self._on_new)
        btn_layout.addWidget(self._new_btn)

        self._open_btn = QPushButton("Open Existing Project")
        self._open_btn.clicked.connect(self._on_open)
        btn_layout.addWidget(self._open_btn)

        layout.addWidget(btn_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Cancel)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    @property
    def context(self) -> ProjectContext | None:
        return self._ctx

    def _on_new(self) -> None:
        parent_dir = QFileDialog.getExistingDirectory(self, "Select parent directory")
        if not parent_dir:
            return

        name, ok = QInputDialog.getText(self, "Project name", "New project folder name")
        if not ok:
            return
        name = (name or "").strip()
        if not name:
            return

        project_dir = Path(parent_dir) / name
        if project_dir.exists() and any(project_dir.iterdir()):
            QMessageBox.warning(
                self,
                "Folder not empty",
                "Selected project folder already exists and is not empty. Choose a different name.",
            )
            return

        event_csv, _ = QFileDialog.getOpenFileName(
            self, "Select event catalog CSV", "", "CSV Files (*.csv)"
        )
        if not event_csv:
            return

        try:
            self._ctx = create_new_project(project_dir, event_csv)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(
                self, "Create project failed", f"{type(e).__name__}: {e}"
            )
            return
        self.accept()

    def _on_open(self) -> None:
        project_dir = QFileDialog.getExistingDirectory(
            self, "Open existing project directory"
        )
        if not project_dir:
            return

        try:
            self._ctx = load_existing_project(project_dir)
        except Exception as e:  # noqa: BLE001
            QMessageBox.critical(
                self, "Open project failed", f"{type(e).__name__}: {e}"
            )
            return
        self.accept()
