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

import datetime
import logging
import sys
import threading
from collections.abc import Callable, Mapping
from typing import TYPE_CHECKING, Any

from PySide6.QtCore import SignalInstance

from .types import LogEntry

if TYPE_CHECKING:
    from .types import LoguruMessage


class _QtLogDispatcher:
    """
    Shared thread-safe dispatcher converting log records and forwarding to Qt.

    Handles per-thread re-entrancy protection, off-thread ``LogEntry``
    conversion, duck-typed ``.emit(entry)`` vs plain callable targets, and
    silent ``RuntimeError`` suppression when a Qt receiver is already deleted.
    """

    __slots__ = ("_emit", "_local")

    def __init__(self, target: SignalInstance | Callable[[LogEntry], None]) -> None:
        """
        Initialize the dispatcher with a Qt signal or callable receiver.

        Parameters
        ----------
        target : SignalInstance | Callable[[LogEntry], None]
            Qt ``Signal(object)`` or callable accepting a ``LogEntry``.

        Raises
        ------
        TypeError
            If ``target`` neither exposes a callable ``.emit`` nor is callable.
        """
        emit_fn = getattr(target, "emit", None)
        if callable(emit_fn):
            self._emit: Callable[[LogEntry], Any] = emit_fn
        elif callable(target):
            self._emit = target
        else:
            raise TypeError(
                "target must be a Qt Signal (with callable .emit) or a callable."
            )

        self._local = threading.local()

    def dispatch(
        self,
        build_entry: Callable[[], LogEntry],
        *,
        on_error: Callable[[], object],
    ) -> None:
        """
        Build a ``LogEntry`` via ``build_entry`` and deliver it to the target.

        Parameters
        ----------
        build_entry : Callable[[], LogEntry]
            Zero-argument factory producing the ``LogEntry`` to emit.
        on_error : Callable[[], object]
            Error fallback invoked if building the entry raises any exception
            or emission raises a non-``RuntimeError`` exception.
        """
        if getattr(self._local, "in_emit", False):
            return

        self._local.in_emit = True
        try:
            entry = build_entry()
            try:
                self._emit(entry)
            except RuntimeError:
                # Qt signal source was deleted, ignore silent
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
            If ``message`` does not expose a ``record`` mapping attribute.
        """
        if not isinstance(getattr(message, "record", None), Mapping):
            raise ValueError("Expected a loguru message with a 'record' mapping.")

        self._dispatcher.dispatch(
            lambda: LogEntry.from_object(message),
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

    Because ``Timestamp``, ``Level``, and ``Origin`` already have dedicated
    table columns in ``LogViewerWidget``, any custom formatter attached via
    ``setFormatter()`` should format only the ``Message`` column (for example,
    ``logging.Formatter("[%(funcName)s] %(message)s")``), and may optionally
    specify ``datefmt`` to customize the ``Timestamp`` column.
    """

    def __init__(
        self,
        target: SignalInstance | Callable[[LogEntry], None],
        level: int | str = logging.NOTSET,
    ) -> None:
        """
        Initialize the ``QtLogHandler`` with a target emission sink.

        Parameters
        ----------
        target : SignalInstance | Callable[[LogEntry], None]
            Typically a PySide6 ``Signal(object)`` (such as
            ``log_viewer.log_received``), or any callable accepting a single
            ``LogEntry`` instance.
        level : int | str, default=logging.NOTSET
            Minimum severity level handled by this handler.
        """
        super().__init__(level=level)
        self._dispatcher = _QtLogDispatcher(target)

    def _build_entry(self, record: logging.LogRecord) -> LogEntry:
        if self.formatter is None:
            return LogEntry.from_object(record)

        msg = self.format(record)
        if self.formatter.datefmt:
            ts = self.formatter.formatTime(record, self.formatter.datefmt)
        else:
            ts = datetime.datetime.fromtimestamp(record.created).strftime(
                "%Y-%m-%d %H:%M:%S.%f"
            )[:-3]
        return LogEntry(
            timestamp=ts,
            level=record.levelname,
            origin=record.name,
            message=msg,
            raw=None,
        )

    def emit(self, record: logging.LogRecord) -> None:
        """
        Convert a ``LogRecord`` to ``LogEntry`` and emit it to the target.

        Parameters
        ----------
        record : logging.LogRecord
            Standard Python logging record to convert and forward.
        """
        self._dispatcher.dispatch(
            lambda: self._build_entry(record),
            on_error=lambda: self.handleError(record),
        )
