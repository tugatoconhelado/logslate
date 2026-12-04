"""Hierarchical sidebar tree model tracking severity and origin counts."""

from __future__ import annotations

from collections.abc import Callable, Generator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import ClassVar

from PySide6.QtCore import (
    QObject,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QFont, QStandardItem, QStandardItemModel

from ..theme import ColorInput, _ColorResolver
from ..types import LogEntry, LogSeverity


@dataclass(slots=True)
class _CounterRow:
    """Single checkable ``(label_item, count_item)`` row in a sidebar counter tree."""

    label_item: QStandardItem
    count_item: QStandardItem
    count: int = 0

    def add(self, delta: int) -> int:
        """Apply ``delta`` clamped at zero, update text, and return applied delta."""
        new_count = max(0, self.count + delta)
        applied = new_count - self.count
        if applied:
            self.count = new_count
            self.count_item.setText(str(self.count))
        return applied

    def reset(self) -> None:
        """Reset the row count and display text to zero."""
        self.count = 0
        self.count_item.setText("0")

    def set_foreground(self, color: QColor) -> None:
        """Apply a foreground ``QColor`` to both the label and count items."""
        self.label_item.setData(color, role=Qt.ItemDataRole.ForegroundRole)
        self.count_item.setData(color, role=Qt.ItemDataRole.ForegroundRole)


class _CounterGroup:
    """
    Two-level checkable counter tree with a tristate root and named child rows.

    Manages one sidebar section (either ``TOTAL`` severity levels or
    ``ORIGINS`` logger names), keeping the root row strictly separate from
    child data keys so entries named ``"TOTAL"`` or ``"ORIGINS"`` never collide
    with their root node.
    """

    __slots__ = ("children", "fixed_keys", "root", "root_name")

    def __init__(
        self,
        model: QStandardItemModel,
        *,
        root_name: str,
        fixed_keys: Sequence[str] = (),
        color_fn: Callable[[str], QColor] | None = None,
    ) -> None:
        """
        Create the tristate root row and any built-in child rows.

        Parameters
        ----------
        model : QStandardItemModel
            Owning tree model that receives the top-level root row.
        root_name : str
            Display label for the tristate root (e.g., ``"TOTAL"`` or
            ``"ORIGINS"``).
        fixed_keys : Sequence[str], optional
            Permanent built-in child keys retained across ``clear()`` calls.
        color_fn : Callable[[str], QColor] | None, optional
            Optional callback resolving initial foreground colors for
            ``fixed_keys``.
        """
        self.root_name: str = root_name
        self.fixed_keys: tuple[str, ...] = tuple(fixed_keys)
        self.children: dict[str, _CounterRow] = {}
        self.root: _CounterRow = self._build_root(model, root_name)

        for key in self.fixed_keys:
            color = color_fn(key) if color_fn is not None else None
            self.add_child(key, color=color)

    @staticmethod
    def _build_root(model: QStandardItemModel, name: str) -> _CounterRow:
        """Construct and append the bold tristate root row to ``model``."""
        label_item = QStandardItem(name)
        label_item.setEditable(False)
        label_item.setCheckable(True)
        label_item.setAutoTristate(True)
        label_item.setCheckState(Qt.CheckState.Checked)

        count_item = QStandardItem("0")
        count_item.setEditable(False)

        bold_font = QFont()
        bold_font.setBold(True)
        label_item.setData(bold_font, role=Qt.ItemDataRole.FontRole)
        count_item.setData(bold_font, role=Qt.ItemDataRole.FontRole)

        model.appendRow([label_item, count_item])
        return _CounterRow(label_item=label_item, count_item=count_item)

    def add_child(self, key: str, *, color: QColor | None = None) -> _CounterRow:
        """
        Append a new child counter row under ``root`` and register it.

        New children inherit ``Unchecked`` when ``root`` is currently
        ``Unchecked`` so an active "uncheck all" filter stays consistent.
        """
        label_item = QStandardItem(key)
        label_item.setEditable(False)
        label_item.setCheckable(True)
        initial_state = (
            Qt.CheckState.Unchecked
            if self.root.label_item.checkState() == Qt.CheckState.Unchecked
            else Qt.CheckState.Checked
        )
        label_item.setCheckState(initial_state)

        count_item = QStandardItem("0")
        count_item.setEditable(False)

        row = _CounterRow(label_item=label_item, count_item=count_item)
        if color is not None:
            row.set_foreground(color)

        self.root.label_item.appendRow([label_item, count_item])
        self.children[key] = row
        return row

    def owns_item(self, item: QStandardItem) -> bool:
        """Return ``True`` if ``item`` is this group's root or one of its children."""
        return item is self.root.label_item or item.parent() is self.root.label_item

    def adjust(
        self,
        key: str,
        delta: int,
        *,
        color: QColor | None = None,
    ) -> bool:
        """
        Adjust a child key and root total by ``delta``, creating the row if needed.

        Avoids creating ghost zero-count rows when decrementing an absent key.

        Returns
        -------
        bool
            ``True`` if a brand-new child row was added, ``False`` otherwise.
        """
        if delta == 0:
            return False
        added = False
        row = self.children.get(key)
        if row is None:
            if delta < 0:
                return False
            row = self.add_child(key, color=color)
            added = True
        applied = row.add(delta)
        self.root.add(applied)
        return added

    def apply_item_toggle(self, item: QStandardItem) -> None:
        """Propagate a checkbox change between ``root`` and its child rows."""
        if item is self.root.label_item:
            target_state = item.checkState()
            if target_state == Qt.CheckState.PartiallyChecked:
                target_state = Qt.CheckState.Checked
                item.setCheckState(target_state)
            for child in self.children.values():
                child.label_item.setCheckState(target_state)
        else:
            self.sync_root_tristate()

    def sync_root_tristate(self) -> None:
        """Recompute ``root``'s tri-state checkbox from its current child rows."""
        if not self.children:
            return
        states = [child.label_item.checkState() for child in self.children.values()]
        if all(s == Qt.CheckState.Checked for s in states):
            self.root.label_item.setCheckState(Qt.CheckState.Checked)
        elif all(s == Qt.CheckState.Unchecked for s in states):
            self.root.label_item.setCheckState(Qt.CheckState.Unchecked)
        else:
            self.root.label_item.setCheckState(Qt.CheckState.PartiallyChecked)

    def set_checked(self, key: str, checked: bool) -> bool:
        """Set the checkbox state for ``root_name`` or a child key."""
        state = Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
        if key == self.root_name:
            self.root.label_item.setCheckState(state)
            return True
        row = self.children.get(key)
        if row is None:
            return False
        row.label_item.setCheckState(state)
        return True

    def checked_keys(self) -> set[str] | None:
        """Return checked child keys, or ``None`` if all (or zero) children match."""
        if not self.children:
            return None
        checked = {
            name
            for name, row in self.children.items()
            if row.label_item.checkState() == Qt.CheckState.Checked
        }
        if len(checked) == len(self.children):
            return None
        return checked

    def unchecked_keys(self) -> set[str]:
        """Return the set of currently unchecked child keys."""
        return {
            name
            for name, row in self.children.items()
            if row.label_item.checkState() == Qt.CheckState.Unchecked
        }

    def clear(self, *, reset_root_checked: bool = False) -> None:
        """
        Zero all counts and prune dynamic child rows beyond ``fixed_keys``.

        Parameters
        ----------
        reset_root_checked : bool, default=False
            When ``True``, reset ``root`` to ``Checked`` (used for dynamic-only
            groups like ``ORIGINS``). When ``False``, resync ``root`` tri-state
            from remaining ``fixed_keys`` rows.
        """
        base_count = len(self.fixed_keys)
        extra_count = self.root.label_item.rowCount() - base_count
        if extra_count > 0:
            self.root.label_item.removeRows(base_count, extra_count)

        fixed_set = set(self.fixed_keys)
        for key in list(self.children):
            if key not in fixed_set:
                del self.children[key]
            else:
                self.children[key].reset()

        self.root.reset()
        if reset_root_checked:
            self.root.label_item.setCheckState(Qt.CheckState.Checked)
        else:
            self.sync_root_tristate()


class LogMetricsModel(QStandardItemModel):
    """
    Hierarchical metrics and filter model backing the sidebar ``QTreeView``.

    Maintains real-time counts and tri-state checkboxes for two sections:

    - Root node ``TOTAL``: built-in and dynamically discovered severity levels.
    - Root node ``ORIGINS``: dynamically discovered logger/module origins.
    """

    LEVELS: ClassVar[tuple[str, ...]] = LogSeverity.DEFAULT_LEVELS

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

        self._updating_checks: bool = False
        self._colors: _ColorResolver = (
            color_resolver if color_resolver is not None else _ColorResolver()
        )

        self.setColumnCount(2)
        self.setHorizontalHeaderLabels(["Filter", "Count"])
        self._levels = _CounterGroup(
            self,
            root_name="TOTAL",
            fixed_keys=self.LEVELS,
            color_fn=self._colors.resolve,
        )
        self._origins = _CounterGroup(self, root_name="ORIGINS")

        self.itemChanged.connect(self._on_item_changed)

    @contextmanager
    def _suspend_check_signals(self) -> Generator[None, None, None]:
        """Temporarily suppress ``_on_item_changed`` while mutating tree items."""
        prev = self._updating_checks
        self._updating_checks = True
        try:
            yield
        finally:
            self._updating_checks = prev

    # =========================================================================
    # Properties
    # =========================================================================

    @property
    def level_counts(self) -> dict[str, int]:
        """Return a snapshot mapping ``"TOTAL"`` and each level to its count."""
        return {
            "TOTAL": self._levels.root.count,
            **{name: row.count for name, row in self._levels.children.items()},
        }

    @property
    def checked_levels(self) -> set[str] | None:
        """Return checked level names, or ``None`` if all levels are checked."""
        return self._levels.checked_keys()

    @property
    def checked_origins(self) -> set[str] | None:
        """Return checked origin names, or ``None`` if all origins are checked."""
        return self._origins.checked_keys()

    # =========================================================================
    # Severity colors
    # =========================================================================

    def refresh_colors(self) -> None:
        """Update ``ForegroundRole`` on all child level rows without filter emits."""
        with self._suspend_check_signals():
            for lvl, row in self._levels.children.items():
                row.set_foreground(self._colors.resolve(lvl))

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

    # =========================================================================
    # Checkbox synchronization
    # =========================================================================

    def _on_item_changed(self, item: QStandardItem) -> None:
        """Synchronize checkbox states and emit checked levels or origins."""
        if self._updating_checks or item.column() != 0:
            return

        is_origin = self._origins.owns_item(item)
        group = self._origins if is_origin else self._levels

        with self._suspend_check_signals():
            group.apply_item_toggle(item)

        if is_origin:
            self.checked_origins_changed.emit(self.checked_origins)
        else:
            self.checked_levels_changed.emit(self.checked_levels)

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
        return self._levels.set_checked(key, checked)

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
        return self._origins.set_checked(key, checked)

    # =========================================================================
    # Count updates & resets
    # =========================================================================

    def update_counts(
        self,
        added: Sequence[LogEntry] = (),
        removed: Sequence[LogEntry] = (),
    ) -> None:
        """
        Update severity and origin counters for added and/or evicted entries.

        Tallies net deltas in a single pass and coalesces
        ``checked_levels_changed`` / ``checked_origins_changed`` to at most one
        emission per call when new custom levels or origins appear.

        Parameters
        ----------
        added : Sequence[LogEntry], optional
            Newly appended log entries (each contributes ``+1``).
        removed : Sequence[LogEntry], optional
            Evicted log entries (each contributes ``-1``).
        """
        if not added and not removed:
            return

        level_deltas: dict[str, int] = {}
        origin_deltas: dict[str, int] = {}

        for entries, sign in ((added, 1), (removed, -1)):
            for entry in entries:
                level_deltas[entry.level] = level_deltas.get(entry.level, 0) + sign
                orig = entry.origin.strip() if entry.origin else "(default)"
                origin_deltas[orig] = origin_deltas.get(orig, 0) + sign

        levels_added = False
        origins_added = False
        with self._suspend_check_signals():
            for lvl, delta in level_deltas.items():
                if self._levels.adjust(lvl, delta, color=self._colors.resolve(lvl)):
                    levels_added = True
            for orig, delta in origin_deltas.items():
                if self._origins.adjust(orig, delta):
                    origins_added = True

        if levels_added:
            self.checked_levels_changed.emit(self.checked_levels)
        if origins_added:
            self.checked_origins_changed.emit(self.checked_origins)

    def clear_metrics(self) -> None:
        """
        Reset all counts to zero and prune dynamic custom-level and origin rows.

        Retains the built-in ``LEVELS`` rows and the ``ORIGINS`` root while
        removing stale dynamic children from previous files or sessions. Emits
        ``checked_levels_changed`` or ``checked_origins_changed`` if pruning
        changed the active filter sets.
        """
        prev_levels = self.checked_levels
        prev_origins = self.checked_origins

        with self._suspend_check_signals():
            self._levels.clear(reset_root_checked=False)
            self._origins.clear(reset_root_checked=True)

        new_levels = self.checked_levels
        if new_levels != prev_levels:
            self.checked_levels_changed.emit(new_levels)

        new_origins = self.checked_origins
        if new_origins != prev_origins:
            self.checked_origins_changed.emit(new_origins)

    def replace_all(self, entries: Sequence[LogEntry]) -> None:
        """
        Replace all metrics with ``entries`` while preserving active origin filters.

        Used on full-buffer overflow so evicted origins are pruned without
        resetting unchecked origin checkboxes or an unchecked ``ORIGINS`` root.

        Parameters
        ----------
        entries : Sequence[LogEntry]
            Kept log entries to tally after an overflow reset.
        """
        origins_root_unchecked = (
            self._origins.root.label_item.checkState() == Qt.CheckState.Unchecked
        )
        unchecked_origins = self._origins.unchecked_keys()

        self.clear_metrics()

        if origins_root_unchecked:
            with self._suspend_check_signals():
                self._origins.root.label_item.setCheckState(Qt.CheckState.Unchecked)

        self.update_counts(added=entries)

        if unchecked_origins and not origins_root_unchecked:
            with self._suspend_check_signals():
                for orig in unchecked_origins:
                    if orig in self._origins.children:
                        self._origins.children[orig].label_item.setCheckState(
                            Qt.CheckState.Unchecked
                        )
                self._origins.sync_root_tristate()
            self.checked_origins_changed.emit(self.checked_origins)
