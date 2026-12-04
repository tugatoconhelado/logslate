"""Virtual Qt table model storing log entries in a bounded ring buffer."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar

from PySide6.QtCore import (
    QAbstractTableModel,
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    Qt,
)
from PySide6.QtGui import QColor, QFont

from ..theme import ColorInput, _ColorResolver
from ..types import LogEntry, LogInput

_INVALID_INDEX = QModelIndex()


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
        self,
        parent: QObject | None = None,
        max_entries: int = DEFAULT_MAX_ENTRIES,
        *,
        color_resolver: _ColorResolver | None = None,
    ) -> None:
        """
        Initialize the virtual log table model.

        Parameters
        ----------
        parent : QObject | None, optional
            Parent ``QObject``, by default ``None``.
        max_entries : int, default=10_000
            Maximum ring-buffer capacity (clamped to a minimum of ``10``).
        color_resolver : _ColorResolver | None, optional
            Optional shared color resolver. When ``None``, creates an isolated
            resolver for standalone model usage.
        """
        super().__init__(parent)

        self._max_entries: int = max(10, max_entries)
        self._entries: list[LogEntry] = []
        self._expanded_rows: dict[int, int] = {}  # source_row, id(entry)
        self._colors: _ColorResolver = (
            color_resolver if color_resolver is not None else _ColorResolver()
        )

        self._bold_font = QFont()
        self._bold_font.setBold(True)

    @property
    def max_entries(self) -> int:
        """Return the ring-buffer capacity of the table model."""
        return self._max_entries

    @property
    def custom_level_names(self) -> frozenset[str]:
        """Return custom (non-standard) level names defined in color overrides."""
        return self._colors.custom_level_names

    def refresh_colors(self) -> None:
        """Emit ``dataChanged`` for ``ForegroundRole`` across all rows."""
        if self._entries:
            top_left = self.index(0, 0)
            bottom_right = self.index(len(self._entries) - 1, len(self.HEADERS) - 1)
            self.dataChanged.emit(
                top_left, bottom_right, [Qt.ItemDataRole.ForegroundRole]
            )

    def set_dark_mode(self, dark: bool) -> None:
        """
        Switch the fallback built-in severity palette between dark and light.

        Parameters
        ----------
        dark : bool
            ``True`` to use ``LogColors.dark()``, ``False`` for ``LogColors.light()``.
        """
        if self._colors.set_dark_mode(dark):
            self.refresh_colors()

    def set_colors(self, colors: ColorInput) -> None:
        """
        Apply per-model severity color overrides and repaint existing rows.

        Parameters
        ----------
        colors : LogColors | Mapping[str, str | QColor]
            Palette dataclass or mapping of severity names to colors. Levels
            omitted from ``colors`` continue using the active built-in palette.
        """
        self._colors.set_colors(colors)
        self.refresh_colors()

    def reset_colors(self) -> None:
        """Clear all color overrides and revert to the active built-in palette."""
        if self._colors.reset_colors():
            self.refresh_colors()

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
            return self._colors.resolve(entry.level)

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
                self._expanded_rows: dict[int, int] = {
                    r - overflow: eid
                    for r, eid in self._expanded_rows.items()
                    if r >= overflow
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

    @property
    def expanded_row_ids(self) -> dict[int, int]:
        """Return a snapshot mapping expanded source row indices to entry IDs."""
        return dict(self._expanded_rows)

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
            del self._expanded_rows[row]
            expanded = False
        else:
            self._expanded_rows[row] = id(self._entries[row])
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
