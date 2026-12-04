"""O(k) proxy-row height synchronization for expanded multi-line log entries."""

from __future__ import annotations

from PySide6.QtCore import QModelIndex, QObject, QTimer, Slot
from PySide6.QtWidgets import QTableView

from ..models import LogFilterModel, LogTableModel


class _RowHeightSynchronizer(QObject):
    """
    Maintain visual row heights in ``QTableView`` for expanded source rows.

    ``QTableView`` tracks custom row heights by proxy (visual) row index, while
    ``LogTableModel`` tracks expansion by source row index. This helper keeps
    the two synchronized in ``O(k)`` time (where ``k`` is the number of
    expanded rows) across filtering, ring-buffer eviction, clears, and
    ``Message`` column resizes.
    """

    def __init__(
        self,
        *,
        table_view: QTableView,
        table_model: LogTableModel,
        filter_model: LogFilterModel,
        default_row_height: int,
        parent: QObject | None = None,
    ) -> None:
        """
        Initialize the synchronizer and connect model and header signals.

        Parameters
        ----------
        table_view : QTableView
            Table view displaying filtered log rows.
        table_model : LogTableModel
            Source table model storing entries and expanded source row indices.
        filter_model : LogFilterModel
            Proxy model mapping source rows to visual proxy rows.
        default_row_height : int
            Collapsed single-line row height in pixels.
        parent : QObject | None, optional
            Parent ``QObject``, by default ``None``.
        """
        super().__init__(parent)

        self._table_view = table_view
        self._table_model = table_model
        self._filter_model = filter_model
        self._default_row_height = default_row_height

        self._sized_proxy_rows: dict[int, int] = {}
        self._row_height_timer = QTimer(self)
        self._row_height_timer.setSingleShot(True)
        self._row_height_timer.setInterval(50)  # Debounce message column resize
        self._row_height_timer.timeout.connect(self._on_timer_timeout)

        filter_model.layoutChanged.connect(self._on_proxy_rows_changed)
        filter_model.modelReset.connect(self._on_proxy_rows_changed)
        filter_model.rowsRemoved.connect(self._on_proxy_rows_changed)
        filter_model.rowsInserted.connect(self._on_proxy_rows_changed)
        table_view.horizontalHeader().sectionResized.connect(
            self._on_header_section_resized
        )

    def _resize_expanded_row(self, proxy_row: int) -> None:
        """Resize ``proxy_row`` to fit its contents without shrinking below deafult."""
        target_height = max(
            self._default_row_height, self._table_view.sizeHintForRow(proxy_row)
        )
        self._table_view.setRowHeight(proxy_row, target_height)

    @Slot(QModelIndex)
    def toggle_expansion(self, proxy_index: QModelIndex) -> None:
        """
        Toggle a log row between full wrapped/multiline and single-line summary.

        Parameters
        ----------
        proxy_index : QModelIndex
            Clicked index in the proxy (filter) model.
        """
        if not proxy_index.isValid():
            return

        source_index: QModelIndex = self._filter_model.mapToSource(proxy_index)
        source_row: int = source_index.row()
        entry = self._table_model.get_entry(source_row)
        if not entry:
            return

        proxy_row: int = proxy_index.row()
        currently_expanded = source_row in self._table_model.expanded_rows
        if not currently_expanded:
            is_multiline = "\n" in entry.message or "\r" in entry.message
            if (
                not is_multiline
                and self._table_view.sizeHintForRow(proxy_row)
                <= self._default_row_height
            ):
                return

        is_expanded = self._table_model.toggle_expansion(source_row)
        if is_expanded:
            self._resize_expanded_row(proxy_row)
            self._sized_proxy_rows[proxy_row] = id(entry)
        else:
            self._table_view.setRowHeight(proxy_row, self._default_row_height)
            self._sized_proxy_rows.pop(proxy_row, None)

    def sync(self, *, force_resize: bool = False) -> None:
        """
        Re-synchronize visual row heights with currently expanded source rows.

        Runs in ``O(k)`` where ``k`` is the number of expanded rows, with an
        immediate no-op fast path when no rows are expanded or previously
        resized.

        Parameters
        ----------
        force_resize : bool, default=False
            When ``True`` (e.g., after the ``Message`` column width changes),
            recompute heights even for proxy rows whose source row did not move.
        """
        expanded_source_ids = self._table_model.expanded_row_ids
        if not self._sized_proxy_rows and not expanded_source_ids:
            return

        row_count = self._filter_model.rowCount()
        new_sized: dict[int, int] = {}
        for source_row, entry_id in expanded_source_ids.items():
            source_idx = self._table_model.index(source_row, LogTableModel.COL_MSG)
            proxy_idx = self._filter_model.mapFromSource(source_idx)
            if proxy_idx.isValid():
                new_sized[proxy_idx.row()] = entry_id

        # Fast path: mapping unchanged (e.g., live append at bottom)
        if not force_resize and new_sized == self._sized_proxy_rows:
            return

        # Reset proxy rows that used to be tall but are no longer expanded
        for old_row in self._sized_proxy_rows:
            if old_row not in new_sized and 0 <= old_row < row_count:
                self._table_view.setRowHeight(old_row, self._default_row_height)

        # Resize only newly expanded/moved proxy rows (or all visible on width resize)
        for proxy_row, entry_id in new_sized.items():
            if force_resize or self._sized_proxy_rows.get(proxy_row) != entry_id:
                self._resize_expanded_row(proxy_row)

        self._sized_proxy_rows = new_sized

    @Slot()
    def reset(self) -> None:
        """Stop pending resize timers and clear tracked expanded proxy rows."""
        self._row_height_timer.stop()
        self._sized_proxy_rows.clear()

    @Slot()
    def stop(self) -> None:
        """Stop the debounced column-resize timer during teardown."""
        self._row_height_timer.stop()

    # =========================================================================
    # Internal slots
    # =========================================================================

    @Slot()
    def _on_proxy_rows_changed(self) -> None:
        """Synchronize expanded row heights after proxy layout/filter/eviction edits."""
        self.sync(force_resize=False)

    @Slot(int, int, int)
    def _on_header_section_resized(
        self, logical_index: int, _old_size: int, _new_size: int
    ) -> None:
        """Debounce expanded row height recalculation when Message column resizes."""
        if logical_index == LogTableModel.COL_MSG and self._table_model.expanded_rows:
            self._row_height_timer.start()

    @Slot()
    def _on_timer_timeout(self) -> None:
        """Recompute heights for visible expanded rows after a column width resize."""
        self.sync(force_resize=True)
