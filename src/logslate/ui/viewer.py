"""Reusable QWidget for displaying and navigating log entries."""

from __future__ import annotations

import datetime
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import (
    QCoreApplication,
    QEvent,
    QPoint,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QClipboard,
    QCloseEvent,
    QFont,
    QFontDatabase,
    QFontMetrics,
    QGuiApplication,
    QKeySequence,
    QPalette,
    QShortcut,
)
from PySide6.QtWidgets import (
    QFileDialog,
    QHeaderView,
    QMenu,
    QMessageBox,
    QScrollBar,
    QSplitter,
    QTableView,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from ..exporter import LogExporter
from ..models import LogFilterModel, LogMetricsModel, LogTableModel
from ..parser import LogParser
from ..theme import ColorInput, ColorResolver
from ..types import LogEntry, LogInput
from .file_loader import _FileLoadController
from .row_heights import _RowHeightSynchronizer
from .status_bar import LogStatusBar
from .toolbar import LogToolbar

__all__ = ["LogViewerWidget"]


@dataclass(frozen=True, slots=True)
class LogViewerConfig:
    """Immutable configuration for ``LogViewerWidget``."""

    max_entries: int = LogTableModel.DEFAULT_MAX_ENTRIES
    show_open_button: bool = True
    show_clear_button: bool = True
    show_sidebar: bool = True
    show_toolbar: bool = True
    show_statusbar: bool = True
    colors: ColorInput | None = None

    def __post_init__(self) -> None:
        if self.max_entries < 10:
            raise ValueError(
                f"max_entries must be at least 10 (got {self.max_entries})."
            )

    @classmethod
    def embedded(
        cls,
        *,
        max_entries: int = LogTableModel.DEFAULT_MAX_ENTRIES,
        colors: ColorInput | None = None,
    ) -> LogViewerConfig:
        """Preset for an embedded live log panel (hides the Open button)."""
        return cls(
            max_entries=max_entries,
            show_open_button=False,
            colors=colors,
        )

    @classmethod
    def minimal(
        cls,
        *,
        max_entries: int = LogTableModel.DEFAULT_MAX_ENTRIES,
        colors: ColorInput | None = None,
    ) -> LogViewerConfig:
        """Preset for a compact table-only log viewer."""
        return cls(
            max_entries=max_entries,
            show_sidebar=False,
            show_toolbar=False,
            show_statusbar=False,
            colors=colors,
        )


class LogViewerWidget(QWidget):
    """
    Reusable ``QWidget`` for viewing, filtering, and exporting log entries.

    Attributes
    ----------
    log_received : Signal(object)
        Thread-safe entry point signal for incoming log records.
    alert_logged : Signal(object)
        Emitted with each flushed ``LogEntry`` whose level is ``ERROR`` or
        ``CRITICAL``.
    file_load_started : Signal(str)
        Emitted with the file path string when asynchronous file loading begins.
    file_load_completed : Signal(int)
        Emitted with the total number of parsed entries when file loading ends.
    file_load_error : Signal(str)
        Emitted with an error message when file loading fails.
    """

    log_received = Signal(object)
    alert_logged = Signal(object)
    file_load_started = Signal(str)
    file_load_completed = Signal(int)
    file_load_error = Signal(str)

    def __init__(
        self, parent: QWidget | None = None, *, config: LogViewerConfig | None = None
    ) -> None:
        """
        Initialize the Log Viewer widget.

        Parameters
        ----------
        parent : QWidget | None, optional
            Parent widget, by default None.
        max_entries : int, default=10_000
            Maximum number of log entries to retain in the ring buffer.
            Oldest entries are evicted once this limit is reached.
        show_open_button : bool, default=True
            Whether to display the 'Open' log file button in the toolbar.
        show_clear_button : bool, default=True
            Whether to display the 'Clear' button in the toolbar.
        show_sidebar : bool, default=True
            Whether to display the left severity/origin metrics tree sidebar.
        show_toolbar : bool, default=True
            Whether to display the entire top filter/action toolbar.
        show_statusbar : bool, default=True
            Whether to display the bottom status bar.
        colors : LogColors | Mapping[str, str | QColor] | None, optional
            Optional initial severity color overrides (standard levels, custom
            levels via ``LogColors(extra={...})``, or a plain level-to-color
            mapping). When ``None``, built-in light or dark colors are selected
            automatically from the widget palette.
        """
        super().__init__(parent)

        cfg: LogViewerConfig = config if config else LogViewerConfig()
        self._auto_scroll: bool = True
        self._toolbar_pinned: bool = cfg.show_toolbar
        self._updating_view: bool = False
        self._quit_hook_connected: bool = False
        self._pending_logs: list[LogEntry] = []

        self._flush_timer = QTimer(self)
        self._flush_timer.setSingleShot(True)
        self._flush_timer.setInterval(16)  # Around 60 fps ui coalescing
        self._flush_timer.timeout.connect(self.flush_pending_logs)

        self._color_resolver = ColorResolver(self)
        self.table_model = LogTableModel(
            self, max_entries=cfg.max_entries, color_resolver=self._color_resolver
        )
        self.metrics_model = LogMetricsModel(self, color_resolver=self._color_resolver)
        self.filter_model = LogFilterModel(self)
        self.filter_model.setSourceModel(self.table_model)

        self._file_loader = _FileLoadController(self)

        self._init_ui()

        self._row_heights = _RowHeightSynchronizer(
            parent=self,
            table_view=self.log_table,
            table_model=self.table_model,
            filter_model=self.filter_model,
            default_row_height=self._default_row_height,
        )

        self._setup_connections()
        self._setup_shortcuts()

        # Apply initial visibility settings
        self.set_open_button_visible(cfg.show_open_button)
        self.set_clear_button_visible(cfg.show_clear_button)
        self.set_sidebar_visible(cfg.show_sidebar)
        self.set_toolbar_visible(cfg.show_toolbar)
        self.set_statusbar_visible(cfg.show_statusbar)

        # Apply automatic light/dark default palette and any explicit overrides
        self._sync_theme_palette()
        if cfg.colors is not None:
            self.set_colors(cfg.colors)

        self._ensure_quit_hook()

    # =========================================================================
    # UI connections and visibility
    # =========================================================================

    def _init_ui(self) -> None:
        """Initialize UI elements of the widget."""
        self.setWindowTitle("Log Viewer Widget")

        self._main_layout = QVBoxLayout()
        self._main_layout.setContentsMargins(0, 0, 0, 0)
        self._main_layout.setSpacing(6)

        self._toolbar = LogToolbar(self)

        # -- Central Workspace --
        self._splitter = QSplitter(Qt.Orientation.Horizontal, self)

        # Left sidebar: Metrics tree
        self.level_tree = QTreeView(self)
        self.level_tree.setDropIndicatorShown(False)
        self.level_tree.setDragEnabled(False)
        self.level_tree.setModel(self.metrics_model)
        self.level_tree.setEditTriggers(QTreeView.EditTrigger.NoEditTriggers)
        self.level_tree.setSelectionBehavior(QTreeView.SelectionBehavior.SelectRows)
        self.level_tree.setSelectionMode(QTreeView.SelectionMode.SingleSelection)
        self.level_tree.setRootIsDecorated(True)
        self.level_tree.expandAll()
        self.level_tree.setToolTip(
            "Check or uncheck severity levels and origins to filter the log table."
        )
        tree_header = self.level_tree.header()
        tree_header.setStretchLastSection(False)
        tree_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tree_header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self._splitter.addWidget(self.level_tree)

        # Central log table
        self.log_table = QTableView(self)
        self.log_table.setModel(self.filter_model)
        self.log_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.log_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.log_table.setSelectionMode(QTableView.SelectionMode.ExtendedSelection)
        self.log_table.setWordWrap(True)
        self.log_table.setVerticalScrollMode(QTableView.ScrollMode.ScrollPerPixel)
        self.log_table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)

        font: QFont = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont)
        font.setPointSize(10)
        self.log_table.setFont(font)
        font_metrics = QFontMetrics(font)
        self._default_row_height: int = max(24, font_metrics.height() + 8)

        v_header = self.log_table.verticalHeader()
        v_header.setVisible(False)
        v_header.setSectionResizeMode(QHeaderView.ResizeMode.Fixed)
        v_header.setDefaultSectionSize(self._default_row_height)
        self.log_table.horizontalHeader().setHighlightSections(False)

        header = self.log_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)

        ts_width = font_metrics.horizontalAdvance("2024-06-01 10:00:00.000") + 16
        self.log_table.setColumnWidth(0, ts_width)
        self.log_table.setColumnWidth(1, 90)
        self.log_table.setColumnWidth(2, 140)

        self._splitter.addWidget(self.log_table)
        self._splitter.setSizes([220, 880])

        # -- Bottom status bar area --
        self._status_bar = LogStatusBar(self)

        self._main_layout.addWidget(self._toolbar)
        self._main_layout.addWidget(self._splitter, stretch=1)
        self._main_layout.addWidget(self._status_bar)
        self.setLayout(self._main_layout)

    def _setup_connections(self) -> None:
        """Connect signals and slots across models, views, and UI collaborators."""
        self.log_table.customContextMenuRequested.connect(self._create_context_menu)
        self.log_received.connect(self.handle_log)
        self.metrics_model.checked_levels_changed.connect(
            self._on_checked_levels_changed
        )
        self.metrics_model.checked_origins_changed.connect(
            self._on_checked_origins_changed
        )
        self.log_table.verticalScrollBar().valueChanged.connect(
            self._check_smart_auto_scroll
        )

        self.log_table.doubleClicked.connect(self._row_heights.toggle_expansion)

        self._toolbar.filter_changed.connect(self._on_toolbar_filter_changed)
        self._toolbar.close_requested.connect(self._on_toolbar_close_requested)
        self._toolbar.open_requested.connect(self._on_open_file_clicked)
        self._toolbar.clear_requested.connect(self.clear_table)
        self._toolbar.auto_scroll_toggled.connect(self.set_auto_scroll)

        self._file_loader.load_started.connect(self._on_file_load_started)
        self._file_loader.chunk_ready.connect(self._ingest_batch)
        self._file_loader.progress_message.connect(self._status_bar.set_message)
        self._file_loader.load_completed.connect(self._on_file_read_finished)
        self._file_loader.load_error.connect(self._on_file_read_error)
        self._file_loader.validation_error.connect(self._on_file_validation_error)

    def _setup_shortcuts(self) -> None:
        """
        Configure widget-scoped keyboard shortcuts for open, copy, and find.

        All shortcuts use ``WidgetWithChildrenShortcut`` context so embedded
        viewers do not collide with host window shortcuts such as ``Ctrl+O``
        or ``Ctrl+F``.
        """
        self._open_file_shortcut = QShortcut(
            QKeySequence.StandardKey.Open,
            self,
            context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
        )
        self._open_file_shortcut.activated.connect(self._on_open_shortcut_activated)

        self._copy_msg_shortcut = QShortcut(
            QKeySequence.StandardKey.Copy,
            self.log_table,
            context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
        )
        self._copy_msg_shortcut.activated.connect(self._copy_selected_messages)
        self._find_shortcut = QShortcut(
            QKeySequence.StandardKey.Find,
            self,
            context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
        )
        self._find_shortcut.activated.connect(self._toolbar.open_and_focus)

    @Slot()
    def _on_open_shortcut_activated(self) -> None:
        """Trigger the Open File dialog only when the Open button is active."""
        if self._toolbar.can_open_file:
            self._on_open_file_clicked()

    # -------------------------------------------------------------------------
    # Toolbar access & visibility
    # -------------------------------------------------------------------------

    @property
    def toolbar(self) -> LogToolbar:
        """Return the top ``LogToolbar`` widget."""
        return self._toolbar

    @property
    def status_bar(self) -> LogStatusBar:
        """Return the bottom ``LogStatusBar`` widget."""
        return self._status_bar

    @Slot(bool)
    def set_open_button_visible(self, visible: bool) -> None:
        """Show or hide the 'Open' log file button in the top toolbar."""
        self._toolbar.set_open_button_visible(visible)

    @Slot(bool)
    def set_clear_button_visible(self, visible: bool) -> None:
        """Show or hide the 'Clear' button."""
        self._toolbar.set_clear_button_visible(visible)

    @Slot(bool)
    def set_sidebar_visible(self, visible: bool) -> None:
        """Show or hide the left severity metrics/filter tree sidebar."""
        self.level_tree.setVisible(visible)

    @Slot(bool)
    def set_toolbar_visible(self, visible: bool) -> None:
        """Show or hide the entire top filter/action toolbar."""
        self._toolbar_pinned = visible
        self._toolbar.setVisible(visible)

    @Slot(bool)
    def set_statusbar_visible(self, visible: bool) -> None:
        """Show or hide the bottom status bar."""
        self._status_bar.setVisible(visible)

    # -------------------------------------------------------------------------
    # Severity colors & adaptive light/dark theme
    # -------------------------------------------------------------------------

    def _is_dark_palette(self) -> bool:
        """Return ``True`` when the widget base background is dark."""
        return self.palette().color(QPalette.ColorRole.Base).lightness() < 128

    def _sync_theme_palette(self) -> None:
        """Synchronize fallback built-in severity colors with light/dark mode."""
        self._color_resolver.set_dark_mode(self._is_dark_palette())

    @Slot(object)
    def set_colors(self, colors: ColorInput) -> None:
        """
        Apply custom severity colors and repaint the log table and sidebar.

        Accepts either a ``LogColors`` instance (including ``LogColors.dark()``,
        ``LogColors.light()``, or partial overrides with ``extra`` custom
        levels) or a plain ``Mapping[str, str | QColor]`` so host theme-manager
        signals can be connected directly to this slot.

        Parameters
        ----------
        colors : LogColors | Mapping[str, str | QColor]
            Severity color overrides to apply to this viewer.
        """
        self._color_resolver.set_colors(colors)

    @Slot()
    def reset_colors(self) -> None:
        """Clear custom color overrides and restore automatic light/dark colors."""
        self._color_resolver.reset_colors()
        self._color_resolver.set_dark_mode(self._is_dark_palette())

    def changeEvent(self, event: QEvent) -> None:
        """Update built-in light/dark severity colors on palette changes."""
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange,
        ):
            self._sync_theme_palette()

    # =========================================================================
    # Incoming Logs
    # =========================================================================

    @Slot(object)
    def handle_log(self, log_record: LogInput) -> None:
        """Buffer an incoming log record and schedule a batched UI flush."""
        entry: LogEntry = LogEntry.from_object(log_record)
        self._pending_logs.append(entry)
        if not self._flush_timer.isActive():
            self._flush_timer.start()

    @Slot(list)
    def _ingest_batch(
        self, batch: list[LogEntry], *, emit_alerts: bool = False
    ) -> None:
        """
        Insert a batch into models, refresh status, and auto-scroll the view.

        Guards model mutations and scrolling with ``_updating_view`` so smart
        auto-scroll ignores programmatic scrollbar growth.

        Parameters
        ----------
        batch : list[LogEntry]
            Log entries to append to the table and sidebar metrics models.
        emit_alerts : bool, default=False
            When ``True`` (live log flushes), emit ``alert_logged`` for every
            ``ERROR`` or ``CRITICAL`` entry in ``batch``. Left ``False`` for
            historical file-load chunks to avoid alert spam.
        """
        self._updating_view = True
        try:
            evicted: list[LogEntry] = self.table_model.add_entries(batch)
            if len(batch) >= self.table_model.max_entries:
                kept = batch[-self.table_model.max_entries :]
                self.metrics_model.replace_all(kept)
            else:
                self.metrics_model.update_counts(added=batch, removed=evicted)

            self._update_status()
            if emit_alerts:
                for entry in batch:
                    if entry.level in ("ERROR", "CRITICAL"):
                        self.alert_logged.emit(entry)
            if self._auto_scroll:
                self.log_table.scrollToBottom()
        finally:
            self._updating_view = False

    @Slot()
    def flush_pending_logs(self) -> None:
        """Flush all buffered incoming logs to the table and metrics models."""
        if not self._pending_logs:
            return

        batch = self._pending_logs[:]
        self._pending_logs.clear()
        self._ingest_batch(batch, emit_alerts=True)

    def _update_status(self) -> None:
        """Update the status bar with the current total and visible row counts."""
        self._status_bar.set_counts(
            self.table_model.rowCount(), self.filter_model.rowCount()
        )

    def add_marker(self, label: str = "Marker") -> None:
        """
        Insert a visual separator row stamped with the current local time.

        Parameters
        ----------
        label : str, default="Marker"
            Descriptive text label displayed inside the separator row.
        """
        ts: str = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        entry = LogEntry(
            timestamp=ts,
            level="MARKER",
            origin="session",
            message=f"────────── {label} ──────────",
        )
        self.handle_log(entry)

    # =========================================================================
    # Clear, scroll
    # =========================================================================

    @Slot()
    def clear_table(self) -> None:
        """Stop any active file load and clear all log entries and metrics."""
        self._file_loader.stop()
        self._toolbar.set_open_button_enabled(True)
        self._flush_timer.stop()
        self._row_heights.reset()
        self._pending_logs.clear()
        self.table_model.clear_entries()
        self.metrics_model.clear_metrics()
        self._update_status()

    @Slot(bool)
    def set_auto_scroll(self, enabled: bool) -> None:
        """Enable or disable auto-scrolling to the latest log entry."""
        self._auto_scroll = enabled
        self._toolbar.set_auto_scroll(enabled)
        if enabled and self.filter_model.rowCount() > 0:
            self.log_table.scrollToBottom()

    @Slot(int)
    def _check_smart_auto_scroll(self, value: int) -> None:
        """
        Automatically enable/disable auto-scroll based on user scroll position.

        If the user scrolls to the bottom, auto-scroll is enabled.
        If the user scrolls up, auto-scroll is disabled.

        Parameters
        ----------
        value : int
            The current value of the vertical scrollbar.
        """
        if self._updating_view:
            return

        scrollbar: QScrollBar = self.log_table.verticalScrollBar()
        max_value: int = scrollbar.maximum()
        if max_value == 0:
            return
        if value >= max_value:
            if not self._auto_scroll:
                self.set_auto_scroll(True)
        else:
            if self._auto_scroll:
                self.set_auto_scroll(False)

    # =========================================================================
    # Filter
    # =========================================================================

    @Slot(str, bool, bool)
    def _on_toolbar_filter_changed(
        self, text: str, use_regex: bool, case_sensitive: bool
    ) -> None:
        """Apply filter updates emitted from ``LogToolbar``."""
        self.filter_text(text, use_regex=use_regex, case_sensitive=case_sensitive)

    @Slot()
    def _on_toolbar_close_requested(self) -> None:
        """Clear filter on Esc, return focus to table, and re-hide if unpinned."""
        if self.filter_model.text_filter or self._toolbar.filter_text:
            self.filter_text(
                "",
                use_regex=self.filter_model.use_regex,
                case_sensitive=self.filter_model.case_sensitive,
            )
        if not self._toolbar_pinned:
            self._toolbar.hide()
        self.log_table.setFocus()

    def filter_text(
        self,
        text: str,
        *,
        use_regex: bool = False,
        case_sensitive: bool = False,
    ) -> None:
        """
        Filter the log table by text or regex and synchronize toolbar feedback.

        Parameters
        ----------
        text : str
            Search query or regular expression (empty string clears filtering).
        use_regex : bool, default=False
            Whether to interpret ``text`` as a regular expression.
        case_sensitive : bool, default=False
            Whether matching is case-sensitive.
        """
        self.filter_model.set_text_filter(
            text, use_regex=use_regex, case_sensitive=case_sensitive
        )
        self._toolbar.set_filter(
            text, use_regex=use_regex, case_sensitive=case_sensitive
        )
        self._toolbar.set_regex_error(self.filter_model.regex_error)
        self._update_filter_status()
        self._update_status()

    def set_level_checked(self, level: str, checked: bool) -> bool:
        """
        Check or uncheck a severity level in the sidebar filter tree.

        Parameters
        ----------
        level : str
            Severity level name (e.g., ``"INFO"``, ``"ERROR"``, ``"TOTAL"``).
        checked : bool
            ``True`` to include this level, ``False`` to filter it out.

        Returns
        -------
        bool
            ``True`` if the level row exists and was updated, ``False`` otherwise.
        """
        return self.metrics_model.set_level_checked(level, checked)

    def set_origin_checked(self, origin: str, checked: bool) -> bool:
        """
        Check or uncheck a logger/module origin in the sidebar filter tree.

        Parameters
        ----------
        origin : str
            Origin name (empty string for ``"(default)"``) or ``"ORIGINS"``.
        checked : bool
            ``True`` to include this origin, ``False`` to filter it out.

        Returns
        -------
        bool
            ``True`` if the origin row exists and was updated, ``False`` otherwise.
        """
        return self.metrics_model.set_origin_checked(origin, checked)

    @Slot(object)
    def _on_checked_levels_changed(self, allowed_levels: set[str] | None) -> None:
        """Update table filter and status label when sidebar checkboxes change."""
        self.filter_model.set_allowed_levels(allowed_levels)
        self._update_filter_status()
        self._update_status()

    @Slot(object)
    def _on_checked_origins_changed(self, allowed_origins: set[str] | None) -> None:
        """Update table filter and status label when sidebar origin checkboxes edit."""
        self.filter_model.set_allowed_origins(allowed_origins)
        self._update_filter_status()
        self._update_status()

    # =========================================================================
    # Copy logs
    # =========================================================================

    def _create_context_menu(self, pos: QPoint) -> None:
        """
        Display context menu on right-click in the log table view.

        Parameters
        ----------
        pos : QPoint
            Mouse position in the viewport.
        """
        menu = QMenu(self)
        has_selection: bool = bool(self.log_table.selectionModel().selectedRows())

        copy_msg_action = QAction("Copy Message(s)", self)
        copy_msg_action.setEnabled(has_selection)
        copy_msg_action.triggered.connect(self._copy_selected_messages)
        menu.addAction(copy_msg_action)

        copy_row_action = QAction("Copy Full Row(s)", self)
        copy_row_action.setEnabled(has_selection)
        copy_row_action.triggered.connect(self._copy_selected_rows)
        menu.addAction(copy_row_action)

        export_action = QAction("Export Selected Row(s)...", self)
        export_action.setEnabled(has_selection)
        export_action.triggered.connect(self._export_selected_rows)
        menu.addAction(export_action)

        export_visible_action = QAction("Export All Visible...", self)
        export_visible_action.setEnabled(self.filter_model.rowCount() > 0)
        export_visible_action.triggered.connect(self._export_visible_rows)
        menu.addAction(export_visible_action)

        menu.addSeparator()

        select_all_action = QAction("Select All", self)
        select_all_action.triggered.connect(self.log_table.selectAll)
        menu.addAction(select_all_action)

        insert_marker_action = QAction("Insert Marker", self)
        insert_marker_action.triggered.connect(lambda: self.add_marker("Marker"))
        menu.addAction(insert_marker_action)

        menu.exec(self.log_table.viewport().mapToGlobal(pos))

    def _copy_selected_messages(self) -> None:
        """Copy selected message cells in ascending row order to the clipboard."""
        selection = sorted(
            self.log_table.selectionModel().selectedRows(LogTableModel.COL_MSG),
            key=lambda idx: idx.row(),
        )
        if not selection:
            return

        lines: list[str] = []
        for index in selection:
            text = str(self.filter_model.data(index, Qt.ItemDataRole.UserRole) or "")
            lines.append(text)

        clipboard: QClipboard = QGuiApplication.clipboard()
        clipboard.setText("\n".join(lines))

    def _copy_selected_rows(self) -> None:
        """Copy selected rows in ascending row order as tab-separated lines."""
        selection = sorted(
            self.log_table.selectionModel().selectedRows(LogTableModel.COL_TS),
            key=lambda idx: idx.row(),
        )
        if not selection:
            return

        lines: list[str] = []
        for index in selection:
            row_data: list[str] = []
            for col in range(self.filter_model.columnCount()):
                cell_index = self.filter_model.index(index.row(), col)
                text = str(
                    self.filter_model.data(cell_index, Qt.ItemDataRole.UserRole) or ""
                )
                row_data.append(text)
            lines.append("\t".join(row_data))

        clipboard: QClipboard = QGuiApplication.clipboard()
        clipboard.setText("\n".join(lines))

    def get_metrics_summary(self) -> dict[str, int]:
        """
        Return a dictionary copy of the current metrics counts.

        Returns
        -------
        dict[str, int]
            Dictionary mapping severity name to integer count.
        """
        return self.metrics_model.level_counts

    def _collect_visible_entries(self) -> list[LogEntry]:
        """Collect all ``LogEntry`` objects currently passing active filters."""
        visible_entries: list[LogEntry] = []
        for proxy_row in range(self.filter_model.rowCount()):
            proxy_idx = self.filter_model.index(proxy_row, 0)
            source_row = self.filter_model.mapToSource(proxy_idx).row()
            entry = self.table_model.get_entry(source_row)
            if entry is not None:
                visible_entries.append(entry)
        return visible_entries

    def export_logs(self, file_path: str | Path, *, visible_only: bool = True) -> int:
        """
        Export log entries to ``file_path`` (``.log``, ``.txt``, ``.jsonl``, ``.csv``).

        Parameters
        ----------
        file_path : str | Path
            Destination file path whose suffix determines the export format.
        visible_only : bool, default=True
            When ``True``, export only rows currently passing the active
            filters. When ``False``, export all entries in the table buffer.

        Returns
        -------
        int
            Number of entries written to disk.
        """
        entries = (
            self._collect_visible_entries()
            if visible_only
            else self.table_model.get_all_entries()
        )
        return LogExporter.export(entries, file_path)

    def _export_entries_with_dialog(
        self, title: str, entries: Sequence[LogEntry]
    ) -> None:
        """
        Prompt for a destination path and export ``entries`` to disk.

        Parameters
        ----------
        title : str
            Save File dialog title.
        entries : Sequence[LogEntry]
            Log entries to write when the user confirms a destination path.
        """
        file_path, _ = QFileDialog.getSaveFileName(
            self,
            title,
            str(Path.home() / "exported_logs.log"),
            LogExporter.FILE_DIALOG_FILTER,
        )
        if not file_path:
            return

        try:
            count = LogExporter.export(entries, file_path)
            self._status_bar.set_message(
                f"Exported {count:,} log(s) to {Path(file_path).name}"
            )
        except OSError as exc:
            err_msg = f"Failed to export logs: {exc}"
            self._status_bar.set_message(err_msg)
            self._show_warning("Export Error", err_msg)

    @Slot()
    def _export_visible_rows(self) -> None:
        """Open a Save File dialog and export all currently visible rows."""
        if self.filter_model.rowCount() == 0:
            return
        self._export_entries_with_dialog(
            "Export Visible Logs", self._collect_visible_entries()
        )

    @Slot()
    def _export_selected_rows(self) -> None:
        """Open a Save File dialog and export the currently selected rows."""
        selection = self.log_table.selectionModel().selectedRows()
        if not selection:
            return

        entries: list[LogEntry | None] = [
            self.table_model.get_entry(self.filter_model.mapToSource(idx).row())
            for idx in sorted(selection, key=lambda x: x.row())
        ]
        valid_entries: list[LogEntry] = [e for e in entries if e is not None]
        if not valid_entries:
            return
        self._export_entries_with_dialog("Export Selected Logs", valid_entries)

    # =========================================================================
    # File handling
    # =========================================================================

    @Slot()
    def _on_open_file_clicked(self) -> None:
        """Open a file dialog and start background file loading."""
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "Open Log File",
            str(Path.home()),
            "Log Files (*.log *.txt *.jsonl);;All Files (*)",
        )
        if file_path:
            self.load_log_file(file_path)

    def load_log_file(
        self,
        file_path: str | Path,
        *,
        clear_existing: bool = False,
        parser: LogParser | None = None,
    ) -> None:
        """
        Asynchronously load and parse a log file in a background thread.

        Validates that ``file_path`` exists and refers to a regular file before
        spawning a ``LogFileReaderThread``. Any in-progress read is cancelled
        first.

        Parameters
        ----------
        file_path : str | Path
            Path to the ``.log``, ``.txt``, or ``.jsonl`` file to load.
        clear_existing : bool, default=False
            When ``True``, clear existing table entries and sidebar metrics
            before loading the new file. When ``False`` (default), append
            entries to the existing table.
        parser : LogParser | None, optional
            Optional ``LogParser`` instance (e.g., configured with
            ``custom_patterns``). When ``None``, a ``LogParser`` is created
            automatically using ``self._color_resolver.custom_level_names``.
        """
        effective_parser = (
            parser
            if parser is not None
            else LogParser(extra_levels=self._color_resolver.custom_level_names)
        )
        self._ensure_quit_hook()
        self._file_loader.load(
            file_path,
            parser=effective_parser,
            before_start=self.clear_table if clear_existing else None,
        )

    @Slot(str)
    def _on_file_load_started(self, file_path: str) -> None:
        """Update status, disable the Open button, and emit ``file_load_started``."""
        self._status_bar.set_message(f"Loading {Path(file_path).name}...")
        self._toolbar.set_open_button_enabled(False)
        self.file_load_started.emit(file_path)

    @Slot(int)
    def _on_file_read_finished(self, total_entries: int) -> None:
        """Re-enable Open, refresh status, and emit ``file_load_completed``."""
        self._toolbar.set_open_button_enabled(True)
        self._update_status()
        self.file_load_completed.emit(total_entries)

    @Slot(str)
    def _on_file_read_error(self, err_msg: str) -> None:
        """Handle asynchronous background file-read errors."""
        self._toolbar.set_open_button_enabled(True)
        self._status_bar.set_message(f"Error loading file: {err_msg}")
        self.file_load_error.emit(err_msg)
        self._show_warning("Log File Read Error", err_msg)

    @Slot(str)
    def _on_file_validation_error(self, err_msg: str) -> None:
        """Handle synchronous path validation errors without blocking modals."""
        self._status_bar.set_message(err_msg)
        self.file_load_error.emit(err_msg)

    # -------------------------------------------------------------------------
    # Status & dialogs
    # -------------------------------------------------------------------------

    def _show_warning(self, title: str, message: str) -> None:
        """
        Display a warning ``QMessageBox`` if the viewer is currently visible.

        Parameters
        ----------
        title : str
            Dialog window title.
        message : str
            Warning text to display.
        """
        if self.isVisible():
            QMessageBox.warning(self, title, message)

    def _update_filter_status(self) -> None:
        """Update the status bar summary for active level, origin, and text filters."""
        self._status_bar.set_filter_summary(
            allowed_levels=self.filter_model.allowed_levels,
            allowed_origins=self.filter_model.allowed_origins,
            text_filter=self.filter_model.text_filter,
            regex_error=self.filter_model.regex_error,
        )

    # -------------------------------------------------------------------------
    # Shutdown
    # -------------------------------------------------------------------------

    def _ensure_quit_hook(self) -> None:
        """Connect ``QCoreApplication.aboutToQuit`` to ``shutdown`` once."""
        if self._quit_hook_connected:
            return
        app = QCoreApplication.instance()
        if app is not None:
            app.aboutToQuit.connect(self.shutdown)
            self._quit_hook_connected = True

    @Slot()
    def shutdown(self) -> None:
        """
        Stop timers and background reader threads for safe teardown.

        Safe to call multiple times. Automatically invoked from ``closeEvent``
        and connected to ``QCoreApplication.aboutToQuit`` so embedded widgets
        inside docks or tabs shut down cleanly before Qt teardown.
        """
        self._flush_timer.stop()
        self._toolbar.stop_timers()
        self._row_heights.stop()
        self._file_loader.stop()
        self._toolbar.set_open_button_enabled(True)
        if self._quit_hook_connected:
            app = QCoreApplication.instance()
            if app is not None:
                try:
                    app.aboutToQuit.disconnect(self.shutdown)
                except RuntimeError:
                    pass
            self._quit_hook_connected = False

    def closeEvent(self, event: QCloseEvent) -> None:
        """Ensure timers and background threads stop when the widget closes."""
        self.shutdown()
        super().closeEvent(event)
