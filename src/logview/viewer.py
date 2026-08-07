"""
viewer.py - Production-Ready PySide6 Log Viewer & Navigator Component.

This module implements:
    1. LogViewerWidget: A highly modular QWidget that can be embedded into any
       PySide6 application layout with zero layout margin conflicts, or run
       standalone.
    2. Dual-Input Pipeline:
       - Signal Update Mode: `log_received` custom signal accepting LogRecord/dict/entry.
       - File Load Mode: Asynchronous chunked file reading via background thread.
    3. Model/View Optimization:
       - QTableView backed by LogTableModel and LogFilterProxyModel.
       - QTreeView sidebar displaying real-time metrics summary.
    4. Standalone Application Demo (`if __name__ == '__main__':` pattern):
       - Wraps widget in a QMainWindow and streams live simulation logs.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path
from typing import Any

from PySide6.QtCore import (
    QModelIndex,
    QObject,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QFont,
    QFontDatabase,
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSplitter,
    QTableView,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

try:
    from .models import (
        LogEntry,
        LogFilterProxyModel,
        LogMetricsModel,
        LogSeverity,
        LogTableModel,
    )
    from .reader import LogFileReaderThread
except ImportError:
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    from logview.models import (
        LogEntry,
        LogFilterProxyModel,
        LogMetricsModel,
        LogSeverity,
        LogTableModel,
    )
    from logview.reader import LogFileReaderThread


class LogViewerWidget(QWidget):
    """
    Highly modular, production-ready Log Viewer and Navigator Widget.

    Can be dropped into any PySide6 layout or run as a standalone application.

    Signals
    -------
    log_received : Signal(object)
        Thread-safe signal for receiving log records. Accepts logging.LogRecord,
        dict, LogEntry, or raw text strings.
    file_load_started : Signal(str)
        Emitted when asynchronous file loading begins.
    file_load_completed : Signal(int)
        Emitted with total count when file load finishes.
    file_load_error : Signal(str)
        Emitted with error description if file load fails.
    """

    log_received = Signal(object)
    file_load_started = Signal(str)
    file_load_completed = Signal(int)
    file_load_error = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        # Internal state
        self._reader_thread: LogFileReaderThread | None = None
        self._auto_scroll_enabled: bool = True

        # Initialize models
        self.table_model = LogTableModel(self)
        self.proxy_model = LogFilterProxyModel(self)
        self.proxy_model.setSourceModel(self.table_model)
        self.metrics_model = LogMetricsModel(self)

        # Build UI
        self._init_ui()
        self._setup_connections()
        self._apply_typography()
        self._update_status_label()

    # =========================================================================
    # Setup
    # =========================================================================

    def _init_ui(self) -> None:
        """Construct all UI components and layouts dynamically."""
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(6)

        # Top Toolbar
        top_bar = QHBoxLayout()
        top_bar.setContentsMargins(4, 4, 4, 4)
        top_bar.setSpacing(8)

        # Filter Label
        lbl_filter = QLabel("Filter:")
        top_bar.addWidget(lbl_filter)

        # Live Text/Regex Filter Input
        self.filter_input = QLineEdit()
        self.filter_input.setPlaceholderText(
            "Filter logs (text or regex across Timestamp, Level, Message)..."
        )
        self.filter_input.setClearButtonEnabled(True)
        self.filter_input.setToolTip(
            "Type plain text or a regular expression to filter rows in real time."
        )
        top_bar.addWidget(self.filter_input, stretch=1)

        # "Open Log File" button
        self.btn_open_file = QPushButton("Open Log File")
        self.btn_open_file.setToolTip(
            "Asynchronously load and parse a .log or .txt file"
        )
        top_bar.addWidget(self.btn_open_file)

        # "Clear" button
        self.btn_clear = QPushButton("Clear")
        self.btn_clear.setToolTip(
            "Clear all displayed logs and reset severity counters"
        )
        top_bar.addWidget(self.btn_clear)

        # Auto-scroll checkbox
        self.chk_auto_scroll = QCheckBox("Auto-scroll")
        self.chk_auto_scroll.setChecked(True)
        self.chk_auto_scroll.setToolTip(
            "Automatically scroll table to the bottom when new logs arrive"
        )
        top_bar.addWidget(self.chk_auto_scroll)

        main_layout.addLayout(top_bar)

        # --- Central Workspace: QSplitter ---
        self.splitter = QSplitter(Qt.Orientation.Horizontal, self)

        # Left Sidebar: Metrics Tree Summary
        left_container = QWidget()
        left_layout = QVBoxLayout(left_container)
        left_layout.setContentsMargins(4, 0, 4, 4)
        left_layout.setSpacing(4)

        lbl_sidebar = QLabel("Severity Summary")
        lbl_sidebar_font = QFont()
        lbl_sidebar_font.setBold(True)
        lbl_sidebar.setFont(lbl_sidebar_font)
        left_layout.addWidget(lbl_sidebar)

        self.tree_view = QTreeView(self)
        self.tree_view.setModel(self.metrics_model)
        self.tree_view.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.tree_view.setSelectionBehavior(QTreeView.SelectionBehavior.SelectRows)
        self.tree_view.setSelectionMode(QTreeView.SelectionMode.SingleSelection)
        self.tree_view.setRootIsDecorated(False)
        self.tree_view.setToolTip(
            "Click a severity row to filter table view to that severity. Click TOTAL to view all."
        )
        # Size columns nicely
        self.tree_view.header().setSectionResizeMode(
            0, QHeaderView.ResizeMode.ResizeToContents
        )
        self.tree_view.header().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        left_layout.addWidget(self.tree_view)

        # Right Main View: Table View
        right_container = QWidget()
        right_layout = QVBoxLayout(right_container)
        right_layout.setContentsMargins(4, 0, 4, 4)
        right_layout.setSpacing(4)

        self.table_view = QTableView(self)
        self.table_view.setModel(self.proxy_model)
        self.table_view.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.table_view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table_view.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.table_view.setWordWrap(False)
        self.table_view.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table_view.verticalHeader().setVisible(False)
        self.table_view.horizontalHeader().setHighlightSections(False)

        # Configure horizontal column resizing
        header = self.table_view.horizontalHeader()
        header.setSectionResizeMode(
            LogTableModel.COL_TIMESTAMP, QHeaderView.ResizeMode.ResizeToContents
        )
        header.setSectionResizeMode(
            LogTableModel.COL_LEVEL, QHeaderView.ResizeMode.ResizeToContents
        )
        header.setSectionResizeMode(
            LogTableModel.COL_MESSAGE, QHeaderView.ResizeMode.Stretch
        )
        header.setSectionResizeMode(
            LogTableModel.COL_ORIGIN, QHeaderView.ResizeMode.Fixed
        )

        right_layout.addWidget(self.table_view)

        # Add containers to splitter with clean initial proportions (1 : 4)
        self.splitter.addWidget(left_container)
        self.splitter.addWidget(right_container)
        self.splitter.setSizes([220, 880])
        main_layout.addWidget(self.splitter, stretch=1)

        # --- Bottom Status Bar Area ---
        status_layout = QHBoxLayout()
        status_layout.setContentsMargins(6, 2, 6, 4)
        self.lbl_status = QLabel("Ready")
        status_layout.addWidget(self.lbl_status, stretch=1)

        self.lbl_filter_status = QLabel("Level Filter: All (TOTAL)")
        status_layout.addWidget(self.lbl_filter_status)

        main_layout.addLayout(status_layout)

    def _apply_typography(self) -> None:
        """Apply clean monospace font to log table messages for readability."""
        font = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(10)
        self.table_view.setFont(font)

    def _setup_connections(self) -> None:
        """Connect all signals and slots for interactive filtering and loading."""
        # Top bar controls
        self.filter_input.textChanged.connect(self._on_filter_text_changed)
        self.btn_open_file.clicked.connect(self._on_open_file_clicked)
        self.btn_clear.clicked.connect(self.clear_logs)
        self.chk_auto_scroll.toggled.connect(self._on_auto_scroll_toggled)

        # Tree view severity click filtering
        self.tree_view.clicked.connect(self._on_sidebar_item_clicked)

        # Table view custom context menu
        self.table_view.customContextMenuRequested.connect(
            self._on_table_context_menu_requested
        )

        # Dual-Input Signal Pipeline connection
        self.log_received.connect(self._on_log_received)

    # =========================================================================
    # Internal
    # =========================================================================

    @Slot()
    def clear_logs(self) -> None:
        """Clear all table rows, reset metrics counters, and update status."""
        self.table_model.clear_logs()
        self.metrics_model.reset_counts()
        self._update_status_label()
        self.lbl_status.setText("Logs cleared")

    def load_log_file(self, file_path: str | Path) -> None:
        """
        Asynchronously load and parse a historical log file in a background thread.

        Parameters
        ----------
        file_path : str | Path
            Path to the .log or .txt file.
        """
        path_obj = Path(file_path)
        if not path_obj.exists():
            msg = f"File not found: '{path_obj}'"
            self.lbl_status.setText(msg)
            self.file_load_error.emit(msg)
            return

        # Cancel any active reader thread
        if self._reader_thread and self._reader_thread.isRunning():
            self._reader_thread.cancel()
            self._reader_thread.wait(2000)

        self.file_load_started.emit(str(path_obj))
        self.lbl_status.setText(f"Loading '{path_obj.name}'...")
        self.btn_open_file.setEnabled(False)

        self._reader_thread = LogFileReaderThread(path_obj, chunk_size=500, parent=self)
        self._reader_thread.chunk_ready.connect(self._on_file_chunk_ready)
        self._reader_thread.progress_updated.connect(self._on_file_progress_updated)
        self._reader_thread.finished_reading.connect(self._on_file_read_finished)
        self._reader_thread.error_occurred.connect(self._on_file_read_error)
        self._reader_thread.start()

    def get_metrics_summary(self) -> dict[str, int]:
        """
        Return a dictionary copy of the current metrics counts.

        Returns
        -------
        dict[str, int]
            Dictionary mapping severity name to integer count.
        """
        summary = {}
        for sev in LogMetricsModel.SEVERITIES:
            summary[sev] = self.metrics_model.get_count(sev)
        return summary

    def closeEvent(self, event: Any) -> None:
        """
        Ensure background reader thread is cleanly cancelled on close.

        Parameters
        ----------
        event : Any
            The Qt close event.
        """
        if self._reader_thread and self._reader_thread.isRunning():
            self._reader_thread.cancel()
            self._reader_thread.wait(2000)
        super().closeEvent(event)

    # =========================================================================
    # Internal
    # =========================================================================

    @Slot(object)
    def _on_log_received(self, data: object) -> None:
        """
        Slot handling real-time log record updates from the custom signal.

        Parameters
        ----------
        data : object
            Standard logging.LogRecord, dict, LogEntry, or string.
        """
        entry = LogEntry.from_object(data)
        self.table_model.add_entry(entry)
        self.metrics_model.increment(entry.level, count=1)
        self._update_status_label()

        if self._auto_scroll_enabled:
            self.table_view.scrollToBottom()

    # =========================================================================
    # Filtering
    # =========================================================================

    @Slot(str)
    def _on_filter_text_changed(self, text: str) -> None:
        """
        Slot triggered when the search/filter text changes.

        Parameters
        ----------
        text : str
            Current string in the filter QLineEdit.
        """
        self.proxy_model.set_filter_text(text, use_regex=True)
        self._update_status_label()

    @Slot(QModelIndex)
    def _on_sidebar_item_clicked(self, index: QModelIndex) -> None:
        """
        Slot triggered when a severity row in the metrics tree is clicked.

        Parameters
        ----------
        index : QModelIndex
            Clicked item index in the tree view.
        """
        severity = self.metrics_model.get_severity_from_index(index)
        if not severity or severity.upper() == LogSeverity.TOTAL:
            self.proxy_model.set_level_filter(None)
            self.lbl_filter_status.setText("Level Filter: All (TOTAL)")
        else:
            self.proxy_model.set_level_filter(severity)
            self.lbl_filter_status.setText(f"Level Filter: {severity}")
        self._update_status_label()

    # =========================================================================
    # Scrolling and item behaviour
    # =========================================================================

    @Slot(bool)
    def _on_auto_scroll_toggled(self, checked: bool) -> None:
        """
        Toggle automatic table scrolling on new log arrivals.

        Parameters
        ----------
        checked : bool
            Whether auto-scroll should be enabled.
        """
        self._auto_scroll_enabled = checked
        if checked and self.proxy_model.rowCount() > 0:
            self.table_view.scrollToBottom()

    @Slot()
    def _on_table_context_menu_requested(self, pos: Any) -> None:
        """
        Display context menu on right-click in the log table view.

        Parameters
        ----------
        pos : Any
            Mouse position in the viewport.
        """
        menu = QMenu(self)

        action_copy_msg = QAction("Copy Message(s)", self)
        action_copy_msg.triggered.connect(self._copy_selected_messages)
        menu.addAction(action_copy_msg)

        action_copy_row = QAction("Copy Full Row(s)", self)
        action_copy_row.triggered.connect(self._copy_selected_rows)
        menu.addAction(action_copy_row)

        menu.addSeparator()

        action_select_all = QAction("Select All", self)
        action_select_all.triggered.connect(self.table_view.selectAll)
        menu.addAction(action_select_all)

        menu.exec(self.table_view.viewport().mapToGlobal(pos))

    def _copy_selected_messages(self) -> None:
        """Copy selected message text cells to the clipboard."""
        selection = self.table_view.selectionModel().selectedRows(
            LogTableModel.COL_MESSAGE
        )
        if not selection:
            return
        lines = []
        for index in selection:
            text = str(self.proxy_model.data(index, Qt.ItemDataRole.DisplayRole) or "")
            lines.append(text)
        clipboard = QGuiApplication.clipboard()
        clipboard.setText("\n".join(lines))

    def _copy_selected_rows(self) -> None:
        """Copy selected full rows (Timestamp, Level, Origin, Message) to clipboard."""
        selection = self.table_view.selectionModel().selectedRows(
            LogTableModel.COL_TIMESTAMP
        )
        if not selection:
            return
        lines = []
        for index in selection:
            row_idx = index.row()
            idx_ts = self.proxy_model.index(row_idx, LogTableModel.COL_TIMESTAMP)
            idx_lvl = self.proxy_model.index(row_idx, LogTableModel.COL_LEVEL)
            idx_origin = self.proxy_model.index(row_idx, LogTableModel.COL_ORIGIN)
            idx_msg = self.proxy_model.index(row_idx, LogTableModel.COL_MESSAGE)

            ts = str(self.proxy_model.data(idx_ts, Qt.ItemDataRole.DisplayRole) or "")
            lvl = str(self.proxy_model.data(idx_lvl, Qt.ItemDataRole.DisplayRole) or "")
            origin = str(self.proxy_model.data(idx_origin, Qt.ItemDataRole.DisplayRole) or "")
            msg = str(self.proxy_model.data(idx_msg, Qt.ItemDataRole.DisplayRole) or "")
            
            origin_str = f"({origin}) " if origin else ""
            lines.append(f"{ts} [{lvl}] {origin_str}{msg}")

        clipboard = QGuiApplication.clipboard()
        clipboard.setText("\n".join(lines))

    # =========================================================================
    # Log file handling
    # =========================================================================

    @Slot()
    def _on_open_file_clicked(self) -> None:
        """Open a file dialog and initiate background file loading."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Log File",
            "",
            "Log Files (*.log *.txt);;All Files (*.*)",
        )
        if file_path:
            self.load_log_file(file_path)

    @Slot(list)
    def _on_file_chunk_ready(self, entries: list[LogEntry]) -> None:
        """
        Handle incoming batch of parsed log entries from background reader thread.

        Parameters
        ----------
        entries : list[LogEntry]
            List of LogEntry objects parsed in the current chunk.
        """
        self.table_model.add_entries(entries)
        self.metrics_model.increment_batch(entries)
        self._update_status_label()

        if self._auto_scroll_enabled:
            self.table_view.scrollToBottom()

    @Slot(int, int)
    def _on_file_progress_updated(self, lines_read: int, total_bytes: int) -> None:
        """
        Update UI status bar with ongoing file load progress.

        Parameters
        ----------
        lines_read : int
            Total lines parsed so far.
        total_bytes : int
            Total bytes consumed so far.
        """
        kb = total_bytes / 1024.0
        self.lbl_status.setText(f"Loading file... ({lines_read:,} lines, {kb:,.1f} KB)")

    @Slot(int)
    def _on_file_read_finished(self, total_entries: int) -> None:
        """
        Handle completion of background log file reading.

        Parameters
        ----------
        total_entries : int
            Total number of log records imported.
        """
        self.btn_open_file.setEnabled(True)
        self.lbl_status.setText(f"File loaded successfully ({total_entries:,} entries)")
        self.file_load_completed.emit(total_entries)
        self._update_status_label()

    @Slot(str)
    def _on_file_read_error(self, err_msg: str) -> None:
        """
        Handle error reported by the background file reader thread.

        Parameters
        ----------
        err_msg : str
            Formatted error description.
        """
        self.btn_open_file.setEnabled(True)
        self.lbl_status.setText(f"Error loading file: {err_msg}")
        self.file_load_error.emit(err_msg)
        # Notify user with non-blocking status or dialog if visible
        if self.isVisible():
            QMessageBox.warning(self, "Log File Read Error", err_msg)

    # =========================================================================
    # Status bar
    # =========================================================================

    def _update_status_label(self) -> None:
        """Update the status label showing filtered and total row counts."""
        total = self.table_model.rowCount()
        filtered = self.proxy_model.rowCount()
        if total == 0:
            self.lbl_status.setText("No logs loaded")
        elif total == filtered:
            self.lbl_status.setText(f"Showing all {total:,} logs")
        else:
            self.lbl_status.setText(f"Showing {filtered:,} of {total:,} logs")


