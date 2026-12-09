"""Unit tests for LogToolbar, LogStatusBar, _RowHeightSynchronizer, and loader."""

from __future__ import annotations

import threading
from pathlib import Path

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtWidgets import QHeaderView, QTableView

from logslate.models import LogFilterModel, LogTableModel
from logslate.parser import LogParser
from logslate.types import LogEntry
from logslate.ui import LogStatusBar, LogToolbar
from logslate.ui import file_loader as file_loader_mod
from logslate.ui.file_loader import _FileLoadController
from logslate.ui.row_heights import _RowHeightSynchronizer


class TestLogToolbar:
    """Isolated unit tests for the LogToolbar widget."""

    def test_debounced_filter_emits_once_with_latest_text(self, qtbot):
        """Rapid typing coalesces into a single filter_changed emission."""
        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)

        received: list[tuple[str, bool, bool]] = []
        toolbar.filter_changed.connect(lambda t, rx, cs: received.append((t, rx, cs)))

        toolbar._filter_edit.setText("r")
        toolbar._filter_edit.setText("re")
        toolbar._filter_edit.setText("redis")
        assert received == []
        assert toolbar._filter_timer.isActive() is True

        qtbot.waitUntil(lambda: len(received) == 1, timeout=1000)
        assert received == [("redis", False, False)]

    def test_apply_filter_now_cancels_timer_and_emits_immediately(self, qtbot):
        """apply_filter_now stops the debounce timer and emits right away."""
        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)

        received: list[tuple[str, bool, bool]] = []
        toolbar.filter_changed.connect(lambda t, rx, cs: received.append((t, rx, cs)))

        toolbar._filter_edit.setText("timeout")
        assert toolbar._filter_timer.isActive() is True

        toolbar.apply_filter_now()
        assert toolbar._filter_timer.isActive() is False
        assert received == [("timeout", False, False)]

    def test_regex_and_case_toggles_emit_immediately_and_sync_silently(self, qtbot):
        """Toggling Aa / .* actions emits immediately; set_filter syncs silently."""
        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)

        received: list[tuple[str, bool, bool]] = []
        toolbar.filter_changed.connect(lambda t, rx, cs: received.append((t, rx, cs)))

        assert toolbar._regex_action in toolbar._filter_edit.actions()
        assert toolbar._case_action in toolbar._filter_edit.actions()
        assert toolbar._regex_action.isChecked() is False
        assert toolbar._case_action.isChecked() is False
        assert not toolbar._regex_action.icon().isNull()
        assert not toolbar._case_action.icon().isNull()

        off_img = toolbar._regex_action.icon().pixmap(18, 18).toImage()

        toolbar._filter_edit.setText("Error")
        toolbar._regex_action.trigger()
        assert received == [("Error", True, False)]
        on_img = toolbar._regex_action.icon().pixmap(18, 18).toImage()
        assert on_img != off_img

        toolbar._case_action.trigger()
        assert received == [("Error", True, False), ("Error", True, True)]

        # Programmatic set_filter updates actions silently and stops debounce timer
        received.clear()
        toolbar._filter_edit.setText("pending")
        assert toolbar._filter_timer.isActive() is True
        toolbar.set_filter("sync", use_regex=False, case_sensitive=False)
        assert toolbar._filter_timer.isActive() is False
        assert toolbar._filter_edit.text() == "sync"
        assert toolbar._regex_action.isChecked() is False
        assert toolbar._case_action.isChecked() is False
        assert toolbar._regex_action.icon().pixmap(18, 18).toImage() == off_img
        assert received == []

    def test_open_and_focus_regex_error_and_esc_shortcut(self, qtbot):
        """open_and_focus shows/selects text, set_regex_error styles, Esc emits."""
        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)
        toolbar.hide()

        toolbar.set_filter("existing")
        toolbar.open_and_focus()
        assert toolbar.isHidden() is False
        assert toolbar._filter_edit.selectedText() == "existing"

        # Invalid regex feedback applies border style and error tooltip; None clears it
        default_tip = toolbar._filter_edit.toolTip()
        toolbar.set_regex_error("unterminated character set")
        assert "#ef4444" in toolbar._filter_edit.styleSheet()
        assert "unterminated character set" in toolbar._filter_edit.toolTip()

        toolbar.set_regex_error(None)
        assert toolbar._filter_edit.styleSheet() == ""
        assert toolbar._filter_edit.toolTip() == default_tip

        # Esc shortcut is widget-scoped and emits close_requested
        closed: list[bool] = []
        toolbar.close_requested.connect(lambda: closed.append(True))
        assert (
            toolbar._esc_shortcut.context()
            == Qt.ShortcutContext.WidgetWithChildrenShortcut
        )
        toolbar._esc_shortcut.activated.emit()
        assert closed == [True]

    def test_toggle_icons_rerender_on_palette_change(self, qtbot):
        """Inline SVG toggle icons recolor when the widget palette changes."""
        from PySide6.QtCore import QEvent
        from PySide6.QtGui import QColor, QPalette

        toolbar = LogToolbar()
        qtbot.addWidget(toolbar)

        pal_a = toolbar.palette()
        pal_a.setColor(QPalette.ColorRole.PlaceholderText, QColor("#111111"))
        pal_a.setColor(QPalette.ColorRole.Highlight, QColor("#2563eb"))
        toolbar.setPalette(pal_a)
        toolbar.changeEvent(QEvent(QEvent.Type.PaletteChange))
        img_a = toolbar._case_action.icon().pixmap(18, 18).toImage()

        pal_b = toolbar.palette()
        pal_b.setColor(QPalette.ColorRole.PlaceholderText, QColor("#eeeeee"))
        pal_b.setColor(QPalette.ColorRole.Highlight, QColor("#f59e0b"))
        toolbar.setPalette(pal_b)
        toolbar.changeEvent(QEvent(QEvent.Type.PaletteChange))
        img_b = toolbar._case_action.icon().pixmap(18, 18).toImage()

        assert img_a != img_b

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

        qtbot.mouseClick(toolbar._open_btn, Qt.MouseButton.LeftButton)
        qtbot.mouseClick(toolbar._clear_btn, Qt.MouseButton.LeftButton)
        toolbar._autoscroll_check.setChecked(False)
        toolbar._autoscroll_check.setChecked(True)

        assert opened == [True]
        assert cleared == [True]
        assert auto_scroll_states == [False, True]

        # Programmatic setter updates checkbox state silently (no signal echo)
        auto_scroll_states.clear()
        toolbar.set_auto_scroll(False)
        assert toolbar._autoscroll_check.isChecked() is False
        toolbar.set_auto_scroll(True)
        assert toolbar._autoscroll_check.isChecked() is True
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
        assert toolbar._clear_btn.isHidden() is True
        toolbar.set_clear_button_visible(True)
        assert toolbar._clear_btn.isHidden() is False

        toolbar._filter_edit.setText("pending")
        assert toolbar._filter_timer.isActive() is True
        toolbar.stop_timers()
        assert toolbar._filter_timer.isActive() is False


