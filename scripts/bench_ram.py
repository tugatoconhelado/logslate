"""Quick standalone RAM benchmark for LogViewerWidget (Python heap + process RSS)."""

from __future__ import annotations

import gc
import resource
import sys
import tracemalloc

from PySide6.QtWidgets import QApplication

from logslate import LogEntry, LogViewerWidget


def _rss_mb() -> float:
    """Return process peak RSS in MiB (bytes on macOS, KiB on Linux)."""
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    divisor = (1024 * 1024) if sys.platform == "darwin" else 1024
    return rss / divisor


def _snapshot(label: str) -> None:
    """Force GC and print current Python heap, peak heap, and max process RSS."""
    gc.collect()
    current, peak = tracemalloc.get_traced_memory()
    print(
        f"{label:<36} | "
        f"Py cur: {current / (1024 * 1024):5.2f} MB | "
        f"Py peak: {peak / (1024 * 1024):5.2f} MB | "
        f"RSS max: {_rss_mb():6.1f} MB"
    )


def main() -> None:
    """Run the LogViewerWidget memory benchmark across 30,000 log entries."""
    app = QApplication(sys.argv[:1])
    tracemalloc.start()
    _snapshot("1. Baseline (QApplication)")

    viewer = LogViewerWidget()
    _snapshot("2. Empty LogViewerWidget")

    # Fill to capacity (10,000 entries, including some multi-line tracebacks)
    for i in range(10_000):
        msg = (
            f"Crash #{i}\nTraceback:\n  File 'app.py', line {i}\nRuntimeError: boom"
            if i % 20 == 0
            else f"Processed request #{i} in 12.4ms (status=200)"
        )
        viewer.handle_log(
            LogEntry(
                timestamp="2026-12-04 09:00:00.123",
                level="ERROR" if i % 20 == 0 else "INFO",
                origin=f"svc_{i % 8}",
                message=msg,
            )
        )
    viewer.flush_pending_logs()
    app.processEvents()
    _snapshot("3. After 10,000 entries (full)")

    # Stream another 20,000 entries to exercise steady-state ring-buffer eviction
    for batch_num in range(40):
        for i in range(500):
            idx = 10_000 + batch_num * 500 + i
            viewer.handle_log(
                LogEntry(
                    timestamp="2026-12-04 09:01:00.000",
                    level="INFO",
                    origin=f"svc_{idx % 8}",
                    message=f"Streaming event #{idx}",
                )
            )
        viewer.flush_pending_logs()
    app.processEvents()
    _snapshot("4. After +20,000 evicted entries")

    viewer.clear_table()
    app.processEvents()
    _snapshot("5. After clear_table()")

    viewer.shutdown()
    tracemalloc.stop()


if __name__ == "__main__":
    main()
