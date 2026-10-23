"""
Unit tests for the logging handler classes.
"""

import logging

from loguru import logger as loguru_logger
from PySide6.QtCore import QObject, Signal

from logview.handler import QtLogHandler, QtLoguruSink
from logview.model import LogEntry


class _SignalHelper(QObject):
    """Minimal QObject with a Signal(object) to test Qt signal emission."""

    log_received = Signal(object)


class TestQtLogHandler:
    """Unit tests for the standard logging QtLogHandler bridge."""

    def test_emit_to_callable(self):
        """Test forwarding Python logging records to a plain callable."""
        received: list[logging.LogRecord] = []
        handler = QtLogHandler(target=received.append)

        test_logger = logging.getLogger("test_callable_logger")
        test_logger.setLevel(logging.DEBUG)
        test_logger.addHandler(handler)

        try:
            test_logger.warning("Disk usage at %d%%", 90)
        finally:
            test_logger.removeHandler(handler)

        assert len(received) == 1
        record = received[0]
        assert record.levelname == "WARNING"
        assert record.name == "test_callable_logger"
        assert record.getMessage() == "Disk usage at 90%"
        # Verify handler.format(record) populated record.message and record.asctime
        assert record.message == "Disk usage at 90%"
        assert hasattr(record, "asctime")

    def test_emit_to_qt_signal(self, qtbot):
        """Test forwarding Python logging records to a PySide6 Signal."""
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

        record = blocker.args[0]
        entry = LogEntry.from_object(record)
        assert entry.level == "ERROR"
        assert entry.origin == "test_signal_logger"
        assert entry.message == "Database connection lost"

    def test_respects_handler_level(self):
        """Test that records below the handler's level are ignored."""
        received: list[logging.LogRecord] = []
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
        assert received[0].levelname == "ERROR"


class TestQtLoguruSink:
    """Unit tests for the loguru QtLoguruSink bridge."""

    def test_sink_with_callable(self):
        """Test routing real loguru messages into a plain callable."""
        received: list[dict] = []
        sink = QtLoguruSink(target=received.append)

        sink_id = loguru_logger.add(sink, level="DEBUG")
        try:
            loguru_logger.warning("Loguru warning message")
        finally:
            loguru_logger.remove(sink_id)

        assert len(received) == 1
        data = received[0]
        assert data["level"] == "WARNING"
        assert data["message"] == "Loguru warning message"
        assert data["origin"] == __name__
        assert data["timestamp"] != ""

    def test_sink_with_qt_signal(self, qtbot):
        """Test routing real loguru messages into a PySide6 Signal."""
        helper = _SignalHelper()
        sink = QtLoguruSink(target=helper.log_received)

        sink_id = loguru_logger.add(sink, level="INFO")
        try:
            with qtbot.waitSignal(helper.log_received, timeout=1000) as blocker:
                loguru_logger.error("Loguru critical failure")
        finally:
            loguru_logger.remove(sink_id)

        payload = blocker.args[0]
        entry = LogEntry.from_object(payload)
        assert entry.level == "ERROR"
        assert entry.message == "Loguru critical failure"
        assert entry.origin == __name__

    def test_sink_ignores_malformed_message_gracefully(self):
        """Test that an invalid message object does not raise an unhandled exception."""
        received: list[dict] = []
        sink = QtLoguruSink(target=received.append)

        # Passing an object without a `.record` attribute should not crash
        sink("not a loguru message object")
        assert received == []
