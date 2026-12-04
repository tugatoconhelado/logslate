"""
Unit tests for the LogExporter serialization utility.
"""

import ast
import csv
import json
from pathlib import Path

from logslate.exporter import LogExporter
from logslate.models import LogTableModel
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

    def test_format_text_line_round_trips_through_log_parser(self):
        """All 4 format_text_line shapes round-trip through LogParser."""
        from logslate.parser import LogParser

        entries = [
            LogEntry(
                timestamp="2024-06-01 10:00:00",
                level="INFO",
                origin="auth_service",
                message="Full entry",
            ),
            LogEntry(
                timestamp="2024-06-01 10:00:01",
                level="WARNING",
                origin="",
                message="Timestamp only",
            ),
            LogEntry(
                timestamp="",
                level="INFO",
                origin="auth_service",
                message="Origin only",
            ),
            LogEntry(
                timestamp="",
                level="ERROR",
                origin="",
                message="Level only",
            ),
        ]

        lines = [LogExporter.format_text_line(e) for e in entries]
        parsed = list(LogParser().parse_lines(lines))

        assert [(e.timestamp, e.level, e.origin, e.message) for e in parsed] == [
            (e.timestamp, e.level, e.origin, e.message) for e in entries
        ]

    def test_pure_python_modules_decoupled_from_pyside6(self):
        """types, parser, and exporter have no PySide6 or Qt-module imports."""
        from logslate.types import LOG_COLUMNS

        assert [header for header, _ in LOG_COLUMNS] == LogTableModel.HEADERS

        pkg_root = Path(__file__).resolve().parents[1] / "src" / "logslate"
        qt_modules = {"PySide6", "models", "reader", "theme", "ui", "handler"}

        for filename in ("types.py", "parser.py", "exporter.py"):
            path = pkg_root / filename
            assert path.exists(), f"Expected pure-Python module at {path}"
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top = alias.name.split(".")[0]
                        assert top not in qt_modules, (
                            f"{filename} imports Qt module {alias.name!r}"
                        )
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top = node.module.split(".")[0]
                    assert top not in qt_modules, (
                        f"{filename} imports from Qt module {node.module!r}"
                    )