# ==============================================================================
# STANDALONE APPLICATION PATTERN (`if __name__ == "__main__":`)
# ==============================================================================
# When executed directly, wrap the widget in a QMainWindow and stream simulation logs
# ==============================================================================


class _LogSimulationWorker(QObject):
    """
    Simulation worker generating mock production logs for the standalone demo app.
    """

    sim_log_ready = Signal(object)

    def __init__(self, parent: QObject | None = None) -> None:
        """
        Initialize the simulation worker.

        Parameters
        ----------
        parent : QObject | None, optional
            Parent QObject, by default None.
        """
        super().__init__(parent)
        self._timer: QTimer | None = None
        self._counter: int = 0

        self._sample_events = [
            (
                "INFO",
                "Database pool initialized successfully (max_connections=50)",
            ),
            (
                "INFO",
                "HTTP GET /api/v1/metrics - 200 OK - 14.2ms",
            ),
            (
                "DEBUG",
                "Executing query: SELECT id, name, status FROM users WHERE active = 1;",
            ),
            (
                "WARNING",
                "High memory consumption detected on worker node (84.3% utilized)",
            ),
            (
                "ERROR",
                "Failed to communicate with redis cluster: Connection refused (endpoint=127.0.0.1:6379)",
            ),
            (
                "INFO",
                "User authentication successful (user_id=10492, role=admin)",
            ),
            (
                "DEBUG",
                "Cache miss for key 'cache:users:list:active'; repopulating from DB",
            ),
            (
                "WARNING",
                "Slow API response: /api/v1/reports took 1420ms (threshold=1000ms)",
            ),
            (
                "CRITICAL",
                "FATAL: Database replication lag exceeded critical threshold (delta=45s)!",
            ),
            (
                "ERROR",
                (
                    "Unhandled exception in celery task 'email.send_notification':\n"
                    "Traceback (most recent call last):\n"
                    "  File 'tasks/email.py', line 45, in send_notification\n"
                    "    smtp_client.sendmail(sender, recipients, body)\n"
                    "TimeoutError: Connection timed out to smtp.service.local"
                ),
            ),
        ]

    def start_simulation(self, interval_ms: int = 400) -> None:
        """
        Start generating simulation log events on a timer.

        Parameters
        ----------
        interval_ms : int, default=400
            Interval in milliseconds between generated logs.
        """
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._emit_next_log)
        self._timer.start(interval_ms)

    def stop_simulation(self) -> None:
        """Stop the simulation timer."""
        if self._timer:
            self._timer.stop()

    def _emit_next_log(self) -> None:
        """Generate and emit a random sample log record dict."""
        self._counter += 1
        level, msg = random.choice(self._sample_events)
        record = {
            "level": level,
            "message": f"[Sim #{self._counter}] {msg}",
            "origin": "simulation",
        }
        self.sim_log_ready.emit(record)


