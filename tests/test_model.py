"""
Unit tests for the logslate.models module.
"""

import dataclasses
import datetime
import logging
import sys
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QColor

from logslate.models import LogMetricsModel, LogTableModel
from logslate.theme import ColorResolver, LogColors
from logslate.types import LogEntry, LogSeverity


class TestLogEntry:
    """Unit tests for the LogEntry class."""

    def test_from_object_with_log_entry(self):
        """Test LogEntry.from_object with a LogEntry instance."""
        entry = LogEntry(
            timestamp="2026-08-01 19:21:26.123",
            level="INFO",
            message="Test log entry",
        )
        result = LogEntry.from_object(entry)
        assert result == entry

    def test_from_object_with_log_records(self):
        """Test LogEntry.from_object with a LogRecord instance."""
        record = logging.LogRecord(
            name="test_logger",
            level=logging.WARNING,
            pathname="test.py",
            lineno=10,
            msg="Disk space low on %s",
            args=("/mnt/data",),
            exc_info=None,
        )
        entry = LogEntry.from_object(record)
        assert entry.level == "WARNING"
        assert entry.message == "Disk space low on /mnt/data"
        assert entry.origin == "test_logger"
        assert entry.timestamp is not None

    def test_from_object_with_dict(self):
        """Test LogEntry.from_object with a dictionary."""
        dict_data = {
            "time": "2026-08-01 19:21:26.123",
            "severity": "ERROR",
            "content": "Database replication timeout",
        }
        entry = LogEntry.from_object(dict_data)
        assert entry.timestamp == "2026-08-01 19:21:26.123"
        assert entry.level == "ERROR"
        assert entry.message == "Database replication timeout"

    def test_from_object_with_log_record_exception_and_raw_is_none(self):
        """Test that LogRecord with exc_info formats the traceback and sets raw=None."""
        try:
            _ = 1 / 0
        except ZeroDivisionError:
            exc_info = sys.exc_info()
        record = logging.LogRecord(
            name="err_logger",
            level=logging.ERROR,
            pathname="test.py",
            lineno=42,
            msg="Calculation failed",
            args=(),
            exc_info=exc_info,
        )
        entry = LogEntry.from_object(record)
        assert entry.level == "ERROR"
        assert "Calculation failed" in entry.message
        assert "ZeroDivisionError: division by zero" in entry.message
        assert entry.raw is None

    def test_from_object_with_dict_preserves_zero_levelno(self):
        """Test that levelno=0 (logging.NOTSET) is not skipped by dict lookup."""
        entry = LogEntry.from_object({"levelno": 0, "message": "Zero level"})
        assert entry.level == "NOTSET"
        assert entry.message == "Zero level"

    def test_direct_construction_normalizes_level_and_aliases(self):
        """LogEntry normalizes level casing and aliases on direct construction."""
        warn_entry = LogEntry(timestamp="10:00:00", level="warn", message="Heads up")
        fatal_entry = LogEntry(timestamp="10:00:01", level="fatal", message="Down")
        assert warn_entry.level == "WARNING"
        assert fatal_entry.level == "CRITICAL"

    def test_normalize_ignores_bool_values(self):
        """Boolean values do not match int branch in LogSeverity.normalize."""
        assert LogSeverity.normalize(True) == "INFO"
        assert LogSeverity.normalize(False) == "INFO"

    def test_from_object_with_log_record_includes_stack_info(self):
        """LogRecord.stack_info is appended to LogEntry.message."""
        record = logging.LogRecord(
            name="stack_logger",
            level=logging.INFO,
            pathname="test.py",
            lineno=15,
            msg="Checkpoint reached",
            args=(),
            exc_info=None,
            sinfo="Stack (most recent call last):\n  File 'test.py', line 15",
        )
        entry = LogEntry.from_object(record)
        assert "Checkpoint reached" in entry.message
        assert "Stack (most recent call last):" in entry.message

    def test_log_entry_is_frozen(self):
        """LogEntry instances are immutable once constructed."""
        entry = LogEntry(
            timestamp="2026-08-01 19:21:26.123",
            level="warn",
            message="Immutable entry",
        )
        assert entry.level == "WARNING"
        for field_name in ("message", "level"):
            with pytest.raises(dataclasses.FrozenInstanceError):
                setattr(entry, field_name, "mutated")

    def test_severity_normalize_edge_cases(self):
        """LogSeverity.normalize handles None, ints, blanks, numeric strs, and other."""
        assert LogSeverity.normalize(None) == "INFO"
        assert LogSeverity.normalize(logging.ERROR) == "ERROR"
        assert LogSeverity.normalize(25) == "SUCCESS"
        assert LogSeverity.normalize(77) == "LEVEL 77"
        assert LogSeverity.normalize("   ") == "INFO"
        assert LogSeverity.normalize("30") == "WARNING"
        assert LogSeverity.normalize(object()) == "INFO"  # ty: ignore[invalid-argument-type]

    def test_from_object_loguru_exception_exc_text_and_raw_fallback(self):
        """LogEntry.from_object handles Loguru exc, LogRecord.exc_text, and raw str."""
        # 1. Loguru Message with real exception traceback
        try:
            raise ValueError("bad input")
        except ValueError:
            exc_type, exc_val, exc_tb = sys.exc_info()

        fake_loguru = SimpleNamespace(
            record={
                "time": datetime.datetime(2026, 6, 1, 10, 0, 0, 123000),
                "level": SimpleNamespace(name="ERROR"),
                "name": "app.worker",
                "message": "Task crashed",
                "exception": SimpleNamespace(
                    type=exc_type, value=exc_val, traceback=exc_tb
                ),
            }
        )
        loguru_entry = LogEntry.from_object(fake_loguru)
        assert loguru_entry.timestamp == "2026-06-01 10:00:00.123"
        assert loguru_entry.level == "ERROR"
        assert loguru_entry.origin == "app.worker"
        assert "Task crashed" in loguru_entry.message
        assert "ValueError: bad input" in loguru_entry.message
        assert loguru_entry.raw is None

        # 2. LogRecord with pre-formatted exc_text
        record = logging.LogRecord(
            name="exc_text_logger",
            level=logging.ERROR,
            pathname="app.py",
            lineno=10,
            msg="Failed",
            args=(),
            exc_info=None,
        )
        record.exc_text = "Traceback (cached):\nRuntimeError: cached boom"
        rec_entry = LogEntry.from_object(record)
        assert (
            rec_entry.message
            == "Failed\nTraceback (cached):\nRuntimeError: cached boom"
        )
        assert rec_entry.raw is None

        # 3. Raw string / arbitrary object fallback
        raw_entry = LogEntry.from_object("plain message")
        assert raw_entry.level == "INFO"
        assert raw_entry.message == "plain message"
        assert raw_entry.origin == ""
        assert raw_entry.raw == "plain message"
        assert len(raw_entry.timestamp) == 23


