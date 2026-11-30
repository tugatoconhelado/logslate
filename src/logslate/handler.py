"""
Thread-safe logging bridges for routing Python and Loguru logs into Qt.

This module provides:

- ``QtLogHandler``: A ``logging.Handler`` subclass forwarding standard
  ``logging.LogRecord`` objects into a Qt signal or callable.
- ``QtLoguruSink``: A callable sink forwarding Loguru ``Message`` objects into
  a Qt signal or callable without requiring a runtime ``loguru`` import.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import SignalInstance

if TYPE_CHECKING:
    from .model import LoguruMessage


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
            or any callable that accepts a single `loguru.Message` parameter.
        """
        self._target = target
        self._local = threading.local()

    def __call__(self, message: LoguruMessage) -> None:
        """
        Process and emit the loguru message to the configured target sink.

        Parameters
        ----------
        message : LoguruMessage
            The standard loguru message object containing a `.record` attribute.
        """
        if not hasattr(message, "record"):
            raise ValueError("Expected a loguru message with a 'record' attribute.")

        if getattr(self._local, "in_emit", False):
            return

        self._local.in_emit = True

        try:
            if hasattr(self._target, "emit") and callable(self._target.emit):
                self._target.emit(message)
            elif callable(self._target):
                self._target(message)

        except RuntimeError:
            pass

        except Exception:
            # Prevent infinite recursion if the emission target itself
            # attempts to log an error via standard logging.
            sys.stderr.write("Failed to emit loguru message to target.\n")

        finally:
            self._local.in_emit = False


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
        self._local = threading.local()

    def emit(self, record: logging.LogRecord) -> None:
        """
        Process and emit the LogRecord to the configured target sink.

        Parameters
        ----------
        record : logging.LogRecord
            The standard Python logging record to forward.
        """
        if getattr(self._local, "in_emit", False):
            return

        self._local.in_emit = True
        try:
            # If target is a Qt Signal, it will have an 'emit' method.
            # We duck-type here to support either a Signal or a raw callable.
            if hasattr(self._target, "emit") and callable(self._target.emit):
                self._target.emit(record)
            elif callable(self._target):
                self._target(record)

        except RuntimeError:
            # Qt signal source was deleted; ignore silently
            pass

        except Exception:
            # Prevent infinite recursion if the emission target itself
            # attempts to log an error via standard logging.
            self.handleError(record)

        finally:
            self._local.in_emit = False
