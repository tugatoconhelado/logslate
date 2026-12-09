import dataclasses
import warnings

import pytest
from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QItemSelectionModel,
    QObject,
    Qt,
    Signal,
)
from PySide6.QtGui import QColor, QGuiApplication, QPalette

from logslate import (
    LogColors,
    LogEntry,
    LogParser,
    LogViewerConfig,
    LogViewerWidget,
)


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
        assert viewer.toolbar._autoscroll_check.isChecked() is True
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
        assert viewer.status_bar.message == "Showing all 5 logs"

    def test_text_filter_input_updates_table_and_status(self, viewer, sample_entries):
        """Test typing in filter_edit filters rows and updates status label."""
        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()
        viewer.toolbar._filter_edit.setText("redis")
        viewer.toolbar.apply_filter_now()
        assert viewer.filter_model.rowCount() == 1
        assert viewer.status_bar.message == "Showing 1 of 5 logs"
        viewer.toolbar._filter_edit.clear()
        viewer.toolbar.apply_filter_now()
        assert viewer.filter_model.rowCount() == 5
        assert viewer.status_bar.message == "Showing all 5 logs"

    def test_sidebar_checkbox_filters_by_level(self, viewer, sample_entries):
        """Unchecking levels in the sidebar filters the table and updates labels."""
        for entry in sample_entries:
            viewer.handle_log(entry)

        viewer.flush_pending_logs()
        # Uncheck INFO (2 entries in sample_entries are INFO)
        assert viewer.set_level_checked("INFO", False) is True
        assert viewer.filter_model.rowCount() == 3
        assert viewer.status_bar.message == "Showing 3 of 5 logs"
        assert "INFO" not in viewer.status_bar.filter_summary

        # Re-check TOTAL to restore all levels
        assert viewer.set_level_checked("TOTAL", True) is True
        assert viewer.filter_model.rowCount() == 5
        assert viewer.status_bar.filter_summary == "Level Filter: All"
        assert viewer.status_bar.message == "Showing all 5 logs"

    def test_clear_button_resets_table_and_metrics(self, viewer, sample_entries, qtbot):
        """Test clicking the Clear button clears table rows and resets counters."""
        for entry in sample_entries:
            viewer.handle_log(entry)

        viewer.flush_pending_logs()

        assert viewer.table_model.rowCount() == 5

        qtbot.mouseClick(viewer.toolbar._clear_btn, Qt.MouseButton.LeftButton)

        assert viewer.table_model.rowCount() == 0
        assert viewer.filter_model.rowCount() == 0
        assert viewer.get_metrics_summary()["TOTAL"] == 0
        assert viewer.status_bar.message == "No logs loaded"

    def test_autoscroll_checkbox_toggle(self, viewer):
        """Test toggling the auto-scroll checkbox updates internal state."""
        assert viewer._auto_scroll is True

        viewer.toolbar._autoscroll_check.setChecked(False)
        assert viewer._auto_scroll is False

        viewer.toolbar._autoscroll_check.setChecked(True)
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
        widget = LogViewerWidget(config=LogViewerConfig(max_entries=10))
        qtbot.addWidget(widget)
        for i in range(15):
            widget.handle_log(
                LogEntry(timestamp="10:00:00", level="INFO", message=f"Log {i}")
            )
        widget.flush_pending_logs()
        assert widget.table_model.rowCount() == 10
        assert widget.get_metrics_summary()["TOTAL"] == 10
        assert widget.get_metrics_summary()["INFO"] == 10

    def test_smart_autoscroll_pauses_on_scroll_up_and_resumes_at_bottom(self, viewer):
        """Scrolling up unchecks auto-scroll and scrolling to bottom re-checks it."""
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
        assert viewer.toolbar._autoscroll_check.isChecked() is False
        # Simulate user scrolling back to the bottom
        scrollbar.setValue(scrollbar.maximum())
        assert viewer._auto_scroll is True
        assert viewer.toolbar._autoscroll_check.isChecked() is True

    def test_embedded_mode_visibility_controls(self, qtbot):
        """Test constructor flags and setter methods for embedded UI controls."""
        widget = LogViewerWidget(
            config=LogViewerConfig(
                show_open_button=False,
                show_clear_button=False,
                show_sidebar=False,
                show_toolbar=False,
                show_statusbar=False,
            )
        )
        qtbot.addWidget(widget)

        assert widget.toolbar._open_btn.isHidden() is True
        assert widget.toolbar._clear_btn.isHidden() is True
        assert widget.level_tree.isHidden() is True
        assert widget.toolbar.isHidden() is True
        assert widget.status_bar.isHidden() is True

        # Re-enable via public setter methods
        widget.set_toolbar_visible(True)
        widget.set_open_button_visible(True)
        widget.set_clear_button_visible(True)
        widget.set_sidebar_visible(True)
        widget.set_statusbar_visible(True)
        assert widget.toolbar.isHidden() is False
        assert widget.toolbar._open_btn.isHidden() is False
        assert widget.toolbar._clear_btn.isHidden() is False
        assert widget.level_tree.isHidden() is False
        assert widget.status_bar.isHidden() is False

    def test_export_selected_rows_from_widget(
        self, viewer, sample_entries, tmp_path, monkeypatch
    ):
        """Filtering, selecting all visible, exporting via _export_selected_rows."""
        from PySide6.QtWidgets import QFileDialog

        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()
        # Filter to only INFO logs (2 entries) and select all visible rows
        viewer.filter_model.set_allowed_levels({"INFO"})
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
        assert viewer.status_bar.message == "Exported 2 log(s) to filtered_info.log"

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

    def test_alert_logged_triggers_for_direct_lowercase_or_alias_entries(self, viewer):
        """Directly constructed lowercase/alias error entries trigger alert_logged."""
        alerts: list[LogEntry] = []
        viewer.alert_logged.connect(alerts.append)

        viewer.handle_log(LogEntry(timestamp="10:00:00", level="error", message="Err"))
        viewer.handle_log(
            LogEntry(timestamp="10:00:01", level="fatal", message="Crash")
        )
        viewer.flush_pending_logs()

        assert [e.level for e in alerts] == ["ERROR", "CRITICAL"]

    def test_add_marker_inserts_marker_entry(self, viewer):
        """Test that add_marker inserts a session marker row."""
        viewer.add_marker("Scan #1")
        viewer.flush_pending_logs()

        assert viewer.table_model.rowCount() == 1
        entry = viewer.table_model.get_entry(0)
        assert entry.level == "MARKER"
        assert entry.origin == "session"
        assert "Scan #1" in entry.message

    def test_sidebar_origin_checkbox_filters_by_origin(self, viewer, sample_entries):
        """Test unchecking an origin in the sidebar filters out that module's logs."""
        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()

        # sample_entries has 5 logs; 1 is from "auth_service"
        assert viewer.set_origin_checked("auth_service", False) is True
        assert viewer.filter_model.rowCount() == 4

        # Re-check ORIGINS root item to restore all origins
        assert viewer.set_origin_checked("ORIGINS", True) is True
        assert viewer.filter_model.rowCount() == 5

    def test_open_shortcut_is_widget_scoped_and_respects_visibility(
        self, qtbot, monkeypatch
    ):
        """Ctrl+O uses WidgetWithChildrenShortcut and ignores hidden open_btn."""
        called: list[bool] = []
        widget = LogViewerWidget(config=LogViewerConfig.embedded())
        qtbot.addWidget(widget)
        monkeypatch.setattr(
            widget, "_on_open_file_clicked", lambda: called.append(True)
        )

        assert (
            widget._open_file_shortcut.context()
            == Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        widget._on_open_shortcut_activated()
        assert called == []

        widget.set_open_button_visible(True)
        widget._on_open_shortcut_activated()
        assert called == [True]

    def test_copy_selected_rows_preserves_ascending_row_order(
        self, viewer, sample_entries
    ):
        """Copying rows selected out of order outputs them in ascending row order."""
        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()

        sel_model = viewer.log_table.selectionModel()
        flags = (
            QItemSelectionModel.SelectionFlag.Select
            | QItemSelectionModel.SelectionFlag.Rows
        )
        # Select row 3 first, then row 0
        sel_model.select(viewer.filter_model.index(3, 0), flags)
        sel_model.select(viewer.filter_model.index(0, 0), flags)

        viewer._copy_selected_messages()
        copied = QGuiApplication.clipboard().text().splitlines()
        assert copied == [
            sample_entries[0].message,
            sample_entries[3].message,
        ]

    def test_add_marker_uses_local_time(self, viewer):
        """Test that add_marker stamps entries using local time, not UTC."""
        import datetime

        before = datetime.datetime.now().replace(microsecond=0)
        viewer.add_marker("Local Check")
        viewer.flush_pending_logs()
        after = datetime.datetime.now()

        entry = viewer.table_model.get_entry(0)
        assert entry is not None
        parsed = datetime.datetime.strptime(entry.timestamp, "%Y-%m-%d %H:%M:%S.%f")
        assert before <= parsed <= after + datetime.timedelta(seconds=1)

    def test_load_log_file_rejects_directory_synchronously(
        self, viewer, tmp_path, monkeypatch
    ):
        """Passing a directory emits file_load_error without a modal popup."""
        from PySide6.QtWidgets import QMessageBox

        modal_calls: list[tuple[str, str]] = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, title, text: modal_calls.append((title, text)),
        )

        viewer.show()
        errors: list[str] = []
        started: list[str] = []
        viewer.file_load_error.connect(errors.append)
        viewer.file_load_started.connect(started.append)

        viewer.load_log_file(tmp_path)
        assert started == []
        assert len(errors) == 1
        assert "not a regular file" in errors[0].lower()
        assert viewer.status_bar.message == errors[0]
        assert modal_calls == []

    def test_invalid_path_during_active_load_is_non_modal_and_preserves_load(
        self, viewer, tmp_path, qtbot, monkeypatch
    ):
        """Sync validation failure mid-load stays non-modal and leaves load intact."""
        from PySide6.QtWidgets import QMessageBox

        modal_calls: list[tuple[str, str]] = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, title, text: modal_calls.append((title, text)),
        )

        big_file = tmp_path / "big.log"
        big_file.write_text(
            "2024-06-01 10:00:00 - INFO - Sample log line\n" * 2000,
            encoding="utf-8",
        )

        viewer.show()
        errors: list[str] = []
        viewer.file_load_error.connect(errors.append)

        assert not hasattr(viewer, "_loading_file")

        with qtbot.waitSignal(viewer.file_load_completed, timeout=5000):
            viewer.load_log_file(big_file)
            assert viewer.toolbar._open_btn.isEnabled() is False

            # Trigger sync validation failure while the active load is running
            viewer.load_log_file(tmp_path / "missing.log")
            assert modal_calls == []
            assert viewer.toolbar._open_btn.isEnabled() is False
            assert len(errors) == 1
            assert "not found" in errors[0].lower()

        assert viewer.toolbar._open_btn.isEnabled() is True
        assert viewer.table_model.rowCount() == 2000

    def test_load_log_file_and_shutdown_cleans_up_thread(self, viewer, tmp_path, qtbot):
        """Loading a valid file populates entries and shutdown() is safe."""
        log_file = tmp_path / "sample.log"
        log_file.write_text(
            "2024-06-01 10:00:00 - INFO - Line 1\n"
            "2024-06-01 10:00:01 - ERROR - Line 2\n",
            encoding="utf-8",
        )

        with qtbot.waitSignal(viewer.file_load_completed, timeout=3000) as blocker:
            viewer.load_log_file(log_file)

        assert blocker.args == [2]
        assert viewer.table_model.rowCount() == 2
        assert viewer.toolbar._open_btn.isEnabled() is True

        # Calling shutdown multiple times (e.g., on close + aboutToQuit) is safe
        viewer.shutdown()
        viewer.shutdown()

    def test_initial_status_label_matches_empty_state(self, viewer):
        """Initial empty status label matches post-clear 'No logs loaded' text."""
        assert viewer.status_bar.message == "No logs loaded"

    def test_expanded_row_height_resyncs_across_filtering_and_clear(self, viewer):
        """Expanded row height follows its entry across filter changes and clears."""
        viewer.resize(800, 400)
        multiline_msg = "Crash header\nLine 2\nLine 3\nLine 4\nLine 5"
        entries = [
            LogEntry(timestamp="10:00:00", level="INFO", message="Server started"),
            LogEntry(timestamp="10:00:01", level="INFO", message="User logged in"),
            LogEntry(timestamp="10:00:02", level="ERROR", message=multiline_msg),
            LogEntry(timestamp="10:00:03", level="INFO", message="Health check ok"),
        ]
        for entry in entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()

        default_h = viewer.log_table.verticalHeader().defaultSectionSize()
        # Expand row 2 (the multi-line ERROR entry) via table double-click
        viewer.log_table.doubleClicked.emit(viewer.filter_model.index(2, 0))
        expanded_h = viewer.log_table.rowHeight(2)
        assert expanded_h > default_h
        assert viewer.table_model.expanded_rows == frozenset({2})

        # Filter to ERROR -> expanded entry moves from visual row 2 to visual row 0
        viewer.filter_model.set_allowed_levels({"ERROR"})
        assert viewer.filter_model.rowCount() == 1
        assert viewer.log_table.rowHeight(0) > default_h

        # Filter to INFO -> ERROR is hidden; all visible rows must be default height
        viewer.filter_model.set_allowed_levels({"INFO"})
        assert viewer.filter_model.rowCount() == 3
        for row in range(3):
            assert viewer.log_table.rowHeight(row) == default_h

        # Clear filter -> row 2 is expanded again and row 0 stays default height
        viewer.filter_model.set_allowed_levels(None)
        assert viewer.log_table.rowHeight(0) == default_h
        assert viewer.log_table.rowHeight(2) > default_h

        # Clear table resets expanded tracking
        viewer.clear_table()
        assert viewer.table_model.expanded_rows == frozenset()

    def test_expanded_row_height_resyncs_on_eviction(self, qtbot):
        """Ring-buffer eviction shifts tall row height to the entry's new row."""
        widget = LogViewerWidget(config=LogViewerConfig(max_entries=10))
        qtbot.addWidget(widget)
        widget.resize(800, 400)

        for i in range(10):
            msg = f"Line {i}\nDetail 1\nDetail 2\nDetail 3" if i == 5 else f"Log {i}"
            widget.handle_log(LogEntry(timestamp="10:00:00", level="INFO", message=msg))
        widget.flush_pending_logs()

        default_h = widget.log_table.verticalHeader().defaultSectionSize()
        widget.log_table.doubleClicked.emit(widget.filter_model.index(5, 0))
        assert widget.log_table.rowHeight(5) > default_h
        assert widget.table_model.expanded_rows == frozenset({5})

        # Push 2 more entries -> evicts rows 0..1, shifting row 5 to row 3
        for i in range(2):
            widget.handle_log(
                LogEntry(timestamp="10:00:01", level="INFO", message=f"New {i}")
            )
        widget.flush_pending_logs()

        assert widget.table_model.expanded_rows == frozenset({3})
        assert widget.log_table.rowHeight(3) > default_h
        assert widget.log_table.rowHeight(5) == default_h

    def test_init_colors_and_custom_level_file_parsing(self, qtbot, tmp_path):
        """LogViewerConfig(colors=...) styles custom levels and parses them in files."""
        widget = LogViewerWidget(
            config=LogViewerConfig(
                colors=LogColors(info="#123456", extra={"AUDIT": "#7c3aed"})
            )
        )
        qtbot.addWidget(widget)

        log_file = tmp_path / "audit.log"
        log_file.write_text(
            "2024-06-01 10:00:00 - AUDIT - Secret accessed\n"
            "2024-06-01 10:00:01 - INFO - Done\n",
            encoding="utf-8",
        )

        with qtbot.waitSignal(widget.file_load_completed, timeout=3000):
            widget.load_log_file(log_file)

        assert widget.table_model.rowCount() == 2
        audit_entry = widget.table_model.get_entry(0)
        assert audit_entry is not None and audit_entry.level == "AUDIT"

        audit_idx = widget.table_model.index(0, 1)
        info_idx = widget.table_model.index(1, 1)
        assert widget.table_model.data(
            audit_idx, Qt.ItemDataRole.ForegroundRole
        ) == QColor("#7c3aed")
        assert widget.table_model.data(
            info_idx, Qt.ItemDataRole.ForegroundRole
        ) == QColor("#123456")

        # Sidebar AUDIT item also uses the configured color
        total_root = widget.metrics_model.item(0, 0)
        assert total_root is not None
        audit_item = total_root.child(total_root.rowCount() - 1, 0)
        assert audit_item is not None and audit_item.text() == "AUDIT"
        assert audit_item.data(Qt.ItemDataRole.ForegroundRole) == QColor("#7c3aed")

    def test_set_colors_slot_and_palette_change_auto_adaptation(self, viewer):
        """set_colors works via Qt signal and PaletteChange adapts light/dark."""

        class _ThemeBus(QObject):
            theme_changed = Signal(object)

        viewer.handle_log(LogEntry(timestamp="10:00:00", level="INFO", message="Hello"))
        viewer.flush_pending_logs()
        idx = viewer.table_model.index(0, 1)

        # Simulate switching widget palette to light and dark
        light_pal = QPalette()
        light_pal.setColor(QPalette.ColorRole.Base, QColor("#ffffff"))
        viewer.setPalette(light_pal)
        viewer.changeEvent(QEvent(QEvent.Type.PaletteChange))
        light_map, _ = LogColors.light().to_qcolor_map()
        assert (
            viewer.table_model.data(idx, Qt.ItemDataRole.ForegroundRole)
            == (light_map["INFO"])
        )

        dark_pal = QPalette()
        dark_pal.setColor(QPalette.ColorRole.Base, QColor("#1e1e2e"))
        viewer.setPalette(dark_pal)
        viewer.changeEvent(QEvent(QEvent.Type.PaletteChange))
        dark_map, _ = LogColors.dark().to_qcolor_map()
        assert (
            viewer.table_model.data(idx, Qt.ItemDataRole.ForegroundRole)
            == (dark_map["INFO"])
        )

        # Connect a host signal directly to viewer.set_colors slot
        bus = _ThemeBus()
        bus.theme_changed.connect(viewer.set_colors)
        bus.theme_changed.emit({"INFO": "#00aa88"})
        assert viewer.table_model.data(idx, Qt.ItemDataRole.ForegroundRole) == QColor(
            "#00aa88"
        )

        # Reset returns to the current dark palette
        viewer.reset_colors()
        assert (
            viewer.table_model.data(idx, Qt.ItemDataRole.ForegroundRole)
            == (dark_map["INFO"])
        )

    def test_load_log_file_appends_by_default_and_clears_when_requested(
        self, viewer, tmp_path, qtbot
    ):
        """load_log_file appends by default and replaces when clear_existing=True."""
        file_a = tmp_path / "a.log"
        file_b = tmp_path / "b.log"
        file_a.write_text("2024-06-01 10:00:00 - INFO - From A\n", encoding="utf-8")
        file_b.write_text("2024-06-01 10:00:01 - ERROR - From B\n", encoding="utf-8")

        with qtbot.waitSignal(viewer.file_load_completed, timeout=3000):
            viewer.load_log_file(file_a)
        assert viewer.table_model.rowCount() == 1

        # Default clear_existing=False appends file_b
        with qtbot.waitSignal(viewer.file_load_completed, timeout=3000):
            viewer.load_log_file(file_b)
        assert viewer.table_model.rowCount() == 2

        # clear_existing=True replaces existing entries and metrics
        with qtbot.waitSignal(viewer.file_load_completed, timeout=3000):
            viewer.load_log_file(file_b, clear_existing=True)
        assert viewer.table_model.rowCount() == 1
        assert viewer.get_metrics_summary()["TOTAL"] == 1
        assert viewer.get_metrics_summary()["ERROR"] == 1

    def test_large_batch_eviction_leaves_no_ghost_zero_count_rows(self, qtbot):
        """Flushing more than max_entries at once does not create ghost 0-count rows."""
        widget = LogViewerWidget(config=LogViewerConfig(max_entries=10))
        qtbot.addWidget(widget)

        # First 5 entries have custom level GHOST and origin ghost_mod; last 10 are INFO
        for i in range(5):
            widget.handle_log(
                LogEntry(
                    timestamp="10:00:00",
                    level="GHOST",
                    origin="ghost_mod",
                    message=f"Evicted {i}",
                )
            )
        for i in range(10):
            widget.handle_log(
                LogEntry(
                    timestamp="10:00:01",
                    level="INFO",
                    origin="live_mod",
                    message=f"Kept {i}",
                )
            )
        widget.flush_pending_logs()

        assert widget.table_model.rowCount() == 10
        assert "GHOST" not in widget.get_metrics_summary()
        origins_root = widget.metrics_model.item(1, 0)
        assert origins_root is not None
        assert origins_root.rowCount() == 1
        assert origins_root.child(0, 0).text() == "live_mod"
        assert origins_root.child(0, 1).text() == "10"

    def test_large_batch_overflow_preserves_origin_filter(self, qtbot):
        """Overflowing max_entries in one batch preserves active origin checkboxes."""
        widget = LogViewerWidget(config=LogViewerConfig(max_entries=10))
        qtbot.addWidget(widget)

        widget.handle_log(
            LogEntry(timestamp="10:00:00", level="INFO", origin="svc_a", message="A0")
        )
        widget.handle_log(
            LogEntry(timestamp="10:00:00", level="INFO", origin="svc_b", message="B0")
        )
        widget.flush_pending_logs()

        assert widget.set_origin_checked("svc_a", False) is True
        assert widget.filter_model.rowCount() == 1

        # Push 15 entries in a single batch (5 evicted old_svc, 5 svc_a, 5 svc_b kept)
        for i in range(5):
            widget.handle_log(
                LogEntry(
                    timestamp="10:00:01",
                    level="INFO",
                    origin="old_svc",
                    message=f"O{i}",
                )
            )
        for i in range(5):
            widget.handle_log(
                LogEntry(
                    timestamp="10:00:02", level="INFO", origin="svc_a", message=f"A{i}"
                )
            )
        for i in range(5):
            widget.handle_log(
                LogEntry(
                    timestamp="10:00:03", level="INFO", origin="svc_b", message=f"B{i}"
                )
            )
        widget.flush_pending_logs()

        assert widget.table_model.rowCount() == 10
        origins_root = widget.metrics_model.item(1, 0)
        assert origins_root is not None
        origin_labels = [
            origins_root.child(i, 0).text() for i in range(origins_root.rowCount())
        ]
        assert "old_svc" not in origin_labels
        assert widget.metrics_model.checked_origins == {"svc_b"}
        assert widget.filter_model.rowCount() == 5

        # Also verify when ORIGINS root itself is Unchecked before an overflow batch
        assert widget.set_origin_checked("ORIGINS", False) is True
        for i in range(12):
            widget.handle_log(
                LogEntry(
                    timestamp="10:00:04",
                    level="INFO",
                    origin="new_svc",
                    message=f"N{i}",
                )
            )
        widget.flush_pending_logs()

        assert widget.metrics_model.checked_origins == set()
        assert widget.filter_model.rowCount() == 0

    def test_filter_status_label_and_public_checkbox_and_export_helpers(
        self, viewer, sample_entries, tmp_path
    ):
        """Test filter_status_lbl updates for origin/text and export_logs helper."""
        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()

        assert viewer.set_level_checked("INFO", False) is True
        assert viewer.set_origin_checked("redis_client", False) is True
        viewer.filter_text("memory")

        status_text = viewer.status_bar.filter_summary
        assert "Origins:" in status_text
        assert "Text: 'memory'" in status_text

        visible_out = tmp_path / "visible.jsonl"
        all_out = tmp_path / "all.jsonl"
        assert viewer.export_logs(visible_out, visible_only=True) == 1
        assert viewer.export_logs(all_out, visible_only=False) == len(sample_entries)
        assert len(visible_out.read_text(encoding="utf-8").splitlines()) == 1
        assert len(all_out.read_text(encoding="utf-8").splitlines()) == len(
            sample_entries
        )

    def test_load_log_file_with_custom_parser(self, viewer, tmp_path, qtbot):
        """load_log_file accepts an explicit LogParser with custom patterns."""
        custom_file = tmp_path / "custom.log"
        custom_file.write_text(
            "SVC_ERR [payments] Card declined\nSVC_INFO [auth] Token refreshed\n",
            encoding="utf-8",
        )
        parser = LogParser(
            custom_patterns=[
                r"^SVC_(?P<level>\w+)\s+\[(?P<origin>[^\]]+)\]\s+(?P<message>.*)$"
            ]
        )

        with qtbot.waitSignal(viewer.file_load_completed, timeout=3000) as blocker:
            viewer.load_log_file(custom_file, parser=parser)

        assert blocker.args == [2]
        entries = viewer.table_model.get_all_entries()
        assert [(e.level, e.origin, e.message) for e in entries] == [
            ("ERROR", "payments", "Card declined"),
            ("INFO", "auth", "Token refreshed"),
        ]

    def test_shutdown_disconnects_about_to_quit_and_load_reconnects(
        self, viewer, tmp_path, qtbot
    ):
        """shutdown() disconnects aboutToQuit cleanly and load_log_file reconnects."""
        app = QCoreApplication.instance()
        assert app is not None
        assert viewer._quit_hook_connected is True

        viewer.shutdown()
        assert viewer._quit_hook_connected is False
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            try:
                still_connected = bool(app.aboutToQuit.disconnect(viewer.shutdown))
            except RuntimeError:
                still_connected = False
        assert still_connected is False

        # Repeated shutdown() calls remain safe and idempotent
        viewer.shutdown()

        # Re-loading a file on a reused widget re-attaches the quit hook
        log_file = tmp_path / "reused.log"
        log_file.write_text("2024-06-01 10:00:00 - INFO - Again\n", encoding="utf-8")
        with qtbot.waitSignal(viewer.file_load_completed, timeout=3000):
            viewer.load_log_file(log_file)
        assert viewer._quit_hook_connected is True

    def test_smart_autoscroll_stays_disabled_when_scrollbar_maximum_is_zero(
        self, viewer, qtbot
    ):
        """Filtering to fit the viewport does not re-enable unchecked auto-scroll."""
        viewer.resize(800, 200)
        viewer.show()
        for i in range(50):
            viewer.handle_log(
                LogEntry(timestamp="10:00:00", level="INFO", message=f"Row {i}")
            )
        viewer.flush_pending_logs()

        scrollbar = viewer.log_table.verticalScrollBar()
        assert scrollbar.maximum() > 0
        scrollbar.setValue(0)
        assert viewer._auto_scroll is False

        # Filter down to a single row so scrollbar.maximum() drops to 0
        viewer.filter_text("^Row 0$", use_regex=True)
        qtbot.waitUntil(lambda: scrollbar.maximum() == 0, timeout=1000)
        viewer._check_smart_auto_scroll(0)
        assert viewer._auto_scroll is False
        assert viewer.toolbar._autoscroll_check.isChecked() is False

    def test_export_selected_rows_skips_dialog_when_no_valid_entries(
        self, viewer, sample_entries, monkeypatch
    ):
        """_export_selected_rows skips Save dialog if no valid entries resolve."""
        from PySide6.QtWidgets import QFileDialog

        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()

        viewer.log_table.selectRow(0)
        monkeypatch.setattr(viewer.table_model, "get_entry", lambda _row: None)

        dialog_calls: list[str] = []
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *args, **kwargs: (dialog_calls.append("called") or "", ""),
        )

        viewer._export_selected_rows()
        assert dialog_calls == []


