from __future__ import annotations

import logging
import random
import tracemalloc

import loguru
from loguru import logger as loguru_logger
from PySide6.QtCore import QObject, QTimer, Signal

from .handler import QtLogHandler, QtLoguruSink

# Example log pool
SAMPLE_EVENTS: list[tuple[str, str]] = [
    (
        "INFO",
        "Database pool initialized successfully (max_connections=50)" * 10,
    ),
    (
        "INFO",
        "HTTP GET /api/v1/metrics - 200 OK - 14.2ms" * 10,
    ),
    (
        "DEBUG",
        "Executing query: SELECT id, name, status FROM users WHERE active = 1;"
        * 10,
    ),
    (
        "WARNING",
        "High memory consumption detected on worker node (84.3% utilized)",
    ),
    (
        "ERROR",
        "Failed to communicate with redis cluster: Connection refused (endpoint=127.0.0.1:6379)",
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
        "User authentication successful (user_id=10492, role=admin)",
    ),
    (
        "TRACE",
        "Executing query: SELECT id, name, status FROM users WHERE active = 1;",
    ),
    (
        "QUEST",
        "Executing query: SELECT id, name, status FROM users WHERE active = 1;",
    ),
    (
        "CRITICAL",
        "FATAL: Database replication lag exceeded critical threshold (delta=45s)!",
    ),
    (
        "ERROR",
        (
            "Unhandled exception in celery task 'email.send_notification':\n"
            "Traceback (most recent call last):\n"
            "  File 'tasks/email.py', line 45, in send_notification\n"
            "    smtp_client.sendmail(sender, recipients, body)\n"
            "TimeoutError: Connection timed out to smtp.service.local"
        ),
    ),
]


class _LogSimulationWorker(QObject):
    """
    Simulation worker generating mock production logs for the standalone demo app.
    """

    log_signal = Signal(object)

    def __init__(
        self, parent: QObject | None = None, use_loguru: bool = False
    ) -> None:
        """
        Initialize the simulation worker.

        Parameters
        ----------
        parent : QObject | None, optional
            Parent QObject, by default None.
        """
        super().__init__(parent)
        self._use_loguru: bool = use_loguru
        self._timer: QTimer | None = None
        self._counter: int = 0

        tracemalloc.start()

        if self._use_loguru:
            loguru_logger.remove()
            try:
                loguru_logger.level("QUEST", no=8)
            except TypeError:
                pass
            loguru_logger.add(QtLoguruSink(self.log_signal), level=1)
        else:
            self.qt_handler = QtLogHandler(self.log_signal)
            self.logger = logging.getLogger(__name__)
            self.logger.setLevel(1)
            self.logger.addHandler(self.qt_handler)

            console_handler = logging.StreamHandler()
            console_handler.setLevel(logging.INFO)

            log_format = logging.Formatter(
                "%(name)s - %(levelname)s - %(message)s"
            )
            console_handler.setFormatter(log_format)
            self.qt_handler.setFormatter(log_format)
            # self.logger.addHandler(console_handler)
            self.logger.info(
                "This shows on console, but isn't written to errors.log."
            )
            self.logger.error(
                "This output fires on BOTH the console and gets saved to file."
            )

            logging.addLevelName(5, "TRACE")
            logging.addLevelName(25, "SUCCESS")
            logging.addLevelName(8, "QUEST")

    def start_simulation(self, interval_ms: int = 10) -> None:
        """
        Start generating simulation log events on a timer.

        Parameters
        ----------
        interval_ms : int, default=400
            Interval in milliseconds between generated logs.
        """
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._get_random_log)
        self._timer.start(interval_ms)

    def stop_simulation(self) -> None:
        """Stop the simulation timer."""
        if self._timer:
            self._timer.stop()

    def _get_random_log(self) -> None:
        """Generate a random log record dict for simulation purposes."""
        aliases = {
            "TRACE": 5,
            "QUEST": 8,
            "SUCCESS": 25,
        }
        for _ in range(50):
            self._counter += 1
            level, msg = random.choice(SAMPLE_EVENTS)

            if self._use_loguru:
                loguru_logger.log(level, msg)
            else:
                if level in aliases:
                    self.logger.log(aliases[level], msg)
                else:
                    self.logger.log(getattr(logging, level, 10), msg)

            error_chance = 70
            if random.randint(1, 100) <= error_chance:
                local_work_buffer = bytearray(1_024 * 1_024)  # 1 MB
                try:
                    _ = 1 / 0
                except ZeroDivisionError:
                    if self._use_loguru:
                        loguru_logger.exception(
                            f"Loguru logger: Worker failed while processing {len(local_work_buffer)} bytes",
                        )
                    else:
                        self.logger.exception(
                            "Standard logging: Worker failed while processing %d bytes",
                            len(local_work_buffer),
                        )

        if self._counter % 100 == 0:
            current_bytes, peak_bytes = tracemalloc.get_traced_memory()
            print(
                f"Python RAM: {current_bytes / (1024 * 1024):.1f} MB (Peak: {peak_bytes / (1024 * 1024):.1f} MB)"
            )

        # if self._counter == 100:
        #     self.logger.info("Simulation reached 100 log events, stopping.")
        #     self.stop_simulation()
