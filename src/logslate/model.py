"""Definition of LogEntry, LogSeverity, and Qt models for display and filtering."""

from __future__ import annotations

import dataclasses
import datetime
import logging
import re
import traceback
from collections.abc import Mapping, Sequence
from typing import Any, ClassVar, Protocol, TypeAlias

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QStandardItem, QStandardItemModel

_INVALID_INDEX = QModelIndex()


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
    MARKER = "MARKER"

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
        MARKER: QColor("#fab387"),
    }
    DEFAULT_CUSTOM_COLOR: ClassVar[QColor] = QColor(
        "#cba6f7"
    )  # Mauve for custom levels

    @classmethod
    def register_level(cls, name: str, color: str | QColor) -> str:
        """Register a custom log level and its display color."""
        clean_name = name.strip().upper()
        cls._COLORS[clean_name] = QColor(color) if isinstance(color, str) else color
        return clean_name

    @classmethod
    def normalize(cls, level: str | int | None) -> str:
        """Normalize aliases and numbers while preserving custom level names."""
        if level is None:
            return cls.INFO
        if isinstance(level, int):
            if level in cls._ALIASES:
                return cls._ALIASES[level]
            # Check if a custom level name was registered in Python's logging module
            custom_name = logging.getLevelName(level)
            if isinstance(custom_name, str) and not custom_name.startswith("Level "):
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


class LoguruMessage(Protocol):
    """Structural protocol matching a ``loguru.Message`` object."""

    @property
    def record(self) -> Mapping[str, Any]:
        """Return the structured loguru record mapping."""
        ...


@dataclasses.dataclass(slots=True)
class LogEntry:
    """
    Standardized representation of a log record.

    Attributes
    ----------
    timestamp : str
        Formatted timestamp string of the log event.
    level : str
        Normalized severity level name (e.g., ``"INFO"``, ``"ERROR"``).
    message : str
        Log message text (may contain multiple lines for stack traces).
    origin : str, default=""
        Logger name or module identifier.
    raw : Any, optional
        Reference to original source object (e.g., mapping or raw line),
        or ``None`` when dropped to avoid retaining traceback frame references.
    """

    timestamp: str
    level: str
    message: str
    origin: str = ""
    raw: Any = None

    @staticmethod
    def _first_present(mapping: Mapping[str, Any], keys: tuple[str, ...]) -> object:
        """
        Return the first non-empty, non-``None`` value for ``keys`` in ``mapping``.

        Preserves falsy numeric values such as ``0`` (e.g., ``logging.NOTSET``).

        Parameters
        ----------
        mapping : Mapping[str, Any]
            Source mapping to search.
        keys : tuple[str, ...]
            Candidate key names in lookup priority order.

        Returns
        -------
        object
            First matching value that is neither ``None`` nor ``""``, or ``""``
            if none match.
        """
        for key in keys:
            if key in mapping:
                value = mapping[key]
                if value is not None and value != "":
                    return value
        return ""

    @classmethod
    def from_object(cls, obj: LogInput) -> LogEntry:
        """
        Convert an incoming log object into a standardized ``LogEntry``.

        Supports ``LogEntry`` instances (pass-through), Loguru ``Message``
        objects, ``logging.LogRecord`` instances, ``dict``/``Mapping`` objects
        with common key aliases, and plain strings.

        Parameters
        ----------
        obj : LogInput
            Raw log record to convert.

        Returns
        -------
        LogEntry
            Standardized log entry.
        """
        if isinstance(obj, cls):
            return obj

        rec = getattr(obj, "record", None)
        if isinstance(rec, Mapping):
            # Loguru Message object is a str with a record mapping attribute
            # see https://loguru.readthedocs.io/en/stable/api/logger.html
            ts = rec["time"].strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            level = LogSeverity.normalize(rec["level"].name)
            origin = str(rec.get("name") or "")
            msg = str(rec.get("message") or "")

            exc = rec.get("exception")
            if exc and exc.type is not None:
                tb_str: str = "".join(
                    traceback.format_exception(exc.type, exc.value, exc.traceback)
                ).rstrip()
                msg = f"{msg}\n{tb_str}" if msg else tb_str

            return cls(timestamp=ts, level=level, origin=origin, message=msg, raw=None)

        elif isinstance(obj, logging.LogRecord):
            # Format timestamp from LogRecord created timestamp if possible
            dt = datetime.datetime.fromtimestamp(obj.created)
            ts = dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            level = LogSeverity.normalize(obj.levelname)
            origin = obj.name
            msg = obj.getMessage()

            if obj.exc_info and obj.exc_info[0] is not None:
                tb_str: str = "".join(
                    traceback.format_exception(*obj.exc_info)
                ).rstrip()
                msg = f"{msg}\n{tb_str}" if msg else tb_str

            elif obj.exc_text:
                msg = f"{msg}\n{obj.exc_text}" if msg else str(obj.exc_text)

            return cls(timestamp=ts, level=level, origin=origin, message=msg, raw=None)

        elif isinstance(obj, Mapping):
            ts = str(
                cls._first_present(obj, ("timestamp", "time", "@timestamp", "date"))
            )
            level_raw = cls._first_present(
                obj, ("level", "levelname", "severity", "levelno")
            )
            level = LogSeverity.normalize(
                level_raw if isinstance(level_raw, str | int) else None
            )

            origin = str(cls._first_present(obj, ("origin", "logger", "name")))
            msg = str(cls._first_present(obj, ("message", "msg", "text", "content")))

            return cls(timestamp=ts, level=level, origin=origin, message=msg, raw=obj)

        # Fallback for raw string or other objects
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return cls(
            timestamp=ts,
            level="INFO",
            message=str(obj),
            origin="",
            raw=obj,
        )


