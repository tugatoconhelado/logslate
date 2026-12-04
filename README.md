# LogSlate

A modular, high-throughput **PySide6** log viewer and navigator component. Run
it as a standalone desktop log inspector via the `logslate` CLI, or embed
`LogViewerWidget` directly into any PySide6 `QMainWindow`, `QDockWidget`, or
layout with zero outer margin conflicts.

<!-- Screenshot placeholder: add docs/screenshot.png and uncomment for GitHub + PyPI
![LogSlate Screenshot](https://raw.githubusercontent.com/tugatoconhelado/logslate/main/docs/screenshot.png)
-->

---

## Installation

```bash
# Core package (PySide6 + standard library logging)
pip install logslate

# With optional Loguru extra
pip install "logslate[loguru]"

# Or with uv
uv add logslate
```

Requires **Python 3.11+** and **PySide6 6.6+**.

---

## Key Features

### Unified Input Pipeline

- **Standard Python `logging` (`QtLogHandler`)**: Thread-safe `logging.Handler`
  that forwards `LogRecord` objects (including formatted exception tracebacks)
  into the Qt event loop with re-entrancy protection.
- **Loguru Integration (`QtLoguruSink`)**: Callable sink for
  `loguru.logger.add(...)` supporting custom levels, origins, and exception
  tracebacks with zero hard runtime dependency on `loguru`.
- **Direct Signal Ingestion (`viewer.log_received`)**: Accepts
  `logging.LogRecord`, Loguru `Message`, `dict` / `Mapping`, `LogEntry`, or raw
  `str` objects safely across threads.
- **Async File Loader (`LogFileReaderThread` & `LogParser`)**: Background
  `QThread` chunked reader for `.log`, `.txt`, and `.jsonl` (NDJSON and Loguru
  serialized) files with multi-line stack trace stitching, Loguru/stdlib/ISO-8601
  detection, and custom regex pattern registration.

### High-Throughput Architecture & Memory Safety

- **Virtual `LogTableModel` (`QAbstractTableModel`)**: Stores slotted
  `LogEntry` dataclasses in a bounded ring buffer (`max_entries`, default
  `10,000`) with DPI-aware fixed row heights and lazy cell evaluation.
- **60 FPS UI Coalescing & Debounced Search**: Batches high-frequency live logs
  into `16 ms` UI flushes and debounces regex filtering (`150 ms`).
- **Zero Frame-Reference Leaks**: Formats exception tracebacks at ingestion time
  and drops raw traceback frame references so local variables in worker threads
  are garbage-collected promptly.

### Interactive Navigation, Theming & Export

- **Sidebar Level & Origin Tree (`LogMetricsModel`)**: Real-time counters and
  tri-state checkboxes to filter by severity (`TOTAL` -> `TRACE`...`CRITICAL` +
  custom levels) and logger/module origin (`ORIGINS` -> per-module checkboxes).
- **Adaptive Light/Dark & Custom Colors (`LogColors`)**: Automatically selects
  high-contrast light (Catppuccin Latte) or dark (Catppuccin Mocha) severity
  colors from the active Qt palette, or lets host applications push custom
  colors and custom levels (`extra`) via `LogViewerWidget(colors=...)` or the
  `viewer.set_colors(...)` Qt slot.
- **Inline Row Expansion**: Double-click any multi-line traceback or long log to
  expand full wrapped text, with `O(k)` row-height synchronization across
  filtering, eviction, and column resizing.
- **Smart Auto-Scroll**: Pauses `Auto-scroll` when you scroll up to inspect
  older entries and resumes when you scroll back to the bottom.
- **Export & Clipboard**: Right-click context menu and widget-scoped `Ctrl+C` /
  `Ctrl+O` shortcuts to copy messages/rows in log order or export selected rows
  to `.log`, `.txt`, `.jsonl`, or `.csv` via `LogExporter`.

---

## Quickstart

### Standalone CLI

```bash
# Open an empty log viewer
logslate

# Open a log file directly
logslate /path/to/app.log

# Preview with live simulated logs (and optional color/buffer flags)
logslate --demo --colors light --max-entries 5000

# Or invoke via Python module
python -m logslate --demo
```

### Embedding in a Host PySide6 Application

See [examples/embedded_dock.py](examples/embedded_dock.py) and
[examples/loguru_example.py](examples/loguru_example.py) for complete runnable
scripts.

```python
import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QDockWidget, QMainWindow

from logslate import LogColors, LogViewerWidget, QtLogHandler


class WorkbenchWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()

        # 1. Create and configure the embedded LogViewerWidget
        self.log_viewer = LogViewerWidget(
            max_entries=25_000,
            show_open_button=False,  # Hide file open button in embedded mode
            colors=LogColors(error="#dc2626"),
        )

        # 2. Place inside a bottom QDockWidget
        log_dock = QDockWidget("System Logs", self)
        log_dock.setWidget(self.log_viewer)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, log_dock)

        # 3. Connect standard Python logging
        self.qt_handler = QtLogHandler(self.log_viewer.log_received)
        logging.getLogger().addHandler(self.qt_handler)

        # 4. Optional: Listen for ERROR / CRITICAL alerts
        self.log_viewer.alert_logged.connect(
            lambda entry: log_dock.setWindowTitle(f"System Logs ({entry.level})")
        )

        # 5. Optional: Insert visual session markers
        self.log_viewer.add_marker("Session #1 Started")

    def closeEvent(self, event: QCloseEvent) -> None:
        logging.getLogger().removeHandler(self.qt_handler)
        self.log_viewer.shutdown()
        super().closeEvent(event)
```

### Customizing Severity Colors, Custom Levels & File Regex Patterns

```python
from logslate import LogColors, LogParser, LogViewerWidget

# Configure partial overrides and custom levels (works for live logs and file parsing)
viewer = LogViewerWidget(
    colors=LogColors(error="#dc2626", extra={"AUDIT": "#7c3aed"}),
)

# Push a preset or custom mapping at runtime (also works as a Qt @Slot)
viewer.set_colors(LogColors.light())
viewer.set_colors({"INFO": "#2563eb", "AUDIT": "#7c3aed"})
viewer.reset_colors()  # Return to automatic light/dark palette detection

# Parse custom log file formats with an isolated LogParser instance
parser = LogParser(
    custom_patterns=[
        r"^(?P<timestamp>\S+)\s+(?P<origin>\S+)\s+(?P<level>\w+):\s+(?P<message>.*)$"
    ]
)
viewer.load_log_file("app.log", parser=parser)
```

---

## API Overview (`LogViewerWidget`)

| Category | Members |
| --- | --- |
| **Constructor options** | `parent`, `max_entries=10_000`, `show_open_button=True`, `show_clear_button=True`, `show_sidebar=True`, `show_toolbar=True`, `show_statusbar=True`, `colors=None` |
| **Signals** | `log_received(object)`, `alert_logged(object)`, `file_load_started(str)`, `file_load_completed(int)`, `file_load_error(str)` |
| **Key methods / slots** | `handle_log(record)`, `load_log_file(path)`, `add_marker(label)`, `clear_table()`, `set_colors(colors)`, `reset_colors()`, `get_metrics_summary()`, `shutdown()` |
| **Visibility slots** | `set_open_button_visible(bool)`, `set_clear_button_visible(bool)`, `set_sidebar_visible(bool)`, `set_toolbar_visible(bool)`, `set_statusbar_visible(bool)`, `set_auto_scroll(bool)` |

---

## Development & Tests

```bash
uv sync
uv run ruff check .
uv run ruff format --check .
uv run ty check
QT_QPA_PLATFORM=offscreen uv run pytest --cov=logslate
```

---

## License

MIT License — see [LICENSE](LICENSE) for details.