class TestLogTableModel:
    """Unit tests for the LogTableModel class."""

    def test_add_entry(self, table_model):
        """Test adding a LogEntry to the LogTableModel."""
        entry = LogEntry(
            timestamp="2026-08-01 19:21:26.123",
            level="INFO",
            message="Test log entry",
        )
        table_model.add_entry(entry)
        assert table_model.rowCount() == 1
        assert table_model.get_entry(0) == entry
        assert table_model.data(table_model.index(0, 0)) == entry.timestamp
        assert table_model.data(table_model.index(0, 1)) == entry.level
        assert table_model.data(table_model.index(0, 2)) == entry.origin
        assert table_model.data(table_model.index(0, 3)) == entry.message

    def test_add_entries(self, sample_entries, table_model):
        """Test adding multiple LogEntry instances to the LogTable"""
        table_model.add_entries(sample_entries)
        assert table_model.rowCount() == len(sample_entries)
        for i, entry in enumerate(sample_entries):
            assert table_model.get_entry(i) == entry
            assert table_model.data(table_model.index(i, 0)) == entry.timestamp
            assert table_model.data(table_model.index(i, 1)) == entry.level
            assert table_model.data(table_model.index(i, 2)) == entry.origin
            assert table_model.data(table_model.index(i, 3)) == entry.message

    def test_get_entry(self, table_model):
        """Test retrieving a LogEntry from the LogTableModel."""
        entry = LogEntry(
            timestamp="2026-08-01 19:21:26.123",
            level="INFO",
            message="Test log entry",
        )
        table_model.add_entry(entry)
        retrieved_entry = table_model.get_entry(0)
        assert retrieved_entry == entry

    def test_get_entry_out_of_bounds_returns_none(self, table_model):
        """Test that retrieving an out-of-bounds index returns None."""
        assert table_model.get_entry(0) is None
        entry = LogEntry(
            timestamp="2026-08-01 19:21:26.123",
            level="INFO",
            message="Test log entry",
        )
        table_model.add_entry(entry)
        assert table_model.get_entry(0) == entry
        assert table_model.get_entry(1) is None

    def test_clear_entries(self, sample_entries, table_model):
        """Test clearing all entries from the LogTableModel."""
        table_model.add_entries(sample_entries)
        assert table_model.rowCount() == len(sample_entries)
        table_model.clear_entries()
        assert table_model.rowCount() == 0
        assert table_model.get_all_entries() == []
        assert table_model.columnCount() == 4

    def test_get_all_entries(self, sample_entries, table_model):
        """Test retrieving all entries from the LogTableModel."""
        table_model.add_entries(sample_entries)
        all_entries = table_model.get_all_entries()
        assert all_entries == sample_entries

    def test_max_entries_evicts_oldest_rows(self):
        """Test that exceeding max_entries evicts the oldest rows from the top."""
        model = LogTableModel(max_entries=10)
        entries = [
            LogEntry(timestamp=f"10:00:{i:02d}", level="INFO", message=f"Msg {i}")
            for i in range(15)
        ]
        evicted = model.add_entries(entries[:10])
        assert evicted == []
        assert model.rowCount() == 10
        # Adding 5 more should evict the first 5 (Msg 0 .. Msg 4)
        evicted = model.add_entries(entries[10:])
        assert len(evicted) == 5
        assert evicted[0].message == "Msg 0"
        assert model.rowCount() == 10
        first = model.get_entry(0)
        last = model.get_entry(9)
        assert first is not None and first.message == "Msg 5"
        assert last is not None and last.message == "Msg 14"

    def test_toggle_expansion_multiline_message(self, table_model):
        """Test 1-line preview formatting and toggling multiline expansion."""
        entry = LogEntry(
            timestamp="2026-08-01 19:21:26",
            level="ERROR",
            message="Line 1\nLine 2\nLine 3",
        )
        table_model.add_entry(entry)
        msg_idx = table_model.index(0, LogTableModel.COL_MSG)
        # Starts collapsed to 1 line in DisplayRole, full text in UserRole
        assert (
            table_model.data(msg_idx, Qt.ItemDataRole.DisplayRole)
            == "Line 1   [+2 lines]"
        )
        assert (
            table_model.data(msg_idx, Qt.ItemDataRole.UserRole)
            == "Line 1\nLine 2\nLine 3"
        )
        # Expand
        assert table_model.toggle_expansion(0) is True
        assert (
            table_model.data(msg_idx, Qt.ItemDataRole.DisplayRole)
            == "Line 1\nLine 2\nLine 3"
        )
        # Collapse back
        assert table_model.toggle_expansion(0) is False
        assert (
            table_model.data(msg_idx, Qt.ItemDataRole.DisplayRole)
            == "Line 1   [+2 lines]"
        )

    def test_toggle_expansion_out_of_bounds_returns_false(self, table_model):
        """Test that out-of-bounds row indices are safely ignored."""
        assert table_model.toggle_expansion(-1) is False
        assert table_model.toggle_expansion(0) is False
        assert table_model.toggle_expansion(99) is False
        assert table_model.expanded_rows == frozenset()

    def test_max_entries_is_keyword_only(self):
        """Optional max_entries must be passed by keyword."""
        with pytest.raises(TypeError):
            LogTableModel(None, 50)  # ty: ignore[too-many-positional-arguments]

    def test_format_preview_fast_path_and_edge_cases(self):
        """Default 1-line preview avoids splitlines() and handles edge cases."""

        class _NoSplitlinesStr(str):
            def splitlines(self, keepends: bool = False) -> list[str]:
                raise AssertionError("splitlines() should not be called on hot path")

        # Hot path: single-line, trailing newline, and multi-line with \n
        assert LogTableModel.format_preview(_NoSplitlinesStr("Single line")) == (
            "Single line"
        )
        assert LogTableModel.format_preview(_NoSplitlinesStr("Single\n")) == "Single\n"
        assert LogTableModel.format_preview(
            _NoSplitlinesStr("Line 1\nLine 2\nLine 3")
        ) == ("Line 1   [+2 lines]")
        assert LogTableModel.format_preview(_NoSplitlinesStr("Line 1\nLine 2\n")) == (
            "Line 1   [+1 lines]"
        )

        # Edge cases: CRLF, lone CR, and multi-line limit > 1
        assert LogTableModel.format_preview("Line 1\r\nLine 2\r\nLine 3") == (
            "Line 1   [+2 lines]"
        )
        assert LogTableModel.format_preview("Line 1\r\n") == "Line 1\r\n"
        assert LogTableModel.format_preview("A\nB\nC\nD", max_lines=2) == (
            "A\nB\n... [+2 more lines — double-click to expand]"
        )
        assert LogTableModel.format_preview("A\nB", max_lines=2) == "A\nB"
        assert LogTableModel.format_preview("Single", max_lines=2) == "Single"

    def test_table_model_boundary_noops(self, table_model):
        """Empty batches, empty clears, and invalid/child Qt indices are safe."""
        assert table_model.add_entries([]) == []
        table_model.clear_entries()
        assert table_model.data(QModelIndex()) is None

        table_model.add_entry(LogEntry(timestamp="10:00:00", level="INFO", message="A"))
        valid_idx = table_model.index(0, 0)
        assert table_model.rowCount(valid_idx) == 0
        assert table_model.columnCount(valid_idx) == 0
        assert table_model.data(table_model.createIndex(99, 0)) is None


