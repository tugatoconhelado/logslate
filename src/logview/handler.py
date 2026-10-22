"""
handler.py - Standard logging bridge for the Log Viewer component.

This module provides QtLogHandler, a custom logging.Handler subclass
designed to bridge standard Python `logging` directly into a Qt Signal
or callable in a thread-safe manner.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from PySide6.QtCore import SignalInstance


class QtLoguruSink:
    """
    Custom sink for the `loguru` library that routes logs into the Qt Event loop.

    Usage:
        from loguru import logger
        logger.add(QtLoguruSink(viewer.log_received))
    """

    def __init__(self, target: SignalInstance | Callable[[Any], None]) -> None:
        """
        Initialize the QtLoguruSink with a target emission sink.

        Parameters
        ----------
        target : SignalInstance | Callable[[Any], None]
            Typically a PySide6 `Signal(object)` (like `log_viewer.log_received`),
            or any callable that accepts a single `dict` parameter.
        """
        self._target = target

    def __call__(self, message: Any) -> None:
        """
        Process and emit the loguru message to the configured target sink.

        Parameters
        ----------
        message : Any
            The standard loguru message object containing a `.record` attribute.
        """
        try:
            rec = message.record
            ts = rec["time"].strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            data = {
                "timestamp": ts,
                "level": rec["level"].name,
                "message": rec["message"],
                "origin": rec["name"],
            }
            if hasattr(self._target, "emit") and callable(
                getattr(self._target, "emit")
            ):
                getattr(self._target, "emit")(data)  # type: ignore
            elif callable(self._target):
                self._target(data)  # type: ignore
        except Exception:  # noqa: BLE001, S110
            pass


class QtLogHandler(logging.Handler):
    """
    Custom logging handler that forwards Python log records to a Qt Signal or callable.

    Thread-safe by design, it allows background threads or standard loggers
    to route records flawlessly into the main Qt event loop where the
    LogViewerWidget operates.
    """

    def __init__(self, target: SignalInstance | Callable[[Any], None]) -> None:
        """
        Initialize the QtLogHandler with a target emission sink.

        Parameters
        ----------
        target : SignalInstance | Callable[[Any], None]
            Typically a PySide6 `Signal(object)` (like `log_viewer.log_received`),
            or any callable that accepts a single `logging.LogRecord` parameter.
        """
        super().__init__()
        self._target = target

        # Specify our internal formatter to ensure we have uncorrupted timestamps
        # and standard string casting.
        self.setFormatter(
            logging.Formatter(
                "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
            )
        )

    def emit(self, record: logging.LogRecord) -> None:
        """
        Process and emit the LogRecord to the configured target sink.

        Parameters
        ----------
        record : logging.LogRecord
            The standard Python logging record to forward.
        """
        # Formats the record (which populates record.message and record.asctime)
        try:
            self.format(record)
        except Exception:  # noqa: BLE001, S110
            # Fallback if custom formatting fails
            pass

        try:
            # If target is a Qt Signal, it will have an 'emit' method.
            # We duck-type here to support either a Signal or a raw callable.
            if hasattr(self._target, "emit") and callable(
                getattr(self._target, "emit")
            ):
                getattr(self._target, "emit")(record)  # type: ignore
            elif callable(self._target):
                self._target(record)  # type: ignore
        except Exception:  # noqa: BLE001
            # Prevent infinite recursion if the emission target itself
            # attempts to log an error via standard logging.
            self.handleError(record)