def _run_standalone_application() -> int:
    """
    Launch LogViewerWidget wrapped in a QMainWindow as a standalone desktop app.

    Returns
    -------
    int
        The application exit code.
    """
    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)

    # Apply modern Fusion style
    app.setStyle("Fusion")  # type: ignore

    main_win = QMainWindow()
    main_win.setWindowTitle("Log Viewer & Navigator - Production PySide6 Demo")
    main_win.resize(1150, 700)

    # Main widget
    log_viewer = LogViewerWidget(main_win)
    main_win.setCentralWidget(log_viewer)

    # Menu bar
    menu_bar = main_win.menuBar()
    file_menu = menu_bar.addMenu("&File")

    action_open = QAction("&Open Log File...", main_win)
    action_open.setShortcut("Ctrl+O")
    action_open.triggered.connect(log_viewer._on_open_file_clicked)
    file_menu.addAction(action_open)

    action_clear = QAction("&Clear Logs", main_win)
    action_clear.setShortcut("Ctrl+L")
    action_clear.triggered.connect(log_viewer.clear_logs)
    file_menu.addAction(action_clear)

    file_menu.addSeparator()

    action_exit = QAction("E&xit", main_win)
    action_exit.setShortcut("Ctrl+Q")
    action_exit.triggered.connect(main_win.close)
    file_menu.addAction(action_exit)

    # Status bar
    status_bar = main_win.statusBar()
    status_bar.showMessage("Standalone simulation running...")

    # Start mock logging simulator
    simulator = _LogSimulationWorker(main_win)
    simulator.sim_log_ready.connect(log_viewer.log_received)
    simulator.start_simulation(interval_ms=350)

    # Inject initial sample entries immediately
    initial_samples = [
        {
            "level": "INFO",
            "message": "LogViewerWidget standalone demo application launched.",
            "origin": "main",
        },
        {
            "level": "DEBUG",
            "message": "Initialized UI components and proxy filter models.",
            "origin": "main",
        },
        {
            "level": "WARNING",
            "message": "Simulation mode active - generating mock logs.",
            "origin": "main",
        },
    ]
    for s in initial_samples:
        log_viewer.log_received.emit(s)

    main_win.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(_run_standalone_application())