def _find_child_pair(metrics_model: LogMetricsModel, root_row: int, label: str):
    """Find ``(label_item, count_item)`` under ``root_row`` (0=TOTAL, 1=ORIGINS)."""
    root = metrics_model.item(root_row, 0)
    assert root is not None
    for idx in range(root.rowCount()):
        lbl_item = root.child(idx, 0)
        if lbl_item is not None and lbl_item.text() == label:
            return lbl_item, root.child(idx, 1)
    raise AssertionError(f"Row {label!r} not found under root {root_row}")


class TestLogMetricsModel:
    """Unit tests for the LogMetricsModel class."""

    def test_initial_counts(self, metrics_model):
        """Test that the initial counts for all severity levels are zero."""
        counts = metrics_model.level_counts
        assert counts["TOTAL"] == 0
        for level in metrics_model.LEVELS:
            assert counts[level] == 0

    def test_update_counts_added(self, sample_entries, metrics_model):
        """Test tallying added entries across severity and origin counts."""
        metrics_model.update_counts(added=sample_entries)

        counts = metrics_model.level_counts
        assert counts["INFO"] == 2
        assert counts["WARNING"] == 1
        assert counts["ERROR"] == 1
        assert counts["DEBUG"] == 1
        assert counts["TOTAL"] == len(sample_entries)

        assert _find_child_pair(metrics_model, 0, "INFO")[1].text() == "2"
        assert _find_child_pair(metrics_model, 0, "ERROR")[1].text() == "1"
        assert _find_child_pair(metrics_model, 0, "DEBUG")[1].text() == "1"

    def test_clear_metrics(self, sample_entries, metrics_model):
        """Test clearing all counts in the LogMetricsModel."""
        metrics_model.update_counts(added=sample_entries)
        assert metrics_model.level_counts["TOTAL"] == len(sample_entries)

        metrics_model.clear_metrics()
        counts = metrics_model.level_counts
        assert counts["TOTAL"] == 0
        for level in metrics_model.LEVELS:
            assert counts[level] == 0

    def test_checkbox_filtering_and_tristate(self, metrics_model):
        """Test unchecking a child level updates TOTAL to PartiallyChecked."""
        # Initially all levels are checked -> checked_levels returns None
        assert metrics_model.checked_levels is None

        # Uncheck DEBUG
        assert metrics_model.set_level_checked("DEBUG", False) is True
        checked = metrics_model.checked_levels
        assert checked is not None
        assert "DEBUG" not in checked
        assert "INFO" in checked

        # TOTAL should now be PartiallyChecked
        total_item = metrics_model.item(0, 0)
        assert total_item is not None
        assert total_item.checkState() == Qt.CheckState.PartiallyChecked

        # Unchecking TOTAL should uncheck all children
        assert metrics_model.set_level_checked("TOTAL", False) is True
        assert metrics_model.checked_levels == set()

    def test_update_counts_removed_and_combined(self, sample_entries, metrics_model):
        """Test decrementing evicted entries and combined added/removed updates."""
        metrics_model.update_counts(added=sample_entries)
        assert metrics_model.level_counts["TOTAL"] == 5
        assert metrics_model.level_counts["INFO"] == 2

        # Evict the first two entries (1 INFO, 1 WARNING)
        metrics_model.update_counts(removed=sample_entries[:2])
        counts = metrics_model.level_counts
        assert counts["TOTAL"] == 3
        assert counts["INFO"] == 1
        assert counts["WARNING"] == 0

    def test_custom_level_included_in_checked_levels_and_level_counts(
        self, metrics_model
    ):
        """A dynamically added custom level is checked and included in level_counts."""
        assert metrics_model.set_level_checked("DEBUG", False) is True
        metrics_model.update_counts(
            added=[
                LogEntry(timestamp="10:00:00", level="QUEST", message="Q1"),
                LogEntry(timestamp="10:00:01", level="QUEST", message="Q2"),
            ]
        )
        checked = metrics_model.checked_levels
        assert checked is not None
        assert "QUEST" in checked
        assert metrics_model.level_counts["QUEST"] == 2


