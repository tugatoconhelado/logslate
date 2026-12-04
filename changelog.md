# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-01

### Added
- Embeddable `LogViewerWidget` (`QWidget`) with virtual `LogTableModel` ring buffer, 60 FPS batch coalescing, debounced regex search, smart auto-scroll, inline multi-line expansion with `O(k)` proxy height sync, and sidebar severity/origin tri-state filtering (`LogMetricsModel`).
- Built-in light (Catppuccin Latte) and dark (Catppuccin Mocha) palettes with automatic `QPalette` detection, plus immutable `LogColors` configuration, custom levels (`extra`), and runtime `@Slot` `set_colors()` / `reset_colors()`.
- Thread-safe `QtLogHandler` for stdlib `logging` and `QtLoguruSink` for optional `loguru` integration.
- Asynchronous `LogFileReaderThread` and multi-format `LogParser` supporting stdlib logs, Loguru pipe/JSONL, flat JSONL, ISO-8601, bracketed levels, multi-line traceback stitching, and custom regex patterns.
- `LogExporter` supporting `.log`, `.txt`, `.jsonl`, and `.csv` export plus clipboard copy in log order.
- Standalone `logslate` CLI (`logslate [FILE] [--demo] [--max-entries N] [--colors auto|dark|light]`) and runnable examples under `examples/`.
