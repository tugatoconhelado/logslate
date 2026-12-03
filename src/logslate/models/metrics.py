"""Hierarchical sidebar tree model tracking severity and origin counts."""

from __future__ import annotations

from collections.abc import Sequence
from typing import ClassVar, Literal

from PySide6.QtCore import (
    QObject,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QStandardItem, QStandardItemModel

from ..theme import ColorInput, _ColorResolver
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

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        color_resolver: _ColorResolver | None = None,
    ) -> None:
        """
        Initialize the hierarchical sidebar metrics model.

        Parameters
        ----------
        parent : QObject | None, optional
            Parent ``QObject``, by default ``None``.
        color_resolver : _ColorResolver | None, optional
            Optional shared color resolver. When ``None``, creates an isolated
            resolver for standalone model usage.
        """
        super().__init__(parent)

        self._counts: dict[str, int] = {lvl: 0 for lvl in self.LEVELS}
        self._metrics_items: dict[str, tuple[QStandardItem, QStandardItem]] = {}
        self._total_item: QStandardItem | None = None

        self._origin_counts: dict[str, int] = {"ORIGINS": 0}
        self._origin_items: dict[str, tuple[QStandardItem, QStandardItem]] = {}
        self._origins_item: QStandardItem | None = None

        self._updating_checks: bool = False
        self._colors: _ColorResolver = (
            color_resolver if color_resolver is not None else _ColorResolver()
        )

        self._init_rows()
        self.itemChanged.connect(self._on_item_changed)

    def refresh_colors(self) -> None:
        """Update ``ForegroundRole`` on all child level items without filter emits."""
        prev_updating = self._updating_checks
        self._updating_checks = True
        try:
            for lvl, (lvl_item, count_item) in self._metrics_items.items():
                if lvl == "TOTAL":
                    continue
                fg_color = self._colors.resolve(lvl)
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
        if self._colors.set_dark_mode(dark):
            self.refresh_colors()

    def set_colors(self, colors: ColorInput) -> None:
        """
        Apply per-model severity color overrides and update sidebar rows.

        Parameters
        ----------
        colors : LogColors | Mapping[str, str | QColor]
            Palette dataclass or mapping of severity names to colors.
        """
        self._colors.set_colors(colors)
        self.refresh_colors()

    def reset_colors(self) -> None:
        """Clear all color overrides and revert sidebar rows to built-in colors."""
        if self._colors.reset_colors():
            self.refresh_colors()

    def _init_rows(self) -> None:
        self.setColumnCount(2)
        self.setHorizontalHeaderLabels(["Filter", "Count"])
        for lvl in self.LEVELS:
            self._add_level_row(lvl)

        self._add_origin_row("ORIGINS")

    # =========================================================================
    # Row creation and checkbox checking
    # =========================================================================

    def _create_tree_row(
        self,
        key: str,
        *,
        is_root: bool,
        parent_item: QStandardItem | None,
        foreground: QColor | None = None,
    ) -> tuple[QStandardItem, QStandardItem]:
        """
        Build a checkable ``(label_item, count_item)`` tree row and attach it.

        Dynamic children inherit ``Unchecked`` when their root parent is
        currently unchecked so an active "uncheck all" filter stays consistent.

        Parameters
        ----------
        key : str
            Row label and ``UserRole`` identifier.
        is_root : bool
            ``True`` for top-level tristate roots (``"TOTAL"`` / ``"ORIGINS"``).
        parent_item : QStandardItem | None
            Parent root item for child rows, or ``None`` to append at top level.
        foreground : QColor | None, optional
            Optional foreground color applied to both label and count items.

        Returns
        -------
        tuple[QStandardItem, QStandardItem]
            Created ``(label_item, count_item)`` pair.
        """
        label_item = QStandardItem(key)
        label_item.setEditable(False)
        label_item.setCheckable(True)

        if (
            not is_root
            and parent_item is not None
            and parent_item.checkState() == Qt.CheckState.Unchecked
        ):
            initial_state = Qt.CheckState.Unchecked
        else:
            initial_state = Qt.CheckState.Checked
        label_item.setCheckState(initial_state)

        count_item = QStandardItem("0")
        count_item.setEditable(False)

        label_item.setData(key, role=Qt.ItemDataRole.UserRole)
        count_item.setData(0, role=Qt.ItemDataRole.UserRole)

        if is_root:
            label_item.setAutoTristate(True)
            bold_font = QFont()
            bold_font.setBold(True)
            label_item.setData(bold_font, role=Qt.ItemDataRole.FontRole)
            count_item.setData(bold_font, role=Qt.ItemDataRole.FontRole)
        elif foreground is not None:
            label_item.setData(foreground, role=Qt.ItemDataRole.ForegroundRole)
            count_item.setData(foreground, role=Qt.ItemDataRole.ForegroundRole)

        if not is_root and parent_item is not None:
            parent_item.appendRow([label_item, count_item])
        else:
            self.appendRow([label_item, count_item])

        return label_item, count_item

    def _add_level_row(self, lvl: str) -> None:
        """
        Create a row for ``TOTAL`` (root) or a child severity level.

        Parameters
        ----------
        lvl : str
            Severity level name (``"TOTAL"`` or a normalized level).
        """
        prev_updating = self._updating_checks
        self._updating_checks = True
        try:
            self._counts[lvl] = 0
            is_root = lvl == "TOTAL"
            fg_color = None if is_root else self._colors.resolve(lvl)
            pair = self._create_tree_row(
                lvl,
                is_root=is_root,
                parent_item=self._total_item,
                foreground=fg_color,
            )
            if is_root:
                self._total_item = pair[0]
            self._metrics_items[lvl] = pair
        finally:
            self._updating_checks = prev_updating

    def _add_origin_row(self, origin: str) -> None:
        """
        Create a row for ``ORIGINS`` (root) or a child logger/module origin.

        Parameters
        ----------
        origin : str
            Origin key (``"ORIGINS"`` or a cleaned logger/module name).
        """
        prev_updating = self._updating_checks
        self._updating_checks = True
        try:
            self._origin_counts[origin] = 0
            is_root = origin == "ORIGINS"
            pair = self._create_tree_row(
                origin,
                is_root=is_root,
                parent_item=self._origins_item,
            )
            if is_root:
                self._origins_item = pair[0]
            self._origin_items[origin] = pair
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

    def _adjust_batch(self, entries: Sequence[LogEntry], sign: Literal[1, -1]) -> None:
        """
        Adjust level and origin counters for a batch of entries.

        Parameters
        ----------
        entries : Sequence[LogEntry]
            Log entries to tally.
        sign : Literal[1, -1]
            ``1`` to increment counts or ``-1`` to decrement counts.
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
            self.increment(lvl, sign * count)

        for orig, count in origin_counts.items():
            self.increment_origin(orig, sign * count)

    def increment_batch(self, entries: Sequence[LogEntry]) -> None:
        """
        Increment metrics from a batch of ``LogEntry`` objects in a single pass.

        Parameters
        ----------
        entries : Sequence[LogEntry]
            Sequence of ``LogEntry`` instances.
        """
        self._adjust_batch(entries, 1)

    def decrement_batch(self, entries: Sequence[LogEntry]) -> None:
        """
        Decrement metrics for a batch of evicted ``LogEntry`` objects.

        Parameters
        ----------
        entries : Sequence[LogEntry]
            Sequence of evicted ``LogEntry`` instances.
        """
        self._adjust_batch(entries, -1)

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