class TestLogFilterModel:
    """Unit tests for the LogFilterModel proxy class."""

    def test_initial_state_accepts_all_rows(self, filter_model, sample_entries):
        """Test that an unfiltered proxy model shows all source rows."""
        assert filter_model.rowCount() == len(sample_entries)

    def test_set_allowed_levels_filtering_and_reset(self, filter_model, sample_entries):
        """Test filtering rows by specific severity levels and resetting."""
        filter_model.set_allowed_levels({"INFO"})
        assert filter_model.rowCount() == 2

        filter_model.set_allowed_levels({"ERROR"})
        assert filter_model.rowCount() == 1
        assert (
            filter_model.data(filter_model.index(0, LogTableModel.COL_MSG))
            == "Connection refused redis"
        )

        filter_model.set_allowed_levels({"CRITICAL"})
        assert filter_model.rowCount() == 0

        # Resetting with None should restore all rows
        filter_model.set_allowed_levels(None)
        assert filter_model.rowCount() == len(sample_entries)

        filter_model.set_allowed_levels({"WARNING"})
        assert filter_model.rowCount() == 1
        filter_model.set_allowed_levels(None)
        assert filter_model.rowCount() == len(sample_entries)

    def test_set_text_filter_case_insensitive(self, filter_model, sample_entries):
        """Test case-insensitive text filtering across messages."""
        # Matches "User login user=nicky" and "Cache miss
        # for key 'cache:users:list:active'"
        filter_model.set_text_filter("USER")
        assert filter_model.rowCount() == 2

        # Clearing text filter restores all rows
        filter_model.set_text_filter("")
        assert filter_model.rowCount() == len(sample_entries)

    def test_set_text_filter_regex(self, filter_model):
        """Test regular expression filtering across columns."""
        # Regex alternation on Message column
        filter_model.set_text_filter(r"redis|memory", use_regex=True)
        assert filter_model.rowCount() == 2

        # Regex matching on Timestamp column (10:00:00 and 10:00:01)
        filter_model.set_text_filter(r"10:00:0[01]$", use_regex=True)
        assert filter_model.rowCount() == 2

    def test_set_text_filter_invalid_regex_falls_back_to_literal(
        self, table_model, filter_model
    ):
        """An incomplete/invalid regex does not crash and escapes literally."""
        table_model.add_entry(
            LogEntry(
                timestamp="2024-06-01 10:00:05",
                level="INFO",
                message="Unclosed bracket [test in log",
            )
        )
        # "[test" is an invalid regular expression (unclosed character class)
        filter_model.set_text_filter("[test", use_regex=True)
        assert filter_model.rowCount() == 1

    def test_set_text_filter_literal_mode(self, table_model, filter_model):
        """use_regex=False uses plain case-folded substring matching without regex."""
        table_model.add_entry(
            LogEntry(
                timestamp="2024-06-01 10:00:05",
                level="INFO",
                origin="auth.OAuth",
                message="Literal regex chars (a|b) .*",
            )
        )
        # With use_regex=False, ".*" matches literally and skips regex compilation
        filter_model.set_text_filter(".*", use_regex=False)
        assert filter_model._compiled_regex is None
        assert filter_model.rowCount() == 1

        # Case-insensitive substring matches across origin, timestamp, and level
        filter_model.set_text_filter("auth.oauth", use_regex=False)
        assert filter_model._compiled_regex is None
        assert filter_model.rowCount() == 1

        filter_model.set_text_filter("10:00:05", use_regex=False)
        assert filter_model.rowCount() == 1

        # Invalid regex also falls back to literal substring without compiling regex
        filter_model.set_text_filter("(a|b", use_regex=True)
        assert filter_model._compiled_regex is None
        assert filter_model.rowCount() == 1

        # Switching back to valid regex compiles regex and clears literal fast path
        filter_model.set_text_filter(r"redis|memory", use_regex=True)
        assert filter_model._compiled_regex is not None
        assert filter_model.rowCount() == 2

    def test_case_sensitive_and_regex_error_reporting(self, table_model, filter_model):
        """case_sensitive works in literal/regex modes and regex_error tracks errors."""
        table_model.add_entry(
            LogEntry(
                timestamp="2024-06-01 10:00:05",
                level="INFO",
                origin="AuthSvc",
                message="Token Refresh [ABC",
            )
        )
        assert filter_model.case_sensitive is False
        assert filter_model.regex_error is None

        # Case-sensitive literal mode
        filter_model.set_text_filter("Token", use_regex=False, case_sensitive=True)
        assert filter_model.use_regex is False
        assert filter_model.case_sensitive is True
        assert filter_model.regex_error is None
        assert filter_model.rowCount() == 1

        filter_model.set_text_filter("token", use_regex=False, case_sensitive=True)
        assert filter_model.rowCount() == 0

        # Case-sensitive regex mode
        filter_model.set_text_filter(
            r"Auth[A-Z]vc", use_regex=True, case_sensitive=True
        )
        assert filter_model.use_regex is True
        assert filter_model.regex_error is None
        assert filter_model.rowCount() == 1

        filter_model.set_text_filter(
            r"auth[A-Z]vc", use_regex=True, case_sensitive=True
        )
        assert filter_model.rowCount() == 0

        # Invalid regex records regex_error and respects case_sensitive on fallback
        filter_model.set_text_filter("[ABC", use_regex=True, case_sensitive=True)
        assert filter_model.regex_error is not None
        assert filter_model.rowCount() == 1

        filter_model.set_text_filter("[abc", use_regex=True, case_sensitive=True)
        assert filter_model.regex_error is not None
        assert filter_model.rowCount() == 0

        # Clearing or switching to literal clears regex_error
        filter_model.set_text_filter("[abc", use_regex=False, case_sensitive=False)
        assert filter_model.regex_error is None
        assert filter_model.rowCount() == 1
        # Repeating identical filter settings is a safe no-op
        filter_model.set_text_filter("[abc", use_regex=False, case_sensitive=False)
        assert filter_model.rowCount() == 1

    def test_combined_level_and_text_filter(self, filter_model):
        """Test that level filter and text filter work together (AND logic)."""
        # Both rows 0 and 4 have level="INFO", but only row 4 mentions "Database"
        filter_model.set_allowed_levels({"INFO"})
        filter_model.set_text_filter("Database")
        assert filter_model.rowCount() == 1
        assert (
            filter_model.data(filter_model.index(0, LogTableModel.COL_MSG))
            == "Database replication lag exceeded critical threshold"
        )

    def test_set_allowed_levels_normalizes_case_and_aliases(self, filter_model):
        """Test that set_allowed_levels normalizes lowercase names and aliases."""
        filter_model.set_allowed_levels({"info", "warn"})
        assert filter_model.rowCount() == 3

    def test_direct_unnormalized_log_entry_matches_level_filter(
        self, table_model, filter_model
    ):
        """Directly constructed LogEntry(level='warn') matches WARNING filter."""
        table_model.add_entry(
            LogEntry(timestamp="2024-06-01 10:00:05", level="warn", message="Low disk")
        )
        filter_model.set_allowed_levels({"WARNING"})
        # sample_entries has 1 WARNING + our newly added "warn" entry
        assert filter_model.rowCount() == 2

    def test_readonly_filter_properties(self, filter_model):
        """Public properties expose immutable snapshots of active filter state."""
        assert filter_model.allowed_levels is None
        assert filter_model.allowed_origins is None
        assert filter_model.text_filter == ""

        filter_model.set_allowed_levels({"info", "warn"})
        filter_model.set_allowed_origins({"auth_service"})
        filter_model.set_text_filter("redis")

        assert isinstance(filter_model.allowed_levels, frozenset)
        assert filter_model.allowed_levels == frozenset({"INFO", "WARNING"})
        assert isinstance(filter_model.allowed_origins, frozenset)
        assert filter_model.allowed_origins == frozenset({"auth_service"})
        assert filter_model.text_filter == "redis"

        filter_model.set_allowed_levels(None)
        filter_model.set_allowed_origins(None)
        filter_model.set_text_filter("")
        assert filter_model.allowed_levels is None
        assert filter_model.allowed_origins is None
        assert filter_model.text_filter == ""


