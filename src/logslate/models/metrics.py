"""Hierarchical sidebar tree model tracking severity and origin counts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar

from PySide6.QtCore import (
    QObject,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QStandardItem, QStandardItemModel

from ..theme import ColorInput, _coerce_colors, _resolve_level_color
from ..types import LogEntry, LogSeverity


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
        self._dark_mode: bool = True
        self._color_overrides: dict[str, QColor] = {}
        self._custom_color_override: QColor | None = None

        self._init_rows()
        self.itemChanged.connect(self._on_item_changed)

    def _refresh_level_colors(self) -> None:
        """Update ``ForegroundRole`` on all child level items without filter emits."""
        prev_updating = self._updating_checks
        self._updating_checks = True
        try:
            for lvl, (lvl_item, count_item) in self._metrics_items.items():
                if lvl == "TOTAL":
                    continue
                fg_color = _resolve_level_color(
                    lvl,
                    dark=self._dark_mode,
                    overrides=self._color_overrides,
                    custom_override=self._custom_color_override,
                )
                lvl_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
                count_item.setData(fg_color, role=Qt.ItemDataRole.ForegroundRole)
        finally:
            self._updating_checks = prev_updating

    def set_dark_mode(self, dark: bool) -> None:
        """
        Switch the fallback built-in severity palette between dark and light.

        Parameters
        ----------
        dark : bool
            ``True`` to use ``LogColors.dark()``, ``False`` for ``LogColors.light()``.
        """
        if self._dark_mode == dark:
            return
        self._dark_mode = dark
        self._refresh_level_colors()

    def set_colors(self, colors: ColorInput) -> None:
        """
        Apply per-model severity color overrides and update sidebar rows.

        Parameters
        ----------
        colors : LogColors | Mapping[str, str | QColor]
            Palette dataclass or mapping of severity names to colors.
        """
        self._color_overrides, self._custom_color_override = _coerce_colors(colors)
        self._refresh_level_colors()

    def reset_colors(self) -> None:
        """Clear all color overrides and revert sidebar rows to built-in colors."""
        if not self._color_overrides and self._custom_color_override is None:
            return
        self._color_overrides.clear()
        self._custom_color_override = None
        self._refresh_level_colors()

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
                fg_color = _resolve_level_color(
                    lvl,
                    dark=self._dark_mode,
                    overrides=self._color_overrides,
                    custom_override=self._custom_color_override,
                )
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
        """
        Reset all counts to zero and prune dynamic custom-level and origin rows.

        Retains the built-in ``LEVELS`` rows and the ``ORIGINS`` root while
        removing stale dynamic children from previous files or sessions via
        batch ``removeRows()`` calls. Emits ``checked_levels_changed`` or
        ``checked_origins_changed`` if pruning changed the active filter sets.
        """
        prev_checked_levels = self.get_checked_levels()
        prev_checked_origins = self.get_checked_origins()
        base_levels = set(self.LEVELS)

        prev_updating = self._updating_checks
        self._updating_checks = True
        try:
            # Remove dynamically added custom level rows beyond the built-in levels
            if self._total_item is not None:
                base_child_count = len(self.LEVELS) - 1
                extra_count = self._total_item.rowCount() - base_child_count
                if extra_count > 0:
                    self._total_item.removeRows(base_child_count, extra_count)

            for lvl in list(self._counts):
                if lvl not in base_levels:
                    del self._counts[lvl]
                    self._metrics_items.pop(lvl, None)
                else:
                    self._counts[lvl] = 0

            for _, count_item in self._metrics_items.values():
                count_item.setText("0")

            # Sync TOTAL tri-state from remaining built-in levels
            if self._total_item is not None:
                child_states = [
                    item.checkState()
                    for name, (item, _) in self._metrics_items.items()
                    if name != "TOTAL"
                ]
                if all(s == Qt.CheckState.Checked for s in child_states):
                    self._total_item.setCheckState(Qt.CheckState.Checked)
                elif all(s == Qt.CheckState.Unchecked for s in child_states):
                    self._total_item.setCheckState(Qt.CheckState.Unchecked)
                else:
                    self._total_item.setCheckState(Qt.CheckState.PartiallyChecked)

            # Remove all dynamic origin child rows and reset ORIGINS root
            if self._origins_item is not None:
                origin_child_count = self._origins_item.rowCount()
                if origin_child_count > 0:
                    self._origins_item.removeRows(0, origin_child_count)
                self._origins_item.setCheckState(Qt.CheckState.Checked)

            for orig in list(self._origin_counts):
                if orig != "ORIGINS":
                    del self._origin_counts[orig]
                    self._origin_items.pop(orig, None)
                else:
                    self._origin_counts[orig] = 0

            for _, count_item in self._origin_items.values():
                count_item.setText("0")
        finally:
            self._updating_checks = prev_updating

        new_checked_levels = self.get_checked_levels()
        if new_checked_levels != prev_checked_levels:
            self.checked_levels_changed.emit(new_checked_levels)

        new_checked_origins = self.get_checked_origins()
        if new_checked_origins != prev_checked_origins:
            self.checked_origins_changed.emit(new_checked_origins)

    def set_level_checked(self, level: str, checked: bool) -> bool:
        """
        Set the checkbox state for a severity level (or ``"TOTAL"``).

        Parameters
        ----------
        level : str
            Severity level name (e.g., ``"INFO"``, ``"ERROR"``, ``"TOTAL"``).
        checked : bool
            ``True`` to check the row, ``False`` to uncheck it.

        Returns
        -------
        bool
            ``True`` if the level row exists and was updated, ``False`` otherwise.
        """
        clean = level.strip().upper()
        key = "TOTAL" if clean == "TOTAL" else LogSeverity.normalize(level)
        pair = self._metrics_items.get(key)
        if pair is None:
            return False
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        pair[0].setCheckState(state)
        return True

    def set_origin_checked(self, origin: str, checked: bool) -> bool:
        """
        Set the checkbox state for a logger/module origin (or ``"ORIGINS"``).

        Parameters
        ----------
        origin : str
            Origin name (empty strings map to ``"(default)"``) or ``"ORIGINS"``.
        checked : bool
            ``True`` to check the row, ``False`` to uncheck it.

        Returns
        -------
        bool
            ``True`` if the origin row exists and was updated, ``False`` otherwise.
        """
        key = origin.strip() if origin else "(default)"
        pair = self._origin_items.get(key)
        if pair is None:
            return False
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        pair[0].setCheckState(state)
        return True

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
