"""
LogViewerWidget - A reusable QWidget for displaying and navigating log entries.
"""

from __future__ import annotations

import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QModelIndex, Qt, QTimer, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QClipboard,
    QFont,
    QFontDatabase,
    QGuiApplication,
    QKeySequence,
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

from logslate.exporter import LogExporter

from .model import LogEntry, LogFilterModel, LogMetricsModel, LogTableModel
from .reader import LogFileReaderThread

__all__ = ["LogViewerWidget"]


class LogViewerWidget(QWidget):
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
        """
        super().__init__(parent)

        self._reader_thread: LogFileReaderThread | None = None
        self._auto_scroll: bool = True
        self._updating_view: bool = False
        self._pending_logs: list[LogEntry] = []

        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.setInterval(16)  # Around 60 fps ui coalescing
        self._flush_timer.timeout.connect(self.flush_pending_logs)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)  # Debounce filter input
        self._filter_timer.timeout.connect(self._apply_text_filter)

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

    # =========================================================================
    # UI connections and visibility
    # =========================================================================

    def init_ui(self):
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
            "Type plain text or a regular expression"
            " to filter rows in real time."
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
        self.level_tree.setSelectionBehavior(
            QTreeView.SelectionBehavior.SelectRows
        )
        self.level_tree.setSelectionMode(
            QTreeView.SelectionMode.SingleSelection
        )
        self.level_tree.setRootIsDecorated(True)
        self.level_tree.expandAll()
        self.level_tree.setToolTip(
            "Select a log level to filter the "
            "log entries displayed in the table."
        )
        self.level_tree.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.level_tree.header().setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        self.splitter.addWidget(self.level_tree)

        # Central log table
        self.log_table = QTableView(self)
        self.log_table.setModel(self.filter_model)
        self.log_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.log_table.setSelectionBehavior(
            QTableView.SelectionBehavior.SelectRows
        )
        self.log_table.setSelectionMode(
            QTableView.SelectionMode.ExtendedSelection
        )
        self.log_table.setWordWrap(True)
        self.log_table.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        v_header = self.log_table.verticalHeader()
        v_header.setVisible(False)
        v_header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v_header.setDefaultSectionSize(24)
        self.log_table.horizontalHeader().setHighlightSections(False)

        header = self.log_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

        self.log_table.setColumnWidth(0, 175)
        self.log_table.setColumnWidth(1, 90)
        self.log_table.setColumnWidth(2, 140)

        font: QFont = QFontDatabase.systemFont(
            QFontDatabase.SystemFont.FixedFont
        )
        font.setPointSize(10)
        self.log_table.setFont(font)

        self.splitter.addWidget(self.log_table)
        self.splitter.setSizes([220, 880])

        # -- Bottom status bar area --
        self.status_widget = QWidget(self)
        self.status_layout = QHBoxLayout(self.status_widget)
        self.status_layout.setContentsMargins(6, 2, 6, 4)
        self.status_lbl = QLabel("Showing 0 logs", self)
        self.filter_status_lbl = QLabel("Level Filter: All", self)

        self.status_layout.addWidget(self.status_lbl, stretch=1)
        self.status_layout.addWidget(self.filter_status_lbl)

        self.main_layout.addWidget(self.toolbar_widget)
        self.main_layout.addWidget(self.splitter, stretch=1)
        self.main_layout.addWidget(self.status_widget)
        self.setLayout(self.main_layout)

    def setup_connections(self):
        self.clear_btn.clicked.connect(self.clear_table)
        self.autoscroll_check.toggled.connect(self.set_auto_scroll)
        self.filter_edit.textChanged.connect(self._on_filter_text_changed)
        self.log_table.customContextMenuRequested.connect(
            self._create_context_menu
        )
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

    def setup_shortcuts(self):
        """Set up keyboard shortcuts for common actions."""
        self.open_btn.setShortcut("Ctrl+O")
        self.copy_msg_shortcut = QShortcut(
            QKeySequence.StandardKey.Copy,
            self.log_table,
            context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
        )
        self.copy_msg_shortcut.activated.connect(self._copy_selected_messages)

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
    # Incoming Logs
    # =========================================================================

    def handle_log(self, log_record: Any) -> None:
        """Buffer an incoming log record and schedule a batched UI flush."""
        entry: LogEntry = LogEntry.from_object(log_record)
        self._pending_logs.append(entry)
        if not self._flush_timer.isActive():
            self._flush_timer.start()

    @Slot()
    def flush_pending_logs(self) -> None:
        """Flush all buffered incoming logs to the table and metrics models."""
        if not self._pending_logs:
            return

        batch = self._pending_logs[:]
        self._pending_logs.clear()

        self._updating_view = True

        try:
            evicted: list[LogEntry] = self.table_model.add_entries(batch)
            self.metrics_model.increment_batch(batch)
            if evicted:
                self.metrics_model.decrement_batch(evicted)

            self._update_status()
            for entry in batch:
                if entry.level in ("ERROR", "CRITICAL"):
                    self.alert_logged.emit(entry)
            if self._auto_scroll:
                self.log_table.scrollToBottom()

        finally:
            self._updating_view = False

    def _update_status(self):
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
        Insert a visual separator row into the log stream.
        Parameters
        ----------
        label : str, default="Marker"
            Descriptive text label displayed inside the separator row.
        """
        ts: str = datetime.datetime.now(datetime.timezone.utc).strftime(
            "%Y-%m-%d %H:%M:%S.%f"
        )[:-3]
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
    def clear_table(self):
        """Clear all log entries from the table and reset metrics."""
        self._flush_timer.stop()
        self._pending_logs.clear()
        self.table_model.clear_entries()
        self.metrics_model.clear_metrics()
        self._update_status()

    @Slot(bool)
    def set_auto_scroll(self, enabled: bool):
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
        self.filter_model.set_text_filter(text, use_regex=True)
        self._update_status()

    @Slot(object)
    def _on_checked_levels_changed(
        self, allowed_levels: set[str] | None
    ) -> None:
        """Update table filter and status label when sidebar checkboxes change."""
        self.filter_model.set_allowed_levels(allowed_levels)
        if allowed_levels is None:
            self.filter_status_lbl.setText("Level Filter: All")
        elif not allowed_levels:
            self.filter_status_lbl.setText("Level Filter: None")
        else:
            sorted_lvls = ", ".join(sorted(allowed_levels))
            self.filter_status_lbl.setText(f"Level Filter: {sorted_lvls}")
        self._update_status()

    @Slot(str)
    def _on_filter_text_changed(self, _text: str) -> None:
        """Restart the debounce timer when the user types in the filter box."""
        self._filter_timer.start()

    @Slot(object)
    def _on_checked_origins_changed(
        self, allowed_origins: set[str] | None
    ) -> None:
        """Update table filter when sidebar origin checkboxes change."""
        self.filter_model.set_allowed_origins(allowed_origins)
        self._update_status()

    @Slot()
    def _apply_text_filter(self) -> None:
        """Apply the current filter_edit text after the debounce delay."""
        self.filter_text(self.filter_edit.text())

    # =========================================================================
    # Copy logs
    # =========================================================================

    def _create_context_menu(self, pos: Any) -> None:
        """
        Display context menu on right-click in the log table view.

        Parameters
        ----------
        pos: Any
            Mouse position in the viewport
        """
        menu = QMenu(self)
        has_selection: bool = bool(
            self.log_table.selectionModel().selectedRows()
        )

        copy_msg_action = QAction("Copy Message (s)", self)
        copy_msg_action.setEnabled(has_selection)
        copy_msg_action.triggered.connect(self._copy_selected_messages)
        menu.addAction(copy_msg_action)

        copy_row_action = QAction("Copy full row (s)", self)
        copy_row_action.setEnabled(has_selection)
        copy_row_action.triggered.connect(self._copy_selected_rows)
        menu.addAction(copy_row_action)

        export_action = QAction("Export selected row(s)...", self)
        export_action.setEnabled(has_selection)
        export_action.triggered.connect(self._export_selected_rows)
        menu.addAction(export_action)

        menu.addSeparator()

        select_all_action = QAction("Select All", self)
        select_all_action.triggered.connect(self.log_table.selectAll)
        menu.addAction(select_all_action)

        insert_marker_action = QAction("Insert Marker", self)
        insert_marker_action.triggered.connect(
            lambda: self.add_marker("Marker")
        )
        menu.addAction(insert_marker_action)

        menu.exec(self.log_table.viewport().mapToGlobal(pos))

    def _copy_selected_messages(self) -> None:
        """Copy selected message text cells to the clipboard."""
        selection = self.log_table.selectionModel().selectedRows(
            LogTableModel.COL_MSG
        )
        if not selection:
            return

        lines: list[str] = []
        for index in selection:
            text = str(
                self.filter_model.data(index, Qt.ItemDataRole.UserRole) or ""
            )
            lines.append(text)

        clipboard: QClipboard = QGuiApplication.clipboard()
        clipboard.setText("\n".join(lines))

    def _copy_selected_rows(self) -> None:
        """Copy selected rows to clipboard."""
        selection = self.log_table.selectionModel().selectedRows(
            LogTableModel.COL_TS
        )
        if not selection:
            return

        lines: list[str] = []
        for index in selection:
            row_data: list[str] = []
            for col in range(self.filter_model.columnCount()):
                cell_index = self.filter_model.index(index.row(), col)
                text = str(
                    self.filter_model.data(cell_index, Qt.ItemDataRole.UserRole)
                    or ""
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
        """
        Toggle a log row between full wrapped/multiline height and single-line summary.
        """
        if not proxy_index.isValid():
            return

        source_index: QModelIndex = self.filter_model.mapToSource(proxy_index)
        source_row: int = source_index.row()
        entry = self.table_model.get_entry(source_row)
        if not entry:
            return

        is_expanded = self.table_model.toggle_expansion(source_row)
        if is_expanded:
            self.log_table.resizeRowToContents(proxy_index.row())
        else:
            self.log_table.setRowHeight(proxy_index.row(), 24)

    # =========================================================================
    # File handling
    # =========================================================================

    def _on_open_file_clicked(self):
        """Open a file dialog and start background file loading."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Log File",
            str(Path.home()),
            "Log Files (*.log *.txt *.jsonl);;All Files (*)",
        )
        if file_path:
            self.load_log_file(file_path)

    def load_log_file(self, file_path: str | Path) -> None:
        """Asynchronously load a log file in a background thread."""
        path_obj = Path(file_path)
        if not path_obj.exists():
            msg = f"File {file_path} not found."
            self.status_lbl.setText(msg)
            self.file_load_error.emit(msg)
            return

        # Cancel any currently running reader thread
        self._stop_reader_thread()

        self.file_load_started.emit(str(path_obj))
        self.status_lbl.setText(f"Loading {path_obj.name}...")
        self.open_btn.setEnabled(False)

        self._reader_thread = LogFileReaderThread(
            path_obj, chunk_size=500, parent=self
        )

        self._reader_thread.chunk_ready.connect(self._on_file_chunk_ready)
        self._reader_thread.progress_updated.connect(
            self._on_file_progress_updated
        )
        self._reader_thread.finished_reading.connect(
            self._on_file_read_finished
        )
        self._reader_thread.error_occurred.connect(self._on_file_read_error)
        self._reader_thread.start()

    @Slot(list)
    def _on_file_chunk_ready(self, entries: list[LogEntry]) -> None:
        """Handle incoming batch of parsed LogEntry items from the reader thread."""
        self._updating_view = True
        try:
            evicted: list[LogEntry] = self.table_model.add_entries(entries)
            self.metrics_model.increment_batch(entries)
            if evicted:
                self.metrics_model.decrement_batch(evicted)
            self._update_status()
            if self._auto_scroll:
                self.log_table.scrollToBottom()
        finally:
            self._updating_view = False

    @Slot(int, int)
    def _on_file_progress_updated(
        self, lines_read: int, total_bytes: int
    ) -> None:
        """Update status bar with ongoing file load progress."""
        kb = total_bytes / 1024.0
        self.status_lbl.setText(
            f"Loading file... ({lines_read:,} lines, {kb:,.1f} KB)"
        )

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
        """Disconnect and stop any currently running file reader thread."""
        if self._reader_thread is not None:
            try:
                self._reader_thread.chunk_ready.disconnect(
                    self._on_file_chunk_ready
                )
                self._reader_thread.progress_updated.disconnect(
                    self._on_file_progress_updated
                )
                self._reader_thread.finished_reading.disconnect(
                    self._on_file_read_finished
                )
                self._reader_thread.error_occurred.disconnect(
                    self._on_file_read_error
                )
            except RuntimeError:
                pass
            if self._reader_thread.isRunning():
                self._reader_thread.cancel()
                self._reader_thread.wait(2000)
            self._reader_thread = None

    def closeEvent(self, event: Any) -> None:
        """Ensure background reader thread is cleanly stopped when widget closes."""
        self._flush_timer.stop()
        self._filter_timer.stop()
        self._stop_reader_thread()
        super().closeEvent(event)


if __name__ == "__main__":
    import sys

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)

    window = LogViewerWidget()
    window.resize(1000, 600)
    window.show()

    sys.exit(app.exec())
