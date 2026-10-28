from PySide6.QtCore import QItemSelectionModel, Qt
from PySide6.QtGui import QGuiApplication

from logview import LogEntry, LogViewerWidget
from logview.model import LogMetricsModel


class TestLogViewerWidget:
    """Integration and GUI tests for LogViewerWidget."""

    def test_initial_layout_and_state(self, viewer):
        """Test zero layout margins and initial empty state."""
        margins = viewer.layout().contentsMargins()
        assert margins.left() == 0
        assert margins.top() == 0
        assert margins.right() == 0
        assert margins.bottom() == 0

        assert viewer.table_model.rowCount() == 0
        assert viewer.filter_model.rowCount() == 0
        assert viewer.autoscroll_check.isChecked() is True
        assert viewer._auto_scroll is True
        assert viewer.get_metrics_summary()["TOTAL"] == 0

    def test_log_received_signal_pipeline(self, viewer, sample_entries):
        """Test that emitting to log_received populates table, metrics, and status."""
        for entry in sample_entries:
            viewer.log_received.emit(entry)

        viewer.flush_pending_logs()

        assert viewer.table_model.rowCount() == len(sample_entries)
        assert viewer.filter_model.rowCount() == len(sample_entries)

        summary = viewer.get_metrics_summary()
        assert summary["TOTAL"] == 5
        assert summary["INFO"] == 2
        assert summary["WARNING"] == 1
        assert summary["ERROR"] == 1
        assert summary["DEBUG"] == 1
        assert summary["CRITICAL"] == 0
        assert viewer.status_lbl.text() == "Showing all 5 logs"

    def test_text_filter_input_updates_table_and_status(
        self, viewer, sample_entries
    ):
        """Test typing in filter_edit filters rows and updates status label."""
        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()
        viewer.filter_edit.setText("redis")
        viewer._apply_text_filter()
        assert viewer.filter_model.rowCount() == 1
        assert viewer.status_lbl.text() == "Showing 1 of 5 logs"
        viewer.filter_edit.clear()
        viewer._apply_text_filter()
        assert viewer.filter_model.rowCount() == 5
        assert viewer.status_lbl.text() == "Showing all 5 logs"

    def test_sidebar_checkbox_filters_by_level(self, viewer, sample_entries):
        """Test unchecking levels in the sidebar filters the table and updates labels."""
        for entry in sample_entries:
            viewer.handle_log(entry)

        viewer.flush_pending_logs()
        # Uncheck INFO (2 entries in sample_entries are INFO)
        info_item, _ = viewer.metrics_model._metrics_items["INFO"]
        info_item.setCheckState(Qt.CheckState.Unchecked)
        assert viewer.filter_model.rowCount() == 3
        assert viewer.status_lbl.text() == "Showing 3 of 5 logs"
        assert "INFO" not in viewer.filter_status_lbl.text()

        # Re-check TOTAL to restore all levels
        total_item, _ = viewer.metrics_model._metrics_items["TOTAL"]
        total_item.setCheckState(Qt.CheckState.Checked)
        assert viewer.filter_model.rowCount() == 5
        assert viewer.filter_status_lbl.text() == "Level Filter: All"
        assert viewer.status_lbl.text() == "Showing all 5 logs"

    def test_clear_button_resets_table_and_metrics(
        self, viewer, sample_entries, qtbot
    ):
        """Test clicking the Clear button clears table rows and resets counters."""
        for entry in sample_entries:
            viewer.handle_log(entry)

        viewer.flush_pending_logs()

        assert viewer.table_model.rowCount() == 5

        qtbot.mouseClick(viewer.clear_btn, Qt.MouseButton.LeftButton)

        assert viewer.table_model.rowCount() == 0
        assert viewer.filter_model.rowCount() == 0
        assert viewer.get_metrics_summary()["TOTAL"] == 0
        assert viewer.status_lbl.text() == "No logs loaded"

    def test_autoscroll_checkbox_toggle(self, viewer):
        """Test toggling the auto-scroll checkbox updates internal state."""
        assert viewer._auto_scroll is True

        viewer.autoscroll_check.setChecked(False)
        assert viewer._auto_scroll is False

        viewer.autoscroll_check.setChecked(True)
        assert viewer._auto_scroll is True

    def test_copy_selected_messages_and_rows(self, viewer, sample_entries):
        """Test copying selected messages and tab-separated rows to the clipboard."""
        for entry in sample_entries:
            viewer.handle_log(entry)

        viewer.flush_pending_logs()

        # Select the first row (index 0) in log_table
        first_row_index = viewer.filter_model.index(0, 0)
        viewer.log_table.selectionModel().select(
            first_row_index,
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows,
        )

        clipboard = QGuiApplication.clipboard()

        # 1. Test copying message only
        viewer._copy_selected_messages()
        assert clipboard.text() == "User login user=nicky"

        # 2. Test copying full row (tab-separated)
        viewer._copy_selected_rows()
        expected_row = (
            "2024-06-01 10:00:00\t"
            + "INFO\t"
            + "auth_service\t"
            + "User login user=nicky"
        )
        assert clipboard.text() == expected_row

    def test_timer_coalesces_live_logs_automatically(
        self, viewer, sample_entries, qtbot
    ):
        """Test that _flush_timer automatically flushes buffered logs after 16ms."""
        for entry in sample_entries:
            viewer.handle_log(entry)
        # Immediately after handle_log, entries are still buffered in _pending_logs
        assert len(viewer._pending_logs) == 5
        assert viewer.table_model.rowCount() == 0
        # Wait for the 16ms QTimer to fire automatically
        qtbot.waitUntil(lambda: viewer.table_model.rowCount() == 5, timeout=500)
        assert viewer._pending_logs == []
        assert viewer.get_metrics_summary()["TOTAL"] == 5

    def test_max_entries_keeps_table_and_sidebar_metrics_synced(self, qtbot):
        """Test that when max_entries evicts old logs, sidebar TOTAL stays synced."""
        widget = LogViewerWidget(max_entries=10)
        qtbot.addWidget(widget)
        for i in range(15):
            widget.handle_log(
                LogEntry(timestamp="10:00:00", level="INFO", message=f"Log {i}")
            )
        widget.flush_pending_logs()
        assert widget.table_model.rowCount() == 10
        assert widget.get_metrics_summary()["TOTAL"] == 10
        assert widget.get_metrics_summary()["INFO"] == 10

    def test_smart_autoscroll_pauses_on_scroll_up_and_resumes_at_bottom(
        self, viewer
    ):
        """Test that scrolling up unchecks auto-scroll and scrolling to bottom re-checks it."""
        viewer.resize(800, 200)
        viewer.show()
        for i in range(50):
            viewer.handle_log(
                LogEntry(timestamp="10:00:00", level="INFO", message=f"Row {i}")
            )
        viewer.flush_pending_logs()
        scrollbar = viewer.log_table.verticalScrollBar()
        assert scrollbar.maximum() > 0
        assert viewer._auto_scroll is True
        # Simulate user scrolling up away from the bottom
        scrollbar.setValue(0)
        assert viewer._auto_scroll is False
        assert viewer.autoscroll_check.isChecked() is False
        # Simulate user scrolling back to the bottom
        scrollbar.setValue(scrollbar.maximum())
        assert viewer._auto_scroll is True
        assert viewer.autoscroll_check.isChecked() is True

    def test_embedded_mode_visibility_controls(self, qtbot):
        """Test constructor flags and setter methods for embedded UI controls."""
        widget = LogViewerWidget(
            show_open_button=False,
            show_clear_button=False,
            show_sidebar=False,
            show_toolbar=False,
            show_statusbar=False,
        )
        qtbot.addWidget(widget)

        assert widget.open_btn.isHidden() is True
        assert widget.clear_btn.isHidden() is True
        assert widget.level_tree.isHidden() is True
        assert widget.toolbar_widget.isHidden() is True
        assert widget.status_widget.isHidden() is True

        # Re-enable via public setter methods
        widget.set_toolbar_visible(True)
        widget.set_open_button_visible(True)
        widget.set_clear_button_visible(True)
        widget.set_sidebar_visible(True)
        widget.set_statusbar_visible(True)
        assert widget.toolbar_widget.isHidden() is False
        assert widget.open_btn.isHidden() is False
        assert widget.clear_btn.isHidden() is False
        assert widget.level_tree.isHidden() is False
        assert widget.status_widget.isHidden() is False

    def test_export_selected_rows_from_widget(
        self, viewer, sample_entries, tmp_path, monkeypatch
    ):
        """Test filtering, selecting all visible rows, and exporting via _export_selected_rows."""
        from PySide6.QtWidgets import QFileDialog

        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()
        # Filter to only INFO logs (2 entries) and select all visible rows
        viewer.filter_model.set_level_filter("INFO")
        viewer.log_table.selectAll()
        out_file = tmp_path / "filtered_info.log"
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *args, **kwargs: (str(out_file), "Log Files (*.log *.txt)"),
        )
        viewer._export_selected_rows()
        assert out_file.exists()
        lines = out_file.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 2
        assert (
            viewer.status_lbl.text() == "Exported 2 log(s) to filtered_info.log"
        )

    def test_alert_logged_signal_emits_on_error_and_critical(
        self, viewer, sample_entries
    ):
        """Test that alert_logged emits only for ERROR and CRITICAL entries."""
        alerts: list[LogEntry] = []
        viewer.alert_logged.connect(alerts.append)

        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()

        # sample_entries has 1 ERROR entry
        assert len(alerts) == 1
        assert alerts[0].level == "ERROR"

    def test_add_marker_inserts_marker_entry(self, viewer):
        """Test that add_marker inserts a session marker row."""
        viewer.add_marker("Scan #1")
        viewer.flush_pending_logs()

        assert viewer.table_model.rowCount() == 1
        entry = viewer.table_model.get_entry(0)
        assert entry.level == "MARKER"
        assert entry.origin == "session"
        assert "Scan #1" in entry.message

    def test_sidebar_origin_checkbox_filters_by_origin(
        self, viewer, sample_entries
    ):
        """Test unchecking an origin in the sidebar filters out that module's logs."""
        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()

        # sample_entries has 5 logs; 1 is from "auth_service"
        auth_item, _ = viewer.metrics_model._origin_items["auth_service"]
        auth_item.setCheckState(Qt.CheckState.Unchecked)
        assert viewer.filter_model.rowCount() == 4

        # Re-check ORIGINS root item to restore all origins
        origins_root, _ = viewer.metrics_model._origin_items["ORIGINS"]
        origins_root.setCheckState(Qt.CheckState.Checked)
        assert viewer.filter_model.rowCount() == 5
