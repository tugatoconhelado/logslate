"""Simulation worker generating sample log events for ``logslate --demo``."""

from __future__ import annotations

import logging
import random

from PySide6.QtCore import QObject, QTimer, Signal, Slot

from .handler import QtLogHandler, QtLoguruSink

try:
    from loguru import logger as _loguru_logger
except ImportError:  # pragma: no cover - exercised when optional loguru is absent
    _loguru_logger = None

# Realistic sample log events spanning all built-in levels, a custom level,
# and a multi-line traceback.
SAMPLE_EVENTS: list[tuple[str, str]] = [
    (
        "INFO",
        "Database pool initialized successfully (max_connections=50)",
    ),
    (
        "INFO",
        "HTTP GET /api/v1/metrics - 200 OK - 14.2ms",
    ),
    (
        "DEBUG",
        "Executing query: SELECT id, name, status FROM users WHERE active = 1;",
    ),
    (
        "WARNING",
        "High memory consumption detected on worker node (84.3% utilized)",
    ),
    (
        "ERROR",
        "Failed to communicate with redis cluster: "
        "Connection refused (endpoint=127.0.0.1:6379)",
    ),
    (
        "INFO",
        "User authentication successful (user_id=10492, role=admin)",
    ),
    (
        "DEBUG",
        "Cache miss for key 'cache:users:list:active'; repopulating from DB",
    ),
    (
        "WARNING",
        "Slow API response: /api/v1/reports took 1420ms (threshold=1000ms)",
    ),
    (
        "SUCCESS",
        "Nightly snapshot uploaded to object storage (duration=3.4s)",
    ),
    (
        "TRACE",
        "Acquired connection #12 from pool in 0.18ms",
    ),
    (
        "AUDIT",
        "Role permissions updated for user_id=10492 by operator=admin",
    ),
    (
        "CRITICAL",
        "Database replication lag exceeded critical threshold (delta=45s)!",
    ),
    (
        "ERROR",
        (
            "Unhandled exception in task 'email.send_notification':\n"
            "Traceback (most recent call last):\n"
            '  File "tasks/email.py", line 45, in send_notification\n'
            "    smtp_client.sendmail(sender, recipients, body)\n"
            "TimeoutError: Connection timed out to smtp.service.local"
        ),
    ),
]

_CUSTOM_LEVEL_NUMBERS: dict[str, int] = {
    "TRACE": 5,
    "AUDIT": 22,
    "SUCCESS": 25,
}


class _LogSimulationWorker(QObject):
    """
    Simulation worker generating periodic sample logs for ``logslate --demo``.

    Uses ``loguru`` when installed and requested, or falls back cleanly to an
    isolated standard-library ``logging.Logger`` when ``loguru`` is unavailable.

    Attributes
    ----------
    log_signal : Signal(object)
        Emits each generated log record or Loguru message to the connected UI.
    """

    log_signal = Signal(object)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        use_loguru: bool | None = None,
    ) -> None:
        """
        Initialize the simulation worker.

        Parameters
        ----------
        parent : QObject | None, optional
            Optional Qt parent object.
        use_loguru : bool | None, optional
            Force Loguru (``True``) or stdlib ``logging`` (``False``). When
            ``None`` (default), uses Loguru if installed and falls back to
            stdlib ``logging`` otherwise.
        """
        super().__init__(parent)
        if use_loguru is None:
            self._use_loguru = _loguru_logger is not None
        else:
            self._use_loguru = bool(use_loguru) and _loguru_logger is not None

        self._timer: QTimer | None = None
        self._sink_id: int | None = None
        self._qt_handler: QtLogHandler | None = None
        self._logger: logging.Logger | None = None

        if self._use_loguru and _loguru_logger is not None:
            try:
                _loguru_logger.level("AUDIT", no=_CUSTOM_LEVEL_NUMBERS["AUDIT"])
            except ValueError:
                pass
            self._sink_id = _loguru_logger.add(
                QtLoguruSink(self.log_signal),
                level=1,
            )
        else:
            for name, level_no in _CUSTOM_LEVEL_NUMBERS.items():
                logging.addLevelName(level_no, name)
            self._qt_handler = QtLogHandler(self.log_signal)
            self._logger = logging.getLogger("logslate.demo")
            self._logger.setLevel(1)
            self._logger.propagate = False
            self._logger.addHandler(self._qt_handler)

    def start_simulation(self, interval_ms: int = 400) -> None:
        """
        Start emitting sample log events on a repeating ``QTimer``.

        Parameters
        ----------
        interval_ms : int, default=400
            Interval in milliseconds between generated log entries.
        """
        if self._timer is None:
            self._timer = QTimer(self)
            self._timer.timeout.connect(self._emit_random_log)
        self._timer.start(interval_ms)

    @Slot()
    def stop_simulation(self) -> None:
        """Stop the simulation timer and detach any registered handler or sink."""
        if self._timer is not None:
            self._timer.stop()

        if self._sink_id is not None and _loguru_logger is not None:
            try:
                _loguru_logger.remove(self._sink_id)
            except ValueError:
                pass
            self._sink_id = None

        if self._logger is not None and self._qt_handler is not None:
            self._logger.removeHandler(self._qt_handler)
            self._qt_handler = None

    @Slot()
    def _emit_random_log(self) -> None:
        """Emit one randomly selected sample event through the configured backend."""
        level, msg = random.choice(SAMPLE_EVENTS)

        if self._use_loguru and _loguru_logger is not None:
            _loguru_logger.log(level, msg)
        elif self._logger is not None:
            level_no = _CUSTOM_LEVEL_NUMBERS.get(level, getattr(logging, level, 20))
            self._logger.log(level_no, msg)
