import dataclasses
import datetime
import enum
import logging
from typing import Any, ClassVar

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QRegularExpression,
    QSortFilterProxyModel,
    Qt,
)
from PySide6.QtGui import QColor, QFont, QStandardItem, QStandardItemModel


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
    origin: str
    message: str
    raw: Any = None

    @classmethod
    def from_object(cls, obj) -> LogEntry:

        if isinstance(obj, cls):
            return obj

        elif isinstance(obj, logging.LogRecord):
            dt = datetime.datetime.fromtimestamp(obj.created, tz=datetime.UTC)
            ts = dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            level = obj.levelname
            origin = obj.name
            msg = obj.getMessage()

            return cls(
                timestamp=ts, level=level, origin=origin, message=msg, raw=obj
            )

        elif isinstance(obj, dict):
            ts = obj.get("timestamp", "")
            level = obj.get("level", "")
            origin = obj.get("origin", "")
            msg = obj.get("message", "")

            return cls(
                timestamp=ts, level=level, origin=origin, message=msg, raw=obj
            )

        else:
            raise TypeError(
                f"Cannot create LogEntry from object of type {type(obj)}"
            )


class LogColors(enum.Enum):
    CRITICAL = QColor("#ef4444")
    ERROR = QColor("#f38ba8")
    WARNING = QColor("#f9e2af")
    INFO = QColor("#94e2d5")
    DEBUG = QColor("#89b4fa")


class LogTableModel(QStandardItemModel):
    COL_TS = 0
    COL_LVL = 1
    COL_ORIGIN = 2
    COL_MSG = 3

    HEADERS: ClassVar[list[str]] = ["Timestamp", "Level", "Origin", "Message"]

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setColumnCount(len(self.HEADERS))
        self.setHorizontalHeaderLabels(self.HEADERS)

        self._entries: list = []

    def add_entry(self, log) -> LogEntry:
        entry = LogEntry.from_object(log)
        # print(f"Received {entry} on Model.")
        self._entries.append(entry)

        fg_color = (
            LogColors[entry.level].value
            if entry.level in LogColors.__members__
            else QColor("white")
        )

        ts_item = QStandardItem(entry.timestamp)
        ts_item.setData(entry.timestamp, role=Qt.ItemDataRole.UserRole)
        ts_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
        ts_item.setEditable(False)

        lvl_item = QStandardItem(entry.level)
        lvl_item.setData(entry.level, role=Qt.ItemDataRole.UserRole)
        lvl_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
        lvl_item.setEditable(False)

        origin_item = QStandardItem(entry.origin)
        origin_item.setData(entry.origin, role=Qt.ItemDataRole.UserRole)
        origin_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
        origin_item.setEditable(False)

        msg_item = QStandardItem(entry.message)
        msg_item.setData(entry.message, role=Qt.ItemDataRole.UserRole)
        msg_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
        msg_item.setEditable(False)

        row = [ts_item, lvl_item, origin_item, msg_item]

        self.appendRow(row)

        return entry

    def clear_entries(self):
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


class LogMetricsModel(QStandardItemModel):
    LEVELS: ClassVar[list[str]] = [
        "TOTAL",
        "DEBUG",
        "INFO",
        "WARNING",
        "ERROR",
        "CRITICAL",
    ]

    def __init__(self, parent=None):
        super().__init__(parent)

        self._counts: dict[str, int] = {lvl: 0 for lvl in self.LEVELS}
        self._metrics_items: dict[str, tuple[QStandardItem, QStandardItem]] = {}

        self._init_rows()

    def _init_rows(self):
        self.setColumnCount(2)
        self.setHorizontalHeaderLabels(["Level", "Count"])
        for idx, lvl in enumerate(self.LEVELS):
            lvl_item = QStandardItem(lvl)
            lvl_item.setEditable(False)

            count_item = QStandardItem(str(self._counts[lvl]))
            count_item.setEditable(False)

            if lvl != "TOTAL":
                fg_color = LogColors[lvl].value
                lvl_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
                count_item.setData(
                    fg_color, role=Qt.ItemDataRole.ForegroundRole
                )
            else:
                total_font = QFont()
                total_font.setBold(True)
                lvl_item.setData(lvl, role=Qt.ItemDataRole.FontRole)
                count_item.setData(
                    self._counts[lvl], role=Qt.ItemDataRole.FontRole
                )

            lvl_item.setData(lvl, role=Qt.ItemDataRole.UserRole)
            count_item.setData(self._counts[lvl], role=Qt.ItemDataRole.UserRole)

            self.setItem(idx, 0, lvl_item)
            self.setItem(idx, 1, count_item)

            self._metrics_items[lvl] = (lvl_item, count_item)

    def increment(self, level: str, count: int = 1):
        if level not in self._counts:
            self._counts[level] = 0
        self._counts[level] += count
        self._counts["TOTAL"] += count

        self._metrics_items[level][1].setText(str(self._counts[level]))
        self._metrics_items["TOTAL"][1].setText(str(self._counts["TOTAL"]))

    def clear_metrics(self):
        self._counts = {lvl: 0 for lvl in self.LEVELS}
        for _, count_item in self._metrics_items.values():
            count_item.setText("0")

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


class LogFilterModel(QSortFilterProxyModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._text_filter: str = ""
        self._use_regex: bool = True
        self._level_filter: str | None = None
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

    def set_level_filter(self, level: str | None):

        if not level or level.upper() == "TOTAL":
            level = None
        if self._level_filter == level:
            return  # No change

        self._level_filter = level
        self.invalidate()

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

        if self._level_filter:
            level_index: QModelIndex = model.index(
                source_row, LogTableModel.COL_LVL, source_parent
            )
            level = str(
                model.data(level_index, Qt.ItemDataRole.DisplayRole) or ""
            )
            if level != self._level_filter:
                return False

        # If no text filter is active, accept row
        if not self._text_filter:
            return True

        for col in range(model.columnCount()):
            index = model.index(source_row, col, source_parent)
            text = str(model.data(index, Qt.ItemDataRole.DisplayRole) or "")
            if text and self._compiled_regex.match(text).hasMatch():
                return True
        return False
