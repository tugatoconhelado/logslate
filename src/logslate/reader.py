"""
Asynchronous chunked log file reader thread.

Provides ``LogFileReaderThread``, a ``QThread`` worker that streams log files
through ``LogParser`` in background chunks without blocking the Qt event loop.
"""

from __future__ import annotations

import io
import threading
from collections.abc import Iterator
from pathlib import Path

from PySide6.QtCore import QObject, QThread, Signal

from .parser import LogParser
from .types import LogEntry


class LogFileReaderThread(QThread):
    """
    Background worker thread for reading and parsing historical log files.

    Reads files asynchronously in fixed-size entry chunks and emits signals
    back to the UI thread, keeping the Qt event loop responsive on large files.

    Attributes
    ----------
    chunk_ready : Signal(list)
        Emitted periodically with a ``list[LogEntry]`` batch.
    progress_updated : Signal(int, int, int)
        Emitted with ``(lines_read, bytes_read, total_bytes)`` after each chunk.
    finished_reading : Signal(int)
        Emitted when reading completes with the total number of entries parsed.
    error_occurred : Signal(str)
        Emitted with a descriptive error message when file I/O or parsing fails.
    """

    chunk_ready = Signal(list)
    progress_updated = Signal(int, int, int)
    finished_reading = Signal(int)
    error_occurred = Signal(str)

    def __init__(
        self,
        file_path: str | Path,
        parent: QObject | None = None,
        *,
        chunk_size: int = 500,
        parser: LogParser | None = None,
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
        parser : LogParser | None, optional
            Optional ``LogParser`` instance used to parse lines. Defaults to a
            standard ``LogParser()`` when ``None``.
        """
        super().__init__(parent)
        self._file_path = Path(file_path)
        self._chunk_size = max(10, chunk_size)
        self._cancel_event = threading.Event()
        self._parser: LogParser = parser if parser is not None else LogParser()

    def cancel(self) -> None:
        """
        Request early cancellation of the background file read.

        Sets both the internal cancellation flag (for pre-start cancellation)
        and Qt's thread-safe interruption flag via ``requestInterruption()``.
        """
        self._cancel_event.set()
        self.requestInterruption()

    def _should_stop(self) -> bool:
        """Return whether cancellation or Qt thread interruption was requested."""
        return self._cancel_event.is_set() or self.isInterruptionRequested()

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

        lines_read = 0
        total_entries = 0
        chunk: list[LogEntry] = []

        try:
            file_size = self._file_path.stat().st_size
            with self._file_path.open(
                "r", encoding="utf-8", errors="replace"
            ) as file_handle:
                buf = file_handle.buffer
                bytes_pos = (
                    buf.tell if isinstance(buf, io.BufferedIOBase) else (lambda: 0)
                )

                def _iter_lines() -> Iterator[str]:
                    nonlocal lines_read
                    for line in file_handle:
                        if self._should_stop():
                            break
                        lines_read += 1
                        yield line

                for entry in self._parser.parse_lines(_iter_lines()):
                    if self._should_stop():
                        break
                    chunk.append(entry)
                    total_entries += 1
                    if len(chunk) >= self._chunk_size:
                        self.chunk_ready.emit(list(chunk))
                        self.progress_updated.emit(lines_read, bytes_pos(), file_size)
                        chunk.clear()

                # Emit final chunk if non-empty
                if chunk and not self._should_stop():
                    self.chunk_ready.emit(list(chunk))
                    self.progress_updated.emit(lines_read, bytes_pos(), file_size)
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