LogInput: TypeAlias = (
    LogEntry | logging.LogRecord | LoguruMessage | Mapping[str, Any] | str
)


class LogTableModel(QAbstractTableModel):
    """
    Virtual ``QAbstractTableModel`` backing the log ``QTableView``.

    Stores ``LogEntry`` dataclasses in a bounded ring buffer and computes cell
    data lazily on demand for visible rows.
    """

    COL_TS = 0
    COL_LVL = 1
    COL_ORIGIN = 2
    COL_MSG = 3
    MAX_DEFAULT_LINES = 1
    DEFAULT_MAX_ENTRIES = 10_000

    HEADERS: ClassVar[list[str]] = ["Timestamp", "Level", "Origin", "Message"]

    def __init__(
        self, parent: QObject | None = None, max_entries: int = DEFAULT_MAX_ENTRIES
    ) -> None:
        super().__init__(parent)

        self._max_entries: int = max(10, max_entries)
        self._entries: list[LogEntry] = []
        self._expanded_rows: set[int] = set()

        self._bold_font = QFont()
        self._bold_font.setBold(True)

    # =========================================================================
    # QAbstractTableModel overrides
    # =========================================================================

    def rowCount(
        self, parent: QModelIndex | QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        """Return the number of rows in the model."""
        if parent.isValid():
            return 0

        return len(self._entries)

    def columnCount(
        self, parent: QModelIndex | QPersistentModelIndex = _INVALID_INDEX
    ) -> int:
        """Return the number of columns in the model."""
        if parent.isValid():
            return 0
        return len(self.HEADERS)

    def headerData(
        self,
        section: int,
        orientation: Qt.Orientation,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> str | None:
        """Return the header label for the given section and orientation."""
        if (
            orientation == Qt.Orientation.Horizontal
            and role == Qt.ItemDataRole.DisplayRole
            and 0 <= section < len(self.HEADERS)
        ):
            return self.HEADERS[section]
        return None

    def data(
        self,
        index: QModelIndex | QPersistentModelIndex,
        role: int = Qt.ItemDataRole.DisplayRole,
    ) -> str | QColor | QFont | None:
        """Return the data for the given index and role."""
        if not index.isValid():
            return None

        row: int = index.row()
        if not (0 <= row < len(self._entries)):
            return None

        entry: LogEntry = self._entries[row]
        col: int = index.column()

        if role == Qt.ItemDataRole.DisplayRole:
            if col == self.COL_TS:
                return entry.timestamp
            if col == self.COL_LVL:
                return entry.level
            if col == self.COL_ORIGIN:
                return entry.origin
            if col == self.COL_MSG:
                if row in self._expanded_rows:
                    return entry.message
                return self.format_preview(entry.message)

        elif role == Qt.ItemDataRole.UserRole:
            if col == self.COL_TS:
                return entry.timestamp
            if col == self.COL_LVL:
                return entry.level
            if col == self.COL_ORIGIN:
                return entry.origin
            if col == self.COL_MSG:
                return entry.message

        elif role == Qt.ItemDataRole.ForegroundRole:
            return LogSeverity.get_color(entry.level)

        elif role == Qt.ItemDataRole.FontRole and col == self.COL_LVL:
            return self._bold_font

        return None

    # =========================================================================
    # Adding entries
    # =========================================================================

    def add_entry(self, log: LogInput) -> LogEntry:
        """
        Append a single LogEntry row to the model.

        Parameters
        ----------
        log : LogInput
            A LogEntry instance, logging.LogRecord, loguru message, mapping, or str.

        Returns
        -------
        entry : LogEntry
            LogEntry instance to insert.
        """
        entry = LogEntry.from_object(log)
        self.add_entries([entry])
        return entry

    def add_entries(self, entries: Sequence[LogEntry]) -> list[LogEntry]:
        """
        Batch append multiple LogEntry objects in a single transaction.

        Evicts oldest entries if max_entries is exceeded and returns evicted items.

        Parameters
        ----------
        entries : Sequence[LogEntry]
            Sequence of LogEntry items to add in a single batch.

        Returns
        -------
        list[LogEntry]
            List of evicted LogEntry items if the model exceeded max_entries.
        """
        if not entries:
            return []

        evicted: list[LogEntry] = []

        # Case 1: Incoming batch alone is larger than max_entries
        if len(entries) >= self._max_entries:
            evicted = list(self._entries) + list(entries[: -self._max_entries])
            kept = list(entries[-self._max_entries :])
            self.beginResetModel()
            self._entries = kept
            self._expanded_rows.clear()
            self.endResetModel()
            return evicted

        # Case 2: Adding the batch exceeds max_entries
        overflow = len(self._entries) + len(entries) - self._max_entries
        if overflow > 0:
            evicted = self._entries[:overflow]
            self.beginRemoveRows(QModelIndex(), 0, overflow - 1)
            del self._entries[:overflow]
            if self._expanded_rows:
                self._expanded_rows: set[int] = {
                    r - overflow for r in self._expanded_rows if r >= overflow
                }
            self.endRemoveRows()

        # Append the new batch
        start_row: int = len(self._entries)
        end_row: int = start_row + len(entries) - 1

        self.beginInsertRows(QModelIndex(), start_row, end_row)
        self._entries.extend(entries)
        self.endInsertRows()
        return evicted

    def clear_entries(self) -> None:
        """Clear all log rows from the model."""
        if not self._entries:
            return
        self.beginResetModel()
        self._entries.clear()
        self._expanded_rows.clear()
        self.endResetModel()

    # =========================================================================
    # Formatting preview and expansion
    # =========================================================================

    @property
    def expanded_rows(self) -> frozenset[int]:
        """Return a read-only snapshot of currently expanded source row indices."""
        return frozenset(self._expanded_rows)

    def toggle_expansion(self, row: int) -> bool:
        """
        Toggle multi-line expansion state for a source row.

        Parameters
        ----------
        row : int
            Zero-based source row index to expand or collapse.

        Returns
        -------
        bool
            ``True`` if the row is now expanded, ``False`` if collapsed or if
            ``row`` is out of bounds.
        """
        if not (0 <= row < len(self._entries)):
            return False
        if row in self._expanded_rows:
            self._expanded_rows.remove(row)
            expanded = False
        else:
            self._expanded_rows.add(row)
            expanded = True
        msg_index = self.index(row, self.COL_MSG)
        self.dataChanged.emit(msg_index, msg_index, [Qt.ItemDataRole.DisplayRole])
        return expanded

    @classmethod
    def format_preview(cls, message: str, max_lines: int | None = None) -> str:
        """
        Truncate a multi-line message to ``max_lines`` for collapsed display.

        Parameters
        ----------
        message : str
            Full log message text.
        max_lines : int | None, optional
            Maximum number of lines to display. Defaults to
            ``MAX_DEFAULT_LINES`` when ``None``.

        Returns
        -------
        str
            Original message if within ``max_lines``, otherwise a truncated
            preview indicating how many lines are hidden.
        """
        if "\n" not in message and "\r" not in message:
            return message
        limit = cls.MAX_DEFAULT_LINES if max_lines is None else max_lines
        lines = message.splitlines()
        if len(lines) <= limit:
            return message
        shown = "\n".join(lines[:limit])
        hidden = len(lines) - limit
        if limit == 1:
            return f"{shown}   [+{hidden} lines]"
        return f"{shown}\n... [+{hidden} more lines — double-click to expand]"

    # =========================================================================
    # Fetching entries
    # =========================================================================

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
            The LogEntry at the specified row, or None if the row index
            is out of bounds.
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
    """
    Hierarchical metrics and filter model backing the sidebar QTreeView.

    Maintains real-time counts and tri-state checkboxes for:
    - Root node 'TOTAL': child rows for standard/custom severity levels.
    - Root node 'ORIGINS': dynamically populated child rows for each logger/module.
    """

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
    checked_origins_changed = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)

        self._counts: dict[str, int] = {lvl: 0 for lvl in self.LEVELS}
        self._metrics_items: dict[str, tuple[QStandardItem, QStandardItem]] = {}
        self._total_item: QStandardItem | None = None

        self._origin_counts: dict[str, int] = {"ORIGINS": 0}
        self._origin_items: dict[str, tuple[QStandardItem, QStandardItem]] = {}
        self._origins_item: QStandardItem | None = None

        self._updating_checks: bool = False

        self._init_rows()
        self.itemChanged.connect(self._on_item_changed)

    def _init_rows(self) -> None:
        self.setColumnCount(2)
        self.setHorizontalHeaderLabels(["Filter", "Count"])
        for lvl in self.LEVELS:
            self._add_level_row(lvl)

        self._add_origin_row("ORIGINS")

    # =========================================================================
    # Row creation and checkbox checking
    # =========================================================================

    def _add_level_row(self, lvl: str) -> None:
        """
        Create a row for ``TOTAL`` (root) or a child severity level.

        Sets all item roles before attaching the row to the model and guards
        against re-entrant ``itemChanged`` signals. Dynamic children inherit
        ``Unchecked`` when ``TOTAL`` is currently unchecked so the active
        filter remains consistent.

        Parameters
        ----------
        lvl : str
            Severity level name (``"TOTAL"`` or a normalized level).
        """
        prev_updating = self._updating_checks
        self._updating_checks = True
        try:
            self._counts[lvl] = 0
            lvl_item = QStandardItem(lvl)
            lvl_item.setEditable(False)
            lvl_item.setCheckable(True)

            if (
                lvl != "TOTAL"
                and self._total_item is not None
                and self._total_item.checkState() == Qt.CheckState.Unchecked
            ):
                initial_state = Qt.CheckState.Unchecked
            else:
                initial_state = Qt.CheckState.Checked
            lvl_item.setCheckState(initial_state)

            count_item = QStandardItem("0")
            count_item.setEditable(False)

            lvl_item.setData(lvl, role=Qt.ItemDataRole.UserRole)
            count_item.setData(0, role=Qt.ItemDataRole.UserRole)

            if lvl == "TOTAL":
                lvl_item.setAutoTristate(True)
                total_font = QFont()
                total_font.setBold(True)
                lvl_item.setData(total_font, role=Qt.ItemDataRole.FontRole)
                count_item.setData(total_font, role=Qt.ItemDataRole.FontRole)
                self._total_item = lvl_item
                self._metrics_items[lvl] = (lvl_item, count_item)
                self.appendRow([lvl_item, count_item])
            else:
                fg_color = LogSeverity.get_color(lvl)
                lvl_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
                count_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
                self._metrics_items[lvl] = (lvl_item, count_item)
                if self._total_item is not None:
                    self._total_item.appendRow([lvl_item, count_item])
                else:
                    self.appendRow([lvl_item, count_item])
        finally:
            self._updating_checks = prev_updating

    def _add_origin_row(self, origin: str) -> None:
        """
        Create a row for ``ORIGINS`` (root) or a child logger/module origin.

        Sets all item roles before attaching the row to the model and guards
        against re-entrant ``itemChanged`` signals. Dynamic children inherit
        ``Unchecked`` when ``ORIGINS`` is currently unchecked so the active
        filter remains consistent.

        Parameters
        ----------
        origin : str
            Origin key (``"ORIGINS"`` or a cleaned logger/module name).
        """
        prev_updating = self._updating_checks
        self._updating_checks = True
        try:
            self._origin_counts[origin] = 0

            orig_item = QStandardItem(origin)
            orig_item.setEditable(False)
            orig_item.setCheckable(True)

            if (
                origin != "ORIGINS"
                and self._origins_item is not None
                and self._origins_item.checkState() == Qt.CheckState.Unchecked
            ):
                initial_state = Qt.CheckState.Unchecked
            else:
                initial_state = Qt.CheckState.Checked
            orig_item.setCheckState(initial_state)

            count_item = QStandardItem("0")
            count_item.setEditable(False)

            orig_item.setData(origin, role=Qt.ItemDataRole.UserRole)
            count_item.setData(0, role=Qt.ItemDataRole.UserRole)

            if origin == "ORIGINS":
                orig_item.setAutoTristate(True)
                bold_font = QFont()
                bold_font.setBold(True)
                orig_item.setData(bold_font, role=Qt.ItemDataRole.FontRole)
                count_item.setData(bold_font, role=Qt.ItemDataRole.FontRole)
                self._origins_item = orig_item
                self._origin_items[origin] = (orig_item, count_item)
                self.appendRow([orig_item, count_item])
            else:
                self._origin_items[origin] = (orig_item, count_item)
                if self._origins_item is not None:
                    self._origins_item.appendRow([orig_item, count_item])
                else:
                    self.appendRow([orig_item, count_item])
        finally:
            self._updating_checks = prev_updating

    def _on_item_changed(self, item: QStandardItem) -> None:
        """Synchronize checkbox states and emit checked levels or origins."""
        if self._updating_checks or item.column() != 0:
            return

        key = item.data(Qt.ItemDataRole.UserRole)
        if not key:
            return

        is_origin: bool = (
            item is self._origins_item or item.parent() is self._origins_item
        )
        root_item = self._origins_item if is_origin else self._total_item
        root_key = "ORIGINS" if is_origin else "TOTAL"
        items_dict = self._origin_items if is_origin else self._metrics_items

        self._updating_checks = True

        try:
            if key == root_key:
                # User clicked TOTAL -> apply its state to all child levels
                target_state = item.checkState()

                if target_state == Qt.CheckState.PartiallyChecked:
                    target_state = Qt.CheckState.Checked
                    item.setCheckState(target_state)

                for name, (child_item, _) in items_dict.items():
                    if name != root_key:
                        child_item.setCheckState(target_state)

            else:
                # User clicked a child level -> recalculate TOTAL tri-state
                child_states = [
                    child_item.checkState()
                    for name, (child_item, _) in items_dict.items()
                    if name != root_key
                ]

                if root_item is not None and child_states:
                    if all(s == Qt.CheckState.Checked for s in child_states):
                        root_item.setCheckState(Qt.CheckState.Checked)
                    elif all(s == Qt.CheckState.Unchecked for s in child_states):
                        root_item.setCheckState(Qt.CheckState.Unchecked)
                    else:
                        root_item.setCheckState(Qt.CheckState.PartiallyChecked)

        finally:
            self._updating_checks = False

        if is_origin:
            self.checked_origins_changed.emit(self.get_checked_origins())
        else:
            self.checked_levels_changed.emit(self.get_checked_levels())

    def get_checked_levels(self) -> set[str] | None:
        """Return the set of checked level names, or None if all levels are checked."""
        total_children = len(self._metrics_items) - 1
        checked = {
            name
            for name, (item, _) in self._metrics_items.items()
            if name != "TOTAL" and item.checkState() == Qt.CheckState.Checked
        }
        if len(checked) == total_children:
            return None  # All levels enabled (no filtering needed)
        return checked

    # =========================================================================
    # Increment counts
    # =========================================================================

    def increment(self, level: str, count: int = 1) -> None:
        """
        Adjust the count for a specific severity level and ``TOTAL``.

        Counts are clamped to a minimum of ``0``. Passing the reserved root
        key ``"TOTAL"`` is ignored to prevent double-counting.

        Parameters
        ----------
        level : str
            Severity level name (normalized via ``LogSeverity.normalize``).
        count : int, default=1
            Delta to apply (positive to increment, negative to decrement).
        """
        norm_level = LogSeverity.normalize(level)
        if norm_level == "TOTAL":
            return
        if norm_level not in self._metrics_items:
            self._add_level_row(norm_level)
            self.checked_levels_changed.emit(self.get_checked_levels())
        self._counts[norm_level] = max(0, self._counts[norm_level] + count)
        self._counts["TOTAL"] = max(0, self._counts["TOTAL"] + count)
        self._metrics_items[norm_level][1].setText(str(self._counts[norm_level]))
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

        batch_counts: dict[str, int] = {}
        origin_counts: dict[str, int] = {}
        for entry in entries:
            lvl = LogSeverity.normalize(entry.level)
            batch_counts[lvl] = batch_counts.get(lvl, 0) + 1
            orig = entry.origin.strip() if entry.origin else "(default)"
            origin_counts[orig] = origin_counts.get(orig, 0) + 1

        for lvl, count in batch_counts.items():
            self.increment(lvl, count)

        for orig, count in origin_counts.items():
            self.increment_origin(orig, count)

    def decrement_batch(self, entries: Sequence[LogEntry]) -> None:
        """Decrement metrics for a batch of evicted LogEntry objects."""
        if not entries:
            return

        batch_counts: dict[str, int] = {}
        origin_counts: dict[str, int] = {}
        for entry in entries:
            lvl = LogSeverity.normalize(entry.level)
            batch_counts[lvl] = batch_counts.get(lvl, 0) + 1
            orig = entry.origin.strip() if entry.origin else "(default)"
            origin_counts[orig] = origin_counts.get(orig, 0) + 1

        for lvl, count in batch_counts.items():
            self.increment(lvl, -count)

        for orig, count in origin_counts.items():
            self.increment_origin(orig, -count)

    def increment_origin(self, origin: str, count: int = 1) -> None:
        """
        Adjust the count for a specific logger/module origin and ``ORIGINS``.

        Counts are clamped to a minimum of ``0``. Passing the reserved root
        key ``"ORIGINS"`` is ignored to prevent double-counting.

        Parameters
        ----------
        origin : str
            Logger or module name string (empty strings map to ``"(default)"``).
        count : int, default=1
            Delta to apply (positive to increment, negative to decrement).
        """
        clean_origin: str = origin.strip() if origin else "(default)"
        if clean_origin == "ORIGINS":
            return
        if clean_origin not in self._origin_items:
            self._add_origin_row(clean_origin)
            self.checked_origins_changed.emit(self.get_checked_origins())
        self._origin_counts[clean_origin] = max(
            0, self._origin_counts[clean_origin] + count
        )
        self._origin_counts["ORIGINS"] = max(0, self._origin_counts["ORIGINS"] + count)
        self._origin_items[clean_origin][1].setText(
            str(self._origin_counts[clean_origin])
        )
        self._origin_items["ORIGINS"][1].setText(str(self._origin_counts["ORIGINS"]))

    def clear_metrics(self) -> None:
        """Reset all metrics to zero."""
        for lvl in self._counts:
            self._counts[lvl] = 0
        for _, count_item in self._metrics_items.values():
            count_item.setText("0")

        for orig in self._origin_counts:
            self._origin_counts[orig] = 0

        for _, count_item in self._origin_items.values():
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

    def get_all_counts(self) -> dict[str, int]:
        """
        Get a copy of all severity counts.

        Returns
        -------
        dict[str, int]
            Dictionary mapping severity levels to their counts.
        """
        return dict(self._counts)

    def get_checked_origins(self) -> set[str] | None:
        """Return checked origin names, or None if all origins are checked."""
        total_children = len(self._origin_items) - 1
        if total_children <= 0:
            return None
        checked = {
            name
            for name, (item, _) in self._origin_items.items()
            if name != "ORIGINS" and item.checkState() == Qt.CheckState.Checked
        }
        if len(checked) == total_children:
            return None
        return checked


class LogFilterModel(QSortFilterProxyModel):
    """Filter model for log entries, supporting regex and level/origin filtering."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._text_filter: str = ""
        self._use_regex: bool = True
        self._allowed_levels: set[str] | None = None
        self._allowed_origins: set[str] | None = None
        self._compiled_regex: re.Pattern[str] | None = None

    def set_text_filter(self, text: str, use_regex: bool = True) -> None:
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

        self._text_filter: str = text
        self._use_regex: bool = use_regex

        if not text:
            self._compiled_regex = None

        elif use_regex:
            try:
                self._compiled_regex = re.compile(text, re.IGNORECASE)
            except re.error:
                # Fallback to literal match if regex is incomplete or invalid
                self._compiled_regex = re.compile(re.escape(text), re.IGNORECASE)
        else:
            self._compiled_regex = re.compile(re.escape(text), re.IGNORECASE)

        self.invalidate()

    def set_allowed_levels(self, levels: set[str] | None) -> None:
        """
        Filter rows to only the specified severity levels.

        Level names are normalized via ``LogSeverity.normalize`` so lowercase
        or alias inputs (e.g., ``{"info", "warn"}``) match consistently.

        Parameters
        ----------
        levels : set[str] | None
            Allowed severity names, or ``None`` to show all levels.
        """
        normalized = (
            {LogSeverity.normalize(lvl) for lvl in levels}
            if levels is not None
            else None
        )
        if self._allowed_levels == normalized:
            return
        self._allowed_levels = normalized
        self.invalidate()

    def set_level_filter(self, level: str | None) -> None:
        """Single-level convenience filter (kept for backwards compatibility)."""
        if not level or level.upper() == "TOTAL":
            self.set_allowed_levels(None)
        else:
            self.set_allowed_levels({level.upper()})

    def set_allowed_origins(self, origins: set[str] | None) -> None:
        """Filter rows to only the specified set of origins (or None to show all)."""
        if self._allowed_origins == origins:
            return
        self._allowed_origins = set(origins) if origins is not None else None
        self.invalidate()

    def filterAcceptsRow(
        self,
        source_row: int,
        source_parent: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        """
        Evaluate severity level, module origin, and regex filter for a source row.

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

        if not isinstance(model, LogTableModel):
            return True  # Fallback for unexpected source model types

        entry = model.get_entry(source_row)
        if entry is None:
            return False

        if self._allowed_levels is not None and entry.level not in self._allowed_levels:
            return False

        if self._allowed_origins is not None:
            orig = entry.origin.strip() if entry.origin else "(default)"
            if orig not in self._allowed_origins:
                return False

        if not self._text_filter:
            return True

        rx = self._compiled_regex
        if rx is None:
            return True

        return bool(
            rx.search(entry.message)
            or rx.search(entry.origin)
            or rx.search(entry.timestamp)
            or rx.search(entry.level)
        )
