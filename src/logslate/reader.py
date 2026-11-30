"""
Asynchronous chunked log file reader and multi-format log line parser.

This module implements two core components:

- ``LogParser``: A multi-format regex, JSON/NDJSON, and fallback parser that
  converts raw text lines from log files into structured ``LogEntry`` objects.
- ``LogFileReaderThread``: A ``QThread`` worker that reads and parses log files
  in background chunks without blocking the Qt event loop, while stitching
  multi-line continuations (such as Python tracebacks) onto their parent entry.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import ClassVar

from PySide6.QtCore import QObject, QThread, Signal

from .model import LogEntry, LogSeverity


class LogParser:
    """
    Multi-format parser converting raw log lines into ``LogEntry`` objects.

    Lines are evaluated in priority order:

    1. **JSON / NDJSON:** Standard flat JSON objects and Loguru serialized JSON
       lines (``logger.add(..., serialize=True)``).
    2. **User-registered patterns:** Custom regular expressions registered via
       ``register_pattern()`` (most recently registered first).
    3. **Built-in structured patterns:**
       - Loguru pipe format:
         ``YYYY-MM-DD HH:MM:SS.mmm | LEVEL | module:func:line - Message``
       - Level-first timestamped format (including ISO-8601 and bracketed levels):
         ``YYYY-MM-DD HH:MM:SS - LEVEL - Message``,
         ``YYYY-MM-DD HH:MM:SS [LEVEL] Message``,
         ``YYYY-MM-DDTHH:MM:SS.mmmZ LEVEL Message``
       - Origin-first timestamped format (standard Python logging / ``LogExporter``):
         ``YYYY-MM-DD HH:MM:SS,mmm - origin - LEVEL - Message``
       - Bracketed level without timestamp:
         ``[LEVEL] Message``
    4. **Unstructured fallback:** Any other non-blank line becomes an ``INFO``
       entry with an empty timestamp, flagged as a continuation candidate when
       streaming files.

    Notes
    -----
    Custom severity levels registered via ``LogSeverity.register_level()`` are
    automatically recognized by the built-in level-first and origin-first
    patterns on the next parse call, with compiled regexes cached in memory.
    """

    _TIMESTAMP_PATTERN: ClassVar[str] = (
        r"(?P<timestamp>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}"
        r"(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
    )

    _LEVEL_ALIASES: ClassVar[frozenset[str]] = frozenset(
        alias for alias in LogSeverity._ALIASES if isinstance(alias, str)
    )

    # Loguru / pipe-delimited format: "TS | LEVEL | [origin - ]message"
    _PATTERN_LOGURU_PIPE: ClassVar[re.Pattern[str]] = re.compile(
        rf"^{_TIMESTAMP_PATTERN}\s*\|\s*"
        r"(?P<level>[A-Z][A-Z0-9_ ]{1,19}?)\s*\|\s*"
        r"(?:(?P<origin>\S+)\s+-(?:\s+|$))?(?P<message>.*)$",
        re.IGNORECASE,
    )

    # Bracketed level without leading timestamp: "[ERROR] message"
    _PATTERN_LEVEL_ONLY: ClassVar[re.Pattern[str]] = re.compile(
        r"^\[(?P<level>[A-Z_]{3,15})\](?:\s+|$)(?P<message>.*)$",
        re.IGNORECASE,
    )

    # User-registered regex patterns (evaluated before built-in patterns)
    _CUSTOM_PATTERNS: ClassVar[list[re.Pattern[str]]] = []

    # In-memory cache of compiled built-in patterns keyed by LogSeverity levels
    _cached_level_key: ClassVar[frozenset[str]] = frozenset()
    _cached_builtin_patterns: ClassVar[tuple[re.Pattern[str], ...]] = ()

    @classmethod
    def _build_level_first_pattern(cls, levels_alt: str) -> re.Pattern[str]:
        """
        Compile the timestamp + level-first regex pattern.

        Parameters
        ----------
        levels_alt : str
            Pipe-separated regex alternation of recognized severity level names.

        Returns
        -------
        re.Pattern[str]
            Compiled regular expression matching ``TS sep LEVEL sep MSG`` and
            ``TS sep [CUSTOM_LEVEL] sep MSG``.
        """
        return re.compile(
            rf"^{cls._TIMESTAMP_PATTERN}"
            r"(?:\s*[-:|]\s*|\s+)"
            rf"(?P<level>\[[A-Z_]{{3,15}}\]|(?:{levels_alt}))"
            r"(?:\s*[-:|]\s*|\s+|$)"
            r"(?P<message>.*)$",
            re.IGNORECASE,
        )

    @classmethod
    def _build_origin_first_pattern(cls, levels_alt: str) -> re.Pattern[str]:
        """
        Compile the timestamp + origin + level regex pattern.

        Parameters
        ----------
        levels_alt : str
            Pipe-separated regex alternation of recognized severity level names.

        Returns
        -------
        re.Pattern[str]
            Compiled regular expression matching
            ``TS sep ORIGIN (-|:||) LEVEL sep MSG``.
        """
        return re.compile(
            rf"^{cls._TIMESTAMP_PATTERN}"
            r"(?:\s*[-:|]\s*|\s+)"
            r"(?P<origin>[\w.-]+)"
            r"\s*[-:|]\s*"
            rf"(?P<level>\[[A-Z_]{{3,15}}\]|(?:{levels_alt}))"
            r"(?:\s*[-:|]\s*|\s+|$)"
            r"(?P<message>.*)$",
            re.IGNORECASE,
        )

    @classmethod
    def _get_builtin_patterns(cls) -> tuple[re.Pattern[str], ...]:
        """
        Return the ordered tuple of compiled built-in patterns.

        Recompiles and caches the level-aware patterns in memory whenever new
        custom levels have been registered on ``LogSeverity``.

        Returns
        -------
        tuple[re.Pattern[str], ...]
            Built-in regex patterns in evaluation priority order.
        """
        if LogSeverity._COLORS.keys() != cls._cached_level_key:
            all_names = set(LogSeverity._COLORS) | cls._LEVEL_ALIASES
            levels_alt = "|".join(
                re.escape(name) for name in sorted(all_names, key=len, reverse=True)
            )
            cls._cached_builtin_patterns = (
                cls._PATTERN_LOGURU_PIPE,
                cls._build_level_first_pattern(levels_alt),
                cls._build_origin_first_pattern(levels_alt),
                cls._PATTERN_LEVEL_ONLY,
            )
            cls._cached_level_key = frozenset(LogSeverity._COLORS)
        return cls._cached_builtin_patterns

    @classmethod
    def _parse_line_with_kind(cls, line: str) -> tuple[LogEntry | None, bool]:
        """
        Parse a single log line and indicate whether it is a continuation line.

        Parameters
        ----------
        line : str
            Raw line read from a log file (may include trailing line endings).

        Returns
        -------
        entry : LogEntry | None
            Parsed ``LogEntry``, or ``None`` if the line is empty or whitespace.
        is_continuation : bool
            ``True`` only when the line did not match JSON, any custom pattern,
            or any built-in structured pattern and fell back to unstructured text.
        """
        stripped = line.rstrip("\r\n")
        if not stripped.strip():
            return None, False

        json_entry = cls._parse_json_line(stripped)
        if json_entry is not None:
            return json_entry, False

        for pattern in (*cls._CUSTOM_PATTERNS, *cls._get_builtin_patterns()):
            match = pattern.match(stripped)
            if match:
                groups = match.groupdict()
                ts = (groups.get("timestamp") or "").strip()
                origin = (groups.get("origin") or "").strip()
                raw_level = (groups.get("level") or "").strip().strip("[]")
                level = LogSeverity.normalize(raw_level)
                msg = groups.get("message") or ""
                return (
                    LogEntry(
                        timestamp=ts,
                        level=level,
                        message=msg,
                        raw=stripped,
                        origin=origin,
                    ),
                    False,
                )

        # Fallback: unstructured line (e.g., traceback or multi-line continuation)
        return (
            LogEntry(
                timestamp="",
                level=LogSeverity.INFO,
                message=stripped,
                raw=stripped,
            ),
            True,
        )

    @classmethod
    def parse_line(cls, line: str) -> LogEntry | None:
        """
        Parse a single log line into a ``LogEntry``.

        Parameters
        ----------
        line : str
            Raw string line read from a log file.

        Returns
        -------
        LogEntry | None
            Parsed ``LogEntry`` instance, or ``None`` if the line is empty or
            contains only whitespace.
        """
        entry, _ = cls._parse_line_with_kind(line)
        return entry

    @classmethod
    def register_pattern(cls, pattern: str | re.Pattern[str]) -> None:
        """
        Register a custom regex pattern evaluated before built-in patterns.

        Parameters
        ----------
        pattern : str | re.Pattern[str]
            Regular expression containing any subset of the named groups
            ``(?P<timestamp>...)``, ``(?P<level>...)``, ``(?P<origin>...)``,
            and ``(?P<message>...)``. String patterns are compiled with
            ``re.IGNORECASE``.
        """
        compiled = (
            re.compile(pattern, re.IGNORECASE) if isinstance(pattern, str) else pattern
        )
        cls._CUSTOM_PATTERNS.insert(0, compiled)

    @classmethod
    def clear_patterns(cls) -> None:
        """Remove all user-registered custom regex patterns."""
        cls._CUSTOM_PATTERNS.clear()

    @classmethod
    def _parse_json_line(cls, stripped: str) -> LogEntry | None:
        """
        Attempt to parse a JSON / NDJSON log line.

        Supports both flat JSON log objects and Loguru's serialized format
        (``logger.add("file.jsonl", serialize=True)``).

        Parameters
        ----------
        stripped : str
            Single log line with trailing newline characters removed.

        Returns
        -------
        LogEntry | None
            Parsed ``LogEntry`` if ``stripped`` is a valid JSON object, or
            ``None`` otherwise.
        """
        if not (stripped.startswith("{") and stripped.endswith("}")):
            return None
        try:
            data = json.loads(stripped)
        except json.JSONDecodeError:
            return None

        # Support Loguru's `logger.add("file.jsonl", serialize=True)` structure
        if "record" in data and isinstance(data["record"], dict):
            rec = data["record"]
            time_val = rec.get("time", {})
            lvl_val = rec.get("level", {})
            msg = str(rec.get("message") or "")

            exc = rec.get("exception")
            if isinstance(exc, dict) and exc.get("type"):
                raw_text = str(data.get("text") or "")
                msg = f"{msg} | {exc.get('type')}: {exc.get('value')}"
                if "\n" in raw_text:
                    traceback_str = raw_text.split("\n", 1)[1].rstrip()
                    msg = f"{msg}\n{traceback_str}"

            return LogEntry(
                timestamp=str(
                    time_val.get("repr", "") if isinstance(time_val, dict) else time_val
                ),
                level=LogSeverity.normalize(
                    lvl_val.get("name", "INFO")
                    if isinstance(lvl_val, dict)
                    else lvl_val
                ),
                origin=str(rec.get("name") or ""),
                message=msg,
                raw=data,
            )

        # Standard flat JSON log dictionary -> reuse LogEntry.from_object(dict)
        entry = LogEntry.from_object(data)
        entry.level = LogSeverity.normalize(entry.level)
        return entry


class LogFileReaderThread(QThread):
    """
    Background worker thread for reading and parsing historical log files.

    Reads files asynchronously in fixed-size entry chunks and emits signals
    back to the UI thread, keeping the Qt event loop responsive on large files.

    Attributes
    ----------
    chunk_ready : Signal(list)
        Emitted periodically with a ``list[LogEntry]`` batch.
    progress_updated : Signal(int, int)
        Emitted with ``(lines_read, total_bytes_read)`` after each chunk.
    finished_reading : Signal(int)
        Emitted when reading completes with the total number of entries parsed.
    error_occurred : Signal(str)
        Emitted with a descriptive error message when file I/O or parsing fails.
    """

    chunk_ready = Signal(list)
    progress_updated = Signal(int, int)
    finished_reading = Signal(int)
    error_occurred = Signal(str)

    def __init__(
        self,
        file_path: str | Path,
        chunk_size: int = 500,
        parent: QObject | None = None,
    ) -> None:
        """
        Initialize the log file reader thread.

        Parameters
        ----------
        file_path : str | Path
            Absolute or relative path to the log file to read.
        chunk_size : int, default=500
            Maximum number of entries emitted per ``chunk_ready`` signal
            (clamped to a minimum of ``10``).
        parent : QObject | None, optional
            Optional Qt parent object.
        """
        super().__init__(parent)
        self._file_path = Path(file_path)
        self._chunk_size = max(10, chunk_size)
        self._is_cancelled = False

    def cancel(self) -> None:
        """
        Request early cancellation of the background file read.

        Sets both the internal cancellation flag (for pre-start cancellation)
        and Qt's thread-safe interruption flag via ``requestInterruption()``.
        """
        self._is_cancelled = True
        self.requestInterruption()

    def _should_stop(self) -> bool:
        """Return whether cancellation or Qt thread interruption was requested."""
        return self._is_cancelled or self.isInterruptionRequested()

    def run(self) -> None:
        """
        Read, parse, and emit log entries from disk on the worker thread.

        Multi-line unstructured continuations (such as Python tracebacks) are
        stitched onto the preceding structured entry, while consecutive
        structured entries without timestamps and plain unstructured files
        remain distinct entries.
        """
        if not self._file_path.exists():
            self.error_occurred.emit(
                f"File not found: '{self._file_path}' does not exist."
            )
            return

        if not self._file_path.is_file():
            self.error_occurred.emit(
                f"Invalid path: '{self._file_path}' is not a regular file."
            )
            return

        total_bytes_read = 0
        lines_read = 0
        total_entries = 0
        chunk: list[LogEntry] = []
        current_entry: LogEntry | None = None
        current_is_structured = False

        try:
            with self._file_path.open(
                "r", encoding="utf-8", errors="replace"
            ) as file_handle:
                for line in file_handle:
                    if self._should_stop():
                        break

                    lines_read += 1
                    total_bytes_read += len(line.encode("utf-8", errors="replace"))

                    entry, is_continuation = LogParser._parse_line_with_kind(line)
                    if entry is None:
                        continue

                    # Stitch unstructured continuations onto a structured parent entry
                    if (
                        is_continuation
                        and current_entry is not None
                        and current_is_structured
                    ):
                        current_entry.message += "\n" + entry.message
                    else:
                        if current_entry is not None:
                            chunk.append(current_entry)
                            total_entries += 1
                            if len(chunk) >= self._chunk_size:
                                self.chunk_ready.emit(list(chunk))
                                self.progress_updated.emit(lines_read, total_bytes_read)
                                chunk.clear()

                        current_entry = entry
                        current_is_structured = not is_continuation

                # Append any remaining final entry
                if current_entry is not None and not self._should_stop():
                    chunk.append(current_entry)
                    total_entries += 1

                # Emit final chunk if non-empty
                if chunk and not self._should_stop():
                    self.chunk_ready.emit(list(chunk))
                    self.progress_updated.emit(lines_read, total_bytes_read)
                    chunk.clear()

        except PermissionError:
            self.error_occurred.emit(
                f"Permission denied while reading: '{self._file_path}'"
            )
            return
        except OSError as exc:
            self.error_occurred.emit(f"OS I/O error reading '{self._file_path}': {exc}")
            return
        except Exception as exc:
            self.error_occurred.emit(
                f"Unexpected error parsing '{self._file_path}': {exc}"
            )
            return

        if not self._should_stop():
            self.finished_reading.emit(total_entries)
