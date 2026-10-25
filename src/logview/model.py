import dataclasses
import datetime
import enum
import logging
from typing import Any, ClassVar, Sequence

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QRegularExpression,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QStandardItem, QStandardItemModel


class LogSeverity:
    """Severity definitions, alias normalization, and extensible color palette."""

    TOTAL = "TOTAL"
    TRACE = "TRACE"
    DEBUG = "DEBUG"
    INFO = "INFO"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"

    # Only map synonyms/aliases and standard Python/Loguru integer level numbers
    _ALIASES: ClassVar[dict[str | int, str]] = {
        5: TRACE,  # Loguru TRACE
        logging.DEBUG: DEBUG,  # 10
        logging.INFO: INFO,  # 20
        25: SUCCESS,  # Loguru SUCCESS
        logging.WARNING: WARNING,  # 30
        logging.ERROR: ERROR,  # 40
        logging.CRITICAL: CRITICAL,  # 50
        "WARN": WARNING,
        "FATAL": CRITICAL,
        "CRIT": CRITICAL,
        "ERR": ERROR,
        "INFORMATION": INFO,
        "DBG": DEBUG,
    }

    # Catppuccin Mocha palette + fallback color for unregistered custom levels
    _COLORS: ClassVar[dict[str, QColor]] = {
        TRACE: QColor("#b4befe"),  # Lavender
        DEBUG: QColor("#89b4fa"),  # Blue
        INFO: QColor("#94e2d5"),  # Teal
        SUCCESS: QColor("#a6e3a1"),  # Green
        WARNING: QColor("#f9e2af"),  # Yellow
        ERROR: QColor("#f38ba8"),  # Red
        CRITICAL: QColor("#ef4444"),  # Ruby Red
    }
    DEFAULT_CUSTOM_COLOR: ClassVar[QColor] = QColor(
        "#cba6f7"
    )  # Mauve for custom levels

    @classmethod
    def register_level(cls, name: str, color: str | QColor) -> str:
        """Register a custom log level and its display color."""
        clean_name = name.strip().upper()
        cls._COLORS[clean_name] = (
            QColor(color) if isinstance(color, str) else color
        )
        return clean_name

    @classmethod
    def normalize(cls, level: str | int | None) -> str:
        """
        Normalize aliases and numbers while preserving custom level names.
        """
        if level is None:
            return cls.INFO
        if isinstance(level, int):
            if level in cls._ALIASES:
                return cls._ALIASES[level]
            # Check if a custom level name was registered in Python's logging module
            custom_name = logging.getLevelName(level)
            if isinstance(custom_name, str) and not custom_name.startswith(
                "Level "
            ):
                return custom_name.strip().upper()
            return f"LEVEL {level}"
        if isinstance(level, str):
            clean = level.strip().upper()
            if not clean:
                return cls.INFO
            if clean.isdigit():
                return cls.normalize(int(clean))
            # If it's a known alias (e.g. "WARN" -> "WARNING"), map it;
            # otherwise KEEP the custom level name (e.g. "AUDIT" -> "AUDIT")!
            return cls._ALIASES.get(clean, clean)
        return cls.INFO

    @classmethod
    def get_color(cls, level: str) -> QColor:
        """Get the QColor for a standard or custom level."""
        norm = cls.normalize(level)
        return cls._COLORS.get(norm, cls.DEFAULT_CUSTOM_COLOR)


