"""Qt proxy model filtering log entries by level, origin, and text/regex."""

from __future__ import annotations

import re

from PySide6.QtCore import (
    QModelIndex,
    QObject,
    QPersistentModelIndex,
    QSortFilterProxyModel,
)

from ..types import LogSeverity
from .table import LogTableModel


class LogFilterModel(QSortFilterProxyModel):
    """Filter model for log entries, supporting regex and level/origin filtering."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._text_filter: str = ""
        self._use_regex: bool = True
        self._allowed_levels: set[str] | None = None
        self._allowed_origins: set[str] | None = None
        self._compiled_regex: re.Pattern[str] | None = None
        self._literal_needle: str = ""
        self._case_sensitive: bool = False
        self._regex_error: str | None = None

    @property
    def allowed_levels(self) -> frozenset[str] | None:
        """Return a read-only snapshot of allowed severity levels, or ``None``."""
        return (
            frozenset(self._allowed_levels)
            if self._allowed_levels is not None
            else None
        )

    @property
    def allowed_origins(self) -> frozenset[str] | None:
        """Return a read-only snapshot of allowed origin names, or ``None``."""
        return (
            frozenset(self._allowed_origins)
            if self._allowed_origins is not None
            else None
        )

    @property
    def text_filter(self) -> str:
        """Return the active text or regex filter string."""
        return self._text_filter

    @property
    def use_regex(self) -> bool:
        """Return whether regex filtering is currently enabled."""
        return self._use_regex

    @property
    def case_sensitive(self) -> bool:
        """Return whether text filtering is case-sensitive."""
        return self._case_sensitive

    @property
    def regex_error(self) -> str | None:
        """Return the regex compilation error in fallback mode, or ``None``."""
        return self._regex_error

    def set_text_filter(
        self, text: str, use_regex: bool = True, *, case_sensitive: bool = False
    ) -> None:
        """
        Update the filter text or regex pattern and invalidate current filter.

        Parameters
        ----------
        text : str
            Text string or regular expression pattern.
        use_regex : bool, default=True
            Whether to treat ``text`` as a regular expression. When ``False``
            (or when ``text`` is an invalid regex), literal substring matching
            is used without regex compilation.
        case_sensitive : bool, default=False
            Whether matching is case-sensitive.
        """
        if (
            self._text_filter == text
            and self._use_regex == use_regex
            and self._case_sensitive == case_sensitive
        ):
            return  # No change

        self._text_filter: str = text
        self._use_regex: bool = use_regex
        self._case_sensitive: bool = case_sensitive

        if not text:
            self._compiled_regex = None
            self._literal_needle = ""
            self._regex_error = None
        elif use_regex:
            flags = 0 if case_sensitive else re.IGNORECASE
            try:
                self._compiled_regex = re.compile(text, flags)
                self._literal_needle = ""
                self._regex_error = None
            except re.error as exc:
                self._compiled_regex = None
                self._literal_needle = text if case_sensitive else text.casefold()
                self._regex_error = str(exc)
        else:
            self._compiled_regex = None
            self._literal_needle = text if case_sensitive else text.casefold()
            self._regex_error = None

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
        Evaluate severity level, module origin, and text/regex filter for a source row.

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
        if rx is not None:
            return bool(
                rx.search(entry.message)
                or rx.search(entry.origin)
                or rx.search(entry.timestamp)
                or rx.search(entry.level)
            )

        needle = self._literal_needle
        if self._case_sensitive:
            return (
                needle in entry.message
                or needle in entry.origin
                or needle in entry.timestamp
                or needle in entry.level
            )
        return (
            needle in entry.message.casefold()
            or needle in entry.origin.casefold()
            or needle in entry.timestamp.casefold()
            or needle in entry.level.casefold()
        )
