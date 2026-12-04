"""
Command-line entry point for launching LogSlate as a standalone application.

Usage
-----
::

    logslate [FILE] [--demo] [--max-entries N] [--colors {auto,dark,light}]
    python -m logslate [FILE] [--demo]
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__


def _parse_max_entries(value: str) -> int:
    """Validate that ``max_entries`` is an int >= 10."""
    try:
        parsed = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid int value: {value!r}") from exc
    if parsed < 10:
        raise argparse.ArgumentTypeError(f"must be at least 10 (got {parsed})")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    """
    Build the command-line argument parser for the LogSlate CLI.

    Returns
    -------
    argparse.ArgumentParser
        Configured parser supporting optional file loading, demo mode,
        ring-buffer sizing, and colors selection.
    """
    parser = argparse.ArgumentParser(
        prog="logslate",
        description="View, filter, and inspect log files with LogSlate.",
    )
    parser.add_argument(
        "-V",
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "file",
        nargs="?",
        type=Path,
        default=None,
        help="Path to a .log, .txt, or .jsonl file to open on startup.",
    )
    parser.add_argument(
        "--demo",
        action="store_true",
        help="Stream simulated log entries to preview the viewer.",
    )
    parser.add_argument(
        "--max-entries",
        type=_parse_max_entries,
        default=10_000,
        help="Maximum number of log entries kept in memory (default: 10000, min=10).",
    )
    parser.add_argument(
        "--colors",
        choices=("auto", "dark", "light"),
        default="auto",
        help="Severity color palette: auto, dark, or light (default: auto).",
    )
    return parser


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    """
    Parse command-line arguments for the LogSlate application.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Argument list to parse. Defaults to ``sys.argv[1:]`` when ``None``.

    Returns
    -------
    argparse.Namespace
        Parsed CLI arguments (``file``, ``demo``, ``max_entries``, ``theme``).
    """
    return build_parser().parse_args(argv)


def run_app(argv: Sequence[str] | None = None) -> int:
    """
    Launch the standalone LogSlate desktop application.

    Parameters
    ----------
    argv : Sequence[str] | None, optional
        Optional CLI argument list (uses ``sys.argv[1:]`` when ``None``).

    Returns
    -------
    int
        Qt application exit status code.
    """
    args = parse_args(argv)

    from PySide6.QtWidgets import QApplication

    from .theme import LogColors
    from .ui import LogViewerConfig, LogViewerWidget

    match args.colors:
        case "dark":
            colors = LogColors.dark()
        case "light":
            colors = LogColors.light()
        case _:
            colors = None

    existing_app = QApplication.instance()
    app = (
        existing_app
        if isinstance(existing_app, QApplication)
        else QApplication(sys.argv[:1])
    )
    app.setStyle("Fusion")

    viewer = LogViewerWidget(
        config=LogViewerConfig(max_entries=args.max_entries, colors=colors)
    )
    viewer.setWindowTitle("LogSlate")

    if args.file is not None:
        if args.file.is_file():
            viewer.setWindowTitle(f"LogSlate - {args.file.name}")
        else:
            sys.stderr.write(
                f"Warning: '{args.file}' does not exist or is not a file.\n"
            )
        viewer.load_log_file(args.file)

    if args.demo:
        from .worker import _LogSimulationWorker

        if args.file is None:
            viewer.setWindowTitle("LogSlate - Demo")
        worker = _LogSimulationWorker(parent=viewer)
        worker.log_signal.connect(viewer.handle_log)
        app.aboutToQuit.connect(worker.stop_simulation)
        worker.start_simulation()

    viewer.resize(1200, 800)
    viewer.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(run_app())
