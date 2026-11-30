# Log Viewer & Navigator

A modular log viewer and navigator component
implemented in Python using **PySide6**. Designed by Principal Python & PySide
GUI architectural standards, it runs seamlessly as an **independent standalone
desktop application** or can be dropped into an existing PySide6 application
layout as a standard `QWidget` with zero layout margin conflicts.

---

## Key Features

### 1. Unified Input Pipeline

- **Standard Python `logging` (`QtLogHandler`)**: Thread-safe `logging.Handler`
  that forwards `LogRecord` objects (including formatted exception tracebacks)
  into the Qt event loop.
- **Loguru Integration (`QtLoguruSink`)**: Custom sink for
  `loguru.logger.add(...)` supporting custom levels, origins, and exception
  tracebacks.
- **Direct Signal Ingestion (`viewer.log_received`)**: Accepts
  `logging.LogRecord`, Loguru `Message`, `dict`, `LogEntry`, or raw `str`
  objects from any background thread.
- **Async File Loader (`LogFileReaderThread` & `LogParser`)**: Background
  `QThread` reader for `.log`, `.txt`, and `.jsonl` (NDJSON / Loguru
  serialized) files with multi-line stack trace stitching and custom regex
  pattern registration.

### 2. High-Throughput Architecture & Memory Safety

- **Virtual `LogTableModel` (`QAbstractTableModel`)**: Stores lightweight
  `LogEntry` dataclasses in a bounded ring buffer (`max_entries`, default
  `10,000`) with `O(1)` fixed `24px` row heights and lazy cell evaluation.
- **60 FPS UI Coalescing & Debounced Search**: Buffers high-frequency live
  logs into `16ms` batch flushes and debounces regex search input (`150ms`)
  compiled via Python's `re` engine.
- **Zero Frame-Reference Leaks**: Formats exception tracebacks at ingestion
  time and drops raw `tb_frame` references so local variables in worker threads
  are garbage-collected immediately.

### 3. Interactive Navigation & Workbench UX

- **Sidebar Level & Origin Tree (`LogMetricsModel`)**: Real-time counters and
  tri-state checkboxes to filter by severity (`TOTAL` -> `TRACE`...`CRITICAL` +
  custom levels) and logger/module origin (`ORIGINS` -> per-module checkboxes).
- **Inline Row Expansion**: Double-click any multi-line traceback or long
  single-line log to toggle full word-wrapped row height.
- **Smart Auto-Scroll**: Automatically pauses `Auto-scroll` when scrolling up
  to inspect older logs and resumes when scrolling back to the bottom.
- **Export & Clipboard**: Right-click context menu and `Ctrl+C` shortcut to
  copy messages/rows or export selected rows to `.log`, `.txt`, `.jsonl`, or
  `.csv` via `LogExporter`.
- **Host App Integration**: Configurable toolbar/sidebar visibility flags,
  `alert_logged` signal on `ERROR`/`CRITICAL` events, and `add_marker()` for
  visual dividers.

---

## Quickstart

### Run Standalone Demo

You can launch the component as an independent application with a live
simulation stream:

```bash
uv run python -m logslate

# Execute via module flag
python -m logslate
```

### Embedding in a Host PySide6 Application

```python
import logging
from loguru import logger
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QDockWidget, QMainWindow
from logslate import LogViewerWidget, QtLogHandler, QtLoguruSink, LogSeverity


class WorkbenchWindow(QMainWindow):
    def __init__(self):
        super().__init__()

        # 1. Create and configure the embedded LogViewerWidget
        self.log_viewer = LogViewerWidget(
            max_entries=25_000,
            show_open_button=False,  # Hide file open button in embedded mode
            show_sidebar=True,
        )

        # 2. Place inside a bottom QDockWidget
        log_dock = QDockWidget("System Logs", self)
        log_dock.setWidget(self.log_viewer)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, log_dock)

        # 3. Connect standard Python logging (or Loguru)
        qt_handler = QtLogHandler(self.log_viewer.log_received)
        logging.getLogger().addHandler(qt_handler)

        # Or with Loguru:
        logger.add(QtLoguruSink(self.log_viewer.log_received), level="TRACE")

        # 4. Optional: Listen for background ERROR / CRITICAL alerts
        self.log_viewer.alert_logged.connect(
            lambda entry: log_dock.setWindowTitle(f"System Logs (⚠ {entry.level})")
        )

        # 5. Optional: Insert visual markers
        self.log_viewer.add_marker("Session #1 Started")
```

### Customizing severity colors, custom levels, and file regex patterns

```python
from logslate import LogColors, LogParser, LogViewerWidget

# Configure built-in light/dark palettes, partial overrides, or custom levels
viewer = LogViewerWidget(colors=LogColors(error="#dc2626", extra={"AUDIT": "#cba6f7"}))

# Or push a new palette at runtime (also works as a Qt slot)
viewer.set_colors(LogColors.light())

# Register a custom log file regex pattern for LogFileReaderThread
LogParser.register_pattern(
    r"^(?P<timestamp>\S+)\s+(?P<origin>\S+)\s+(?P<level>\w+):\s+(?P<message>.*)$"
)
```

---

## Running Unit Tests

The package includes a comprehensive automated test suite (`pytest` + `pytest-qt`):

```bash
uv run pytest -v
```
