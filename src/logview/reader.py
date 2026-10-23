"""
reader.py - Asynchronous chunked log file reader and parser.

This module implements:
    1. LogParser: A robust regex and fallback parser that converts raw text lines
       from historical log files into structured LogEntry objects, with support
       for multi-line stack traces.
    2. LogFileReaderThread: A QThread subclass that reads and parses .log files
       in background chunks without blocking the main Qt event loop.
"""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from .model import LogEntry, LogSeverity


class LogParser:
    """
    Robust log line parser supporting multiple common log formats.

    Recognized Formats:
        1. 'YYYY-MM-DD HH:MM:SS,mmm - LEVEL - Message' (Standard Python logging)
        2. 'YYYY-MM-DD HH:MM:SS [LEVEL] Message'
        3. 'YYYY-MM-DDTHH:MM:SS.mmmZ LEVEL Message' (ISO-8601)
        4. Fallback: extracts leading timestamp if present, otherwise defaults to
           INFO level and treats the line as a message.
    """

    # Primary regex: matches standard date/time, optional
    # separator, level, origin, and message
    _PATTERN_STANDARD = re.compile(
        r"^(?P<timestamp>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
        r"\s*(?:[-:|]\s*|\s+)"
        r"(?:(?P<origin>[\w.-]+)\s+[-:|]\s+)?"
        r"\[?(?P<level>[A-Z_]{3,15})\]?"
        r"(?:\s*[-:|]\s*|\s+)"
        r"(?P<message>.*)$",
        re.IGNORECASE,
    )

    # Secondary regex: bracketed level without leading timestamp
    _PATTERN_LEVEL_ONLY = re.compile(
        r"^\[(?P<level>[A-Z_]{3,15})\]\s+(?P<message>.*)$",
        re.IGNORECASE,
    )

    @classmethod
    def parse_line(cls, line: str) -> LogEntry | None:
        """
        Parse a single log line into a LogEntry.

        Parameters
        ----------
        line : str
            A string line read from a log file.

        Returns
        -------
        LogEntry | None
            LogEntry instance, or None if line is empty/whitespace.
        """
        stripped = line.rstrip("\r\n")
        if not stripped:
            return None

        # Attempt standard timestamp + level pattern
        match = cls._PATTERN_STANDARD.match(stripped)
        if match:
            ts = match.group("timestamp").strip()
            origin = (match.group("origin") or "").strip()
            level = LogSeverity.normalize(match.group("level"))
            msg = match.group("message")
            return LogEntry(
                timestamp=ts,
                level=level,
                message=msg,
                raw=stripped,
                origin=origin,
            )

        # Attempt level-only bracket pattern
        match_lvl = cls._PATTERN_LEVEL_ONLY.match(stripped)
        if match_lvl:
            level = LogSeverity.normalize(match_lvl.group("level"))
            msg = match_lvl.group("message")
            return LogEntry(
                timestamp="", level=level, message=msg, raw=stripped
            )

        # Fallback: Treat as unstructured line (e.g. continuation or custom format)
        return LogEntry(
            timestamp="",
            level=LogSeverity.INFO,
            message=stripped,
            raw=stripped,
        )


class LogFileReaderThread(QThread):
    """
    Background worker thread for reading and parsing historical log files.

    Reads files asynchronously in chunks and emits signals to the UI thread,
    ensuring zero UI freezing even for multi-megabyte log files.

    Signals
    -------
    chunk_ready(list)
        Emitted periodically with a list of parsed LogEntry items.
    progress_updated(int, int)
        Emitted as (lines_read, total_bytes_read).
    finished_reading(int)
        Emitted when file reading finishes with total count.
    error_occurred(str)
        Emitted with a descriptive error if an I/O exception occurs.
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
            Absolute or relative path to the file to read.
        chunk_size : int, default=500
            Maximum number of entries to emit per chunk_ready signal.
        parent : QThread | None, optional
            Optional QObject parent.
        """
        super().__init__(parent)
        self._file_path = Path(file_path)
        self._chunk_size = max(10, chunk_size)
        self._is_cancelled = False

    def cancel(self) -> None:
        """Request early cancellation of the file reader thread."""
        self._is_cancelled = True

    def run(self) -> None:
        """
        Execute file reading and parsing in the background thread.

        Includes comprehensive exception handling for I/O and decoding errors.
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

        try:
            with self._file_path.open(
                "r", encoding="utf-8", errors="replace"
            ) as file_handle:
                for line in file_handle:
                    if self._is_cancelled:
                        break

                    lines_read += 1
                    total_bytes_read += len(
                        line.encode("utf-8", errors="replace")
                    )

                    entry = LogParser.parse_line(line)
                    if entry is None:
                        continue

                    # Handle multi-line continuation (e.g. Python tracebacks)
                    if not entry.timestamp and current_entry is not None:
                        current_entry.message += "\n" + entry.message
                    else:
                        if current_entry is not None:
                            chunk.append(current_entry)
                            total_entries += 1
                            if len(chunk) >= self._chunk_size:
                                self.chunk_ready.emit(list(chunk))
                                self.progress_updated.emit(
                                    lines_read, total_bytes_read
                                )
                                chunk.clear()

                        current_entry = entry

                # Append any remaining final entry
                if current_entry is not None and not self._is_cancelled:
                    chunk.append(current_entry)
                    total_entries += 1

                # Emit final chunk if non-empty
                if chunk and not self._is_cancelled:
                    self.chunk_ready.emit(list(chunk))
                    self.progress_updated.emit(lines_read, total_bytes_read)
                    chunk.clear()

        except FileNotFoundError:
            self.error_occurred.emit(
                f"File not found error while opening: '{self._file_path}'"
            )
            return
        except PermissionError:
            self.error_occurred.emit(
                f"Permission denied while reading: '{self._file_path}'"
            )
            return
        except UnicodeError as exc:
            self.error_occurred.emit(
                f"Encoding error while reading '{self._file_path}': {exc}"
            )
            return
        except OSError as exc:
            self.error_occurred.emit(
                f"OS I/O error reading '{self._file_path}': {exc}"
            )
            return
        except Exception as exc:  # noqa: BLE001
            self.error_occurred.emit(
                f"Unexpected error parsing '{self._file_path}': {exc}"
            )
            return

        if not self._is_cancelled:
            self.finished_reading.emit(total_entries)