@dataclasses.dataclass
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
    def from_object(cls, obj) -> LogEntry:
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

        elif isinstance(obj, logging.LogRecord):
            # Format timestamp from LogRecord created timestamp if possible

            dt = datetime.datetime.fromtimestamp(obj.created, tz=datetime.UTC)
            ts = dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            level = LogSeverity.normalize(obj.levelname)
            origin = obj.name
            msg = obj.getMessage()

            return cls(
                timestamp=ts, level=level, origin=origin, message=msg, raw=obj
            )

        elif isinstance(obj, dict):
            ts = str(
                obj.get("timestamp")
                or obj.get("time")
                or obj.get("@timestamp")
                or obj.get("date")
                or ""
            )
            level_raw = (
                obj.get("level")
                or obj.get("levelname")
                or obj.get("severity")
                or obj.get("levelno")
                or ""
            )
            level = LogSeverity.normalize(level_raw)

            origin = str(
                obj.get("origin") or obj.get("logger") or obj.get("name") or ""
            )
            msg = str(
                obj.get("message")
                or obj.get("msg")
                or obj.get("text")
                or obj.get("content")
                or ""
            )

            return cls(
                timestamp=ts, level=level, origin=origin, message=msg, raw=obj
            )

        # Fallback for raw string or other objects
        ts = datetime.datetime.now(datetime.UTC).strftime(
            "%Y-%m-%d %H:%M:%S.%f"
        )[:-3]
        return cls(
            timestamp=ts,
            level="INFO",
            message=str(obj),
            origin="",
            raw=obj,
        )


