"""
logview - A production-ready, highly modular log viewer/navigator PySide6 component.

Exports:
    LogViewerWidget: Main reusable QWidget log viewer & navigator component.
    QtLogHandler: Python standard logging.Handler subclass for emitting to the widget.
    LogEntry: Immutable dataclass for normalized log records.
    LogSeverity: Visual color palettes and canonical severity helper.
    LogTableModel: QStandardItemModel backing the log table.
    LogFilterProxyModel: High-performance QSortFilterProxyModel for text/regex/level filtering.
    LogMetricsModel: QStandardItemModel backing the severity summary sidebar.
    LogParser: Robust log format parser.
    LogFileReaderThread: Asynchronous chunked log file reader thread.
"""

from __future__ import annotations

from .handler import QtLogHandler, QtLoguruSink
from .model import (
    LogEntry,
    LogFilterModel,
    LogMetricsModel,
    LogTableModel,
)
from .widget import LogViewerWidget

__all__ = [
    "LogEntry",
    "LogFilterModel",
    "LogMetricsModel",
    "LogTableModel",
    "LogViewerWidget",
    "QtLogHandler",
    "QtLoguruSink",
]
