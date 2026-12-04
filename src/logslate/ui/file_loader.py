"""Controller managing asynchronous log file validation and reader thread lifecycle."""

from __future__ import annotations

from collections.abc import Callable
from functools import partial
from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from ..parser import LogParser
from ..reader import LogFileReaderThread
from ..types import LogEntry

_orphaned_threads: set[LogFileReaderThread] = set()


class _FileLoadController(QObject):
    """
    Manage path validation and ``LogFileReaderThread`` lifecycle for the viewer.

    Validates target paths synchronously before spawning a background reader,
    handles cancellation and signal disconnection on stop/restart, and clears
    the internal thread reference safely upon completion or error.

    Attributes
    ----------
    load_started : Signal(str)
        Emitted with the validated file path string before reading begins.
    chunk_ready : Signal(list)
        Emitted with each parsed chunk of ``LogEntry`` objects.
    progress_updated : Signal(int, int, int)
        Emitted with ``(lines_read, bytes_read, total_bytes)`` progress updates.
    progress_message : Signal(str)
        Emitted with a formatted human-readable progress string for status bars.
    load_completed : Signal(int)
        Emitted with the total number of parsed entries when reading completes.
    load_error : Signal(str)
        Emitted with an error message on read error.
    validation_error: Signal(str)
        Emitted for synchronous path validation errors.
    """

    load_started = Signal(str)
    chunk_ready = Signal(list)
    progress_updated = Signal(int, int, int)
    progress_message = Signal(str)
    load_completed = Signal(int)
    load_error = Signal(str)
    validation_error = Signal(str)

    def __init__(
        self,
        parent: QObject | None = None,
        *,
        chunk_size: int = 500,
    ) -> None:
        """
        Initialize the file-load controller.

        Parameters
        ----------
        parent : QObject | None, optional
            Parent ``QObject``, by default ``None``.
        chunk_size : int, default=500
            Number of parsed log entries emitted per ``chunk_ready`` batch.
        """
        super().__init__(parent)
        self._reader_thread: LogFileReaderThread | None = None
        self._chunk_size: int = chunk_size

    @property
    def is_loading(self) -> bool:
        """Return ``True`` when a background reader thread is currently active."""
        return self._reader_thread is not None

    def load(
        self,
        file_path: str | Path,
        *,
        parser: LogParser | None = None,
        before_start: Callable[[], None] | None = None,
    ) -> bool:
        """
        Validate ``file_path`` and start asynchronous background reading.

        Any in-progress reader thread is cancelled first. If ``file_path`` does
        not exist or is not a regular file, ``validation_error`` is emitted
        synchronously and ``before_start`` is not called.

        Parameters
        ----------
        file_path : str | Path
            Path to the ``.log``, ``.txt``, or ``.jsonl`` file to load.
        parser : LogParser | None, optional
            Optional ``LogParser`` instance forwarded to
            ``LogFileReaderThread``.
        before_start : Callable[[], None] | None, optional
            Optional callback invoked after path validation and prior-thread
            cancellation, immediately before emitting ``load_started`` (e.g.,
            clearing existing viewer entries).

        Returns
        -------
        bool
            ``True`` if validation succeeded and background reading started,
            ``False`` otherwise.
        """
        path_obj = Path(file_path)
        if not path_obj.exists():
            msg = f"File {file_path} not found."
            self.validation_error.emit(msg)
            return False

        if not path_obj.is_file():
            msg = f"Invalid path: '{file_path}' is not a regular file."
            self.validation_error.emit(msg)
            return False

        self.stop()

        if before_start is not None:
            before_start()

        self.load_started.emit(str(path_obj))

        thread = LogFileReaderThread(
            path_obj,
            chunk_size=self._chunk_size,
            parent=self,
            parser=parser,
        )
        self._reader_thread = thread

        thread.chunk_ready.connect(self._on_chunk_ready)
        thread.progress_updated.connect(self._on_thread_progress)
        thread.finished_reading.connect(self._on_thread_finished)
        thread.error_occurred.connect(self._on_thread_error)
        thread.finished.connect(thread.deleteLater)
        thread.start()

        return True

    @Slot()
    def stop(self) -> None:
        """Disconnect signals and cleanly cancel any active reader thread."""
        if self._reader_thread is None:
            return

        thread = self._reader_thread
        self._reader_thread = None

        try:
            thread.chunk_ready.disconnect(self._on_chunk_ready)
            thread.progress_updated.disconnect(self._on_thread_progress)
            thread.finished_reading.disconnect(self._on_thread_finished)
            thread.error_occurred.disconnect(self._on_thread_error)
        except RuntimeError:
            pass

        try:
            if thread.isRunning():
                thread.cancel()
                if not thread.wait(2000):
                    thread.setParent(None)
                    _orphaned_threads.add(thread)
                    thread.finished.connect(partial(_orphaned_threads.discard, thread))
                    if not thread.isRunning():
                        _orphaned_threads.discard(thread)
        except RuntimeError:
            pass

    # =========================================================================
    # Internal thread forwarding slots
    # =========================================================================

    @Slot(list)
    def _on_chunk_ready(self, entries: list[LogEntry]) -> None:
        """Forward a parsed chunk from the currently active reader thread."""
        if self.sender() is not self._reader_thread:
            return
        self.chunk_ready.emit(entries)

    @Slot(int, int, int)
    def _on_thread_progress(
        self, lines_read: int, bytes_read: int, total_bytes: int
    ) -> None:
        """Forward raw and formatted progress updates from the active reader thread."""
        if self.sender() is not self._reader_thread:
            return
        self.progress_updated.emit(lines_read, bytes_read, total_bytes)
        kb = bytes_read / 1024.0
        if total_bytes > 0:
            pct = min(100, int(bytes_read * 100 / total_bytes))
            self.progress_message.emit(
                f"Loading file... {pct}% ({lines_read:,} lines, {kb:,.1f} KB)"
            )
        else:
            self.progress_message.emit(
                f"Loading file... ({lines_read:,} lines, {kb:,.1f} KB)"
            )

    @Slot(int)
    def _on_thread_finished(self, total_entries: int) -> None:
        """Clear the thread reference when it completes and emit ``load_completed``."""
        if self.sender() is not self._reader_thread:
            return
        self._reader_thread = None
        self.load_completed.emit(total_entries)

    @Slot(str)
    def _on_thread_error(self, err_msg: str) -> None:
        """Clear the thread reference on failure and emit ``load_error``."""
        if self.sender() is not self._reader_thread:
            return
        self._reader_thread = None
        self.load_error.emit(err_msg)
