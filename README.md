# LogSlate

A modular, high-throughput **PySide6** log viewer and navigator component. Run
it as a standalone desktop log inspector via the `logslate` CLI, or embed
`LogViewerWidget` directly into any PySide6 `QMainWindow`, `QDockWidget`, or
layout with zero outer margin conflicts.

![LogSlate Screenshot](https://raw.githubusercontent.com/tugatoconhelado/logslate/main/docs/screenshot.png)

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
  accepting an optional `level` and honoring `setFormatter()` (message and
  `datefmt`), forwarding `LogRecord` objects (including tracebacks and
  `stack_info`) into the Qt event loop with re-entrancy protection.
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

- **Virtual `LogTableModel` (`QAbstractTableModel`)**: Stores immutable, slotted
  `LogEntry` dataclasses in a bounded ring buffer (`max_entries`, default
  `10,000`) with DPI-aware fixed row heights and lazy cell evaluation.
- **60 FPS UI Coalescing & Debounced Search**: Batches high-frequency live logs
  into `16 ms` UI flushes and debounces text/regex filtering (`150 ms`) with a
  plain-substring fast path when regex mode is off.
- **Zero Frame-Reference Leaks**: Formats exception tracebacks at ingestion time
  and drops raw traceback frame references so local variables in worker threads
  are garbage-collected promptly.

### Interactive Navigation, Theming & Export

- **Sidebar Level & Origin Tree (`LogMetricsModel`)**: Real-time counters and
  tri-state checkboxes to filter by severity (`TOTAL` -> `TRACE`...`CRITICAL` +
  custom levels) and logger/module origin (`ORIGINS` -> per-module checkboxes).
- **Adaptive Light/Dark & Custom Colors (`LogColors`, `ColorResolver`)**:
  Automatically selects high-contrast light (Catppuccin Latte) or dark
  (Catppuccin Mocha) severity colors from the active Qt palette, or lets host
  applications push custom colors and custom levels (`extra`) via
  `LogViewerConfig(colors=...)` or the `viewer.set_colors(...)` Qt slot.
- **Keyboard-First Filtering (`Ctrl+F` / `Esc`)**: Inline case-sensitive (`Aa`)
  and regex (`.*`) toggles inside the filter input with red-border / status-bar
  error feedback on invalid regexes. In minimal/hidden-toolbar mode
  (`show_toolbar=False`), `Ctrl+F` pops open the toolbar on demand and `Esc`
  clears the filter and hides it again.
- **Inline Row Expansion & Smooth Scrolling**: Double-click any multi-line
  traceback or long log to expand full wrapped text with `ScrollPerPixel`
  vertical scrolling and `O(k)` row-height synchronization across filtering,
  eviction, and column resizing.
- **Smart Auto-Scroll**: Pauses `Auto-scroll` when you scroll up to inspect
  older entries and resumes when you scroll back to the bottom.
- **Export & Clipboard**: Right-click context menu and widget-scoped `Ctrl+C` /
  `Ctrl+O` / `Ctrl+F` shortcuts to copy messages/rows in log order or export
  selected/visible rows to `.log`, `.txt`, `.jsonl`, or `.csv` via `LogExporter`.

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

See [examples/embedded_dock.py](https://github.com/tugatoconhelado/logslate/blob/main/examples/embedded_dock.py) and
[examples/loguru_example.py](https://github.com/tugatoconhelado/logslate/blob/main/examples/loguru_example.py) for complete runnable
scripts.

```python
import logging

from PySide6.QtCore import Qt
from PySide6.QtGui import QCloseEvent
from PySide6.QtWidgets import QDockWidget, QMainWindow

from logslate import LogColors, LogViewerConfig, LogViewerWidget, QtLogHandler


class WorkbenchWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()

        # 1. Create and configure the embedded LogViewerWidget
        self.log_viewer = LogViewerWidget(
            config=LogViewerConfig.embedded(
                max_entries=25_000,
                colors=LogColors(error="#dc2626"),
            )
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
from logslate import LogColors, LogParser, LogViewerConfig, LogViewerWidget

# Configure partial overrides and custom levels (works for live logs and file parsing)
viewer = LogViewerWidget(
    config=LogViewerConfig(
        colors=LogColors(error="#dc2626", extra={"AUDIT": "#7c3aed"}),
    )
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
| **Constructor & config** | `LogViewerWidget(parent=None, *, config: LogViewerConfig \| None = None)`; `LogViewerConfig(max_entries=10_000, show_open_button=True, show_clear_button=True, show_sidebar=True, show_toolbar=True, show_statusbar=True, colors=None)` + presets `LogViewerConfig.embedded(...)`, `LogViewerConfig.minimal(...)` |
| **Signals** | `log_received(object)`, `alert_logged(object)`, `file_load_started(str)`, `file_load_completed(int)`, `file_load_error(str)` |
| **Key methods / slots** | `handle_log(record)`, `load_log_file(path, *, clear_existing=False, parser=None)`, `export_logs(path, *, visible_only=True)`, `filter_text(text, *, use_regex=False, case_sensitive=False)`, `add_marker(label)`, `clear_table()`, `set_colors(colors)`, `reset_colors()`, `get_metrics_summary()`, `shutdown()` |
| **Visibility slots** | `set_open_button_visible(bool)`, `set_clear_button_visible(bool)`, `set_sidebar_visible(bool)`, `set_toolbar_visible(bool)`, `set_statusbar_visible(bool)`, `set_auto_scroll(bool)` |
| **Properties & models** | `toolbar`, `status_bar`, `table_model`, `metrics_model`, `filter_model`, `log_table`, `level_tree` |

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

MIT License — see [LICENSE](https://github.com/tugatoconhelado/logslate/blob/main/LICENSE) for details.
