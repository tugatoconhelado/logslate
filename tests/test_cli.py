"""Unit and smoke tests for the LogSlate CLI (__main__.py) and demo worker."""

from __future__ import annotations

from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from logslate.__main__ import parse_args, run_app
from logslate.types import LogEntry, LogInput
from logslate.ui import LogViewerWidget
from logslate.worker import _LogSimulationWorker


class TestCLIArgParsing:
    """Unit tests for argparse configuration in logslate.__main__."""

    def test_defaults_with_no_arguments(self):
        args = parse_args([])
        assert args.file is None
        assert args.demo is False
        assert args.max_entries == 10_000
        assert args.colors == "auto"

    def test_positional_file_and_all_flags(self):
        args = parse_args(
            ["server.log", "--demo", "--max-entries", "2500", "--colors", "light"]
        )
        assert args.file == Path("server.log")
        assert args.demo is True
        assert args.max_entries == 2500
        assert args.colors == "light"

    def test_invalid_colors_exits_with_code_2(self):
        with pytest.raises(SystemExit) as exc_info:
            parse_args(["--colors", "neon"])
        assert exc_info.value.code == 2

    def test_min_valid_max_entries_is_accepted(self):
        assert parse_args(["--max-entries", "10"]).max_entries == 10

    @pytest.mark.parametrize("raw", ["0", "-5", "9", "abc"])
    def test_invalid_max_entries_exits_with_code_2(self, raw: str):
        with pytest.raises(SystemExit) as exc_info:
            parse_args(["--max-entries", raw])
        assert exc_info.value.code == 2


class TestRunApp:
    """Smoke tests for run_app() launching LogViewerWidget headlessly."""

    @staticmethod
    def _patch_exec(monkeypatch, created_viewers: list[LogViewerWidget]) -> None:
        orig_show = LogViewerWidget.show

        def _capture_show(self: LogViewerWidget) -> None:
            created_viewers.append(self)
            orig_show(self)

        monkeypatch.setattr(LogViewerWidget, "show", _capture_show)
        monkeypatch.setattr(QApplication, "exec", lambda _self: 0)

    def test_run_app_missing_file_warns_and_opens_viewer(
        self, qapp, tmp_path: Path, monkeypatch, capsys
    ):
        created: list[LogViewerWidget] = []
        self._patch_exec(monkeypatch, created)

        missing = tmp_path / "missing.log"
        exit_code = run_app([str(missing)])

        try:
            assert exit_code == 0
            assert len(created) == 1
            viewer = created[0]
            assert viewer.windowTitle() == "LogSlate"
            assert "not found" in viewer.status_bar.message.lower()
            captured = capsys.readouterr()
            assert "does not exist" in captured.err
        finally:
            for viewer in created:
                viewer.close()

    def test_run_app_valid_file_and_light_colors(
        self, qapp, tmp_path: Path, monkeypatch
    ):
        created: list[LogViewerWidget] = []
        self._patch_exec(monkeypatch, created)

        log_file = tmp_path / "sample.log"
        log_file.write_text("2024-06-01 10:00:00 - INFO - Hello\n", encoding="utf-8")

        exit_code = run_app(
            [str(log_file), "--colors", "light", "--max-entries", "500"]
        )

        try:
            assert exit_code == 0
            assert len(created) == 1
            viewer = created[0]
            assert viewer.windowTitle() == "LogSlate - sample.log"
            assert viewer.table_model.max_entries == 500
        finally:
            for viewer in created:
                viewer.close()

    def test_run_app_demo_mode_and_dark_colors(self, qapp, monkeypatch):
        created: list[LogViewerWidget] = []
        self._patch_exec(monkeypatch, created)

        exit_code = run_app(["--demo", "--colors", "dark"])

        try:
            assert exit_code == 0
            assert len(created) == 1
            viewer = created[0]
            assert viewer.windowTitle() == "LogSlate - Demo"
            workers = viewer.findChildren(_LogSimulationWorker)
            assert len(workers) == 1
            workers[0].stop_simulation()
        finally:
            for viewer in created:
                viewer.close()


class TestLogSimulationWorker:
    """Unit tests for _LogSimulationWorker stdlib and Loguru backends."""

    def test_stdlib_fallback_emits_records_and_cleans_up(self, qapp):
        received: list[object] = []
        worker = _LogSimulationWorker(use_loguru=False)
        worker.log_signal.connect(received.append)

        try:
            worker.start_simulation(interval_ms=10_000)
            worker._emit_random_log()
            assert len(received) == 1
            assert isinstance(received[0], LogEntry)
            assert received[0].message != ""
            assert worker._logger is not None
            assert worker._logger.propagate is False
        finally:
            worker.stop_simulation()

        assert worker._qt_handler is None
        assert worker._logger is not None
        assert len(worker._logger.handlers) == 0

    def test_loguru_backend_emits_messages_and_cleans_up(self, qapp):
        received: list[LogInput] = []
        worker = _LogSimulationWorker(use_loguru=True)
        worker.log_signal.connect(received.append)

        try:
            worker.start_simulation(interval_ms=10_000)
            worker._emit_random_log()
            assert len(received) == 1
            entry = LogEntry.from_object(received[0])
            assert entry.message != ""
        finally:
            worker.stop_simulation()

        assert worker._sink_id is None