class TestLogMetricsModelFixes:
    """Regression tests for LogMetricsModel signals, tri-state sync, and guards."""

    def test_dynamic_level_and_origin_emit_signal_only_once(self, metrics_model):
        """Adding multiple new custom levels/origins in a batch emits once each."""
        level_emissions: list[set[str] | None] = []
        origin_emissions: list[set[str] | None] = []
        metrics_model.checked_levels_changed.connect(level_emissions.append)
        metrics_model.checked_origins_changed.connect(origin_emissions.append)

        metrics_model.update_counts(
            added=[
                LogEntry(
                    timestamp="10:00:00", level="AUDIT", origin="mod_a", message="A"
                ),
                LogEntry(
                    timestamp="10:00:01", level="METRIC", origin="mod_b", message="B"
                ),
            ]
        )

        assert len(level_emissions) == 1
        assert len(origin_emissions) == 1

    def test_dynamic_child_inherits_unchecked_when_root_unchecked(self, metrics_model):
        """New children inherit Unchecked when TOTAL or ORIGINS root is Unchecked."""
        total_root = metrics_model.item(0, 0)
        assert total_root is not None
        assert metrics_model.set_level_checked("TOTAL", False) is True

        origins_root = metrics_model.item(1, 0)
        assert origins_root is not None
        assert metrics_model.set_origin_checked("ORIGINS", False) is True

        metrics_model.update_counts(
            added=[
                LogEntry(
                    timestamp="10:00:00", level="AUDIT", origin="mod_a", message="A"
                )
            ]
        )
        audit_item, _ = _find_child_pair(metrics_model, 0, "AUDIT")
        assert audit_item.checkState() == Qt.CheckState.Unchecked
        assert total_root.checkState() == Qt.CheckState.Unchecked
        assert metrics_model.checked_levels == set()

        mod_item, _ = _find_child_pair(metrics_model, 1, "mod_a")
        assert mod_item.checkState() == Qt.CheckState.Unchecked
        assert origins_root.checkState() == Qt.CheckState.Unchecked
        assert metrics_model.checked_origins == set()

    def test_root_named_entries_tracked_as_children_and_counts_clamp_at_zero(
        self, metrics_model
    ):
        """Entries named TOTAL/ORIGINS track as child rows without root collision."""
        entries = [
            LogEntry(
                timestamp="10:00:00", level="TOTAL", origin="ORIGINS", message=f"M{i}"
            )
            for i in range(5)
        ]
        metrics_model.update_counts(added=entries)
        assert metrics_model.level_counts["TOTAL"] == 5
        total_root = metrics_model.item(0, 0)
        assert total_root is not None
        total_child_labels = [
            total_root.child(i, 0).text() for i in range(total_root.rowCount())
        ]
        assert "TOTAL" in total_child_labels
        assert metrics_model.item(0, 1).text() == "5"

        origins_root = metrics_model.item(1, 0)
        assert origins_root is not None
        assert origins_root.rowCount() == 1
        assert origins_root.child(0, 0).text() == "ORIGINS"
        assert origins_root.child(0, 1).text() == "5"
        assert metrics_model.item(1, 1).text() == "5"

        # Decrements clamp cleanly at zero without going negative
        metrics_model.update_counts(removed=entries * 2)
        assert metrics_model.level_counts["TOTAL"] == 0
        assert metrics_model.item(0, 1).text() == "0"
        assert origins_root.child(0, 1).text() == "0"
        assert metrics_model.item(1, 1).text() == "0"

    def test_count_items_do_not_store_stale_user_role(self, metrics_model):
        """Count column items do not store dead initial UserRole metadata."""
        assert metrics_model.item(0, 1).data(Qt.ItemDataRole.UserRole) is None
        assert metrics_model.item(1, 1).data(Qt.ItemDataRole.UserRole) is None
        total_root = metrics_model.item(0, 0)
        assert total_root is not None
        assert total_root.child(0, 1).data(Qt.ItemDataRole.UserRole) is None

    def test_clear_metrics_prunes_dynamic_rows_and_resets_origin_filter(
        self, metrics_model
    ):
        """clear_metrics removes stale custom levels and origins from sidebar tree."""
        metrics_model.update_counts(
            added=[
                LogEntry(
                    timestamp="10:00:00", level="INFO", origin="svc_a", message="A"
                ),
                LogEntry(
                    timestamp="10:00:01", level="INFO", origin="svc_a", message="A2"
                ),
                LogEntry(
                    timestamp="10:00:02", level="AUDIT", origin="svc_b", message="B"
                ),
                LogEntry(
                    timestamp="10:00:03", level="AUDIT", origin="svc_b", message="B2"
                ),
                LogEntry(
                    timestamp="10:00:04", level="AUDIT", origin="svc_b", message="B3"
                ),
            ]
        )

        assert metrics_model.set_origin_checked("svc_a", False) is True
        assert metrics_model.checked_origins == {"svc_b"}

        origin_signals: list[set[str] | None] = []
        metrics_model.checked_origins_changed.connect(origin_signals.append)

        metrics_model.clear_metrics()

        assert "AUDIT" not in metrics_model.level_counts
        total_root = metrics_model.item(0, 0)
        assert total_root is not None
        assert total_root.rowCount() == len(LogMetricsModel.LEVELS)
        origins_root = metrics_model.item(1, 0)
        assert origins_root is not None
        assert origins_root.rowCount() == 0
        assert metrics_model.item(1, 1).text() == "0"
        assert metrics_model.level_counts["TOTAL"] == 0
        assert metrics_model.checked_origins is None
        assert origin_signals == [None]

    def test_set_level_and_origin_checked_public_helpers(self, metrics_model):
        """Public checkbox helpers toggle existing rows and return False for missing."""
        metrics_model.update_counts(
            added=[
                LogEntry(
                    timestamp="10:00:00",
                    level="INFO",
                    origin="auth_service",
                    message="Login",
                )
            ]
        )
        assert metrics_model.set_level_checked("info", False) is True
        assert metrics_model.set_level_checked("NONEXISTENT", False) is False
        checked = metrics_model.checked_levels
        assert checked is not None and "INFO" not in checked

        assert metrics_model.set_origin_checked("auth_service", False) is True
        assert metrics_model.set_origin_checked("missing_mod", False) is False
        assert metrics_model.checked_origins == set()

    def test_update_counts_empty_and_removing_untracked_are_noops(self, metrics_model):
        """Empty updates and removing untracked levels/origins create no ghost rows."""
        metrics_model.update_counts()
        metrics_model.update_counts(
            removed=[
                LogEntry(
                    timestamp="10:00:00",
                    level="GHOST",
                    origin="ghost_mod",
                    message="Never added",
                )
            ]
        )
        assert metrics_model.level_counts["TOTAL"] == 0
        assert "GHOST" not in metrics_model.level_counts
        origins_root = metrics_model.item(1, 0)
        assert origins_root is not None
        assert origins_root.rowCount() == 0

    def test_root_partially_checked_snaps_to_checked_and_clear_emits_level_reset(
        self, metrics_model
    ):
        """PartiallyChecked root snaps to Checked and pruning unchecked custom emits."""
        # Clicking a tristate root into PartiallyChecked snaps root/children to Checked
        assert metrics_model.set_level_checked("TOTAL", False) is True
        total_root = metrics_model.item(0, 0)
        assert total_root is not None
        total_root.setCheckState(Qt.CheckState.PartiallyChecked)
        assert total_root.checkState() == Qt.CheckState.Checked
        assert metrics_model.checked_levels is None

        # Uncheck custom level AUDIT, then clear_metrics -> emits checked_levels=None
        metrics_model.update_counts(
            added=[
                LogEntry(
                    timestamp="10:00:00", level="AUDIT", origin="svc_a", message="Hi"
                )
            ]
        )
        assert metrics_model.set_level_checked("AUDIT", False) is True
        assert metrics_model.set_origin_checked("svc_a", False) is True

        level_signals: list[set[str] | None] = []
        metrics_model.checked_levels_changed.connect(level_signals.append)
        metrics_model.clear_metrics()
        assert level_signals == [None]

        # replace_all([]) with partial origin filter handles empty child group cleanly
        metrics_model.update_counts(
            added=[
                LogEntry(
                    timestamp="10:00:01", level="INFO", origin="svc_a", message="A"
                ),
                LogEntry(
                    timestamp="10:00:02", level="INFO", origin="svc_b", message="B"
                ),
            ]
        )
        assert metrics_model.set_origin_checked("svc_a", False) is True
        metrics_model.replace_all([])
        assert metrics_model.checked_origins is None


