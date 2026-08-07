"""
test_logview.py - Complete test suite for the Log Viewer & Navigator component.

Tests cover:
    - LogSeverity normalization and visual color palettes
    - LogEntry conversion from LogRecord, dict, and string
    - LogTableModel batch insertion and severity styling
    - LogFilterProxyModel text/regex and level filtering without row loops
    - LogMetricsModel dynamic severity counter tracking
    - LogParser and LogFileReaderThread asynchronous file loading & multiline logs
    - QtLogHandler standard Python logging bridge
    - LogViewerWidget dual-input pipeline and clean layout isolation
"""

from __future__ import annotations

import logging
import os
import tempfile
from datetime import UTC

from PySide6.QtCore import Qt

from logview import (
    LogEntry,
    LogFileReaderThread,
    LogFilterProxyModel,
    LogMetricsModel,
    LogSeverity,
    LogTableModel,
    LogViewerWidget,
    QtLogHandler,
    QtLoguruSink,
)


def test_severity_normalization_and_colors() -> None:
    """Test standard normalization of string and integer logging levels."""
    assert LogSeverity.normalize(logging.ERROR) == LogSeverity.ERROR
    assert LogSeverity.normalize("warn") == LogSeverity.WARNING
    assert LogSeverity.normalize("CRIT") == LogSeverity.CRITICAL
    assert LogSeverity.normalize(999) == LogSeverity.INFO
    assert LogSeverity.normalize(None) == LogSeverity.INFO

    fg = LogSeverity.get_colors(LogSeverity.ERROR)
    assert fg.isValid()
    assert fg.red() > fg.green()  # Red tint for ERROR


def test_log_entry_from_object() -> None:
    """Test converting various objects into normalized LogEntry instances."""
    # 1. From Python logging.LogRecord
    record = logging.LogRecord(
        name="test_logger",
        level=logging.WARNING,
        pathname="test.py",
        lineno=10,
        msg="Disk space low on %s",
        args=("/mnt/data",),
        exc_info=None,
    )
    entry_from_rec = LogEntry.from_object(record)
    assert entry_from_rec.level == LogSeverity.WARNING
    assert entry_from_rec.message == "Disk space low on /mnt/data"

    # 2. From dict with standard key names
    dict_data = {
        "time": "2026-08-01 19:21:26.123",
        "severity": "ERROR",
        "content": "Database replication timeout",
    }
    entry_from_dict = LogEntry.from_object(dict_data)
    assert entry_from_dict.timestamp == "2026-08-01 19:21:26.123"
    assert entry_from_dict.level == LogSeverity.ERROR
    assert entry_from_dict.message == "Database replication timeout"

    # 3. From raw string
    entry_from_str = LogEntry.from_object("Unstructured log event occurred.")
    assert entry_from_str.level == LogSeverity.INFO
    assert "Unstructured log event occurred." in entry_from_str.message


def test_table_model_batch_insertion_and_styling() -> None:
    """Test adding LogEntry items and verifying custom color roles."""
    model = LogTableModel()
    assert model.rowCount() == 0

    entries = [
        LogEntry(timestamp="10:00:00", level="INFO", message="Started app"),
        LogEntry(timestamp="10:00:01", level="ERROR", message="Failed DB connect"),
    ]
    model.add_entries(entries)
    assert model.rowCount() == 2

    # Check color role on ERROR row
    item_err = model.item(1, LogTableModel.COL_LEVEL)
    assert item_err is not None
    fg_brush = item_err.data(Qt.ItemDataRole.ForegroundRole)
    assert fg_brush is not None
    assert item_err.text() == "ERROR"

    model.clear_logs()
    assert model.rowCount() == 0
    assert model.columnCount() == 4


def test_filter_proxy_model_regex_and_level_filtering() -> None:
    """Test regex and severity filtering across table columns."""
    model = LogTableModel()
    proxy = LogFilterProxyModel()
    proxy.setSourceModel(model)

    model.add_entries(
        [
            LogEntry(timestamp="10:00:00", level="INFO", message="User login user=nicky"),
            LogEntry(timestamp="10:00:01", level="WARNING", message="High memory 85%"),
            LogEntry(timestamp="10:00:02", level="ERROR", message="Connection refused redis"),
        ]
    )
    assert proxy.rowCount() == 3

    # Test regex filtering across message
    proxy.set_filter_text(r"redis|memory")
    assert proxy.rowCount() == 2

    # Test filtering by severity level
    proxy.set_filter_text("")
    proxy.set_level_filter("ERROR")
    assert proxy.rowCount() == 1

    # Reset filters
    proxy.set_level_filter("TOTAL")
    assert proxy.rowCount() == 3


def test_metrics_model_counts() -> None:
    """Test dynamic counter increments and resets in LogMetricsModel."""
    metrics = LogMetricsModel()
    assert metrics.get_count("TOTAL") == 0
    assert metrics.get_count("ERROR") == 0

    metrics.increment("ERROR", 1)
    metrics.increment("INFO", 2)
    assert metrics.get_count("TOTAL") == 3
    assert metrics.get_count("ERROR") == 1
    assert metrics.get_count("INFO") == 2

    metrics.reset_counts()
    assert metrics.get_count("TOTAL") == 0
    assert metrics.get_count("ERROR") == 0


