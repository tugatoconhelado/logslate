"""
widget.py - Compatibility module re-exporting LogViewerWidget and standalone demo runner.

If executed directly (`python src/logview/widget.py` or `python -m logview.widget`),
it wraps LogViewerWidget inside a QMainWindow and loads mock logging simulation data
to act as a standalone application.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QModelIndex, Qt, Signal, Slot
from PySide6.QtGui import (
    QAction,
    QClipboard,
    QFont,
    QFontDatabase,
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMenu,
    QPushButton,
    QSplitter,
    QTableView,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from .model import LogFilterModel, LogMetricsModel, LogTableModel

__all__ = ["LogViewerWidget"]


class LogViewerWidget(QWidget):
    log_received = Signal(object)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._auto_scroll: bool = True
        self.table_model = LogTableModel(self)
        self.metrics_model = LogMetricsModel(self)
        self.filter_model = LogFilterModel(self)
        self.filter_model.setSourceModel(self.table_model)

        self.init_ui()
        self.setup_connections()

    def init_ui(self):
        """Initialize UI elements of the widget."""

        self.setWindowTitle("Log Viewer Widget")

        self.main_layout = QVBoxLayout()
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(6)

        # -- Top bar --
        self.top_bar_layout = QHBoxLayout()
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
        self.level_tree.setModel(self.metrics_model)
        self.level_tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.level_tree.setSelectionBehavior(
            QTreeView.SelectionBehavior.SelectRows
        )
        self.level_tree.setSelectionMode(
            QTreeView.SelectionMode.SingleSelection
        )
        self.level_tree.setRootIsDecorated(False)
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
        self.log_table.setWordWrap(False)
        self.log_table.setContextMenuPolicy(
            Qt.ContextMenuPolicy.CustomContextMenu
        )
        self.log_table.verticalHeader().setVisible(False)
        self.log_table.horizontalHeader().setHighlightSections(False)

        header = self.log_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

        font: QFont = QFontDatabase.systemFont(
            QFontDatabase.SystemFont.FixedFont
        )
        font.setPointSize(10)
        self.log_table.setFont(font)

        self.splitter.addWidget(self.log_table)
        self.splitter.setSizes([220, 880])

        # -- Bottom status bar area --
        self.status_layout = QHBoxLayout()
        self.status_layout.setContentsMargins(6, 2, 6, 4)
        self.status_lbl = QLabel("Showing 0 logs", self)
        self.filter_status_lbl = QLabel("Level Filter: All", self)

        self.status_layout.addWidget(self.status_lbl, stretch=1)
        self.status_layout.addWidget(self.filter_status_lbl)

        self.main_layout.addLayout(self.top_bar_layout)
        self.main_layout.addWidget(self.splitter, stretch=1)
        self.main_layout.addLayout(self.status_layout)
        self.setLayout(self.main_layout)

    def setup_connections(self):
        self.clear_btn.clicked.connect(self.clear_table)
        self.autoscroll_check.toggled.connect(self.set_auto_scroll)
        self.filter_edit.textChanged.connect(self.filter_text)
        self.level_tree.clicked.connect(self._handle_sidebar_click)
        self.log_table.customContextMenuRequested.connect(
            self._create_context_menu
        )

    # =========================================================================
    # Incoming Logs
    # =========================================================================

    def handle_log(self, log_record: dict) -> None:
        """Handle a new log record and update the table model."""
        entry = self.table_model.add_entry(log_record)
        self.metrics_model.increment(entry.level)
        self._update_status()

        if self._auto_scroll:
            self.log_table.scrollToBottom()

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

    # =========================================================================
    # Clear, scroll
    # =========================================================================

    @Slot()
    def clear_table(self):
        """Clear all log entries from the table and reset metrics."""
        self.table_model.clear_entries()
        self.metrics_model.clear_metrics()
        self._update_status()

    @Slot(bool)
    def set_auto_scroll(self, enabled: bool):
        """Enable or disable auto-scrolling to the latest log entry."""
        self._auto_scroll = enabled
        if enabled and self.filter_model.rowCount() > 0:
            self.log_table.scrollToBottom()

    # =========================================================================
    # Filter
    # =========================================================================

    @Slot(str)
    def filter_text(self, text: str) -> None:
        self.filter_model.set_text_filter(text, use_regex=True)
        self._update_status()

    def filter_level(self, level: str):
        if not level or level.upper() == "TOTAL":
            self.filter_model.set_level_filter(None)
            self.filter_status_lbl.setText("Level Filter: All")
        else:
            self.filter_model.set_level_filter(level)
            self.filter_status_lbl.setText(f"Level Filter: {level}")

    @Slot(QModelIndex)
    def _handle_sidebar_click(self, index: QModelIndex):
        """
        Trigerred when a level is clicked in the sidebar."""
        level = self.metrics_model.get_level_from_index(index)
        if level:
            self.filter_level(level)

    # =========================================================================
    # Copy logs
    # =========================================================================

    def _create_context_menu(self, pos: Any) -> None:
        """
        Displat context menu on right-click in the log table view.

        Parameters
        ----------
        pos: Any
            Mouseposition in the viewport
        """
        menu = QMenu(self)

        copy_msg_action = QAction("Copy Message (s)", self)
        copy_msg_action.triggered.connect(self._copy_selected_messages)
        menu.addAction(copy_msg_action)

        copy_row_action = QAction("Copy full row (s)", self)
        copy_row_action.triggered.connect(self._copy_selected_rows)
        menu.addAction(copy_row_action)

        menu.addSeparator()

        select_all_action = QAction("Select All", self)
        select_all_action.triggered.connect(self.log_table.selectAll)
        menu.addAction(select_all_action)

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
                self.filter_model.data(index, Qt.ItemDataRole.DisplayRole) or ""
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
                    self.filter_model.data(
                        cell_index, Qt.ItemDataRole.DisplayRole
                    )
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
        summary = {}
        for sev in LogMetricsModel.LEVELS:
            summary[sev] = self.metrics_model.get_count(sev)
        return summary


if __name__ == "__main__":
    import sys

    from PySide6.QtWidgets import QApplication

    app = QApplication(sys.argv)

    window = LogViewerWidget()
    window.resize(1000, 600)
    window.show()

    sys.exit(app.exec())
