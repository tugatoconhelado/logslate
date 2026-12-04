"""Unit tests for the logslate.reader module (LogParser and LogFileReaderThread)."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

import pytest

from logslate.parser import LogParser
from logslate.reader import LogFileReaderThread
from logslate.types import LogEntry


class TestLogParser:
    """Unit tests for instance-scoped LogParser multi-format line parsing."""

    @staticmethod
    def _parse_one(line: str, parser: LogParser | None = None) -> LogEntry | None:
        return next((parser or LogParser()).parse_lines([line]), None)

    @staticmethod
    def _parse_raw(
        line: str, parser: LogParser | None = None
    ) -> tuple[LogEntry | None, bool]:
        parsed = (parser or LogParser())._parse_raw_line(line)
        if parsed is None:
            return None, False
        return parsed.to_entry(), parsed.is_continuation

    @pytest.mark.parametrize("line", ["", "\n", "\r\n", "   \t  \n"])
    def test_empty_and_whitespace_lines_return_none(self, line: str):
        assert self._parse_one(line) is None

    def test_level_first_with_colon_in_message(self):
        entry = self._parse_one(
            "2024-06-01 10:00:00 - INFO - redis: connection refused"
        )
        assert entry is not None
        assert entry.timestamp == "2024-06-01 10:00:00"
        assert entry.level == "INFO"
        assert entry.origin == ""
        assert entry.message == "redis: connection refused"

    def test_level_first_with_dash_in_message(self):
        entry = self._parse_one(
            "2024-06-01 10:00:00 - INFO - auth_service - User login"
        )
        assert entry is not None
        assert entry.timestamp == "2024-06-01 10:00:00"
        assert entry.level == "INFO"
        assert entry.origin == ""
        assert entry.message == "auth_service - User login"

    def test_level_first_with_level_word_in_message(self):
        entry = self._parse_one("2024-06-01 10:00:00 - INFO - error: something failed")
        assert entry is not None
        assert entry.level == "INFO"
        assert entry.origin == ""
        assert entry.message == "error: something failed"

    def test_origin_first_python_logging_and_exporter_format(self):
        entry = self._parse_one(
            "2024-06-01 10:00:00,123 - app.worker - WARNING - Disk 90% full"
        )
        assert entry is not None
        assert entry.timestamp == "2024-06-01 10:00:00,123"
        assert entry.origin == "app.worker"
        assert entry.level == "WARNING"
        assert entry.message == "Disk 90% full"

    def test_origin_starting_with_level_prefix_not_misclassified(self):
        entry = self._parse_one(
            "2024-06-01 10:00:00 - info_service - ERROR - Upstream timeout"
        )
        assert entry is not None
        assert entry.origin == "info_service"
        assert entry.level == "ERROR"
        assert entry.message == "Upstream timeout"

    def test_origin_first_colon_delimiters(self):
        entry = self._parse_one("2024-06-01 10:00:00 app.auth: ERROR: Invalid token")
        assert entry is not None
        assert entry.origin == "app.auth"
        assert entry.level == "ERROR"
        assert entry.message == "Invalid token"

    def test_unstructured_sentence_after_timestamp_falls_back(self):
        line = "2024-06-01 10:00:00 Connection error occurred"
        entry, is_cont = self._parse_raw(line)
        assert entry is not None
        assert is_cont is True
        assert entry.timestamp == ""
        assert entry.level == "INFO"
        assert entry.message == line

    def test_loguru_default_pipe_format(self):
        entry = self._parse_one(
            "2024-06-01 10:00:00.123 | INFO     | my_module:func:42 - Hello world"
        )
        assert entry is not None
        assert entry.timestamp == "2024-06-01 10:00:00.123"
        assert entry.level == "INFO"
        assert entry.origin == "my_module:func:42"
        assert entry.message == "Hello world"

    def test_loguru_pipe_format_with_module_angle_brackets_and_custom_level(self):
        entry = self._parse_one(
            "2024-06-01 10:00:00.123 | AUDIT    | __main__:<module>:42 - Vault opened"
        )
        assert entry is not None
        assert entry.level == "AUDIT"
        assert entry.origin == "__main__:<module>:42"
        assert entry.message == "Vault opened"

    def test_loguru_pipe_format_without_origin(self):
        entry = self._parse_one("2024-06-01 10:00:00.123 | INFO | User logged in - ok")
        assert entry is not None
        assert entry.level == "INFO"
        assert entry.origin == ""
        assert entry.message == "User logged in - ok"

    def test_loguru_pipe_single_word_prefix_not_misparsed_as_origin(self):
        parser = LogParser()
        http_entry = self._parse_one(
            "2024-06-01 10:00:00.123 | INFO | HTTP - 200 OK", parser
        )
        assert http_entry is not None
        assert http_entry.origin == ""
        assert http_entry.message == "HTTP - 200 OK"

        redis_entry = self._parse_one(
            "2024-06-01 10:00:00.123 | ERROR | Redis - Connection refused", parser
        )
        assert redis_entry is not None
        assert redis_entry.origin == ""
        assert redis_entry.message == "Redis - Connection refused"

        dotted_origin = self._parse_one(
            "2024-06-01 10:00:00.123 | INFO | app.worker - Job started", parser
        )
        assert dotted_origin is not None
        assert dotted_origin.origin == "app.worker"
        assert dotted_origin.message == "Job started"

    def test_iso8601_and_bracketed_timestamp_formats(self):
        parser = LogParser()
        iso_entry = self._parse_one(
            "2024-06-01T10:00:00.123Z WARN High latency detected", parser
        )
        assert iso_entry is not None
        assert iso_entry.timestamp == "2024-06-01T10:00:00.123Z"
        assert iso_entry.level == "WARNING"
        assert iso_entry.message == "High latency detected"

        bracket_entry = self._parse_one(
            "2024-06-01 10:00:00 [AUDIT] Accessed secret key", parser
        )
        assert bracket_entry is not None
        assert bracket_entry.timestamp == "2024-06-01 10:00:00"
        assert bracket_entry.level == "AUDIT"
        assert bracket_entry.message == "Accessed secret key"

    def test_level_only_bracket_format(self):
        entry, is_cont = self._parse_raw("[ERROR] Connection failed")
        assert entry is not None
        assert is_cont is False
        assert entry.timestamp == ""
        assert entry.level == "ERROR"
        assert entry.message == "Connection failed"

    def test_origin_level_without_timestamp_format(self):
        entry, is_cont = self._parse_raw("auth_service - INFO - Origin only")
        assert entry is not None
        assert is_cont is False
        assert entry.timestamp == ""
        assert entry.origin == "auth_service"
        assert entry.level == "INFO"
        assert entry.message == "Origin only"

        empty_msg, empty_cont = self._parse_raw("app.worker - WARNING - ")
        assert empty_msg is not None
        assert empty_cont is False
        assert empty_msg.origin == "app.worker"
        assert empty_msg.level == "WARNING"
        assert empty_msg.message == ""

        # Missing second separator stays a continuation (avoids prose false positives)
        prose, prose_cont = self._parse_raw("status - ERROR")
        assert prose is not None
        assert prose_cont is True
        assert prose.message == "status - ERROR"

    def test_bracketed_non_level_headers_are_continuations(self):
        parser = LogParser()
        proj_entry, proj_cont = self._parse_raw("[project] name = logslate", parser)
        assert proj_entry is not None
        assert proj_cont is True
        assert proj_entry.level == "INFO"
        assert proj_entry.message == "[project] name = logslate"

        default_entry, default_cont = self._parse_raw("[default] timeout=30", parser)
        assert default_entry is not None
        assert default_cont is True

        # Custom levels passed via extra_levels are still recognized in brackets
        custom_entry, custom_cont = self._parse_raw(
            "[AUDIT] Vault accessed", LogParser(extra_levels={"AUDIT"})
        )
        assert custom_entry is not None
        assert custom_cont is False
        assert custom_entry.level == "AUDIT"
        assert custom_entry.message == "Vault accessed"

    def test_extra_levels_recognized_without_delimiters(self):
        level_first = self._parse_one(
            "2024-06-01 10:00:00 - AUDIT - User exported report",
            LogParser(extra_levels={"audit"}),
        )
        assert level_first is not None
        assert level_first.level == "AUDIT"
        assert level_first.origin == ""
        assert level_first.message == "User exported report"

        origin_first = self._parse_one(
            "2024-06-01 10:00:00 - sec.service - AUDIT - Key rotated",
            LogParser(extra_levels={"AUDIT"}),
        )
        assert origin_first is not None
        assert origin_first.level == "AUDIT"
        assert origin_first.origin == "sec.service"
        assert origin_first.message == "Key rotated"

    def test_flat_json_line_and_malformed_json_fallback(self):
        parser = LogParser()
        line = json.dumps(
            {
                "timestamp": "2024-06-01 10:00:00",
                "severity": "warn",
                "logger": "db.pool",
                "message": "Pool nearly exhausted",
            }
        )
        entry, is_cont = self._parse_raw(line, parser)
        assert entry is not None
        assert is_cont is False
        assert entry.timestamp == "2024-06-01 10:00:00"
        assert entry.level == "WARNING"
        assert entry.origin == "db.pool"
        assert entry.message == "Pool nearly exhausted"

        bad_json, bad_cont = self._parse_raw("{not valid json}", parser)
        assert bad_json is not None
        assert bad_cont is True
        assert bad_json.message == "{not valid json}"

    def test_indented_json_line_is_parsed(self):
        entry, is_cont = self._parse_raw(
            '  {"level": "ERROR", "message": "Indented JSON"}  \n'
        )
        assert entry is not None
        assert is_cont is False
        assert entry.level == "ERROR"
        assert entry.message == "Indented JSON"

    def test_loguru_serialized_json_with_and_without_exception(self):
        parser = LogParser()
        plain_payload = json.dumps(
            {
                "text": "2024-06-01 10:00:00 | INFO | app:run:10 - Started\n",
                "record": {
                    "time": {"repr": "2024-06-01 10:00:00.000000+00:00"},
                    "level": {"name": "INFO"},
                    "name": "app",
                    "message": "Started",
                    "exception": None,
                },
            }
        )
        entry = self._parse_one(plain_payload, parser)
        assert entry is not None
        assert entry.timestamp == "2024-06-01 10:00:00.000000+00:00"
        assert entry.level == "INFO"
        assert entry.origin == "app"
        assert entry.message == "Started"

        exc_payload = json.dumps(
            {
                "text": (
                    "2024-06-01 10:00:01 | ERROR | app:calc:20 - Failed\n"
                    "Traceback (most recent call last):\n"
                    "  File 'app.py', line 20, in calc\n"
                    "ZeroDivisionError: division by zero\n"
                ),
                "record": {
                    "time": {"repr": "2024-06-01 10:00:01.000000+00:00"},
                    "level": {"name": "ERROR"},
                    "name": "app",
                    "message": "Failed",
                    "exception": {
                        "type": "ZeroDivisionError",
                        "value": "division by zero",
                    },
                },
            }
        )
        exc_entry = self._parse_one(exc_payload, parser)
        assert exc_entry is not None
        assert exc_entry.level == "ERROR"
        assert "Failed | ZeroDivisionError: division by zero" in exc_entry.message
        assert "Traceback (most recent call last):" in exc_entry.message

    def test_custom_patterns_precedence_and_instance_isolation(self):
        parser_a = LogParser(
            custom_patterns=[
                r"^CUSTOM\s+(?P<level>\w+)\s+\[(?P<origin>[^\]]+)\]\s+(?P<message>.*)$",
            ]
        )
        entry = self._parse_one("CUSTOM ERR [net.io] Socket closed", parser_a)
        assert entry is not None
        assert entry.level == "ERROR"
        assert entry.origin == "net.io"
        assert entry.message == "Socket closed"

        # Earlier custom pattern in sequence takes precedence over later ones
        parser_b = LogParser(
            custom_patterns=[
                re.compile(r"^CUSTOM\s+(?P<level>\w+)\s+(?P<message>.*)$"),
                r"^CUSTOM\s+(?P<level>\w+)\s+\[(?P<origin>[^\]]+)\]\s+(?P<message>.*)$",
            ]
        )
        override = self._parse_one("CUSTOM WARN [net.io] Socket closed", parser_b)
        assert override is not None
        assert override.level == "WARNING"
        assert override.origin == ""
        assert override.message == "[net.io] Socket closed"

        # Separate default LogParser instance has zero leakage from parser_a/parser_b
        default_parser = LogParser()
        fallback, is_cont = self._parse_raw(
            "CUSTOM ERR [net.io] Socket closed", default_parser
        )
        assert fallback is not None
        assert is_cont is True
        assert fallback.level == "INFO"

    def test_unstructured_fallback_preserves_indentation(self):
        entry, is_cont = self._parse_raw("    result = 1 / 0\n")
        assert entry is not None
        assert is_cont is True
        assert entry.message == "    result = 1 / 0"

    @pytest.mark.parametrize(
        ("line", "expected_level"),
        [
            ("2024-06-01 10:00:00 - INFO", "INFO"),
            ("2024-06-01 10:00:00 - ERROR -", "ERROR"),
            ("2024-06-01 10:00:00.123 | WARNING  | app:run:10 -", "WARNING"),
            ("[INFO]", "INFO"),
        ],
    )
    def test_empty_message_structured_lines(self, line: str, expected_level: str):
        entry, is_cont = self._parse_raw(line)
        assert entry is not None
        assert is_cont is False
        assert entry.level == expected_level
        assert entry.message == ""

    def test_parse_lines_streams_and_stitches_continuations(self):
        lines = [
            "=== Banner ===\n",
            "\n",
            "2024-06-01 10:00:00 - ERROR - Crash\n",
            "Traceback (most recent call last):\n",
            "RuntimeError: boom\n",
            "2024-06-01 10:00:01 - INFO - Recovered\n",
        ]
        entries = list(LogParser().parse_lines(lines))
        assert len(entries) == 3
        assert entries[0].level == "INFO"
        assert entries[0].message == "=== Banner ==="
        assert entries[1].level == "ERROR"
        assert entries[1].message == (
            "Crash\nTraceback (most recent call last):\nRuntimeError: boom"
        )
        assert entries[2].level == "INFO"
        assert entries[2].message == "Recovered"

    def test_keep_raw_defaults_false_and_is_opt_in(self):
        """LogParser drops entry.raw by default and preserves it when keep_raw=True."""
        flat_json = json.dumps({"level": "INFO", "message": "Flat"})
        loguru_json = json.dumps(
            {
                "text": "2024-06-01 10:00:00 | INFO | app:run:1 - Hi\n",
                "record": {
                    "time": {"repr": "2024-06-01 10:00:00"},
                    "level": {"name": "INFO"},
                    "name": "app",
                    "message": "Hi",
                    "exception": None,
                },
            }
        )
        lines = [
            "Plain unstructured line\n",
            "2024-06-01 10:00:00 - INFO - Regex line\n",
            flat_json + "\n",
            loguru_json + "\n",
        ]

        # Default: keep_raw=False drops raw across all formats
        default_entries = list(LogParser().parse_lines(lines))
        assert len(default_entries) == 4
        assert all(e.raw is None for e in default_entries)

        # Opt-in: keep_raw=True preserves raw string / parsed JSON dict
        kept_entries = list(LogParser(keep_raw=True).parse_lines(lines))
        assert len(kept_entries) == 4
        assert kept_entries[0].raw == "Plain unstructured line"
        assert kept_entries[1].raw == "2024-06-01 10:00:00 - INFO - Regex line"
        assert kept_entries[2].raw == {"level": "INFO", "message": "Flat"}
        assert isinstance(kept_entries[3].raw, dict)
        assert kept_entries[3].raw["record"]["message"] == "Hi"


class TestLogFileReaderThread:
    """Integration tests for asynchronous LogFileReaderThread file reading."""

    @staticmethod
    def _run_reader(
        qtbot,
        file_path: Path,
        chunk_size: int = 500,
        *,
        parser: LogParser | None = None,
    ) -> tuple[list[list[LogEntry]], list[tuple[int, int, int]], list[int], list[str]]:
        chunks: list[list[LogEntry]] = []
        progress: list[tuple[int, int, int]] = []
        finished: list[int] = []
        errors: list[str] = []

        reader = LogFileReaderThread(file_path, chunk_size=chunk_size, parser=parser)
        reader.chunk_ready.connect(chunks.append)
        reader.progress_updated.connect(lambda n, b, t: progress.append((n, b, t)))
        reader.finished_reading.connect(finished.append)
        reader.error_occurred.connect(errors.append)

        with qtbot.waitSignal(reader.finished, timeout=3000):
            reader.start()

        return chunks, progress, finished, errors

    def test_reads_mixed_formats_and_stitches_tracebacks(self, tmp_path: Path, qtbot):
        log_file = tmp_path / "app.log"
        log_file.write_text(
            "2024-06-01 10:00:00 - INFO - redis: connection refused\n"
            "2024-06-01 10:00:01.123 | ERROR    | app.db:query:14 - Crash\n"
            "Traceback (most recent call last):\n"
            '  File "app/db.py", line 14, in query\n'
            "RuntimeError: boom\n"
            "2024-06-01 10:00:02 - auth - WARNING - Token expiring\n",
            encoding="utf-8",
        )

        chunks, progress, finished, errors = self._run_reader(qtbot, log_file)

        assert errors == []
        assert finished == [3]
        assert len(progress) == 1
        entries = [e for batch in chunks for e in batch]
        assert len(entries) == 3

        assert entries[0].level == "INFO"
        assert entries[0].message == "redis: connection refused"

        assert entries[1].level == "ERROR"
        assert entries[1].origin == "app.db:query:14"
        assert entries[1].message == (
            "Crash\n"
            "Traceback (most recent call last):\n"
            '  File "app/db.py", line 14, in query\n'
            "RuntimeError: boom"
        )

        assert entries[2].level == "WARNING"
        assert entries[2].origin == "auth"
        assert entries[2].message == "Token expiring"

    def test_timestamp_less_bracket_lines_are_not_swallowed(
        self, tmp_path: Path, qtbot
    ):
        log_file = tmp_path / "bracketed.log"
        log_file.write_text(
            "[INFO] Server started\n"
            "[ERROR] Connection failed\n"
            "  detail: socket reset by peer\n"
            "[WARNING] Retrying\n",
            encoding="utf-8",
        )

        chunks, _, finished, errors = self._run_reader(qtbot, log_file)

        assert errors == []
        assert finished == [3]
        entries = [e for batch in chunks for e in batch]
        assert [e.level for e in entries] == ["INFO", "ERROR", "WARNING"]
        assert entries[0].message == "Server started"
        assert entries[1].message == "Connection failed\n  detail: socket reset by peer"
        assert entries[2].message == "Retrying"

    def test_timestamp_less_jsonl_and_custom_pattern_lines_stay_separate(
        self, tmp_path: Path, qtbot
    ):
        jsonl_file = tmp_path / "events.jsonl"
        jsonl_file.write_text(
            json.dumps({"level": "INFO", "message": "First"})
            + "\n"
            + json.dumps({"level": "ERROR", "message": "Second"})
            + "\n",
            encoding="utf-8",
        )

        chunks, _, finished, errors = self._run_reader(qtbot, jsonl_file)
        assert errors == []
        assert finished == [2]
        entries = [e for batch in chunks for e in batch]
        assert [(e.level, e.message) for e in entries] == [
            ("INFO", "First"),
            ("ERROR", "Second"),
        ]

        custom_parser = LogParser(
            custom_patterns=[r"^(?P<level>INFO|ERROR): (?P<message>.*)$"]
        )
        custom_file = tmp_path / "custom.log"
        custom_file.write_text("INFO: Boot\nERROR: Halted\n", encoding="utf-8")

        chunks2, _, finished2, errors2 = self._run_reader(
            qtbot, custom_file, parser=custom_parser
        )
        assert errors2 == []
        assert finished2 == [2]
        entries2 = [e for batch in chunks2 for e in batch]
        assert [(e.level, e.message) for e in entries2] == [
            ("INFO", "Boot"),
            ("ERROR", "Halted"),
        ]

    def test_plain_unstructured_file_keeps_lines_separate(self, tmp_path: Path, qtbot):
        plain_file = tmp_path / "plain.txt"
        plain_file.write_text("Line 1\nLine 2\nLine 3\n", encoding="utf-8")

        chunks, _, finished, errors = self._run_reader(qtbot, plain_file)

        assert errors == []
        assert finished == [3]
        entries = [e for batch in chunks for e in batch]
        assert [e.message for e in entries] == ["Line 1", "Line 2", "Line 3"]

    def test_unstructured_banner_before_structured_error_and_traceback(
        self, tmp_path: Path, qtbot
    ):
        log_file = tmp_path / "banner.log"
        log_file.write_text(
            "=== Worker v1.0 ===\n"
            "Loading configuration...\n"
            "2024-06-01 10:00:00 - ERROR - Startup failed\n"
            "Traceback (most recent call last):\n"
            "ValueError: missing config\n",
            encoding="utf-8",
        )

        chunks, _, finished, errors = self._run_reader(qtbot, log_file)

        assert errors == []
        assert finished == [3]
        entries = [e for batch in chunks for e in batch]
        assert [e.level for e in entries] == ["INFO", "INFO", "ERROR"]
        assert entries[0].message == "=== Worker v1.0 ==="
        assert entries[1].message == "Loading configuration..."
        assert entries[2].message == (
            "Startup failed\n"
            "Traceback (most recent call last):\n"
            "ValueError: missing config"
        )

    def test_bracketed_config_dump_stitches_onto_parent_entry(
        self, tmp_path: Path, qtbot
    ):
        log_file = tmp_path / "toml_dump.log"
        log_file.write_text(
            "2024-06-01 10:00:00 - INFO - Loaded config:\n"
            "[project]\n"
            'name = "logslate"\n'
            "[default]\n"
            "timeout = 30\n",
            encoding="utf-8",
        )

        chunks, _, finished, errors = self._run_reader(qtbot, log_file)
        assert errors == []
        assert finished == [1]
        entries = [e for batch in chunks for e in batch]
        assert len(entries) == 1
        assert entries[0].level == "INFO"
        assert "[project]" in entries[0].message
        assert "[default]" in entries[0].message

    def test_chunked_reading_emits_multiple_batches(self, tmp_path: Path, qtbot):
        log_file = tmp_path / "chunked.log"
        lines = [f"2024-06-01 10:00:{i:02d} - INFO - Event {i}\n" for i in range(25)]
        log_file.write_text("".join(lines), encoding="utf-8")

        chunks, progress, finished, errors = self._run_reader(
            qtbot, log_file, chunk_size=10
        )

        assert errors == []
        assert finished == [25]
        assert [len(batch) for batch in chunks] == [10, 10, 5]
        assert len(progress) == 3
        expected_size = log_file.stat().st_size
        assert all(total == expected_size for _, _, total in progress)
        assert progress[-1] == (25, expected_size, expected_size)

    def test_cancel_stops_reading_and_suppresses_finished_reading(
        self, tmp_path: Path, qtbot
    ):
        log_file = tmp_path / "large.log"
        log_file.write_text(
            "".join(f"2024-06-01 10:00:00 - INFO - Line {i}\n" for i in range(100)),
            encoding="utf-8",
        )

        finished: list[int] = []
        errors: list[str] = []
        reader = LogFileReaderThread(log_file, chunk_size=10)
        reader.finished_reading.connect(finished.append)
        reader.error_occurred.connect(errors.append)
        assert isinstance(reader._cancel_event, threading.Event)
        assert reader._cancel_event.is_set() is False

        # Cancel immediately before starting so run() breaks on the first iteration
        reader.cancel()
        assert reader._cancel_event.is_set() is True
        with qtbot.waitSignal(reader.finished, timeout=3000):
            reader.start()

        assert errors == []
        assert finished == []

    def test_missing_file_and_directory_emit_error_occurred(
        self, tmp_path: Path, qtbot
    ):
        missing = tmp_path / "does_not_exist.log"
        _, _, finished, errors = self._run_reader(qtbot, missing)
        assert finished == []
        assert len(errors) == 1
        assert "not found" in errors[0].lower()

        _, _, finished_dir, errors_dir = self._run_reader(qtbot, tmp_path)
        assert finished_dir == []
        assert len(errors_dir) == 1
        assert "not a regular file" in errors_dir[0].lower()

    def test_blank_lines_inside_file_are_skipped(self, tmp_path: Path, qtbot):
        log_file = tmp_path / "blanks.log"
        log_file.write_text(
            "\n"
            "2024-06-01 10:00:00 - INFO - First\n"
            "   \n"
            "2024-06-01 10:00:01 - WARNING - Second\n"
            "\n",
            encoding="utf-8",
        )

        chunks, _, finished, errors = self._run_reader(qtbot, log_file)

        assert errors == []
        assert finished == [2]
        entries = [e for batch in chunks for e in batch]
        assert [(e.level, e.message) for e in entries] == [
            ("INFO", "First"),
            ("WARNING", "Second"),
        ]

    @pytest.mark.parametrize(
        ("exc_to_raise", "expected_snippet"),
        [
            (PermissionError("denied"), "permission denied"),
            (OSError("disk I/O failure"), "os i/o error"),
        ],
    )
    def test_io_errors_during_open_emit_error_occurred(
        self,
        tmp_path: Path,
        qtbot,
        monkeypatch,
        exc_to_raise: BaseException,
        expected_snippet: str,
    ):
        log_file = tmp_path / "unreadable.log"
        log_file.write_text("2024-06-01 10:00:00 - INFO - Hello\n", encoding="utf-8")

        def _raise_on_open(self, *args, **kwargs):
            raise exc_to_raise

        monkeypatch.setattr(Path, "open", _raise_on_open)

        _, _, finished, errors = self._run_reader(qtbot, log_file)
        assert finished == []
        assert len(errors) == 1
        assert expected_snippet in errors[0].lower()

    def test_unexpected_parser_exception_emits_error_occurred(
        self, tmp_path: Path, qtbot, monkeypatch
    ):
        log_file = tmp_path / "boom.log"
        log_file.write_text("2024-06-01 10:00:00 - INFO - Hello\n", encoding="utf-8")

        def _boom(self, lines):
            raise RuntimeError("parser exploded")

        monkeypatch.setattr(LogParser, "parse_lines", _boom)

        _, _, finished, errors = self._run_reader(qtbot, log_file)
        assert finished == []
        assert len(errors) == 1
        assert "unexpected error" in errors[0].lower()
        assert "parser exploded" in errors[0]

    def test_chunk_size_is_keyword_only(self, tmp_path: Path):
        """Optional chunk_size must be passed by keyword."""
        p = tmp_path / "a.log"
        with pytest.raises(TypeError):
            LogFileReaderThread(p, 100)  # ty: ignore[invalid-argument-type]
        with pytest.raises(TypeError):
            LogFileReaderThread(p, None, 100)  # ty: ignore[too-many-positional-arguments]