class TestLogStatusBar:
    """Isolated unit tests for the LogStatusBar widget."""

    def test_initial_state_and_set_message(self, qtbot):
        """LogStatusBar starts with default status and updates via set_message."""
        bar = LogStatusBar()
        qtbot.addWidget(bar)

        assert bar.message == "No logs loaded"
        assert bar.filter_summary == "Level Filter: All"

        bar.set_message("Loading app.log...")
        assert bar.message == "Loading app.log..."

    def test_set_counts_formats_empty_all_and_filtered(self, qtbot):
        """set_counts formats zero, unfiltered, and filtered row counts."""
        bar = LogStatusBar()
        qtbot.addWidget(bar)

        bar.set_counts(0, 0)
        assert bar.message == "No logs loaded"

        bar.set_counts(1250, 1250)
        assert bar.message == "Showing all 1,250 logs"

        bar.set_counts(1250, 42)
        assert bar.message == "Showing 42 of 1,250 logs"

    def test_set_filter_summary_formats_levels_origins_and_text(self, qtbot):
        """set_filter_summary combines active level, origin, and text filters."""
        bar = LogStatusBar()
        qtbot.addWidget(bar)

        bar.set_filter_summary(
            allowed_levels=None, allowed_origins=None, text_filter=""
        )
        assert bar.filter_summary == "Level Filter: All"

        bar.set_filter_summary(
            allowed_levels=frozenset(),
            allowed_origins=frozenset(),
            text_filter="timeout",
        )
        assert (
            bar.filter_summary == "Level Filter: None | Origins: None | Text: 'timeout'"
        )

        bar.set_filter_summary(
            allowed_levels=frozenset({"WARNING", "ERROR"}),
            allowed_origins=frozenset({"auth", "db"}),
            text_filter="redis",
        )
        assert (
            bar.filter_summary
            == "Level Filter: ERROR, WARNING | Origins: 2 selected | Text: 'redis'"
        )

        bar.set_filter_summary(
            allowed_levels=None,
            allowed_origins=None,
            text_filter="[abc",
            regex_error="unterminated character set",
        )
        assert (
            bar.filter_summary
            == "Level Filter: All | Invalid regex: unterminated character set"
        )

    def test_long_filter_and_error_text_are_truncated_with_tooltip(self, qtbot):
        """Long text_filter/regex_error are truncated and status label ignores width."""
        from PySide6.QtWidgets import QSizePolicy

        bar = LogStatusBar()
        qtbot.addWidget(bar)

        assert (
            bar._status_lbl.sizePolicy().horizontalPolicy()
            == QSizePolicy.Policy.Ignored
        )

        long_query = "a" * 100
        bar.set_filter_summary(
            allowed_levels=None, allowed_origins=None, text_filter=long_query
        )
        assert "..." in bar.filter_summary
        assert len(bar.filter_summary) < 100
        assert long_query in bar._filter_status_lbl.toolTip()

        long_err = "redefinition of group name " + "x" * 100
        bar.set_filter_summary(
            allowed_levels=None,
            allowed_origins=None,
            text_filter="(?P<x>a)",
            regex_error=long_err,
        )
        assert "..." in bar.filter_summary
        assert len(bar.filter_summary) < 100
        assert long_err in bar._filter_status_lbl.toolTip()

        bar.set_filter_summary(
            allowed_levels=None, allowed_origins=None, text_filter="short"
        )
        assert bar._filter_status_lbl.toolTip() == ""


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
        entry_multi = LogEntry(timestamp="10:00:01", level="ERROR", message=multiline)
        table_model.add_entries(
            [
                LogEntry(timestamp="10:00:00", level="INFO", message="One"),
                entry_multi,
            ]
        )

        # Invalid index is ignored safely
        sync.toggle_expansion(QModelIndex())
        assert sync._sized_proxy_rows == {}

        idx = filter_model.index(1, 0)
        sync.toggle_expansion(idx)
        assert table_view.rowHeight(1) > 24
        assert sync._sized_proxy_rows == {1: id(entry_multi)}

        # Toggling again collapses back to default height
        sync.toggle_expansion(idx)
        assert table_view.rowHeight(1) == 24
        assert sync._sized_proxy_rows == {}

    def test_short_single_line_does_not_shrink_and_long_single_line_expands(
        self, qtbot
    ):
        """Short single-line rows never shrink; wrapped single-line rows expand."""
        table_view, table_model, filter_model, sync = self._build_stack(qtbot)
        table_view.setColumnWidth(LogTableModel.COL_MSG, 180)
        short_entry = LogEntry(timestamp="10:00:00", level="INFO", message="Short log")
        long_entry = LogEntry(
            timestamp="10:00:01",
            level="INFO",
            message=" ".join(f"token{i}" for i in range(60)),
        )
        table_model.add_entries([short_entry, long_entry])

        # Double-clicking a short single-line row is a no-op (never shrinks below 24px)
        sync.toggle_expansion(filter_model.index(0, 0))
        assert table_view.rowHeight(0) == 24
        assert table_model.expanded_rows == frozenset()
        assert sync._sized_proxy_rows == {}

        # Double-clicking a long wrapped single-line row expands and collapses cleanly
        sync.toggle_expansion(filter_model.index(1, 0))
        assert table_view.rowHeight(1) > 24
        assert table_model.expanded_rows == frozenset({1})
        assert sync._sized_proxy_rows == {1: id(long_entry)}

        sync.toggle_expansion(filter_model.index(1, 0))
        assert table_view.rowHeight(1) == 24
        assert table_model.expanded_rows == frozenset()
        assert sync._sized_proxy_rows == {}

    def test_eviction_shifting_expanded_entry_onto_another_expanded_index_resizes(
        self, qtbot
    ):
        """Eviction shifting a taller expanded row onto an expanded index resizes it."""
        table_view, table_model, filter_model, sync = self._build_stack(
            qtbot, max_entries=10
        )
        short_multi = LogEntry(
            timestamp="10:00:03", level="INFO", message="Short\nLine 2\nLine 3"
        )
        tall_multi = LogEntry(
            timestamp="10:00:05",
            level="ERROR",
            message="\n".join(f"Trace frame {i}" for i in range(10)),
        )
        entries = [
            LogEntry(timestamp=f"10:00:{i:02d}", level="INFO", message=f"Log {i}")
            for i in range(10)
        ]
        entries[3] = short_multi
        entries[5] = tall_multi
        table_model.add_entries(entries)

        sync.toggle_expansion(filter_model.index(3, 0))
        sync.toggle_expansion(filter_model.index(5, 0))
        short_h = table_view.rowHeight(3)
        tall_h = table_view.rowHeight(5)
        assert tall_h > short_h > 24

        # Evict 2 rows -> old row 3 moves to row 1; old row 5 moves onto row 3
        table_model.add_entries(
            [
                LogEntry(timestamp="10:00:10", level="INFO", message="New 0"),
                LogEntry(timestamp="10:00:11", level="INFO", message="New 1"),
            ]
        )

        assert sync._sized_proxy_rows == {1: id(short_multi), 3: id(tall_multi)}
        assert table_view.rowHeight(1) == short_h
        assert table_view.rowHeight(3) == tall_h
        assert table_view.rowHeight(5) == 24

    def test_sync_tracks_filtering_and_reset_clears_state(self, qtbot):
        """Filtering moves expanded row heights and reset() clears tracked state."""
        table_view, table_model, filter_model, sync = self._build_stack(qtbot)
        multiline = "Crash\nFrame 1\nFrame 2\nFrame 3"
        entry_multi = LogEntry(timestamp="10:00:01", level="ERROR", message=multiline)
        table_model.add_entries(
            [
                LogEntry(timestamp="10:00:00", level="INFO", message="First"),
                entry_multi,
            ]
        )

        sync.toggle_expansion(filter_model.index(1, 0))
        assert sync._sized_proxy_rows == {1: id(entry_multi)}

        filter_model.set_allowed_levels({"ERROR"})
        assert sync._sized_proxy_rows == {0: id(entry_multi)}
        assert table_view.rowHeight(0) > 24

        filter_model.set_allowed_levels(None)
        assert sync._sized_proxy_rows == {1: id(entry_multi)}
        assert table_view.rowHeight(0) == 24
        assert table_view.rowHeight(1) > 24

        sync.reset()
        assert sync._sized_proxy_rows == {}
        assert sync._row_height_timer.isActive() is False

    def test_header_resize_debounces_only_for_message_column(self, qtbot):
        """Resizing Message column triggers debounced sync; other columns do not."""
        table_view, table_model, filter_model, sync = self._build_stack(qtbot)
        multiline = "Long error message\nDetail 1\nDetail 2\nDetail 3"
        entry_multi = LogEntry(timestamp="10:00:00", level="ERROR", message=multiline)
        table_model.add_entries([entry_multi])
        sync.toggle_expansion(filter_model.index(0, 0))

        # Non-message column does not start the timer
        sync._on_header_section_resized(LogTableModel.COL_TS, 100, 150)
        assert sync._row_height_timer.isActive() is False

        # Message column starts the debounce timer
        sync._on_header_section_resized(LogTableModel.COL_MSG, 300, 200)
        assert sync._row_height_timer.isActive() is True

        # Wait for debounce timer to fire cleanly
        qtbot.waitUntil(lambda: not sync._row_height_timer.isActive(), timeout=500)
        assert sync._sized_proxy_rows == {0: id(entry_multi)}
        assert table_view.rowHeight(0) > 24

        # stop() cancels a pending timer
        sync._on_header_section_resized(LogTableModel.COL_MSG, 200, 250)
        assert sync._row_height_timer.isActive() is True
        sync.stop()
        assert sync._row_height_timer.isActive() is False


