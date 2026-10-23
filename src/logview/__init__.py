"""
logview - A production-ready, highly modular log viewer/navigator PySide6 component.
"""

from __future__ import annotations

from .handler import QtLogHandler, QtLoguruSink
from .model import (
    LogEntry,
    LogFilterModel,
    LogMetricsModel,
    LogSeverity,
    LogTableModel,
)
from .reader import LogFileReaderThread, LogParser
from .widget import LogViewerWidget

__all__ = [
    "LogEntry",
    "LogFileReaderThread",
    "LogFilterModel",
    "LogMetricsModel",
    "LogParser",
    "LogSeverity",
    "LogTableModel",
    "LogViewerWidget",
    "QtLogHandler",
    "QtLoguruSink",
]