def test_parser_and_file_reader_thread(qtbot) -> None:
    """Test parsing .log files asynchronously including multiline tracebacks."""
    log_content = (
        "2026-08-01 10:00:00,123 - INFO - Application starting...\n"
        "2026-08-01 10:00:01,000 - ERROR - Unhandled exception:\n"
        "Traceback (most recent call last):\n"
        "  File 'app.py', line 10, in <module>\n"
        "    raise RuntimeError('Fatal crash')\n"
        "2026-08-01 10:00:02,500 - DEBUG - Cleanup complete\n"
    )

    with tempfile.NamedTemporaryFile(mode="w", suffix=".log", delete=False, encoding="utf-8") as tf:
        tf.write(log_content)
        temp_path = tf.name

    try:
        reader = LogFileReaderThread(temp_path, chunk_size=5)
        received_chunks: list[list[LogEntry]] = []
        finished_entries = []

        reader.chunk_ready.connect(lambda chunk: received_chunks.append(chunk))
        reader.finished_reading.connect(lambda total: finished_entries.append(total))

        with qtbot.waitSignal(reader.finished_reading, timeout=3000):
            reader.start()

        assert len(finished_entries) == 1
        assert finished_entries[0] == 3  # INFO, ERROR (with multiline traceback), DEBUG

        all_entries: list[LogEntry] = []
        for chunk in received_chunks:
            all_entries.extend(chunk)

        assert len(all_entries) == 3
        assert all_entries[0].level == "INFO"
        assert all_entries[1].level == "ERROR"
        assert "RuntimeError('Fatal crash')" in all_entries[1].message
        assert all_entries[2].level == "DEBUG"

    finally:
        if os.path.exists(temp_path):
            os.remove(temp_path)


def test_file_reader_error_handling(qtbot) -> None:
    """Test graceful error reporting when a non-existent file path is loaded."""
    reader = LogFileReaderThread("/path/to/nonexistent_test_log_file_12345.log")
    errors = []
    reader.error_occurred.connect(lambda err: errors.append(err))

    with qtbot.waitSignal(reader.error_occurred, timeout=3000):
        reader.start()
    assert len(errors) == 1
    assert "not exist" in errors[0] or "File not found" in errors[0]


def test_qt_log_handler_bridge() -> None:
    """Test standard Python logging forwarding to a Qt callable or signal."""
    records = []
    handler = QtLogHandler(target=lambda rec: records.append(rec))

    logger = logging.getLogger("test_qt_log_handler")
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)

    logger.warning("Testing warning bridge message")
    logger.removeHandler(handler)

    assert len(records) == 1
    assert records[0].getMessage() == "Testing warning bridge message"
    assert records[0].levelname == "WARNING"


def test_qt_loguru_sink_bridge() -> None:
    """Test loguru logging forwarding to a Qt callable or signal."""
    from datetime import datetime

    class MockLevel:
        def __init__(self, name):
            self.name = name

    class MockMessage:
        def __init__(self):
            self.record = {
                "time": datetime(2026, 8, 5, 14, 30, 0, tzinfo=UTC),
                "level": MockLevel("WARNING"),
                "message": "Loguru warning",
                "name": "test.origin",
            }

    records = []
    sink = QtLoguruSink(target=lambda rec: records.append(rec))
    
    msg = MockMessage()
    sink(msg)

    assert len(records) == 1
    assert records[0]["message"] == "Loguru warning"
    assert records[0]["level"] == "WARNING"
    assert records[0]["origin"] == "test.origin"


def test_log_viewer_widget_pipeline_and_layout(qtbot) -> None:
    """Test LogViewerWidget signal update pipeline, live filtering, and layout isolation."""
    widget = LogViewerWidget()
    qtbot.addWidget(widget)

    # 1. Enforce clean layout isolation: zero hardcoded layout margins
    margins = widget.layout().contentsMargins()
    assert margins.left() == 0
    assert margins.top() == 0
    assert margins.right() == 0
    assert margins.bottom() == 0

    # 2. Test Signal Update Mode (log_received signal)
    widget.log_received.emit({"level": "INFO", "message": "First test event"})
    widget.log_received.emit({"level": "ERROR", "message": "Database query failed"})
    widget.log_received.emit({"level": "WARNING", "message": "High latency"})

    assert widget.table_model.rowCount() == 3
    assert widget.proxy_model.rowCount() == 3
    assert widget.metrics_model.get_count("TOTAL") == 3
    assert widget.metrics_model.get_count("ERROR") == 1

    # 3. Test text filter input
    widget.filter_input.setText("Database")
    assert widget.proxy_model.rowCount() == 1

    widget.filter_input.clear()
    assert widget.proxy_model.rowCount() == 3

    # 4. Test clear button
    widget.clear_logs()
    assert widget.table_model.rowCount() == 0
    assert widget.metrics_model.get_count("TOTAL") == 0
