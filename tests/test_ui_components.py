"""Unit tests for LogToolbar, _RowHeightSynchronizer, and _FileLoadController."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import QHeaderView, QTableView

from logslate.models import LogFilterModel, LogTableModel
from logslate.reader import LogParser
from logslate.types import LogEntry
from logslate.ui import LogToolbar
from logslate.ui.file_loader import _FileLoadController
from logslate.ui.row_heights import _RowHeightSynchronizer


class TestLogToolbar:
    """Isolated unit tests for the LogToolbar widget."""

    def test_debounced_filter_emits_once_with_latest_text(self, qtbot):
        """Rapid typing coalesces into a single filter_changed emission."""
        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)

        received: list[str] = []
        toolbar.filter_changed.connect(received.append)

        toolbar.filter_edit.setText("r")
        toolbar.filter_edit.setText("re")
        toolbar.filter_edit.setText("redis")
        assert received == []
        assert toolbar._filter_timer.isActive() is True

        qtbot.waitUntil(lambda: len(received) == 1, timeout=1000)
        assert received == ["redis"]

    def test_apply_filter_now_cancels_timer_and_emits_immediately(self, qtbot):
        """apply_filter_now stops the debounce timer and emits right away."""
        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)

        received: list[str] = []
        toolbar.filter_changed.connect(received.append)

        toolbar.filter_edit.setText("timeout")
        assert toolbar._filter_timer.isActive() is True

        toolbar.apply_filter_now()
        assert toolbar._filter_timer.isActive() is False
        assert received == ["timeout"]

    def test_buttons_and_checkbox_emit_semantic_signals(self, qtbot):
        """User clicks emit semantic signals; programmatic set_auto_scroll does not."""
        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)

        opened: list[bool] = []
        cleared: list[bool] = []
        auto_scroll_states: list[bool] = []

        toolbar.open_requested.connect(lambda: opened.append(True))
        toolbar.clear_requested.connect(lambda: cleared.append(True))
        toolbar.auto_scroll_toggled.connect(auto_scroll_states.append)

        qtbot.mouseClick(toolbar.open_btn, Qt.MouseButton.LeftButton)
        qtbot.mouseClick(toolbar.clear_btn, Qt.MouseButton.LeftButton)
        toolbar.autoscroll_check.setChecked(False)
        toolbar.autoscroll_check.setChecked(True)

        assert opened == [True]
        assert cleared == [True]
        assert auto_scroll_states == [False, True]

        # Programmatic setter updates checkbox state silently (no signal echo)
        auto_scroll_states.clear()
        toolbar.set_auto_scroll(False)
        assert toolbar.autoscroll_check.isChecked() is False
        toolbar.set_auto_scroll(True)
        assert toolbar.autoscroll_check.isChecked() is True
        assert auto_scroll_states == []

    def test_visibility_enable_and_stop_timers(self, qtbot):
        """Visibility/enable slots, can_open_file, and stop_timers behave cleanly."""
        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)
        toolbar.show()

        assert toolbar.can_open_file is True

        toolbar.set_open_button_visible(False)
        assert toolbar.can_open_file is False
        toolbar.set_open_button_visible(True)
        toolbar.set_open_button_enabled(False)
        assert toolbar.can_open_file is False
        toolbar.set_open_button_enabled(True)
        toolbar.setVisible(False)
        assert toolbar.can_open_file is False
        toolbar.setVisible(True)
        assert toolbar.can_open_file is True

        toolbar.set_clear_button_visible(False)
        assert toolbar.clear_btn.isHidden() is True
        toolbar.set_clear_button_visible(True)
        assert toolbar.clear_btn.isHidden() is False

        toolbar.filter_edit.setText("pending")
        assert toolbar._filter_timer.isActive() is True
        toolbar.stop_timers()
        assert toolbar._filter_timer.isActive() is False


class TestRowHeightSynchronizer:
    """Isolated unit tests for _RowHeightSynchronizer."""

    @staticmethod
    def _build_stack(qtbot, *, max_entries: int = 100, default_height: int = 24):
        table_model = LogTableModel(max_entries=max_entries)
        filter_model = LogFilterModel()
        filter_model.setSourceModel(table_model)

        table_view = QTableView()
        qtbot.addWidget(table_view)
        table_view.resize(700, 350)
        table_view.setModel(filter_model)
        table_view.setWordWrap(True)
        v_header = table_view.verticalHeader()
        v_header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v_header.setDefaultSectionSize(default_height)

        sync = _RowHeightSynchronizer(
            table_view=table_view,
            table_model=table_model,
            filter_model=filter_model,
            default_row_height=default_height,
            parent=table_view,
        )
        return table_view, table_model, filter_model, sync

    def test_toggle_expansion_and_invalid_index_noop(self, qtbot):
        """Expanding/collapsing toggles row height; invalid index is a no-op."""
        table_view, table_model, filter_model, sync = self._build_stack(qtbot)
        multiline = "Header\nLine 2\nLine 3\nLine 4"
        table_model.add_entries(
            [
                LogEntry(timestamp="10:00:00", level="INFO", message="One"),
                LogEntry(timestamp="10:00:01", level="ERROR", message=multiline),
            ]
        )

        # Invalid index is ignored safely
        sync.toggle_expansion(QModelIndex())
        assert sync._sized_proxy_rows == {}

        idx = filter_model.index(1, 0)
        sync.toggle_expansion(idx)
        assert table_view.rowHeight(1) > 24
        assert sync._sized_proxy_rows == {1: 1}

        # Toggling again collapses back to default height
        sync.toggle_expansion(idx)
        assert table_view.rowHeight(1) == 24
        assert sync._sized_proxy_rows == {}

    def test_sync_tracks_filtering_and_reset_clears_state(self, qtbot):
        """Filtering moves expanded row heights and reset() clears tracked state."""
        table_view, table_model, filter_model, sync = self._build_stack(qtbot)
        multiline = "Crash\nFrame 1\nFrame 2\nFrame 3"
        table_model.add_entries(
            [
                LogEntry(timestamp="10:00:00", level="INFO", message="First"),
                LogEntry(timestamp="10:00:01", level="ERROR", message=multiline),
            ]
        )

        sync.toggle_expansion(filter_model.index(1, 0))
        assert sync._sized_proxy_rows == {1: 1}

        filter_model.set_allowed_levels({"ERROR"})
        assert sync._sized_proxy_rows == {0: 1}
        assert table_view.rowHeight(0) > 24

        filter_model.set_allowed_levels(None)
        assert sync._sized_proxy_rows == {1: 1}
        assert table_view.rowHeight(0) == 24
        assert table_view.rowHeight(1) > 24

        sync.reset()
        assert sync._sized_proxy_rows == {}
        assert sync._row_height_timer.isActive() is False

    def test_header_resize_debounces_only_for_message_column(self, qtbot):
        """Resizing Message column triggers debounced sync; other columns do not."""
        table_view, table_model, filter_model, sync = self._build_stack(qtbot)
        multiline = "Long error message\nDetail 1\nDetail 2\nDetail 3"
        table_model.add_entries(
            [LogEntry(timestamp="10:00:00", level="ERROR", message=multiline)]
        )
        sync.toggle_expansion(filter_model.index(0, 0))

        # Non-message column does not start the timer
        sync._on_header_section_resized(LogTableModel.COL_TS, 100, 150)
        assert sync._row_height_timer.isActive() is False

        # Message column starts the debounce timer
        sync._on_header_section_resized(LogTableModel.COL_MSG, 300, 200)
        assert sync._row_height_timer.isActive() is True

        # Wait for debounce timer to fire cleanly
        qtbot.waitUntil(lambda: not sync._row_height_timer.isActive(), timeout=500)
        assert sync._sized_proxy_rows == {0: 0}
        assert table_view.rowHeight(0) > 24

        # stop() cancels a pending timer
        sync._on_header_section_resized(LogTableModel.COL_MSG, 200, 250)
        assert sync._row_height_timer.isActive() is True
        sync.stop()
        assert sync._row_height_timer.isActive() is False


class TestFileLoadController:
    """Isolated unit tests for _FileLoadController."""

    def test_invalid_paths_emit_error_without_starting_or_invoking_callback(
        self, tmp_path: Path
    ):
        """Missing file or directory emits load_error and skips before_start."""
        controller = _FileLoadController()
        errors: list[str] = []
        started: list[str] = []
        before_called: list[bool] = []

        controller.load_error.connect(errors.append)
        controller.load_started.connect(started.append)

        # Missing file
        ok_missing = controller.load(
            tmp_path / "does_not_exist.log",
            before_start=lambda: before_called.append(True),
        )
        assert ok_missing is False
        assert started == []
        assert before_called == []
        assert controller.is_loading is False
        assert len(errors) == 1
        assert "not found" in errors[0].lower()

        # Directory path
        ok_dir = controller.load(
            tmp_path,
            before_start=lambda: before_called.append(True),
        )
        assert ok_dir is False
        assert started == []
        assert before_called == []
        assert controller.is_loading is False
        assert len(errors) == 2
        assert "not a regular file" in errors[1].lower()

    def test_valid_file_loads_custom_levels_and_clears_thread_ref(
        self, tmp_path: Path, qtbot
    ):
        """Valid file invokes before_start, parses extra_levels, and clears ref."""
        log_file = tmp_path / "app.log"
        log_file.write_text(
            "2024-06-01 10:00:00 - AUDIT - Policy updated\n"
            "2024-06-01 10:00:01 - INFO - Ready\n",
            encoding="utf-8",
        )

        controller = _FileLoadController(chunk_size=10)
        events: list[str] = []
        chunks: list[list[LogEntry]] = []
        progress: list[tuple[int, int]] = []
        progress_messages: list[str] = []

        controller.load_started.connect(lambda p: events.append(f"started:{p}"))
        controller.chunk_ready.connect(chunks.append)
        controller.progress_updated.connect(lambda lns, b: progress.append((lns, b)))
        controller.progress_message.connect(progress_messages.append)

        with qtbot.waitSignal(controller.load_completed, timeout=3000) as blocker:
            ok = controller.load(
                log_file,
                parser=LogParser(extra_levels={"AUDIT"}),
                before_start=lambda: events.append("before_start"),
            )
            assert ok is True

        assert blocker.args == [2]
        assert events == ["before_start", f"started:{log_file}"]
        assert controller.is_loading is False
        assert controller._reader_thread is None
        flat_entries = [entry for chunk in chunks for entry in chunk]
        assert [e.level for e in flat_entries] == ["AUDIT", "INFO"]
        assert len(progress) >= 1
        assert len(progress_messages) == len(progress)
        assert "Loading file..." in progress_messages[0]

        # stop() when idle is safe and idempotent
        controller.stop()
        controller.stop()

    def test_async_read_error_emits_load_error_and_clears_thread_ref(
        self, tmp_path: Path, qtbot, monkeypatch
    ):
        """Background I/O errors emit load_error and clear the thread reference."""
        log_file = tmp_path / "restricted.log"
        log_file.write_text("2024-06-01 10:00:00 - INFO - Hi\n", encoding="utf-8")

        def _raise_permission(self, *args, **kwargs):
            raise PermissionError("access denied")

        monkeypatch.setattr(Path, "open", _raise_permission)

        controller = _FileLoadController()
        with qtbot.waitSignal(controller.load_error, timeout=3000) as blocker:
            ok = controller.load(log_file)
            assert ok is True

        assert "permission denied" in blocker.args[0].lower()
        assert controller.is_loading is False
        assert controller._reader_thread is None

    def test_stop_cancels_active_load_cleanly(self, tmp_path: Path):
        """Calling stop() while a large file is loading cancels cleanly."""
        big_file = tmp_path / "big.log"
        big_file.write_text(
            "2024-06-01 10:00:00 - INFO - Sample log line\n" * 5000,
            encoding="utf-8",
        )

        controller = _FileLoadController(chunk_size=100)
        ok = controller.load(big_file)
        assert ok is True
        controller.stop()
        assert controller.is_loading is False
        assert controller._reader_thread is None
