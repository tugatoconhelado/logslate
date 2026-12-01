"""
Thread-safe logging bridges for routing Python and Loguru logs into Qt.

This module provides:

- ``QtLogHandler``: A ``logging.Handler`` subclass that converts standard
  ``logging.LogRecord`` objects into ``LogEntry`` instances on the emitting
  thread and forwards them into a Qt signal or callable.
- ``QtLoguruSink``: A callable sink that converts Loguru ``Message`` objects
  into ``LogEntry`` instances on the emitting thread and forwards them into a
  Qt signal or callable without requiring a runtime ``loguru`` import.
"""

from __future__ import annotations

import logging
import sys
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING

from PySide6.QtCore import SignalInstance

from .model import LogEntry

if TYPE_CHECKING:
    from .model import LoguruMessage


class QtLoguruSink:
    """
    Custom sink for ``loguru`` that routes ``LogEntry`` objects into Qt.

    Converts each incoming Loguru ``Message`` to a ``LogEntry`` on the emitting
    thread before forwarding it, immediately releasing any exception traceback
    frame references.

    Examples
    --------
    >>> from loguru import logger
    >>> logger.add(QtLoguruSink(viewer.log_received))
    """

    def __init__(self, target: SignalInstance | Callable[[LogEntry], None]) -> None:
        """
        Initialize the ``QtLoguruSink`` with a target emission sink.

        Parameters
        ----------
        target : SignalInstance | Callable[[LogEntry], None]
            Typically a PySide6 ``Signal(object)`` (such as
            ``log_viewer.log_received``), or any callable accepting a single
            ``LogEntry`` instance.
        """
        self._target = target
        self._local = threading.local()

    def __call__(self, message: LoguruMessage) -> None:
        """
        Convert a Loguru message to ``LogEntry`` and emit it to the target.

        Parameters
        ----------
        message : LoguruMessage
            Loguru message object containing a ``.record`` mapping attribute.

        Raises
        ------
        ValueError
            If ``message`` does not expose a ``record`` attribute.
        """
        if not hasattr(message, "record"):
            raise ValueError("Expected a loguru message with a 'record' attribute.")

        if getattr(self._local, "in_emit", False):
            return

        self._local.in_emit = True

        try:
            entry = LogEntry.from_object(message)
            if hasattr(self._target, "emit") and callable(self._target.emit):
                self._target.emit(entry)
            elif callable(self._target):
                self._target(entry)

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
    Custom ``logging.Handler`` that forwards ``LogEntry`` objects into Qt.

    Converts each ``logging.LogRecord`` into a standardized ``LogEntry`` on the
    emitting thread so formatting and traceback extraction stay off the GUI
    thread and live exception frames are dropped immediately.
    """

    def __init__(self, target: SignalInstance | Callable[[LogEntry], None]) -> None:
        """
        Initialize the ``QtLogHandler`` with a target emission sink.

        Parameters
        ----------
        target : SignalInstance | Callable[[LogEntry], None]
            Typically a PySide6 ``Signal(object)`` (such as
            ``log_viewer.log_received``), or any callable accepting a single
            ``LogEntry`` instance.
        """
        super().__init__()
        self._target = target
        self._local = threading.local()

    def emit(self, record: logging.LogRecord) -> None:
        """
        Convert a ``LogRecord`` to ``LogEntry`` and emit it to the target.

        Parameters
        ----------
        record : logging.LogRecord
            Standard Python logging record to convert and forward.
        """
        if getattr(self._local, "in_emit", False):
            return

        self._local.in_emit = True
        try:
            entry = LogEntry.from_object(record)
            # Duck-type to support either a Qt Signal or a plain callable.
            if hasattr(self._target, "emit") and callable(self._target.emit):
                self._target.emit(entry)
            elif callable(self._target):
                self._target(entry)

        except RuntimeError:
            # Qt signal source was deleted; ignore silently
            pass

        except Exception:
            # Prevent infinite recursion if the emission target itself
            # attempts to log an error via standard logging.
            self.handleError(record)

        finally:
            self._local.in_emit = False
