# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [0.1.0] - 2026-12-09

### Added
- Embeddable `LogViewerWidget` (`QWidget`) configured via immutable `LogViewerConfig` (with `embedded()` and `minimal()` presets), virtual `LogTableModel` ring buffer with frozen `LogEntry` records, 60 FPS batch coalescing, `ScrollPerPixel` inline multi-line expansion with `O(k)` proxy height sync, smart auto-scroll, `LogStatusBar`, and sidebar severity/origin tri-state filtering (`LogMetricsModel`).
- Keyboard-first filtering (`Ctrl+F` / `Esc`) with debounced search, literal substring fast path, inline Lucide SVG case-sensitive (`Aa`) and regex (`.*`) toggles, and red-border / tooltip / status-bar error feedback on invalid regexes.
- Built-in light (Catppuccin Latte) and dark (Catppuccin Mocha) palettes with automatic `QPalette` detection, observable `ColorResolver`, immutable `LogColors` configuration, custom levels (`extra`), and runtime `@Slot` `set_colors()` / `reset_colors()`.
- Thread-safe `QtLogHandler` (supporting `level` and `setFormatter()`) for stdlib `logging` and `QtLoguruSink` for optional `loguru` integration.
- Asynchronous `LogFileReaderThread` (with percentage byte progress) and pure-Python `LogParser` (`parse_lines()` streaming, `keep_raw=False` memory optimization) supporting stdlib logs, Loguru pipe/JSONL, flat JSONL, ISO-8601, bracketed levels, multi-line traceback stitching, and custom regex patterns.
- Pure-Python `LogExporter` supporting `.log`, `.txt`, `.jsonl`, and `.csv` export plus clipboard copy in log order.
- Standalone `logslate` CLI (`logslate [FILE] [--demo] [--max-entries N] [--colors auto|dark|light]`) and runnable examples under `examples/`.
