"""Unit tests for the logging handler classes."""

import datetime
import logging
import threading
from types import SimpleNamespace

import pytest
from loguru import logger as loguru_logger
from PySide6.QtCore import QObject, Signal

from logslate.handler import QtLogHandler, QtLoguruSink
from logslate.types import LogEntry


class _SignalHelper(QObject):
    """Minimal QObject with a Signal(object) to test Qt signal emission."""

    log_received = Signal(object)


class TestQtLogHandler:
    """Unit tests for the standard logging QtLogHandler bridge."""

    def test_emit_to_callable(self):
        """Test forwarding Python logging records as LogEntry to a plain callable."""
        received: list[LogEntry] = []
        handler = QtLogHandler(target=received.append)

        test_logger = logging.getLogger("test_callable_logger")
        test_logger.setLevel(logging.DEBUG)
        test_logger.addHandler(handler)

        try:
            test_logger.warning("Disk usage at %d%%", 90)
        finally:
            test_logger.removeHandler(handler)

        assert len(received) == 1
        entry = received[0]
        assert isinstance(entry, LogEntry)
        assert entry.level == "WARNING"
        assert entry.origin == "test_callable_logger"
        assert entry.message == "Disk usage at 90%"
        assert entry.raw is None

    def test_emit_to_qt_signal(self, qtbot):
        """Test forwarding Python logging records as LogEntry to a PySide6 Signal."""
        helper = _SignalHelper()
        handler = QtLogHandler(target=helper.log_received)

        test_logger = logging.getLogger("test_signal_logger")
        test_logger.setLevel(logging.INFO)
        test_logger.addHandler(handler)

        try:
            with qtbot.waitSignal(helper.log_received, timeout=1000) as blocker:
                test_logger.error("Database connection lost")
        finally:
            test_logger.removeHandler(handler)

        entry = blocker.args[0]
        assert isinstance(entry, LogEntry)
        assert entry.level == "ERROR"
        assert entry.origin == "test_signal_logger"
        assert entry.message == "Database connection lost"

    def test_emit_from_background_thread_delivers_entries_to_qt_signal(self, qtbot):
        """Test thread-safe emission from a real background threading.Thread."""
        helper = _SignalHelper()
        received: list[LogEntry] = []
        helper.log_received.connect(received.append)
        handler = QtLogHandler(target=helper.log_received)

        test_logger = logging.getLogger("test_threaded_logger")
        test_logger.setLevel(logging.INFO)
        test_logger.addHandler(handler)

        def _worker() -> None:
            for i in range(10):
                test_logger.info("Worker event %d", i)

        thread = threading.Thread(target=_worker)
        try:
            thread.start()
            thread.join(timeout=2.0)
            qtbot.waitUntil(lambda: len(received) == 10, timeout=2000)
        finally:
            test_logger.removeHandler(handler)

        assert all(isinstance(e, LogEntry) for e in received)
        assert [e.message for e in received] == [f"Worker event {i}" for i in range(10)]

    def test_respects_handler_level(self):
        """Test that records below the handler's level are ignored."""
        received: list[LogEntry] = []
        handler = QtLogHandler(target=received.append)
        handler.setLevel(logging.ERROR)

        test_logger = logging.getLogger("test_level_logger")
        test_logger.setLevel(logging.DEBUG)
        test_logger.addHandler(handler)

        try:
            test_logger.info("Should be ignored")
            test_logger.warning("Should also be ignored")
            test_logger.error("Should be captured")
        finally:
            test_logger.removeHandler(handler)

        assert len(received) == 1
        assert received[0].level == "ERROR"

    def test_recursion_guard_prevents_infinite_loop(self):
        """Logging inside the target callback does not cause infinite recursion."""
        received: list[LogEntry] = []
        test_logger = logging.getLogger("test_recursion_logger")
        test_logger.setLevel(logging.DEBUG)

        def reentrant_target(entry: LogEntry) -> None:
            received.append(entry)
            # This nested log call on the same thread must be ignored by the guard!
            test_logger.info("Nested log from inside target")

        handler = QtLogHandler(target=reentrant_target)
        test_logger.addHandler(handler)

        try:
            test_logger.info("Outer log message")
        finally:
            test_logger.removeHandler(handler)

        assert len(received) == 1
        assert received[0].message == "Outer log message"

    def test_deleted_signal_runtime_error_is_ignored(self):
        """RuntimeError from a deleted Qt Signal source is ignored safely."""

        def dead_signal_target(_entry: LogEntry) -> None:
            raise RuntimeError("Signal source has been deleted")

        handler = QtLogHandler(target=dead_signal_target)
        test_logger = logging.getLogger("test_dead_signal_logger")
        test_logger.setLevel(logging.INFO)
        test_logger.addHandler(handler)

        try:
            # Should not raise or crash
            test_logger.error("Log after widget closed")
        finally:
            test_logger.removeHandler(handler)

    def test_invalid_target_raises_type_error(self):
        """Passing a non-callable, non-signal target fails eagerly with TypeError."""
        with pytest.raises(TypeError, match="target"):
            QtLogHandler(123)  # ty: ignore[invalid-argument-type]
        with pytest.raises(TypeError, match="target"):
            QtLoguruSink("not callable")  # ty: ignore[invalid-argument-type]

    def test_init_accepts_level_argument(self):
        """QtLogHandler accepts an optional level argument like logging.Handler."""
        received: list[LogEntry] = []
        handler = QtLogHandler(target=received.append, level=logging.WARNING)

        test_logger = logging.getLogger("test_init_level_logger")
        test_logger.setLevel(logging.DEBUG)
        test_logger.addHandler(handler)

        try:
            test_logger.info("Ignored info")
            test_logger.warning("Captured warning")
            test_logger.error("Captured error")
        finally:
            test_logger.removeHandler(handler)

        assert [e.level for e in received] == ["WARNING", "ERROR"]

    def test_runtime_error_during_formatting_calls_handle_error(self, monkeypatch):
        """RuntimeError raised during record formatting routes to handleError."""
        handled: list[logging.LogRecord] = []

        class _BrokenFormatter(logging.Formatter):
            def format(self, record: logging.LogRecord) -> str:
                raise RuntimeError("formatter exploded")

        handler = QtLogHandler(target=lambda _entry: None)
        handler.setFormatter(_BrokenFormatter())
        monkeypatch.setattr(handler, "handleError", handled.append)

        test_logger = logging.getLogger("test_broken_formatter_logger")
        test_logger.setLevel(logging.INFO)
        test_logger.addHandler(handler)

        try:
            test_logger.error("Boom")
        finally:
            test_logger.removeHandler(handler)

        assert len(handled) == 1
        assert handled[0].getMessage() == "Boom"

    def test_set_formatter_customizes_message_and_optional_datefmt(self):
        """setFormatter formats entry.message and honors datefmt for timestamp."""
        received: list[LogEntry] = []
        handler = QtLogHandler(target=received.append)
        handler.setFormatter(logging.Formatter("[%(funcName)s] %(message)s"))

        test_logger = logging.getLogger("test_formatter_logger")
        test_logger.setLevel(logging.INFO)
        test_logger.addHandler(handler)

        try:
            test_logger.info("Formatted message")
            handler.setFormatter(logging.Formatter("%(message)s!", datefmt="%H:%M:%S"))
            test_logger.warning("Custom datefmt")
        finally:
            test_logger.removeHandler(handler)

        assert len(received) == 2
        first, second = received
        assert first.message == (
            "[test_set_formatter_customizes_message_and_optional_datefmt] "
            "Formatted message"
        )
        assert first.level == "INFO"
        assert first.origin == "test_formatter_logger"
        assert first.raw is None
        # Default millisecond timestamp format preserved when datefmt is unset
        assert len(first.timestamp) == 23

        assert second.message == "Custom datefmt!"
        assert second.level == "WARNING"
        assert second.origin == "test_formatter_logger"
        assert second.raw is None
        # Custom datefmt applied to timestamp
        datetime.datetime.strptime(second.timestamp, "%H:%M:%S")


