from __future__ import annotations

from PySide6.QtWidgets import QApplication, QDialog

from focmech_gui.ui.main_window import MainWindow
from focmech_gui.ui.project_chooser import ProjectChooserDialog


def run(argv: list[str]) -> int:
    app = QApplication(argv)

    chooser = ProjectChooserDialog()
    if chooser.exec() != QDialog.DialogCode.Accepted:
        return 0
    ctx = chooser.context
    if ctx is None:
        return 0

    win = MainWindow(ctx.project_dir, ctx.events, ctx.settings)
    win.show()
    return app.exec()
