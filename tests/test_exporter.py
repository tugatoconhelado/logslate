"""
Unit tests for the LogExporter serialization utility.
"""

import csv
import json

from logslate.exporter import LogExporter
from logslate.types import LogEntry


class TestLogExporter:
    """Unit tests for LogExporter."""

    def test_export_empty_entries_returns_zero(self, tmp_path):
        """Test that exporting an empty sequence returns 0 and creates no file."""
        out_path = tmp_path / "empty.log"
        assert LogExporter.export([], out_path) == 0
        assert not out_path.exists()

    def test_export_text_log_format(self, sample_entries, tmp_path):
        """Test exporting entries to a standard .log text file."""
        out_path = tmp_path / "exported.log"
        count = LogExporter.export(sample_entries, out_path)

        assert count == 5
        lines = out_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 5
        assert (
            lines[0]
            == "2024-06-01 10:00:00 - auth_service - INFO - User login user=nicky"
        )

    def test_export_jsonl_format(self, sample_entries, tmp_path):
        """Test exporting entries to a .jsonl (JSON Lines) file."""
        out_path = tmp_path / "exported.jsonl"
        count = LogExporter.export(sample_entries, out_path)

        assert count == 5
        lines = out_path.read_text(encoding="utf-8").splitlines()
        assert len(lines) == 5
        first_record = json.loads(lines[0])
        assert first_record == {
            "timestamp": "2024-06-01 10:00:00",
            "level": "INFO",
            "origin": "auth_service",
            "message": "User login user=nicky",
        }

    def test_export_csv_format(self, sample_entries, tmp_path):
        """Test exporting entries to a .csv file including headers."""
        out_path = tmp_path / "exported.csv"
        count = LogExporter.export(sample_entries, out_path)

        assert count == 5
        with out_path.open("r", encoding="utf-8", newline="") as fh:
            rows = list(csv.reader(fh))

        assert rows[0] == ["Timestamp", "Level", "Origin", "Message"]
        assert rows[1] == [
            "2024-06-01 10:00:00",
            "INFO",
            "auth_service",
            "User login user=nicky",
        ]

    def test_format_text_line_fallbacks(self):
        """Test plain-text line formatting when origin or timestamp is missing."""
        no_origin = LogEntry(
            timestamp="2024-06-01 10:00:00", level="WARN", message="No origin"
        )
        assert (
            LogExporter.format_text_line(no_origin)
            == "2024-06-01 10:00:00 - WARNING - No origin\n"
        )

        no_ts = LogEntry(timestamp="", level="ERROR", message="Only level")
        assert LogExporter.format_text_line(no_ts) == "[ERROR] Only level\n"

        origin_no_ts = LogEntry(
            timestamp="", level="INFO", origin="auth_service", message="Origin only"
        )
        assert (
            LogExporter.format_text_line(origin_no_ts)
            == "auth_service - INFO - Origin only\n"
        )
