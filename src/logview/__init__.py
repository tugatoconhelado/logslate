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
from .models import (
    LogEntry,
    LogFilterProxyModel,
    LogMetricsModel,
    LogSeverity,
    LogTableModel,
)
from .reader import LogFileReaderThread, LogParser
from .viewer import LogViewerWidget

__all__ = [
    "LogEntry",
    "LogFileReaderThread",
    "LogFilterProxyModel",
    "LogMetricsModel",
    "LogParser",
    "LogSeverity",
    "LogTableModel",
    "LogViewerWidget",
    "QtLogHandler",
    "QtLoguruSink",
]
