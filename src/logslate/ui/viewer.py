"""Reusable QWidget for displaying and navigating log entries."""

from __future__ import annotations

import datetime
from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QModelIndex,
    QPoint,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QClipboard,
    QCloseEvent,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QGuiApplication,
    QKeySequence,
    QPalette,
    QShortcut,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollBar,
    QSplitter,
    QTableView,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ..exporter import LogExporter
from ..models import LogFilterModel, LogMetricsModel, LogTableModel
from ..reader import LogFileReaderThread
from ..theme import ColorInput
from ..types import LogEntry, LogInput

__all__ = ["LogViewerWidget"]


class LogViewerWidget(QWidget):
    """
    Reusable ``QWidget`` for viewing, filtering, and exporting log entries.

    Attributes
    ----------
    log_received : Signal(object)
        Thread-safe entry point signal for incoming log records.
    alert_logged : Signal(object)
        Emitted with each flushed ``LogEntry`` whose level is ``ERROR`` or
        ``CRITICAL``.
    file_load_started : Signal(str)
        Emitted with the file path string when asynchronous file loading begins.
    file_load_completed : Signal(int)
        Emitted with the total number of parsed entries when file loading ends.
    file_load_error : Signal(str)
        Emitted with an error message when file loading fails.
    """

    log_received = Signal(object)
    alert_logged = Signal(object)
    file_load_started = Signal(str)
    file_load_completed = Signal(int)
    file_load_error = Signal(str)

    def __init__(
        self,
        parent: QWidget | None = None,
        max_entries: int = 10_000,
        show_open_button: bool = True,
        show_clear_button: bool = True,
        show_sidebar: bool = True,
        show_toolbar: bool = True,
        show_statusbar: bool = True,
        colors: ColorInput | None = None,
    ) -> None:
        """
        Initialize the Log Viewer widget.

        Parameters
        ----------
        parent : QWidget | None, optional
            Parent widget, by default None.
        max_entries : int, default=10_000
            Maximum number of log entries to retain in the ring buffer.
            Oldest entries are evicted once this limit is reached.
        show_open_button : bool, default=True
            Whether to display the 'Open' log file button in the toolbar.
        show_clear_button : bool, default=True
            Whether to display the 'Clear' button in the toolbar.
        show_sidebar : bool, default=True
            Whether to display the left severity/origin metrics tree sidebar.
        show_toolbar : bool, default=True
            Whether to display the entire top filter/action toolbar.
        show_statusbar : bool, default=True
            Whether to display the bottom status bar.
        colors : LogColors | Mapping[str, str | QColor] | None, optional
            Optional initial severity color overrides (standard levels, custom
            levels via ``LogColors(extra={...})``, or a plain level-to-color
            mapping). When ``None``, built-in light or dark colors are selected
            automatically from the widget palette.
        """
        super().__init__(parent)

        self._reader_thread: LogFileReaderThread | None = None
        self._auto_scroll: bool = True
        self._updating_view: bool = False
        self._pending_logs: list[LogEntry] = []
        self._sized_proxy_rows: dict[int, int] = {}

        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.setInterval(16)  # Around 60 fps ui coalescing
        self._flush_timer.timeout.connect(self.flush_pending_logs)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)  # Debounce filter input
        self._filter_timer.timeout.connect(self._apply_text_filter)

        self._row_height_timer = QTimer(self)
        self._row_height_timer.setSingleShot(True)
        self._row_height_timer.setInterval(50)  # Debounce message column resize
        self._row_height_timer.timeout.connect(self._on_row_height_timer_timeout)

        self.table_model = LogTableModel(self, max_entries=max_entries)
        self.metrics_model = LogMetricsModel(self)
        self.filter_model = LogFilterModel(self)
        self.filter_model.setSourceModel(self.table_model)

        self.init_ui()
        self.setup_connections()
        self.setup_shortcuts()

        # Apply initial visibility settings
        self.set_open_button_visible(show_open_button)
        self.set_clear_button_visible(show_clear_button)
        self.set_sidebar_visible(show_sidebar)
        self.set_toolbar_visible(show_toolbar)
        self.set_statusbar_visible(show_statusbar)

        # Apply automatic light/dark default palette and any explicit overrides
        self._sync_theme_palette()
        if colors is not None:
            self.set_colors(colors)

        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)

    # =========================================================================
    # UI connections and visibility
    # =========================================================================

    def init_ui(self) -> None:
        """Initialize UI elements of the widget."""
        self.setWindowTitle("Log Viewer Widget")

        self.main_layout = QVBoxLayout()
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(6)

        # -- Top bar --
        self.toolbar_widget = QWidget(self)
        self.top_bar_layout = QHBoxLayout(self.toolbar_widget)
        self.top_bar_layout.setContentsMargins(0, 0, 0, 0)
        self.top_bar_layout.setSpacing(8)

        # Filter label
        self.filter_lbl = QLabel("Filter:")
        self.top_bar_layout.addWidget(self.filter_lbl)

        # Search text/regex filter
        self.filter_edit = QLineEdit(self)
        self.filter_edit.setPlaceholderText(
            "Type to filter log entries (supports regex)"
        )
        self.filter_edit.setToolTip(
            "Type plain text or a regular expression to filter rows in real time."
        )
        self.filter_edit.setClearButtonEnabled(True)
        self.top_bar_layout.addWidget(self.filter_edit)

        # Load file
        self.open_btn = QPushButton("Open", self)
        self.open_btn.setToolTip(
            "Asynchronously load and parse a .log, .txt, or .jsonl file."
        )
        self.top_bar_layout.addWidget(self.open_btn)

        # Clear button
        self.clear_btn = QPushButton("Clear", self)
        self.clear_btn.setToolTip("Clear all log entries from the table.")
        self.top_bar_layout.addWidget(self.clear_btn)

        # Auto-scroll checkbox
        self.autoscroll_check = QCheckBox("Auto-scroll", self)
        self.autoscroll_check.setChecked(True)
        self.autoscroll_check.setToolTip(
            "Automatically scroll to show the latest log entry."
        )
        self.top_bar_layout.addWidget(self.autoscroll_check)

        # -- Central Workspace --
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)

        # Left sidebar: Metrics tree
        self.level_tree = QTreeView(self)
        self.level_tree.setDropIndicatorShown(False)
        self.level_tree.setDragEnabled(False)
        self.level_tree.setModel(self.metrics_model)
        self.level_tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.level_tree.setSelectionBehavior(QTreeView.SelectionBehavior.SelectRows)
        self.level_tree.setSelectionMode(QTreeView.SelectionMode.SingleSelection)
        self.level_tree.setRootIsDecorated(True)
        self.level_tree.expandAll()
        self.level_tree.setToolTip(
            "Check or uncheck severity levels and origins to filter the log table."
        )
        self.level_tree.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.level_tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.splitter.addWidget(self.level_tree)

        # Central log table
        self.log_table = QTableView(self)
        self.log_table.setModel(self.filter_model)
        self.log_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.log_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.log_table.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.log_table.setWordWrap(True)
        self.log_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        font: QFont = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(10)
        self.log_table.setFont(font)
        self._default_row_height: int = max(24, QFontMetrics(font).height() + 8)

        v_header = self.log_table.verticalHeader()
        v_header.setVisible(False)
        v_header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v_header.setDefaultSectionSize(self._default_row_height)
        self.log_table.horizontalHeader().setHighlightSections(False)

        header = self.log_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

        self.log_table.setColumnWidth(0, 175)
        self.log_table.setColumnWidth(1, 90)
        self.log_table.setColumnWidth(2, 140)

        self.splitter.addWidget(self.log_table)
        self.splitter.setSizes([220, 880])

        # -- Bottom status bar area --
        self.status_widget = QWidget(self)
        self.status_layout = QHBoxLayout(self.status_widget)
        self.status_layout.setContentsMargins(6, 2, 6, 4)
        self.status_lbl = QLabel(self)
        self.filter_status_lbl = QLabel("Level Filter: All", self)
        self._update_status()

        self.status_layout.addWidget(self.status_lbl, stretch=1)
        self.status_layout.addWidget(self.filter_status_lbl)

        self.main_layout.addWidget(self.toolbar_widget)
        self.main_layout.addWidget(self.splitter, stretch=1)
        self.main_layout.addWidget(self.status_widget)
        self.setLayout(self.main_layout)

    def setup_connections(self) -> None:
        """Connect signals and slots for UI interactions."""
        self.clear_btn.clicked.connect(self.clear_table)
        self.autoscroll_check.toggled.connect(self.set_auto_scroll)
        self.filter_edit.textChanged.connect(self._on_filter_text_changed)
        self.log_table.customContextMenuRequested.connect(self._create_context_menu)
        self.log_received.connect(self.handle_log)
        self.open_btn.clicked.connect(self._on_open_file_clicked)
        self.log_table.doubleClicked.connect(self._toggle_row_expansion)
        self.metrics_model.checked_levels_changed.connect(
            self._on_checked_levels_changed
        )
        self.metrics_model.checked_origins_changed.connect(
            self._on_checked_origins_changed
        )

        self.log_table.verticalScrollBar().valueChanged.connect(
            self._check_smart_auto_scroll
        )
        self.filter_model.layoutChanged.connect(self._on_proxy_rows_changed)
        self.filter_model.modelReset.connect(self._on_proxy_rows_changed)
        self.filter_model.rowsRemoved.connect(self._on_proxy_rows_changed)
        self.filter_model.rowsInserted.connect(self._on_proxy_rows_changed)
        self.log_table.horizontalHeader().sectionResized.connect(
            self._on_header_section_resized
        )

    def setup_shortcuts(self) -> None:
        """
        Configure widget-scoped keyboard shortcuts for open and copy actions.

        Both shortcuts use ``WidgetWithChildrenShortcut`` context so embedded
        viewers do not collide with host window shortcuts such as ``Ctrl+O``.
        """
        self.open_file_shortcut = QShortcut(
            QKeySequence.StandardKey.Open,
            self,
            context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
        )
        self.open_file_shortcut.activated.connect(self._on_open_shortcut_activated)

        self.copy_msg_shortcut = QShortcut(
            QKeySequence.StandardKey.Copy,
            self.log_table,
            context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
        )
        self.copy_msg_shortcut.activated.connect(self._copy_selected_messages)

    @Slot()
    def _on_open_shortcut_activated(self) -> None:
        """Trigger the Open File dialog only when the Open button is active."""
        if (
            not self.toolbar_widget.isHidden()
            and not self.open_btn.isHidden()
            and self.open_btn.isEnabled()
        ):
            self._on_open_file_clicked()

    @Slot(bool)
    def set_open_button_visible(self, visible: bool) -> None:
        """Show or hide the 'Open' log file button in the top toolbar."""
        self.open_btn.setVisible(visible)

    @Slot(bool)
    def set_clear_button_visible(self, visible: bool) -> None:
        """Show or hide the 'Clear' button."""
        self.clear_btn.setVisible(visible)

    @Slot(bool)
    def set_sidebar_visible(self, visible: bool) -> None:
        """Show or hide the left severity metrics/filter tree sidebar."""
        self.level_tree.setVisible(visible)

    @Slot(bool)
    def set_toolbar_visible(self, visible: bool) -> None:
        """Show or hide the entire top filter/action toolbar."""
        self.toolbar_widget.setVisible(visible)

    @Slot(bool)
    def set_statusbar_visible(self, visible: bool) -> None:
        """Show or hide the bottom status bar."""
        self.status_widget.setVisible(visible)

    # =========================================================================
    # Severity colors & adaptive light/dark theme
    # =========================================================================

    def _is_dark_palette(self) -> bool:
        """Return ``True`` when the widget base background is dark."""
        return self.palette().color(QPalette.ColorRole.Base).lightness() < 128

    def _sync_theme_palette(self) -> None:
        """Synchronize fallback built-in severity colors with light/dark mode."""
        is_dark = self._is_dark_palette()
        self.table_model.set_dark_mode(is_dark)
        self.metrics_model.set_dark_mode(is_dark)

    @Slot(object)
    def set_colors(self, colors: ColorInput) -> None:
        """
        Apply custom severity colors and repaint the log table and sidebar.

        Accepts either a ``LogColors`` instance (including ``LogColors.dark()``,
        ``LogColors.light()``, or partial overrides with ``extra`` custom
        levels) or a plain ``Mapping[str, str | QColor]`` so host theme-manager
        signals can be connected directly to this slot.

        Parameters
        ----------
        colors : LogColors | Mapping[str, str | QColor]
            Severity color overrides to apply to this viewer.
        """
        self.table_model.set_colors(colors)
        self.metrics_model.set_colors(colors)

    @Slot()
    def reset_colors(self) -> None:
        """Clear custom color overrides and restore automatic light/dark colors."""
        self.table_model.reset_colors()
        self.metrics_model.reset_colors()
        self._sync_theme_palette()

    def changeEvent(self, event: QEvent) -> None:
        """Update built-in light/dark severity colors on palette changes."""
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange,
        ):
            self._sync_theme_palette()

    # =========================================================================
    # Incoming Logs
    # =========================================================================

    def handle_log(self, log_record: LogInput) -> None:
        """Buffer an incoming log record and schedule a batched UI flush."""
        entry: LogEntry = LogEntry.from_object(log_record)
        self._pending_logs.append(entry)
        if not self._flush_timer.isActive():
            self._flush_timer.start()

    def _ingest_batch(self, batch: list[LogEntry]) -> None:
        """Insert a batch into the table and keep sidebar metrics synced."""
        evicted: list[LogEntry] = self.table_model.add_entries(batch)
        if len(batch) >= self.table_model.max_entries:
            kept = batch[-self.table_model.max_entries :]
            self.metrics_model.clear_metrics()
            self.metrics_model.increment_batch(kept)
        else:
            self.metrics_model.increment_batch(batch)
            if evicted:
                self.metrics_model.decrement_batch(evicted)

    @Slot()
    def flush_pending_logs(self) -> None:
        """Flush all buffered incoming logs to the table and metrics models."""
        if not self._pending_logs:
            return

        batch = self._pending_logs[:]
        self._pending_logs.clear()

        self._updating_view = True

        try:
            self._ingest_batch(batch)

            self._update_status()
            for entry in batch:
                if entry.level in ("ERROR", "CRITICAL"):
                    self.alert_logged.emit(entry)
            if self._auto_scroll:
                self.log_table.scrollToBottom()

        finally:
            self._updating_view = False

    def _update_status(self) -> None:
        """Update the status label with the current number of logs."""
        total = self.table_model.rowCount()
        filtered = self.filter_model.rowCount()
        if total == 0:
            self.status_lbl.setText("No logs loaded")
        elif total == filtered:
            self.status_lbl.setText(f"Showing all {total:,} logs")
        else:
            self.status_lbl.setText(f"Showing {filtered:,} of {total:,} logs")

    def add_marker(self, label: str = "Marker") -> None:
        """
        Insert a visual separator row stamped with the current local time.

        Parameters
        ----------
        label : str, default="Marker"
            Descriptive text label displayed inside the separator row.
        """
        ts: str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        entry = LogEntry(
            timestamp=ts,
            level="MARKER",
            origin="session",
            message=f"────────── {label} ──────────",
        )
        self.handle_log(entry)

    # =========================================================================
    # Clear, scroll
    # =========================================================================

    @Slot()
    def clear_table(self) -> None:
        """Stop any active file load and clear all log entries and metrics."""
        self._stop_reader_thread()
        self.open_btn.setEnabled(True)
        self._flush_timer.stop()
        self._row_height_timer.stop()
        self._pending_logs.clear()
        self.table_model.clear_entries()
        self.metrics_model.clear_metrics()
        self._update_status()

    @Slot(bool)
    def set_auto_scroll(self, enabled: bool) -> None:
        """Enable or disable auto-scrolling to the latest log entry."""
        self._auto_scroll = enabled
        if enabled and self.filter_model.rowCount() > 0:
            self.log_table.scrollToBottom()

    @Slot(int)
    def _check_smart_auto_scroll(self, value: int) -> None:
        """
        Automatically enable/disable auto-scroll based on user scroll position.

        If the user scrolls to the bottom, auto-scroll is enabled.
        If the user scrolls up, auto-scroll is disabled.

        Parameters
        ----------
        value : int
            The current value of the vertical scrollbar.
        """
        if self._updating_view:
            return

        scrollbar: QScrollBar = self.log_table.verticalScrollBar()
        max_value: int = scrollbar.maximum()
        if value >= max_value:
            if not self._auto_scroll:
                self.autoscroll_check.setChecked(True)
        else:
            if self._auto_scroll:
                self.autoscroll_check.setChecked(False)

    # =========================================================================
    # Filter
    # =========================================================================

    @Slot(str)
    def filter_text(self, text: str) -> None:
        """Filter the log table based on the provided text or regex pattern."""
        self.filter_model.set_text_filter(text, use_regex=True)
        self._update_filter_status()
        self._update_status()

    def set_level_checked(self, level: str, checked: bool) -> bool:
        """
        Check or uncheck a severity level in the sidebar filter tree.

        Parameters
        ----------
        level : str
            Severity level name (e.g., ``"INFO"``, ``"ERROR"``, ``"TOTAL"``).
        checked : bool
            ``True`` to include this level, ``False`` to filter it out.

        Returns
        -------
        bool
            ``True`` if the level row exists and was updated, ``False`` otherwise.
        """
        return self.metrics_model.set_level_checked(level, checked)

    def set_origin_checked(self, origin: str, checked: bool) -> bool:
        """
        Check or uncheck a logger/module origin in the sidebar filter tree.

        Parameters
        ----------
        origin : str
            Origin name (empty string for ``"(default)"``) or ``"ORIGINS"``.
        checked : bool
            ``True`` to include this origin, ``False`` to filter it out.

        Returns
        -------
        bool
            ``True`` if the origin row exists and was updated, ``False`` otherwise.
        """
        return self.metrics_model.set_origin_checked(origin, checked)

    def _update_filter_status(self) -> None:
        """Update the filter status label for active level, origin, and text filters."""
        allowed_levels = self.filter_model._allowed_levels
        if allowed_levels is None:
            level_part = "Level Filter: All"
        elif not allowed_levels:
            level_part = "Level Filter: None"
        else:
            sorted_lvls = ", ".join(sorted(allowed_levels))
            level_part = f"Level Filter: {sorted_lvls}"

        parts = [level_part]

        allowed_origins = self.filter_model._allowed_origins
        if allowed_origins is not None:
            if not allowed_origins:
                parts.append("Origins: None")
            else:
                parts.append(f"Origins: {len(allowed_origins)} selected")

        text_filter = self.filter_model._text_filter
        if text_filter:
            parts.append(f"Text: '{text_filter}'")

        self.filter_status_lbl.setText(" | ".join(parts))

    @Slot(object)
    def _on_checked_levels_changed(self, allowed_levels: set[str] | None) -> None:
        """Update table filter and status label when sidebar checkboxes change."""
        self.filter_model.set_allowed_levels(allowed_levels)
        self._update_filter_status()
        self._update_status()

    @Slot(str)
    def _on_filter_text_changed(self, _text: str) -> None:
        """Restart the debounce timer when the user types in the filter box."""
        self._filter_timer.start()

    @Slot(object)
    def _on_checked_origins_changed(self, allowed_origins: set[str] | None) -> None:
        """Update table filter and status label when sidebar origin checkboxes edit."""
        self.filter_model.set_allowed_origins(allowed_origins)
        self._update_filter_status()
        self._update_status()

    @Slot()
    def _apply_text_filter(self) -> None:
        """Apply the current filter_edit text after the debounce delay."""
        self.filter_text(self.filter_edit.text())

    # =========================================================================
    # Copy logs
    # =========================================================================

    def _create_context_menu(self, pos: QPoint) -> None:
        """
        Display context menu on right-click in the log table view.

        Parameters
        ----------
        pos : QPoint
            Mouse position in the viewport.
        """
        menu = QMenu(self)
        has_selection: bool = bool(self.log_table.selectionModel().selectedRows())

        copy_msg_action = QAction("Copy Message(s)", self)
        copy_msg_action.setEnabled(has_selection)
        copy_msg_action.triggered.connect(self._copy_selected_messages)
        menu.addAction(copy_msg_action)

        copy_row_action = QAction("Copy Full Row(s)", self)
        copy_row_action.setEnabled(has_selection)
        copy_row_action.triggered.connect(self._copy_selected_rows)
        menu.addAction(copy_row_action)

        export_action = QAction("Export Selected Row(s)...", self)
        export_action.setEnabled(has_selection)
        export_action.triggered.connect(self._export_selected_rows)
        menu.addAction(export_action)

        export_visible_action = QAction("Export All Visible...", self)
        export_visible_action.setEnabled(self.filter_model.rowCount() > 0)
        export_visible_action.triggered.connect(self._export_visible_rows)
        menu.addAction(export_visible_action)

        menu.addSeparator()

        select_all_action = QAction("Select All", self)
        select_all_action.triggered.connect(self.log_table.selectAll)
        menu.addAction(select_all_action)

        insert_marker_action = QAction("Insert Marker", self)
        insert_marker_action.triggered.connect(lambda: self.add_marker("Marker"))
        menu.addAction(insert_marker_action)

        menu.exec(self.log_table.viewport().mapToGlobal(pos))

    def _copy_selected_messages(self) -> None:
        """Copy selected message cells in ascending row order to the clipboard."""
        selection = sorted(
            self.log_table.selectionModel().selectedRows(LogTableModel.COL_MSG),
            key=lambda idx: idx.row(),
        )
        if not selection:
            return

        lines: list[str] = []
        for index in selection:
            text = str(self.filter_model.data(index, Qt.ItemDataRole.UserRole) or "")
            lines.append(text)

        clipboard: QClipboard = QGuiApplication.clipboard()
        clipboard.setText("\n".join(lines))

    def _copy_selected_rows(self) -> None:
        """Copy selected rows in ascending row order as tab-separated lines."""
        selection = sorted(
            self.log_table.selectionModel().selectedRows(LogTableModel.COL_TS),
            key=lambda idx: idx.row(),
        )
        if not selection:
            return

        lines: list[str] = []
        for index in selection:
            row_data: list[str] = []
            for col in range(self.filter_model.columnCount()):
                cell_index = self.filter_model.index(index.row(), col)
                text = str(
                    self.filter_model.data(cell_index, Qt.ItemDataRole.UserRole) or ""
                )
                row_data.append(text)
            lines.append("\t".join(row_data))

        clipboard: QClipboard = QGuiApplication.clipboard()
        clipboard.setText("\n".join(lines))

    def get_metrics_summary(self) -> dict[str, int]:
        """
        Return a dictionary copy of the current metrics counts.

        Returns
        -------
        dict[str, int]
            Dictionary mapping severity name to integer count.
        """
        return self.metrics_model.get_all_counts()

    def export_logs(self, file_path: str | Path, *, visible_only: bool = True) -> int:
        """
        Export log entries to ``file_path`` (``.log``, ``.txt``, ``.jsonl``, ``.csv``).

        Parameters
        ----------
        file_path : str | Path
            Destination file path whose suffix determines the export format.
        visible_only : bool, default=True
            When ``True``, export only rows currently passing the active
            filters. When ``False``, export all entries in the table buffer.

        Returns
        -------
        int
            Number of entries written to disk.
        """
        if visible_only:
            visible_entries: list[LogEntry] = []
            for proxy_row in range(self.filter_model.rowCount()):
                proxy_idx = self.filter_model.index(proxy_row, 0)
                source_row = self.filter_model.mapToSource(proxy_idx).row()
                entry = self.table_model.get_entry(source_row)
                if entry is not None:
                    visible_entries.append(entry)
            entries = visible_entries
        else:
            entries = self.table_model.get_all_entries()

        return LogExporter.export(entries, file_path)

    @Slot()
    def _export_visible_rows(self) -> None:
        """Open a Save File dialog and export all currently visible rows."""
        if self.filter_model.rowCount() == 0:
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Visible Logs",
            str(Path.home() / "exported_logs.log"),
            LogExporter.FILE_DIALOG_FILTER,
        )
        if not file_path:
            return

        try:
            count = self.export_logs(file_path, visible_only=True)
            self.status_lbl.setText(
                f"Exported {count:,} log(s) to {Path(file_path).name}"
            )
        except OSError as exc:
            err_msg = f"Failed to export logs: {exc}"
            self.status_lbl.setText(err_msg)
            if self.isVisible():
                QMessageBox.warning(self, "Export Error", err_msg)

    @Slot()
    def _export_selected_rows(self) -> None:
        """Open a Save File dialog and export the currently selected rows."""
        selection = self.log_table.selectionModel().selectedRows()
        if not selection:
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self,
            "Export Selected Logs",
            str(Path.home() / "exported_logs.log"),
            LogExporter.FILE_DIALOG_FILTER,
        )
        if not file_path:
            return

        entries: list[LogEntry | None] = [
            self.table_model.get_entry(self.filter_model.mapToSource(idx).row())
            for idx in sorted(selection, key=lambda x: x.row())
        ]
        valid_entries: list[LogEntry] = [e for e in entries if e is not None]

        try:
            count: int = LogExporter.export(valid_entries, file_path)
            self.status_lbl.setText(
                f"Exported {count:,} log(s) to {Path(file_path).name}"
            )
        except OSError as exc:
            err_msg = f"Failed to export logs: {exc}"
            self.status_lbl.setText(err_msg)
            if self.isVisible():
                QMessageBox.warning(self, "Export Error", err_msg)

    # =========================================================================
    # Row expansion
    # =========================================================================

    @Slot(QModelIndex)
    def _toggle_row_expansion(self, proxy_index: QModelIndex) -> None:
        """Toggle a log row between full wrapped/multiline and single-line summary."""
        if not proxy_index.isValid():
            return

        source_index: QModelIndex = self.filter_model.mapToSource(proxy_index)
        source_row: int = source_index.row()
        entry = self.table_model.get_entry(source_row)
        if not entry:
            return

        proxy_row: int = proxy_index.row()
        is_expanded = self.table_model.toggle_expansion(source_row)
        if is_expanded:
            self.log_table.resizeRowToContents(proxy_row)
            self._sized_proxy_rows[proxy_row] = source_row
        else:
            self.log_table.setRowHeight(proxy_row, self._default_row_height)
            self._sized_proxy_rows.pop(proxy_row, None)

    @Slot(int, int, int)
    def _on_header_section_resized(
        self, logical_index: int, _old_size: int, _new_size: int
    ) -> None:
        """Debounce expanded row height recalculation when Message column resizes."""
        if logical_index == LogTableModel.COL_MSG and self.table_model.expanded_rows:
            self._row_height_timer.start()

    @Slot()
    def _on_proxy_rows_changed(self) -> None:
        """Synchronize expanded row heights after proxy layout/filter/eviction edits."""
        self._sync_expanded_row_heights(force_resize=False)

    @Slot()
    def _on_row_height_timer_timeout(self) -> None:
        """Recompute heights for visible expanded rows after a column width resize."""
        self._sync_expanded_row_heights(force_resize=True)

    def _sync_expanded_row_heights(self, *, force_resize: bool = False) -> None:
        """
        Re-synchronize visual row heights with currently expanded source rows.

        Runs in O(k) where k is the number of expanded rows, with an immediate
        no-op fast path when no rows are expanded or previously resized.

        Parameters
        ----------
        force_resize : bool, default=False
            When ``True`` (e.g., after the Message column width changes),
            recompute heights even for proxy rows whose source row did not move.
        """
        expanded_source_rows = self.table_model.expanded_rows
        if not self._sized_proxy_rows and not expanded_source_rows:
            return

        row_count = self.filter_model.rowCount()
        new_sized: dict[int, int] = {}
        for source_row in expanded_source_rows:
            source_idx = self.table_model.index(source_row, LogTableModel.COL_MSG)
            proxy_idx = self.filter_model.mapFromSource(source_idx)
            if proxy_idx.isValid():
                new_sized[proxy_idx.row()] = source_row

        # Fast path: mapping unchanged (e.g., live append at bottom)
        if not force_resize and new_sized == self._sized_proxy_rows:
            return

        # Reset proxy rows that used to be tall but are no longer expanded
        for old_row in self._sized_proxy_rows:
            if old_row not in new_sized and 0 <= old_row < row_count:
                self.log_table.setRowHeight(old_row, self._default_row_height)

        # Resize only newly expanded/moved proxy rows (or all visible on width resize)
        for proxy_row, source_row in new_sized.items():
            if force_resize or self._sized_proxy_rows.get(proxy_row) != source_row:
                self.log_table.resizeRowToContents(proxy_row)

        self._sized_proxy_rows = new_sized

    # =========================================================================
    # File handling
    # =========================================================================

    def _on_open_file_clicked(self) -> None:
        """Open a file dialog and start background file loading."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Log File",
            str(Path.home()),
            "Log Files (*.log *.txt *.jsonl);;All Files (*)",
        )
        if file_path:
            self.load_log_file(file_path)

    def load_log_file(
        self, file_path: str | Path, *, clear_existing: bool = False
    ) -> None:
        """
        Asynchronously load and parse a log file in a background thread.

        Validates that ``file_path`` exists and refers to a regular file before
        spawning a ``LogFileReaderThread``. Any in-progress read is cancelled
        first.

        Parameters
        ----------
        file_path : str | Path
            Path to the ``.log``, ``.txt``, or ``.jsonl`` file to load.
        clear_existing : bool, default=False
            When ``True``, clear existing table entries and sidebar metrics
            before loading the new file. When ``False`` (default), append
            entries to the existing table.
        """
        path_obj = Path(file_path)
        if not path_obj.exists():
            msg = f"File {file_path} not found."
            self.status_lbl.setText(msg)
            self.file_load_error.emit(msg)
            return

        if not path_obj.is_file():
            msg = f"Invalid path: '{file_path}' is not a regular file."
            self.status_lbl.setText(msg)
            self.file_load_error.emit(msg)
            return

        # Cancel any currently running reader thread (and optionally clear table)
        if clear_existing:
            self.clear_table()
        else:
            self._stop_reader_thread()

        self.file_load_started.emit(str(path_obj))
        self.status_lbl.setText(f"Loading {path_obj.name}...")
        self.open_btn.setEnabled(False)

        self._reader_thread = LogFileReaderThread(
            path_obj,
            chunk_size=500,
            parent=self,
            extra_levels=self.table_model.custom_level_names,
        )

        self._reader_thread.chunk_ready.connect(self._on_file_chunk_ready)
        self._reader_thread.progress_updated.connect(self._on_file_progress_updated)
        self._reader_thread.finished_reading.connect(self._on_file_read_finished)
        self._reader_thread.error_occurred.connect(self._on_file_read_error)
        self._reader_thread.finished.connect(self._reader_thread.deleteLater)
        self._reader_thread.start()

    @Slot(list)
    def _on_file_chunk_ready(self, entries: list[LogEntry]) -> None:
        """Handle incoming batch of parsed LogEntry items from the reader thread."""
        self._updating_view = True
        try:
            self._ingest_batch(entries)
            self._update_status()
            if self._auto_scroll:
                self.log_table.scrollToBottom()
        finally:
            self._updating_view = False

    @Slot(int, int)
    def _on_file_progress_updated(self, lines_read: int, total_bytes: int) -> None:
        """Update status bar with ongoing file load progress."""
        kb = total_bytes / 1024.0
        self.status_lbl.setText(f"Loading file... ({lines_read:,} lines, {kb:,.1f} KB)")

    @Slot(int)
    def _on_file_read_finished(self, total_entries: int) -> None:
        """Re-enable the Open button and emit completion signal when done."""
        self.open_btn.setEnabled(True)
        self._update_status()
        self.file_load_completed.emit(total_entries)

    @Slot(str)
    def _on_file_read_error(self, err_msg: str) -> None:
        """Handle errors from the background file reader thread."""
        self.open_btn.setEnabled(True)
        self.status_lbl.setText(f"Error loading file: {err_msg}")
        self.file_load_error.emit(err_msg)
        if self.isVisible():
            QMessageBox.warning(self, "Log File Read Error", err_msg)

    def _stop_reader_thread(self) -> None:
        """Disconnect and cleanly stop any active file reader thread."""
        if self._reader_thread is not None:
            thread = self._reader_thread
            self._reader_thread = None
            try:
                thread.chunk_ready.disconnect(self._on_file_chunk_ready)
                thread.progress_updated.disconnect(self._on_file_progress_updated)
                thread.finished_reading.disconnect(self._on_file_read_finished)
                thread.error_occurred.disconnect(self._on_file_read_error)
            except RuntimeError:
                pass
            try:
                if thread.isRunning():
                    thread.cancel()
                    thread.wait(2000)
            except RuntimeError:
                pass

    @Slot()
    def shutdown(self) -> None:
        """
        Stop timers and background reader threads for safe teardown.

        Safe to call multiple times. Automatically invoked from ``closeEvent``
        and connected to ``QCoreApplication.aboutToQuit`` so embedded widgets
        inside docks or tabs shut down cleanly before Qt teardown.
        """
        self._flush_timer.stop()
        self._filter_timer.stop()
        self._row_height_timer.stop()
        self._stop_reader_thread()
        self.open_btn.setEnabled(True)

    def closeEvent(self, event: QCloseEvent) -> None:
        """Ensure timers and background threads stop when the widget closes."""
        self.shutdown()
        super().closeEvent(event)