class TestLogViewerConfig:
    """Unit tests for LogViewerConfig, presets, and LogViewerWidget config API."""

    def test_defaults_and_frozen(self):
        """LogViewerConfig is frozen with expected defaults."""
        cfg = LogViewerConfig()
        assert cfg.max_entries == 10_000
        assert cfg.show_open_button is True
        assert cfg.show_clear_button is True
        assert cfg.show_sidebar is True
        assert cfg.show_toolbar is True
        assert cfg.show_statusbar is True
        assert cfg.colors is None

        with pytest.raises(dataclasses.FrozenInstanceError):
            for field in ("max_entries",):
                setattr(cfg, field, 50)

    @pytest.mark.parametrize("bad_value", [9, 0, -10])
    def test_rejects_max_entries_below_ten(self, bad_value: int):
        """max_entries < 10 raises ValueError eagerly."""
        with pytest.raises(ValueError, match="max_entries"):
            LogViewerConfig(max_entries=bad_value)

    def test_presets_and_overrides(self):
        """embedded() and minimal() presets apply flags and accept overrides."""
        emb = LogViewerConfig.embedded(max_entries=500, colors=LogColors.dark())
        assert emb.show_open_button is False
        assert emb.show_clear_button is True
        assert emb.show_sidebar is True
        assert emb.show_toolbar is True
        assert emb.show_statusbar is True
        assert emb.max_entries == 500
        assert emb.colors == LogColors.dark()

        mini = LogViewerConfig.minimal(max_entries=50, colors=LogColors.light())
        assert mini.show_sidebar is False
        assert mini.show_toolbar is False
        assert mini.show_statusbar is False
        assert mini.max_entries == 50
        assert mini.colors == LogColors.light()

    def test_widget_accepts_keyword_only_config_and_rejects_legacy_kwargs(self, qtbot):
        """LogViewerWidget takes (parent=None, *, config=None) only."""
        widget = LogViewerWidget(config=LogViewerConfig.minimal(max_entries=25))
        qtbot.addWidget(widget)
        assert widget.table_model.max_entries == 25
        assert widget.level_tree.isHidden() is True
        assert widget.toolbar.isHidden() is True
        assert widget.status_bar.isHidden() is True

        # Positional config is rejected
        with pytest.raises(TypeError):
            LogViewerWidget(None, LogViewerConfig())  # ty: ignore[too-many-positional-arguments]

        # Old direct keyword arguments are rejected
        with pytest.raises(TypeError):
            LogViewerWidget(max_entries=25)  # ty: ignore[unknown-argument]

    def test_internal_ui_attributes_are_private(self, viewer):
        """Internal layout, shortcut, setup, and toolbar child attrs are private."""
        for attr in (
            "init_ui",
            "setup_connections",
            "setup_shortcuts",
            "main_layout",
            "splitter",
            "open_file_shortcut",
            "copy_msg_shortcut",
        ):
            assert not hasattr(viewer, attr), (
                f"LogViewerWidget.{attr} should be private"
            )
            assert hasattr(viewer, f"_{attr}"), f"Expected LogViewerWidget._{attr}"

        for attr in ("status_lbl", "filter_status_lbl"):
            assert not hasattr(viewer.status_bar, attr), (
                f"LogStatusBar.{attr} should be private"
            )
            assert hasattr(viewer.status_bar, f"_{attr}"), (
                f"Expected LogStatusBar._{attr}"
            )

        for attr in (
            "filter_lbl",
            "filter_edit",
            "open_btn",
            "clear_btn",
            "autoscroll_check",
        ):
            assert not hasattr(viewer.toolbar, attr), (
                f"LogToolbar.{attr} should be private"
            )
            assert hasattr(viewer.toolbar, f"_{attr}"), f"Expected LogToolbar._{attr}"

    def test_top_level_public_exports(self):
        """Top-level logslate exports LogViewerConfig and public type aliases."""
        import logslate

        expected = {
            "ColorInput",
            "ColorResolver",
            "ColorValue",
            "LogColors",
            "LogEntry",
            "LogExporter",
            "LogFileReaderThread",
            "LogFilterModel",
            "LogInput",
            "LogMetricsModel",
            "LogParser",
            "LogSeverity",
            "LogTableModel",
            "LogViewerConfig",
            "LogViewerWidget",
            "LoguruMessage",
            "QtLogHandler",
            "QtLoguruSink",
            "__version__",
        }
        assert expected.issubset(set(logslate.__all__))
        for name in expected:
            assert hasattr(logslate, name), f"Missing top-level export: {name}"

    def test_scroll_per_pixel_and_column_sizing(self, viewer):
        """Table uses ScrollPerPixel, font-sized timestamp col, and fixed Count col."""
        from PySide6.QtGui import QFontMetrics
        from PySide6.QtWidgets import QHeaderView, QTableView

        assert (
            viewer.log_table.verticalScrollMode()
            == QTableView.ScrollMode.ScrollPerPixel
        )

        tree_header = viewer.level_tree.header()
        assert tree_header.stretchLastSection() is False
        assert tree_header.sectionResizeMode(0) == QHeaderView.ResizeMode.Stretch
        assert (
            tree_header.sectionResizeMode(1) == QHeaderView.ResizeMode.ResizeToContents
        )

        expected_ts_width = (
            QFontMetrics(viewer.log_table.font()).horizontalAdvance(
                "2024-06-01 10:00:00.000"
            )
            + 16
        )
        assert viewer.log_table.columnWidth(0) == expected_ts_width

    def test_ctrl_f_and_esc_behavior_pinned_and_hidden_toolbar(self, qtbot):
        """Ctrl+F reveals/focuses toolbar; Esc clears and re-hides if unpinned."""
        # 1. Pinned toolbar (default show_toolbar=True) stays visible on Esc
        pinned = LogViewerWidget()
        qtbot.addWidget(pinned)
        pinned.show()
        pinned.handle_log(LogEntry(timestamp="10:00:00", level="INFO", message="Alpha"))
        pinned.handle_log(LogEntry(timestamp="10:00:01", level="INFO", message="Beta"))
        pinned.flush_pending_logs()

        assert (
            pinned._find_shortcut.context()
            == Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        pinned.filter_text("Alpha")
        assert pinned.filter_model.rowCount() == 1

        pinned._find_shortcut.activated.emit()
        assert pinned.toolbar._filter_edit.selectedText() == "Alpha"

        pinned.toolbar.close_requested.emit()
        assert pinned.filter_model.rowCount() == 2
        assert pinned.toolbar._filter_edit.text() == ""
        assert pinned.toolbar.isHidden() is False

        # Typing and pressing Esc before the 150ms debounce fires still clears input
        pinned.toolbar._filter_edit.setText("pre-debounce")
        assert pinned.toolbar.filter_text == "pre-debounce"
        pinned.toolbar.close_requested.emit()
        assert pinned.toolbar.filter_text == ""

        # 2. Unpinned toolbar (show_toolbar=False) pops open on Ctrl+F and hides on Esc
        minimal = LogViewerWidget(config=LogViewerConfig.minimal())
        qtbot.addWidget(minimal)
        minimal.show()
        minimal.handle_log(
            LogEntry(timestamp="10:00:00", level="INFO", message="Alpha")
        )
        minimal.flush_pending_logs()
        assert minimal.toolbar.isHidden() is True

        minimal._find_shortcut.activated.emit()
        assert minimal.toolbar.isHidden() is False

        minimal.filter_text("NoMatch")
        assert minimal.filter_model.rowCount() == 0

        minimal.toolbar.close_requested.emit()
        assert minimal.filter_model.rowCount() == 1
        assert minimal.toolbar._filter_edit.text() == ""
        assert minimal.toolbar.isHidden() is True

    def test_filter_text_syncs_toolbar_and_regex_error_feedback(self, viewer):
        """Programmatic filter_text syncs toolbar controls and invalid-regex styling."""
        viewer.handle_log(
            LogEntry(timestamp="10:00:00", level="INFO", message="Token [ABC")
        )
        viewer.handle_log(
            LogEntry(timestamp="10:00:01", level="INFO", message="token lower")
        )
        viewer.flush_pending_logs()

        viewer.filter_text("Token", use_regex=False, case_sensitive=True)
        assert viewer.filter_model.rowCount() == 1
        assert viewer.toolbar._filter_edit.text() == "Token"
        assert viewer.toolbar._regex_action.isChecked() is False
        assert viewer.toolbar._case_action.isChecked() is True
        assert viewer.toolbar._filter_edit.styleSheet() == ""

        # Invalid regex shows error border/tooltip and status bar notice
        viewer.filter_text("[ABC", use_regex=True, case_sensitive=True)
        assert viewer.filter_model.rowCount() == 1
        assert "#ef4444" in viewer.toolbar._filter_edit.styleSheet()
        assert "Invalid regex" in viewer.toolbar._filter_edit.toolTip()
        assert "Invalid regex:" in viewer.status_bar.filter_summary

        # Clearing resets error styling, status bar notice, and restores all rows
        viewer.filter_text("")
        assert viewer.filter_model.rowCount() == 2
        assert viewer.toolbar._filter_edit.styleSheet() == ""
        assert viewer.status_bar.filter_summary == "Level Filter: All"

    def test_context_menu_actions_empty_vs_selected(
        self, viewer, sample_entries, monkeypatch
    ):
        """Context menu enables selection/export actions appropriately."""
        from PySide6.QtCore import QPoint
        from PySide6.QtWidgets import QMenu

        from logslate.ui import viewer as viewer_mod

        captured_actions: list[dict[str, bool]] = []

        class _FakeMenu(QMenu):
            def exec(self, *args, **kwargs):
                captured_actions.append(
                    {
                        a.text(): a.isEnabled()
                        for a in self.actions()
                        if not a.isSeparator()
                    }
                )
                return None

        monkeypatch.setattr(viewer_mod, "QMenu", _FakeMenu)

        # Empty table -> copy and both export actions disabled
        viewer._create_context_menu(QPoint(5, 5))
        assert captured_actions[-1]["Copy Message(s)"] is False
        assert captured_actions[-1]["Copy Full Row(s)"] is False
        assert captured_actions[-1]["Export Selected Row(s)..."] is False
        assert captured_actions[-1]["Export All Visible..."] is False
        assert captured_actions[-1]["Insert Marker"] is True

        # Populated table with row selected -> all copy/export actions enabled
        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()
        viewer.log_table.selectRow(0)

        viewer._create_context_menu(QPoint(5, 5))
        assert captured_actions[-1]["Copy Message(s)"] is True
        assert captured_actions[-1]["Copy Full Row(s)"] is True
        assert captured_actions[-1]["Export Selected Row(s)..."] is True
        assert captured_actions[-1]["Export All Visible..."] is True

    def test_open_file_dialog_and_export_visible_and_errors(
        self, viewer, sample_entries, tmp_path, monkeypatch
    ):
        """Cover _on_open_file_clicked, _export_visible_rows, OSError, and modals."""
        from PySide6.QtWidgets import QFileDialog, QMessageBox

        from logslate.exporter import LogExporter

        warnings_shown: list[tuple[str, str]] = []
        monkeypatch.setattr(
            QMessageBox,
            "warning",
            lambda _parent, title, msg: warnings_shown.append((title, msg)),
        )

        # 1. Empty-selection copy/export and empty-batch ingest are safe no-ops
        clipboard = QGuiApplication.clipboard()
        clipboard.setText("sentinel")
        viewer._copy_selected_messages()
        viewer._copy_selected_rows()
        assert clipboard.text() == "sentinel"
        viewer._ingest_batch([])

        dialog_calls: list[str] = []
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *args, **kwargs: (dialog_calls.append("save") or "", ""),
        )
        viewer._export_selected_rows()
        viewer._export_visible_rows()
        assert dialog_calls == []

        # 2. _on_open_file_clicked: cancelled dialog is a no-op; selected path loads
        loaded_paths: list[str] = []
        monkeypatch.setattr(
            viewer, "load_log_file", lambda p, **_kw: loaded_paths.append(str(p))
        )
        monkeypatch.setattr(
            QFileDialog, "getOpenFileName", lambda *args, **kwargs: ("", "")
        )
        viewer._on_open_file_clicked()
        assert loaded_paths == []

        sample_file = tmp_path / "demo.log"
        monkeypatch.setattr(
            QFileDialog,
            "getOpenFileName",
            lambda *args, **kwargs: (str(sample_file), "Log Files"),
        )
        viewer._on_open_file_clicked()
        assert loaded_paths == [str(sample_file)]

        # 3. _export_visible_rows writes visible entries; cancelled save is no-op
        for entry in sample_entries:
            viewer.handle_log(entry)
        viewer.flush_pending_logs()

        viewer._export_visible_rows()
        assert len(dialog_calls) == 1

        out_path = tmp_path / "visible.log"
        monkeypatch.setattr(
            QFileDialog,
            "getSaveFileName",
            lambda *args, **kwargs: (str(out_path), "Log Files"),
        )
        viewer._export_visible_rows()
        assert out_path.exists()
        assert "Exported 5 log(s)" in viewer.status_bar.message

        # 4. Export OSError updates status bar and shows warning only when visible
        def _raise_oserror(*_args, **_kwargs):
            raise OSError("disk full")

        monkeypatch.setattr(LogExporter, "export", _raise_oserror)
        viewer.hide()
        viewer._export_visible_rows()
        assert "Failed to export logs: disk full" in viewer.status_bar.message
        assert warnings_shown == []

        viewer.show()
        viewer._export_visible_rows()
        assert len(warnings_shown) == 1
        assert warnings_shown[0][0] == "Export Error"

        # 5. Async file read error re-enables Open, emits signal, and respects modal
        read_errors: list[str] = []
        viewer.file_load_error.connect(read_errors.append)
        viewer._on_file_read_error("Permission denied")
        assert read_errors == ["Permission denied"]
        assert "Permission denied" in viewer.status_bar.message
        assert len(warnings_shown) == 2
        assert warnings_shown[1] == ("Log File Read Error", "Permission denied")

    def test_multithreaded_burst_logging_during_shutdown(self, qtbot):
        """Concurrent worker threads emitting logs during shutdown do not crash."""
        import logging
        import threading

        from logslate import QtLogHandler

        widget = LogViewerWidget()
        qtbot.addWidget(widget)

        handler = QtLogHandler(widget.log_received)
        logger = logging.getLogger("test_burst_shutdown_logger")
        logger.setLevel(logging.DEBUG)
        logger.propagate = False
        logger.addHandler(handler)

        stop_event = threading.Event()
        errors: list[Exception] = []

        def _burst(worker_id: int) -> None:
            try:
                for i in range(150):
                    if stop_event.is_set():
                        break
                    logger.info("worker=%d msg=%d", worker_id, i)
            except Exception as exc:  # pragma: no cover
                errors.append(exc)

        threads = [threading.Thread(target=_burst, args=(w,)) for w in range(3)]
        try:
            for t in threads:
                t.start()
            # Shut down mid-burst while background threads are still emitting
            widget.shutdown()
            stop_event.set()
            for t in threads:
                t.join(timeout=3.0)
        finally:
            logger.removeHandler(handler)

        assert errors == []
        assert all(not t.is_alive() for t in threads)
