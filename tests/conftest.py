"""
Pytest fixtures common for logslate testing.
"""

import pytest

from logslate.models import (
    LogFilterModel,
    LogMetricsModel,
    LogTableModel,
)
from logslate.types import LogEntry
from logslate.ui import LogViewerWidget


@pytest.fixture
def sample_entries():
    """Provide a list of sample LogEntry instances for testing."""

    return [
        LogEntry(
            timestamp="2024-06-01 10:00:00",
            level="INFO",
            message="User login user=nicky",
            origin="auth_service",
        ),
        LogEntry(
            timestamp="2024-06-01 10:00:01",
            level="WARNING",
            message="High memory 85%",
            origin="memory_monitor",
        ),
        LogEntry(
            timestamp="2024-06-01 10:00:02",
            level="ERROR",
            message="Connection refused redis",
            origin="redis_client",
        ),
        LogEntry(
            timestamp="2024-06-01 10:00:03",
            level="DEBUG",
            message="Cache miss for key 'cache:users:list:active'",
            origin="cache_service",
        ),
        LogEntry(
            timestamp="2024-06-01 10:00:04",
            level="INFO",
            message="Database replication lag exceeded critical threshold",
        ),
    ]


@pytest.fixture
def table_model():
    """Provide a fresh instance of LogTableModel for testing."""
    return LogTableModel()


@pytest.fixture
def metrics_model():
    """Provide a fresh instance of LogMetricsModel for testing."""
    return LogMetricsModel()


@pytest.fixture
def filter_model(table_model, sample_entries):
    """Provide a LogFilterModel connected to a populated LogTableModel."""
    table_model.add_entries(sample_entries)
    proxy = LogFilterModel()
    proxy.setSourceModel(table_model)
    return proxy


@pytest.fixture
def viewer(qtbot):
    """Provide a fresh LogViewerWidget registered with qtbot."""
    widget = LogViewerWidget()
    qtbot.addWidget(widget)
    return widget
