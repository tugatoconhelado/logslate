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

from .types import LogEntry, LogInput

if TYPE_CHECKING:
    from .types import LoguruMessage


class _QtLogDispatcher:
    """
    Shared thread-safe dispatcher converting log records and forwarding to Qt.

    Handles per-thread re-entrancy protection, off-thread ``LogEntry``
    conversion, duck-typed ``.emit(entry)`` vs plain callable targets, and
    silent ``RuntimeError`` suppression when a Qt receiver is already deleted.
    """

    __slots__ = ("_local", "_target")

    def __init__(self, target: SignalInstance | Callable[[LogEntry], None]) -> None:
        """
        Initialize the dispatcher with a Qt signal or callable receiver.

        Parameters
        ----------
        target : SignalInstance | Callable[[LogEntry], None]
            Qt ``Signal(object)`` or callable accepting a ``LogEntry``.
        """
        self._target = target
        self._local = threading.local()

    def dispatch(
        self,
        record: LogInput,
        *,
        on_error: Callable[[], object],
    ) -> None:
        """
        Convert ``record`` to ``LogEntry`` and deliver it to the target.

        Parameters
        ----------
        record : LogInput
            Incoming ``logging.LogRecord``, Loguru ``Message``, or compatible
            log input.
        on_error : Callable[[], object]
            Error fallback invoked if conversion or emission raises an
            unexpected non-``RuntimeError`` exception.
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
            on_error()
        finally:
            self._local.in_emit = False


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
        self._dispatcher = _QtLogDispatcher(target)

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

        self._dispatcher.dispatch(
            message,
            on_error=lambda: sys.stderr.write(
                "Failed to emit loguru message to target.\n"
            ),
        )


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
        self._dispatcher = _QtLogDispatcher(target)

    def emit(self, record: logging.LogRecord) -> None:
        """
        Convert a ``LogRecord`` to ``LogEntry`` and emit it to the target.

        Parameters
        ----------
        record : logging.LogRecord
            Standard Python logging record to convert and forward.
        """
        self._dispatcher.dispatch(
            record,
            on_error=lambda: self.handleError(record),
        )