class TestLogColors:
    """Unit tests for LogColors palettes and per-model color configuration."""

    def test_dark_and_light_presets_differ_for_standard_levels(self):
        dark_map, dark_custom = LogColors.dark().to_qcolor_map()
        light_map, light_custom = LogColors.light().to_qcolor_map()

        assert set(dark_map.keys()) == set(light_map.keys())
        assert dark_custom is not None and light_custom is not None
        assert dark_map["INFO"] != light_map["INFO"]
        assert dark_map["WARNING"] != light_map["WARNING"]
        assert dark_custom != light_custom

    def test_table_model_dark_light_and_partial_overrides(self):
        resolver = ColorResolver()
        table_model = LogTableModel(color_resolver=resolver)
        table_model.add_entry(
            LogEntry(timestamp="10:00:00", level="INFO", message="Info msg")
        )
        table_model.add_entry(
            LogEntry(timestamp="10:00:01", level="AUDIT", message="Audit msg")
        )
        info_idx = table_model.index(0, LogTableModel.COL_MSG)
        audit_idx = table_model.index(1, LogTableModel.COL_MSG)

        dark_info = table_model.data(info_idx, Qt.ItemDataRole.ForegroundRole)
        resolver.set_dark_mode(False)
        light_info = table_model.data(info_idx, Qt.ItemDataRole.ForegroundRole)
        assert light_info != dark_info

        # Partial LogColors override affects only specified levels and extra
        resolver.set_colors(
            LogColors(error="#112233", custom="#445566", extra={"audit": "#778899"})
        )
        assert table_model.data(info_idx, Qt.ItemDataRole.ForegroundRole) == light_info
        assert table_model.data(audit_idx, Qt.ItemDataRole.ForegroundRole) == QColor(
            "#778899"
        )
        assert resolver.custom_level_names == frozenset({"AUDIT"})

        # Mapping input also works (including CUSTOM fallback)
        resolver.set_colors({"info": "#abcdef", "custom": "#123456"})
        assert table_model.data(info_idx, Qt.ItemDataRole.ForegroundRole) == QColor(
            "#abcdef"
        )
        assert table_model.data(audit_idx, Qt.ItemDataRole.ForegroundRole) == QColor(
            "#123456"
        )

        # Reset restores active built-in light palette
        resolver.reset_colors()
        assert table_model.data(info_idx, Qt.ItemDataRole.ForegroundRole) == light_info
        assert resolver.custom_level_names == frozenset()

    def test_metrics_model_set_colors_does_not_emit_checked_signal(self):
        resolver = ColorResolver()
        metrics_model = LogMetricsModel(color_resolver=resolver)
        emissions: list[set[str] | None] = []
        metrics_model.checked_levels_changed.connect(emissions.append)

        resolver.set_colors(LogColors(info="#224466", extra={"AUDIT": "#778899"}))
        resolver.set_dark_mode(False)
        resolver.reset_colors()

        assert emissions == []
        info_item, count_item = _find_child_pair(metrics_model, 0, "INFO")
        light_map, _ = LogColors.light().to_qcolor_map()
        assert info_item.data(Qt.ItemDataRole.ForegroundRole) == light_map["INFO"]
        assert count_item.data(Qt.ItemDataRole.ForegroundRole) == light_map["INFO"]

    def test_color_resolver_cache_and_invalidation(self):
        """ColorResolver caches lookups, invalidates on mutation, and emits changed."""
        resolver = ColorResolver()
        changed_count = 0

        def _on_changed() -> None:
            nonlocal changed_count
            changed_count += 1

        resolver.changed.connect(_on_changed)

        assert resolver.custom_level_names == frozenset()

        # First lookup populates cache; repeated lookup hits cached QColor
        dark_info = resolver.resolve("INFO")
        assert "INFO" in resolver._cache
        assert resolver.resolve("INFO") is dark_info
        # Lowercase and alias names resolve to the same built-in color
        assert resolver.resolve("info") == dark_info
        assert resolver.resolve("warn") == resolver.resolve("WARNING")

        # Same dark_mode is a no-op (keeps cache, no signal)
        resolver.set_dark_mode(True)
        assert "INFO" in resolver._cache
        assert changed_count == 0

        # Switching to light mode invalidates cache, emits changed, updates QColor
        resolver.set_dark_mode(False)
        assert resolver._cache == {}
        assert changed_count == 1
        light_info = resolver.resolve("INFO")
        assert light_info != dark_info

        # set_colors clears cache, emits changed, and exposes custom_level_names
        resolver.set_colors(LogColors(info="#112233", extra={"AUDIT": "#778899"}))
        assert resolver._cache == {}
        assert changed_count == 2
        assert resolver.custom_level_names == frozenset({"AUDIT"})
        assert resolver.resolve("INFO") == QColor("#112233")
        assert resolver.resolve("info") == QColor("#112233")
        assert resolver.resolve("AUDIT") == QColor("#778899")

        # reset_colors clears overrides & cache and emits; second reset is a no-op
        resolver.reset_colors()
        assert resolver._cache == {}
        assert changed_count == 3
        assert resolver.custom_level_names == frozenset()
        assert resolver.resolve("INFO") == light_info
        resolver.reset_colors()
        assert changed_count == 3

    def test_shared_color_resolver_repaints_both_models_automatically(self):
        """Mutating a shared ColorResolver repaints both models automatically."""
        resolver = ColorResolver()
        table = LogTableModel(color_resolver=resolver)
        metrics = LogMetricsModel(color_resolver=resolver)

        table.add_entry(LogEntry(timestamp="10:00:00", level="INFO", message="Hi"))
        data_changed_calls: list[list[int]] = []
        table.dataChanged.connect(
            lambda _tl, _br, roles: data_changed_calls.append(list(roles))
        )

        # Mutate shared resolver directly -> both models repaint automatically
        resolver.set_colors(LogColors(info="#336699"))

        assert len(data_changed_calls) == 1
        assert Qt.ItemDataRole.ForegroundRole in data_changed_calls[0]
        table_idx = table.index(0, LogTableModel.COL_MSG)
        assert table.data(table_idx, Qt.ItemDataRole.ForegroundRole) == QColor(
            "#336699"
        )
        info_item, count_item = _find_child_pair(metrics, 0, "INFO")
        assert info_item.data(Qt.ItemDataRole.ForegroundRole) == QColor("#336699")
        assert count_item.data(Qt.ItemDataRole.ForegroundRole) == QColor("#336699")

        # Switching dark mode on the resolver repaints both models again
        resolver.set_dark_mode(False)
        assert len(data_changed_calls) == 2