class TestFileLoadController:
    """Isolated unit tests for _FileLoadController."""

    def test_invalid_paths_emit_validation_error_without_starting(self, tmp_path: Path):
        """Missing file or directory emits validation_error, not load_error."""
        controller = _FileLoadController()
        validation_errors: list[str] = []
        load_errors: list[str] = []
        started: list[str] = []
        before_called: list[bool] = []

        controller.validation_error.connect(validation_errors.append)
        controller.load_error.connect(load_errors.append)
        controller.load_started.connect(started.append)

        # Missing file
        ok_missing = controller.load(
            tmp_path / "does_not_exist.log",
            before_start=lambda: before_called.append(True),
        )
        assert ok_missing is False
        assert started == []
        assert before_called == []
        assert load_errors == []
        assert controller.is_loading is False
        assert len(validation_errors) == 1
        assert "not found" in validation_errors[0].lower()

        # Directory path
        ok_dir = controller.load(
            tmp_path,
            before_start=lambda: before_called.append(True),
        )
        assert ok_dir is False
        assert started == []
        assert before_called == []
        assert load_errors == []
        assert controller.is_loading is False
        assert len(validation_errors) == 2
        assert "not a regular file" in validation_errors[1].lower()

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
        progress: list[tuple[int, int, int]] = []
        progress_messages: list[str] = []

        controller.load_started.connect(lambda p: events.append(f"started:{p}"))
        controller.chunk_ready.connect(chunks.append)
        controller.progress_updated.connect(
            lambda lns, b, t: progress.append((lns, b, t))
        )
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
        assert progress[-1][2] == log_file.stat().st_size
        assert len(progress_messages) == len(progress)
        assert "Loading file..." in progress_messages[0]
        assert "%" in progress_messages[0]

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

    def test_reader_thread_unparented_and_tracked_until_finished(
        self, tmp_path: Path, qtbot, monkeypatch
    ):
        """Reader thread is unparented and tracked until QThread.finished."""
        log_file = tmp_path / "stalled.log"
        log_file.write_text("2024-06-01 10:00:00 - INFO - Hello\n", encoding="utf-8")

        entered = threading.Event()
        release = threading.Event()
        orig_open = Path.open

        def _slow_open(self: Path, *args, **kwargs):
            if self == log_file:
                entered.set()
                release.wait(timeout=3.0)
            return orig_open(self, *args, **kwargs)

        monkeypatch.setattr(Path, "open", _slow_open)

        controller = _FileLoadController()
        assert controller.load(log_file) is True
        assert entered.wait(timeout=3.0)

        thread = controller._reader_thread
        assert thread is not None
        real_wait = thread.wait
        monkeypatch.setattr(thread, "wait", lambda _ms=0: False)

        try:
            assert thread.parent() is None
            assert thread in file_loader_mod._live_threads
            controller.stop()
            assert controller.is_loading is False
            assert thread.parent() is None
            assert thread in file_loader_mod._live_threads
        finally:
            release.set()
            real_wait(3000)

        qtbot.waitUntil(
            lambda: thread not in file_loader_mod._live_threads, timeout=2000
        )
