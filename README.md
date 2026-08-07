# Log Viewer & Navigator (PySide6 Component)

A production-ready, highly modular log viewer and navigator component implemented in Python using **PySide6**. Designed by Principal Python & PySide GUI architectural standards, it runs seamlessly as an **independent standalone desktop application** or can be dropped into an existing PySide6 application layout as a standard `QWidget` with zero layout margin conflicts.

---

## Key Architectural Highlights

### 1. Dual-Input Pipeline (Unified Interface)
- **Signal Update Mode (`log_received = Signal(object)`)**: Thread-safe custom Qt Signal that accepts standard Python `logging.LogRecord` objects, dictionaries (e.g. `{"level": "ERROR", "message": "..."}`), normalized `LogEntry` instances, or raw strings to populate the view instantly without freezing the UI.
- **Python Standard Logging Integration (`QtLogHandler`)**: A custom `logging.Handler` subclass (`QtLogHandler`) that bridges any standard Python `logger` pipeline directly into the widget's Qt signal in a thread-safe manner.
- **File Load Mode (`LogFileReaderThread`)**: Asynchronous, chunked `.log` and `.txt` file reader using a background `QThread` with robust multiline stack trace parsing and exception handling (`FileNotFoundError`, `PermissionError`, `UnicodeDecodeError`, `OSError`).

### 2. Model/View Optimization
- **`LogTableModel` (`QStandardItemModel`)**: High-performance tabular model backing `Timestamp`, `Level`, and `Message` columns with batch row insertion and severity visual anchors.
- **`LogFilterProxyModel` (`QSortFilterProxyModel`)**: Hardware-accelerated text and regex filtering across **all columns** (Timestamp, Level, Message) and severity level filtering. **Zero manual row loops** are performed during filtering—relying entirely on Qt's C++ proxy model layer.
- **`LogMetricsModel` (`QStandardItemModel`)**: Powers the interactive left sidebar (`QTreeView`) displaying dynamic real-time counts for `TOTAL`, `CRITICAL`, `ERROR`, `WARNING`, `INFO`, and `DEBUG`.

### 3. UI Layout & UX Components
- **Top Bar**: Live Text/Regex filter `QLineEdit`, "Open Log File..." `QPushButton`, "Clear" button, and "Auto-scroll" checkbox.
- **Central Workspace (`QSplitter`)**: Resizable splitter dividing the left metrics sidebar and right main `QTableView`. Clicking a severity row in the sidebar instantly filters the main table to that severity.
- **Visual Anchors**: Every cell in a row is styled via `Qt.ItemDataRole.BackgroundRole` and `Qt.ItemDataRole.ForegroundRole` with high-legibility severity color pairings (e.g., ruby red for `CRITICAL`, soft pink-red for `ERROR`, amber for `WARNING`, crisp slate-blue for `INFO`).
- **Clean Layout Isolation**: The top-level layout inside `LogViewerWidget` enforces zero margins (`setContentsMargins(0, 0, 0, 0)`), ensuring perfect nesting when embedded inside another widget, dialog, or dock area.

---

## Quickstart

### Running Standalone Demo
You can launch the component as an independent application with a live simulation stream:

```bash
# Execute via module flag
python -m logview

# Or run the viewer script directly
python src/logview/viewer.py
```

### Embedding in an Existing PySide6 Application

```python
import sys
import logging
from PySide6.QtWidgets import QApplication, QMainWindow, QVBoxLayout, QWidget, QPushButton
from logview import LogViewerWidget, QtLogHandler

class MyMainApp(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("My Application with Embedded Log Viewer")
        self.resize(1000, 600)

        # Central container
        central = QWidget()
        layout = QVBoxLayout(central)
        
        # Instantiate LogViewerWidget
        self.log_viewer = LogViewerWidget()
        layout.addWidget(self.log_viewer)
        
        self.setCentralWidget(central)

        # Hook up Python standard logging to the viewer!
        qt_handler = QtLogHandler(self.log_viewer.log_received)
        logging.getLogger().addHandler(qt_handler)
        logging.getLogger().setLevel(logging.DEBUG)

        # Log some messages
        logging.info("Application initialized successfully.")
        logging.warning("Memory usage is slightly elevated.")
        logging.error("Failed to connect to secondary database.")

if __name__ == "__main__":
    app = QApplication(sys.argv)
    win = MyMainApp()
    win.show()
    sys.exit(app.exec())
```

---

## Running Unit Tests

The package includes a comprehensive automated test suite (`pytest` + `pytest-qt`):

```bash
QT_QPA_PLATFORM=offscreen pytest -v
```

All tests execute headless and test:
- Severity color palettes & normalization
- Dataclass conversions (`LogRecord`, `dict`, `str`)
- Model batch insertion and custom color roles
- Regex proxy model filtering without row loops
- Interactive sidebar metrics counters
- Asynchronous chunked `.log` file reading & multiline Python traceback parsing
- Graceful exception handling for file I/O
- Clean layout margin isolation (`0, 0, 0, 0`)
