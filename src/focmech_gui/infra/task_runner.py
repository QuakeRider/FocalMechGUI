from __future__ import annotations

from dataclasses import dataclass
import inspect
import threading
from typing import Callable, Generic, TypeVar

from PySide6.QtCore import QObject, QRunnable, QThreadPool, QTimer, Signal, Slot

T = TypeVar("T")


class _WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(str)
    progress = Signal(str)


class CancellationToken:
    def __init__(self) -> None:
        self._flag = threading.Event()

    def cancel(self) -> None:
        self._flag.set()

    @property
    def is_cancelled(self) -> bool:
        return self._flag.is_set()


@dataclass(frozen=True)
class TaskContext:
    cancel: CancellationToken
    report: Callable[[str], None]


class _Worker(QRunnable):
    def __init__(self, fn: Callable[..., object], cancel: CancellationToken):
        super().__init__()
        self._fn = fn
        self._cancel = cancel
        self.signals = _WorkerSignals()

    @Slot()
    def run(self) -> None:
        try:
            if self._cancel.is_cancelled:
                self.signals.failed.emit("Cancelled")
                return

            ctx = TaskContext(cancel=self._cancel, report=self.signals.progress.emit)

            # Support fn() or fn(ctx) for cooperative cancellation/progress.
            try:
                arity = len(inspect.signature(self._fn).parameters)
            except Exception:  # noqa: BLE001
                arity = 0

            if arity == 0:
                result = self._fn()
            else:
                result = self._fn(ctx)
        except Exception as e:  # noqa: BLE001
            self.signals.failed.emit(f"{type(e).__name__}: {e}")
            return
        self.signals.finished.emit(result)


@dataclass
class TaskHandle(Generic[T]):
    """A minimal handle to connect callbacks.

    Cancellation is cooperative: call cancel() and the task function can
    check ctx.cancel.is_cancelled (if it accepts a TaskContext).
    """

    worker: _Worker

    def cancel(self) -> None:
        self.worker._cancel.cancel()  # noqa: SLF001


class TaskRunner(QObject):
    """Runs tasks off the UI thread.

    MVP: background execution + success/failure callbacks.
    Next: cooperative cancellation + progress signals.
    """

    def __init__(self) -> None:
        super().__init__()
        self._pool = QThreadPool.globalInstance()

    def submit(self, fn: Callable[..., T]) -> TaskHandle[T]:
        cancel = CancellationToken()
        worker: _Worker = _Worker(fn, cancel)
        QTimer.singleShot(0, lambda: self._pool.start(worker))
        return TaskHandle(worker=worker)