class LogTableModel(QStandardItemModel):
    """
    QStandardItemModel backing the QTableView.

    Manages 4 columns (Timestamp, Level, Origin, Message) and applies severity
    color anchors (BackgroundRole & ForegroundRole) to every cell in a row.
    """

    COL_TS = 0
    COL_LVL = 1
    COL_ORIGIN = 2
    COL_MSG = 3
    MAX_DEFAULT_LINES = 8

    HEADERS: ClassVar[list[str]] = ["Timestamp", "Level", "Origin", "Message"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(len(self.HEADERS))
        self.setHorizontalHeaderLabels(self.HEADERS)

        self._entries: list = []

    def add_entry(self, log) -> LogEntry:
        """
        Append a single LogEntry row to the model.

        Parameters
        ----------
        entry : LogEntry
            LogEntry instance to insert.
        """
        entry = LogEntry.from_object(log)
        self.add_entries([entry])
        return entry

    @classmethod
    def format_preview(cls, message: str, max_lines: int | None = None) -> str:
        """
        Truncate message to max_lines if it exceeds the limit.

        Parameters
        ----------
        message : str
            The log message to format.
        max_lines : int, optional
            Maximum number of lines to display. If None, defaults to
            MAX_DEFAULT_LINES.

        Returns
        -------
        str
            The formatted message, truncated with an ellipsis if necessary.

        """
        limit = cls.MAX_DEFAULT_LINES if max_lines is None else max_lines
        lines = message.splitlines()
        if len(lines) <= limit:
            return message
        shown = "\n".join(lines[:limit])
        hidden = len(lines) - limit
        if limit == 1:
            return f"{shown}   [+{hidden} lines]"
        return f"{shown}\n... [+{hidden} more lines — double-click to expand]"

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
            fg_color = LogSeverity.get_color(entry.level)

            # Column 0: Timestamp
            item_ts = QStandardItem(entry.timestamp)
            item_ts.setData(fg_color, Qt.ItemDataRole.ForegroundRole)
            item_ts.setData(entry.timestamp, Qt.ItemDataRole.UserRole)
            item_ts.setEditable(False)

            # Column 1: Level
            item_lvl = QStandardItem(entry.level)
            item_lvl.setData(fg_color, Qt.ItemDataRole.ForegroundRole)
            item_lvl.setData(entry.level, Qt.ItemDataRole.UserRole)
            lvl_font = QFont()
            lvl_font.setBold(True)
            item_lvl.setData(lvl_font, Qt.ItemDataRole.FontRole)
            item_lvl.setEditable(False)

            item_origin = QStandardItem(entry.origin)
            item_origin.setData(fg_color, Qt.ItemDataRole.ForegroundRole)
            item_origin.setData(entry.origin, Qt.ItemDataRole.UserRole)
            item_origin.setEditable(False)

            # Column 3: Message
            item_msg = QStandardItem(self.format_preview(entry.message))
            item_msg.setData(fg_color, Qt.ItemDataRole.ForegroundRole)
            item_msg.setData(entry.message, Qt.ItemDataRole.UserRole)
            item_msg.setEditable(False)

            rows.append([item_ts, item_lvl, item_origin, item_msg])

        for row in rows:
            self.appendRow(row)

    def clear_entries(self):
        """Clear all log rows from the model and reset header labels."""
        self.removeRows(0, self.rowCount())
        self._entries.clear()
        self.setHorizontalHeaderLabels(self.HEADERS)

    def get_entry(self, row: int) -> LogEntry | None:
        """
        Get the LogEntry at the specified row.

        Parameters
        ----------
        row : int
            The row index of the log entry to retrieve.

        Returns
        -------
        LogEntry | None
            The LogEntry at the specified row, or None if the row index is out of bounds.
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


class LogMetricsModel(QStandardItemModel):
    LEVELS: ClassVar[list[str]] = [
        "TOTAL",
        "TRACE",
        "DEBUG",
        "INFO",
        "SUCCESS",
        "WARNING",
        "ERROR",
        "CRITICAL",
    ]

    checked_levels_changed = Signal(object)

    def __init__(self, parent=None):
        super().__init__(parent)

        self._counts: dict[str, int] = {lvl: 0 for lvl in self.LEVELS}
        self._metrics_items: dict[str, tuple[QStandardItem, QStandardItem]] = {}
        self._total_item: QStandardItem | None = None
        self._updating_checks: bool = False

        self._init_rows()
        self.itemChanged.connect(self._on_item_changed)

    def _init_rows(self):
        self.setColumnCount(2)
        self.setHorizontalHeaderLabels(["Level", "Count"])
        for lvl in self.LEVELS:
            self._add_level_row(lvl)

    def increment(self, level: str, count: int = 1):
        """
        Increment the count for a specific level and the TOTAL count.

        Parameters
        ----------
        level: str
            Normalized severity level string.
        count : int, default=1
            Number of records to add to the counter.
        """

        norm_level = LogSeverity.normalize(level)
        if norm_level not in self._metrics_items:
            self._add_level_row(
                norm_level
            )  # <-- Dynamically adds custom level to sidebar!
        self._counts[norm_level] += count
        self._counts["TOTAL"] += count
        self._metrics_items[norm_level][1].setText(
            str(self._counts[norm_level])
        )
        self._metrics_items["TOTAL"][1].setText(str(self._counts["TOTAL"]))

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
        for entry in entries:
            self.increment(entry.level, 1)

    def clear_metrics(self):
        """Reset all severity metrics to zero."""
        for lvl in self._counts:
            self._counts[lvl] = 0
        for _, count_item in self._metrics_items.values():
            count_item.setText("0")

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

    def get_level_from_index(self, index: QModelIndex) -> str | None:
        """
        Get the log level from the given index.

        Parameters
        ----------
        index : QModelIndex
            The index to retrieve the log level from.

        Returns
        -------
        str | None
            The log level corresponding to the index, or None if invalid.
        """
        if not index.isValid():
            return None

        level_item = self.itemFromIndex(index.siblingAtColumn(0))
        if level_item:
            return level_item.data(Qt.ItemDataRole.UserRole)
        return None

    def _add_level_row(self, lvl: str) -> None:
        """Create a row for TOTAL (root) or a child severity level with a checkbox."""
        self._counts[lvl] = 0
        lvl_item = QStandardItem(lvl)
        lvl_item.setEditable(False)
        lvl_item.setCheckable(True)
        lvl_item.setCheckState(Qt.CheckState.Checked)

        count_item = QStandardItem("0")
        count_item.setEditable(False)

        if lvl == "TOTAL":
            lvl_item.setAutoTristate(True)
            total_font = QFont()
            total_font.setBold(True)
            lvl_item.setData(total_font, role=Qt.ItemDataRole.FontRole)
            count_item.setData(total_font, role=Qt.ItemDataRole.FontRole)

            self.appendRow([lvl_item, count_item])
            self._total_item = lvl_item
        else:
            fg_color = LogSeverity.get_color(lvl)
            lvl_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
            count_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)

            if self._total_item is not None:
                self._total_item.appendRow([lvl_item, count_item])

            else:
                self.appendRow([lvl_item, count_item])

        lvl_item.setData(lvl, role=Qt.ItemDataRole.UserRole)
        count_item.setData(0, role=Qt.ItemDataRole.UserRole)
        self._metrics_items[lvl] = (lvl_item, count_item)

    def _on_item_changed(self, item: QStandardItem) -> None:
        """Synchronize parent/child checkbox states and emit checked levels."""
        if self._updating_checks or item.column() != 0:
            return

        lvl = item.data(Qt.ItemDataRole.UserRole)

        if not lvl:
            return

        self._updating_checks = True

        try:
            if lvl == "TOTAL":
                # User clicked TOTAL -> apply its state to all child levels
                target_state = item.checkState()

                if target_state == Qt.CheckState.PartiallyChecked:
                    target_state = Qt.CheckState.Checked
                    item.setCheckState(target_state)

                for name, (child_item, _) in self._metrics_items.items():
                    if name != "TOTAL":
                        child_item.setCheckState(target_state)

            else:
                # User clicked a child level -> recalculate TOTAL tri-state
                child_states = [
                    child_item.checkState()
                    for name, (child_item, _) in self._metrics_items.items()
                    if name != "TOTAL"
                ]

                if self._total_item is not None and child_states:
                    if all(s == Qt.CheckState.Checked for s in child_states):
                        self._total_item.setCheckState(Qt.CheckState.Checked)
                    elif all(
                        s == Qt.CheckState.Unchecked for s in child_states
                    ):
                        self._total_item.setCheckState(Qt.CheckState.Unchecked)
                    else:
                        self._total_item.setCheckState(
                            Qt.CheckState.PartiallyChecked
                        )

        finally:
            self._updating_checks = False

        self.checked_levels_changed.emit(self.get_checked_levels())

    def get_checked_levels(self) -> set[str] | None:
        """
        Return the set of checked level names, or None if all levels are checked.
        """
        total_children = len(self._metrics_items) - 1
        checked = {
            name
            for name, (item, _) in self._metrics_items.items()
            if name != "TOTAL" and item.checkState() == Qt.CheckState.Checked
        }
        if len(checked) == total_children:
            return None  # All levels enabled (no filtering needed)
        return checked


class LogFilterModel(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._text_filter: str = ""
        self._use_regex: bool = True
        self._allowed_levels: set[str] | None = None
        self._compiled_regex = QRegularExpression(
            "", QRegularExpression.PatternOption.CaseInsensitiveOption
        )

    def set_text_filter(self, text: str, use_regex: bool = True):
        """
        Update the filter text or regex pattern and invalidate current filter.

        Parameters
        ----------
        text : str
            Text string or regular expression pattern.
        use_regex : bool, default=True
            Whether to treat text as a regular expression.
        """
        if self._text_filter == text and self._use_regex == use_regex:
            return  # No change

        self._text_filter = text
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
            self._compiled_regex = QRegularExpression(
                "", QRegularExpression.PatternOption.CaseInsensitiveOption
            )

        self.invalidate()

    def set_allowed_levels(self, levels: set[str] | None) -> None:
        """
        Filter rows to only the specified set of levels (or None to show all).
        """
        if self._allowed_levels == levels:
            return
        self._allowed_levels = set(levels) if levels is not None else None
        self.invalidate()

    def set_level_filter(self, level: str | None) -> None:
        """Single-level convenience filter (kept for backwards compatibility)."""
        if not level or level.upper() == "TOTAL":
            self.set_allowed_levels(None)
        else:
            self.set_allowed_levels({level.upper()})

    def filterAcceptsRow(
        self,
        source_row: int,
        source_parent: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        """
        Override Qt's proxy filter method to evaluate level and regex across columns.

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

        # Check multi-level checkbox filter
        if self._allowed_levels is not None:
            level_index: QModelIndex = model.index(
                source_row, LogTableModel.COL_LVL, source_parent
            )
            level = str(
                model.data(level_index, Qt.ItemDataRole.DisplayRole) or ""
            )
            if level not in self._allowed_levels:
                return False

        # If no text filter is active, accept row
        if not self._text_filter:
            return True

        for col in range(model.columnCount()):
            index = model.index(source_row, col, source_parent)
            text = str(model.data(index, Qt.ItemDataRole.UserRole) or "")
            if text and self._compiled_regex.match(text).hasMatch():
                return True
        return False
