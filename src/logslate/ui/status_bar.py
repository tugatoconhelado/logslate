"""Bottom status bar widget displaying row counts, progress, and active filters."""

from __future__ import annotations

from collections.abc import Collection

from PySide6.QtCore import Slot
from PySide6.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QWidget

__all__ = ["LogStatusBar"]


_MAX_SUMMARY_VALUE_LEN = 60


def _truncate(text: str, limit: int = _MAX_SUMMARY_VALUE_LEN) -> tuple[str, bool]:
    """Truncate ``text`` with ``...`` when it exceeds ``limit`` characters."""
    if len(text) <= limit:
        return text, False
    return f"{text[: limit - 3]}...", True


class LogStatusBar(QWidget):
    """
    Bottom status bar for ``LogViewerWidget``.

    Follows Qt's methods-down encapsulation: external callers update status
    text, row counts, and active filter summaries through semantic slots
    without accessing internal ``QLabel`` widgets directly.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Initialize the status bar labels and horizontal layout.

        Parameters
        ----------
        parent : QWidget | None, optional
            Parent widget, by default ``None``.
        """
        super().__init__(parent)
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(6, 2, 6, 4)

        self._status_lbl = QLabel("No logs loaded", self)
        self._status_lbl.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        self._filter_status_lbl = QLabel("Level Filter: All", self)

        self._layout.addWidget(self._status_lbl, stretch=1)
        self._layout.addWidget(self._filter_status_lbl)

    @property
    def message(self) -> str:
        """Return the current primary status message text."""
        return self._status_lbl.text()

    @property
    def filter_summary(self) -> str:
        """Return the current active-filter summary text."""
        return self._filter_status_lbl.text()

    @Slot(str)
    def set_message(self, text: str) -> None:
        """
        Update the primary status message label.

        Parameters
        ----------
        text : str
            Status text to display (e.g., loading progress or export result).
        """
        self._status_lbl.setText(text)

    def set_counts(self, total: int, visible: int) -> None:
        """
        Update the primary status label from total and visible row counts.

        Parameters
        ----------
        total : int
            Total number of entries stored in the table model.
        visible : int
            Number of entries currently visible after filtering.
        """
        if total == 0:
            self._status_lbl.setText("No logs loaded")
        elif total == visible:
            self._status_lbl.setText(f"Showing all {total:,} logs")
        else:
            self._status_lbl.setText(f"Showing {visible:,} of {total:,} logs")

    def set_filter_summary(
        self,
        *,
        allowed_levels: Collection[str] | None,
        allowed_origins: Collection[str] | None,
        text_filter: str,
        regex_error: str | None = None,
    ) -> None:
        """
        Update the filter summary label for active level, origin, and text filters.

        Parameters
        ----------
        allowed_levels : Collection[str] | None
            Allowed severity names, or ``None`` when all levels are shown.
        allowed_origins : Collection[str] | None
            Allowed origin names, or ``None`` when all origins are shown.
        text_filter : str
            Active text/regex filter query (empty string when unfiltered).
        """
        if allowed_levels is None:
            level_part = "Level Filter: All"
        elif not allowed_levels:
            level_part = "Level Filter: None"
        else:
            sorted_lvls = ", ".join(sorted(allowed_levels))
            level_part = f"Level Filter: {sorted_lvls}"

        parts = [level_part]

        if allowed_origins is not None:
            if not allowed_origins:
                parts.append("Origins: None")
            else:
                parts.append(f"Origins: {len(allowed_origins)} selected")

        truncated = False
        full_parts = list(parts)

        if text_filter:
            if regex_error:
                short_err, truncated = _truncate(regex_error)
                parts.append(f"Invalid regex: {short_err}")
                full_parts.append(f"Invalid regex: {regex_error}")
            else:
                short_text, truncated = _truncate(text_filter)
                parts.append(f"Text: '{short_text}'")
                full_parts.append(f"Text: '{text_filter}'")

        self._filter_status_lbl.setText(" | ".join(parts))
        self._filter_status_lbl.setToolTip(" | ".join(full_parts) if truncated else "")
