"""Serialization and file export utilities for LogEntry collections."""

from __future__ import annotations

import csv
import json
from collections.abc import Sequence
from pathlib import Path

from .models import LogTableModel
from .types import LogEntry


class LogExporter:
    """Utility for exporting LogEntry sequences to .log, .txt, .jsonl, or .csv."""

    FILE_DIALOG_FILTER = (
        "Log Files (*.log *.txt);;"
        "JSON Lines (*.jsonl);;"
        "CSV Files (*.csv);;"
        "All Files (*)"
    )

    @classmethod
    def export(cls, entries: Sequence[LogEntry], file_path: str | Path) -> int:
        """
        Write a sequence of LogEntry objects to disk, inferring format from suffix.

        Parameters
        ----------
        entries : Sequence[LogEntry]
            The log entries to write.
        file_path : str | Path
            Destination path (.log, .txt, .jsonl, or .csv).

        Returns
        -------
        int
            Number of entries written.
        """
        if not entries:
            return 0

        path_obj = Path(file_path)
        suffix = path_obj.suffix.lower()

        if suffix == ".jsonl":
            cls._write_jsonl(entries, path_obj)
        elif suffix == ".csv":
            cls._write_csv(entries, path_obj)
        else:
            cls._write_text(entries, path_obj)

        return len(entries)

    @staticmethod
    def format_text_line(entry: LogEntry) -> str:
        """
        Format a single ``LogEntry`` as a standard plain-text log line.

        Parameters
        ----------
        entry : LogEntry
            Log entry to serialize.

        Returns
        -------
        str
            Formatted plain-text line ending with a newline character.
        """
        if entry.timestamp and entry.origin:
            return (
                f"{entry.timestamp} - {entry.origin} - "
                f"{entry.level} - {entry.message}\n"
            )
        if entry.timestamp:
            return f"{entry.timestamp} - {entry.level} - {entry.message}\n"
        if entry.origin:
            return f"{entry.origin} - {entry.level} - {entry.message}\n"
        return f"[{entry.level}] {entry.message}\n"

    @classmethod
    def _write_text(cls, entries: Sequence[LogEntry], path_obj: Path) -> None:
        with path_obj.open("w", encoding="utf-8") as fh:
            for entry in entries:
                fh.write(cls.format_text_line(entry))

    @staticmethod
    def _write_jsonl(entries: Sequence[LogEntry], path_obj: Path) -> None:
        with path_obj.open("w", encoding="utf-8") as fh:
            for entry in entries:
                record = {
                    "timestamp": entry.timestamp,
                    "level": entry.level,
                    "origin": entry.origin,
                    "message": entry.message,
                }
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")

    @staticmethod
    def _write_csv(entries: Sequence[LogEntry], path_obj: Path) -> None:
        with path_obj.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.writer(fh)
            writer.writerow(LogTableModel.HEADERS)
            for entry in entries:
                writer.writerow(
                    [
                        entry.timestamp,
                        entry.level,
                        entry.origin,
                        entry.message,
                    ]
                )
