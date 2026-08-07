"""
models.py - Core data models and proxy filters for the Log Viewer component.

This module implements:
    1. LogSeverity: Helper enumeration and styling definitions for log severities.
    2. LogEntry: Dataclass representing a normalized logging entry.
    3. LogTableModel: QStandardItemModel subclass backing the main log table view
       with custom severity color roles (Visual Anchors).
    4. LogFilterProxyModel: QSortFilterProxyModel subclass for fast text/regex and
       severity-level filtering without manual row iteration.
    5. LogMetricsModel: QStandardItemModel subclass backing the left sidebar
       summary of log counts by severity level.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, ClassVar

from PySide6.QtCore import (
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QRegularExpression,
    QSortFilterProxyModel,
    Qt,
)
from PySide6.QtGui import QBrush, QColor, QFont, QStandardItem, QStandardItemModel


class LogSeverity:
    """
    Severity definitions, normalization, and visual color palettes.

    Provides background and foreground QColor pairings for each standard
    syslog / Python logging severity level to act as clear visual anchors.
    """

    CRITICAL = "CRITICAL"
    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"
    DEBUG = "DEBUG"
    TOTAL = "TOTAL"

    # Normalized mapping from various string representations or level numbers
    _LEVEL_MAP: ClassVar[dict[str | int, str]] = {
        # Python logging integer levels
        logging.CRITICAL: CRITICAL,
        logging.ERROR: ERROR,
        logging.WARNING: WARNING,
        logging.INFO: INFO,
        logging.DEBUG: DEBUG,
        # Standard strings
        "CRITICAL": CRITICAL,
        "FATAL": CRITICAL,
        "CRIT": CRITICAL,
        "ERROR": ERROR,
        "ERR": ERROR,
        "WARNING": WARNING,
        "WARN": WARNING,
        "INFO": INFO,
        "INFORMATION": INFO,
        "DEBUG": DEBUG,
        "DBG": DEBUG,
        "TRACE": DEBUG,
    }

    # Visual Anchor Color Palette (Background, Foreground)
    # Designed for high legibility and immediate severity recognition.
    _COLORS: ClassVar[dict[str, QColor]] = {
        CRITICAL: QColor("#ef4444"),
        ERROR: QColor("#f38ba8"),
        WARNING: QColor("#f9e2af"),
        INFO: QColor("#94e2d5"),
        DEBUG: QColor("#89b4fa"),
    }

    info = "#94e2d5"
    debug = "#89b4fa"
    error = "#f38ba8"
    warning = "#f9e2af"
    critical = "#ef4444"

    @classmethod
    def normalize(cls, level: str | int | None) -> str:
        """
        Normalize an input severity (string or integer) to a canonical severity string.

        Parameters
        ----------
        level : str | int | None
            Raw severity representation (e.g., 'WARN', 30, 'error').

        Returns
        -------
        str
            Canonical severity string ('CRITICAL', 'ERROR', 'WARNING', 'INFO', 'DEBUG').
        """
        if level is None:
            return cls.INFO
        if isinstance(level, int):
            return cls._LEVEL_MAP.get(level, cls.INFO)
        if isinstance(level, str):
            clean_str = level.strip().upper()
            return cls._LEVEL_MAP.get(clean_str, cls.INFO)
        return cls.INFO

    @classmethod
    def get_colors(cls, severity: str) -> QColor:
        """
        Retrieve the foreground QColor for a canonical severity.

        Parameters
        ----------
        severity : str
            Canonical severity string.

        Returns
        -------
        QColor
            Foreground color.
        """
        norm_sev = cls.normalize(severity)
        return cls._COLORS.get(
            norm_sev,
            QColor(200, 200, 200),
        )


@dataclass
class LogEntry:
    """
    Standardized immutable representation of a log record.

    Attributes
    ----------
    timestamp : str
        String timestamp of the log event.
    level : str
        Normalized severity level string.
    message : str
        Log message content.
    raw : Any, optional
        Reference to original source object (e.g., logging.LogRecord or dict).
    """

    timestamp: str
    level: str
    message: str
    origin: str = ""
    raw: Any = None

    @classmethod
    def from_object(cls, obj: Any) -> LogEntry:
        """
        Convert an arbitrary incoming logging object into a standardized LogEntry.

        Supports logging.LogRecord instances, dict instances (with various standard
        key names), LogEntry instances (pass-through), and raw strings.

        Parameters
        ----------
        obj : Any
            The raw log record to convert.

        Returns
        -------
        LogEntry
            The standardized log entry.
        """
        if isinstance(obj, cls):
            return obj

        if isinstance(obj, logging.LogRecord):
            # Format timestamp from LogRecord created timestamp if possible
            try:
                dt = datetime.fromtimestamp(obj.created, tz=UTC)
                ts = dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            except Exception:  # noqa: BLE001
                ts = str(getattr(obj, "asctime", "UNKNOWN TIME"))
            level = LogSeverity.normalize(obj.levelno)
            msg = obj.getMessage()
            origin = getattr(obj, "name", "")
            return cls(timestamp=ts, level=level, message=msg, origin=origin, raw=obj)

        if isinstance(obj, dict):
            # Attempt standard timestamp key names
            ts = str(
                obj.get("timestamp")
                or obj.get("time")
                or obj.get("@timestamp")
                or obj.get("date")
                or datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            )
            # Attempt standard level key names
            level_raw = (
                obj.get("level")
                or obj.get("levelname")
                or obj.get("severity")
                or obj.get("levelno")
                or "INFO"
            )
            level = LogSeverity.normalize(level_raw)
            # Attempt standard message key names
            msg = str(
                obj.get("message")
                or obj.get("msg")
                or obj.get("text")
                or obj.get("content")
                or ""
            )
            origin = str(
                obj.get("origin")
                or obj.get("logger")
                or obj.get("name")
                or ""
            )
            return cls(timestamp=ts, level=level, message=msg, origin=origin, raw=obj)

        # Fallback for raw string or other objects
        ts = datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return cls(timestamp=ts, level=LogSeverity.INFO, message=str(obj), origin="", raw=obj)


class LogTableModel(QStandardItemModel):
    """
    QStandardItemModel backing the QTableView.

    Manages three columns (Timestamp, Level, Message) and applies severity
    color anchors (BackgroundRole & ForegroundRole) to every cell in a row.
    """

    COL_TIMESTAMP = 0
    COL_LEVEL = 1
    COL_ORIGIN = 2
    COL_MESSAGE = 3
    COLUMN_COUNT = 4

    HEADERS: ClassVar[list[str]] = ["Timestamp", "Level", "Origin", "Message"]

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(0, self.COLUMN_COUNT, parent)
        self.setHorizontalHeaderLabels(self.HEADERS)
        self._entries: list[LogEntry] = []

    def add_entry(self, entry: LogEntry) -> None:
        """
        Append a single LogEntry row to the model.

        Parameters
        ----------
        entry : LogEntry
            LogEntry instance to insert.
        """
        self.add_entries([entry])

    def add_entries(self, entries: Sequence[LogEntry]) -> None:
        """
        Batch append multiple LogEntry objects for high-performance file loading.

        Parameters
        ----------
        entries : Sequence[LogEntry]
            Sequence of LogEntry items to add in a single batch.
        """
        if not entries:
            return

        rows: list[list[QStandardItem]] = []
        for entry in entries:
            self._entries.append(entry)
            fg_color = LogSeverity.get_colors(entry.level)
            fg_brush = QBrush(fg_color)

            # Column 0: Timestamp
            item_ts = QStandardItem(entry.timestamp)
            item_ts.setData(fg_brush, Qt.ItemDataRole.ForegroundRole)
            item_ts.setData(entry.level, Qt.ItemDataRole.UserRole)
            item_ts.setEditable(False)

            # Column 1: Level (formatted with bold font for emphasis)
            item_lvl = QStandardItem(entry.level)
            item_lvl.setData(fg_brush, Qt.ItemDataRole.ForegroundRole)
            item_lvl.setData(entry.level, Qt.ItemDataRole.UserRole)
            lvl_font = QFont()
            lvl_font.setBold(True)
            item_lvl.setData(lvl_font, Qt.ItemDataRole.FontRole)
            item_lvl.setEditable(False)

            item_origin = QStandardItem(entry.origin)
            item_origin.setData(fg_brush, Qt.ItemDataRole.ForegroundRole)
            item_origin.setData(entry.level, Qt.ItemDataRole.UserRole)
            item_origin.setEditable(False)

            # Column 3: Message
            item_msg = QStandardItem(entry.message)
            item_msg.setData(fg_brush, Qt.ItemDataRole.ForegroundRole)
            item_msg.setData(entry.level, Qt.ItemDataRole.UserRole)
            item_msg.setEditable(False)

            rows.append([item_ts, item_lvl, item_origin, item_msg])

        for row in rows:
            self.appendRow(row)

    def clear_logs(self) -> None:
        """Clear all log rows from the model and reset header labels."""
        self.removeRows(0, self.rowCount())
        self._entries.clear()
        self.setHorizontalHeaderLabels(self.HEADERS)

    def get_entry(self, row: int) -> LogEntry | None:
        """
        Retrieve the underlying LogEntry for a given row index.

        Parameters
        ----------
        row : int
            Row index in the source model.

        Returns
        -------
        LogEntry | None
            LogEntry if index is valid, else None.
        """
        if 0 <= row < len(self._entries):
            return self._entries[row]
        return None

    def get_all_entries(self) -> list[LogEntry]:
        """
        Return a copy of all stored LogEntry instances.

        Returns
        -------
        list[LogEntry]
            A list containing all stored LogEntry items.
        """
        return list(self._entries)


class LogFilterProxyModel(QSortFilterProxyModel):
    """
    High-performance QSortFilterProxyModel for filtering logs.

    Filters rows across all three columns (Timestamp, Level, Message) using
    Qt's QRegularExpression layer, and optionally filters by severity level.
    Zero Python row loops are used during filtering.
    """

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._filter_text: str = ""
        self._level_filter: str | None = None
        self._use_regex: bool = True
        self._compiled_regex = QRegularExpression(
            "", QRegularExpression.PatternOption.CaseInsensitiveOption
        )
        self.setDynamicSortFilter(True)

    def set_filter_text(self, text: str, use_regex: bool = True) -> None:
        """
        Update the filter text or regex pattern and invalidate current filter.

        Parameters
        ----------
        text : str
            Text string or regular expression pattern.
        use_regex : bool, default=True
            Whether to treat text as a regular expression.
        """
        if self._filter_text == text and self._use_regex == use_regex:
            return
        self._filter_text = text
        self._use_regex = use_regex

        if use_regex and text:
            rx = QRegularExpression(
                text, QRegularExpression.PatternOption.CaseInsensitiveOption
            )
            # If the user typed an incomplete/invalid regex, fall back to literal
            if rx.isValid():
                self._compiled_regex = rx
            else:
                self._compiled_regex = QRegularExpression(
                    QRegularExpression.escape(text),
                    QRegularExpression.PatternOption.CaseInsensitiveOption,
                )
        elif text:
            self._compiled_regex = QRegularExpression(
                QRegularExpression.escape(text),
                QRegularExpression.PatternOption.CaseInsensitiveOption,
            )
        else:
            self._compiled_regex = QRegularExpression("")

        self.invalidate()

    def set_level_filter(self, level: str | None) -> None:
        """
        Filter rows by a specific severity level (or None/'TOTAL' for all).

        Parameters
        ----------
        level : str | None
            Canonical severity string (e.g. 'ERROR'), or None/'TOTAL'.
        """
        norm_level = (
            None
            if (not level or level.upper() == LogSeverity.TOTAL)
            else LogSeverity.normalize(level)
        )
        if self._level_filter == norm_level:
            return
        self._level_filter = norm_level
        self.invalidate()

    def filterAcceptsRow(
        self, source_row: int, source_parent: QModelIndex | QPersistentModelIndex
    ) -> bool:
        """
        Override Qt's proxy filter method to evaluate severity and regex across columns.

        Parameters
        ----------
        source_row : int
            Source model row index.
        source_parent : QModelIndex
            Source model parent index.

        Returns
        -------
        bool
            True if row satisfies severity and text filter, False otherwise.
        """
        model = self.sourceModel()
        if not model:
            return True

        # Check severity level filter first
        if self._level_filter is not None:
            index_lvl = model.index(source_row, LogTableModel.COL_LEVEL, source_parent)
            row_level = str(model.data(index_lvl, Qt.ItemDataRole.DisplayRole) or "")
            if row_level != self._level_filter:
                return False

        # If no filter text is active, accept row
        if not self._filter_text:
            return True

        # Check across all three columns (Timestamp, Level, Message)
        for col in range(LogTableModel.COLUMN_COUNT):
            index = model.index(source_row, col, source_parent)
            text = str(model.data(index, Qt.ItemDataRole.DisplayRole) or "")
            match = self._compiled_regex.match(text)
            if match.hasMatch():
                return True

        return False


class LogMetricsModel(QStandardItemModel):
    """
    QStandardItemModel backing the left sidebar metrics summary (QTreeView).

    Displays dynamic counts for TOTAL, CRITICAL, ERROR, WARNING, INFO, and DEBUG.
    """

    SEVERITIES: ClassVar[list[str]] = [
        LogSeverity.TOTAL,
        LogSeverity.CRITICAL,
        LogSeverity.ERROR,
        LogSeverity.WARNING,
        LogSeverity.INFO,
        LogSeverity.DEBUG,
    ]

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(len(self.SEVERITIES), 2, parent)
        self.setHorizontalHeaderLabels(["Severity", "Count"])
        self._counts: dict[str, int] = {sev: 0 for sev in self.SEVERITIES}
        self._items_by_severity: dict[str, tuple[QStandardItem, QStandardItem]] = {}
        self._initialize_rows()

    def _initialize_rows(self) -> None:
        """Create and style default severity summary rows."""
        for row_idx, sev in enumerate(self.SEVERITIES):
            item_sev = QStandardItem(sev)
            item_sev.setEditable(False)

            item_cnt = QStandardItem("0")
            item_cnt.setEditable(False)

            # Apply severity background and foreground visual anchors
            if sev != LogSeverity.TOTAL:
                fg_color = LogSeverity.get_colors(sev)
                item_sev.setData(QBrush(fg_color), Qt.ItemDataRole.ForegroundRole)
                item_cnt.setData(QBrush(fg_color), Qt.ItemDataRole.ForegroundRole)
            else:
                # Distinct formatting for TOTAL row
                total_font = QFont()
                total_font.setBold(True)
                item_sev.setData(total_font, Qt.ItemDataRole.FontRole)
                item_cnt.setData(total_font, Qt.ItemDataRole.FontRole)

            item_sev.setData(sev, Qt.ItemDataRole.UserRole)
            item_cnt.setData(sev, Qt.ItemDataRole.UserRole)

            self.setItem(row_idx, 0, item_sev)
            self.setItem(row_idx, 1, item_cnt)
            self._items_by_severity[sev] = (item_sev, item_cnt)

    def increment(self, severity: str, count: int = 1) -> None:
        """
        Increment the count for a specific severity and the TOTAL count.

        Parameters
        ----------
        severity : str
            Normalized severity level string.
        count : int, default=1
            Number of records to add to the counter.
        """
        norm_sev = LogSeverity.normalize(severity)
        if norm_sev not in self._counts:
            norm_sev = LogSeverity.INFO

        self._counts[norm_sev] += count
        self._counts[LogSeverity.TOTAL] += count

        # Update display text for modified items
        _, cnt_item = self._items_by_severity[norm_sev]
        cnt_item.setText(str(self._counts[norm_sev]))

        _, total_item = self._items_by_severity[LogSeverity.TOTAL]
        total_item.setText(str(self._counts[LogSeverity.TOTAL]))

    def increment_batch(self, entries: Sequence[LogEntry]) -> None:
        """
        Increment metrics from a batch of LogEntry objects in a single pass.

        Parameters
        ----------
        entries : Sequence[LogEntry]
            Sequence of LogEntry instances.
        """
        if not entries:
            return

        batch_counts: dict[str, int] = {}
        total = 0
        for entry in entries:
            sev = LogSeverity.normalize(entry.level)
            batch_counts[sev] = batch_counts.get(sev, 0) + 1
            total += 1

        for sev, count in batch_counts.items():
            if sev in self._counts:
                self._counts[sev] += count
                _, cnt_item = self._items_by_severity[sev]
                cnt_item.setText(str(self._counts[sev]))

        self._counts[LogSeverity.TOTAL] += total
        _, total_item = self._items_by_severity[LogSeverity.TOTAL]
        total_item.setText(str(self._counts[LogSeverity.TOTAL]))

    def reset_counts(self) -> None:
        """Reset all severity metrics to zero."""
        for sev in self.SEVERITIES:
            self._counts[sev] = 0
            _, cnt_item = self._items_by_severity[sev]
            cnt_item.setText("0")

    def get_count(self, severity: str) -> int:
        """
        Get the current count for a given severity level.

        Parameters
        ----------
        severity : str
            Severity string ('TOTAL', 'ERROR', etc.).

        Returns
        -------
        int
            Current integer count.
        """
        return self._counts.get(severity.upper(), 0)

    def get_severity_from_index(self, index: QModelIndex) -> str | None:
        """
        Retrieve the severity string corresponding to a QModelIndex.

        Parameters
        ----------
        index : QModelIndex
            QModelIndex clicked or selected in the tree view.

        Returns
        -------
        str | None
            Severity string if valid index, else None.
        """
        if not index.isValid():
            return None
        item = self.itemFromIndex(index)
        if item:
            return str(item.data(Qt.ItemDataRole.UserRole) or "")
        return None