class TestQtLoguruSink:
    """Unit tests for the loguru QtLoguruSink bridge."""

    def test_sink_with_callable(self):
        """Test routing real loguru messages as LogEntry into a plain callable."""
        received: list[LogEntry] = []
        sink = QtLoguruSink(target=received.append)

        sink_id = loguru_logger.add(sink, level="DEBUG")
        try:
            loguru_logger.warning("Loguru warning message")
        finally:
            loguru_logger.remove(sink_id)

        assert len(received) == 1
        entry = received[0]
        assert isinstance(entry, LogEntry)
        assert entry.level == "WARNING"
        assert entry.message == "Loguru warning message"
        assert entry.origin == __name__
        assert entry.timestamp != ""
        assert entry.raw is None

    def test_sink_with_qt_signal(self, qtbot):
        """Test routing real loguru messages as LogEntry into a PySide6 Signal."""
        helper = _SignalHelper()
        sink = QtLoguruSink(target=helper.log_received)

        sink_id = loguru_logger.add(sink, level="INFO")
        try:
            with qtbot.waitSignal(helper.log_received, timeout=1000) as blocker:
                loguru_logger.error("Loguru critical failure")
        finally:
            loguru_logger.remove(sink_id)

        entry = blocker.args[0]
        assert isinstance(entry, LogEntry)
        assert entry.level == "ERROR"
        assert entry.message == "Loguru critical failure"
        assert entry.origin == __name__

    def test_sink_raises_value_error_on_malformed_message(self):
        """Test that a malformed message without a `.record` mapping raises."""
        received: list[LogEntry] = []
        sink = QtLoguruSink(target=received.append)
        with pytest.raises(ValueError, match="record"):
            sink("not a loguru message object")  # ty: ignore[invalid-argument-type]
        with pytest.raises(ValueError, match="record"):
            sink(SimpleNamespace(record=None))
        with pytest.raises(ValueError, match="record"):
            sink(SimpleNamespace(record="not a mapping"))
        assert received == []

    def test_sink_writes_emission_failure_to_stderr(self, capsys):
        """Test that emission errors write to stderr rather than stdout."""

        def broken_target(_entry: LogEntry) -> None:
            raise ValueError("broken sink")

        sink = QtLoguruSink(target=broken_target)

        class _FakeMsg:
            record = {
                "time": datetime.datetime.now(),
                "level": SimpleNamespace(name="INFO"),
                "name": "test",
                "message": "hello",
                "exception": None,
            }

        sink(_FakeMsg())
        captured = capsys.readouterr()
        assert captured.out == ""
        assert "Failed to emit loguru message" in captured.err
