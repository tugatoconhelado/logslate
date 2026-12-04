"""Top toolbar widget with debounced text filter and action controls."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, QTimer, Signal, Slot
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

__all__ = ["LogToolbar"]


class LogToolbar(QWidget):
    """
    Top action and filter toolbar for ``LogViewerWidget``.

    Follows Qt's signals-up, methods-down pattern: user interactions emit
    semantic signals and external state updates flow in via explicit slots.
    Text input is debounced by ``150 ms`` before emitting ``filter_changed``.

    Attributes
    ----------
    filter_changed : Signal(str)
        Emitted with the current filter text after the debounce delay or an
        immediate ``apply_filter_now()`` call.
    open_requested : Signal()
        Emitted when the user clicks the ``Open`` button.
    clear_requested : Signal()
        Emitted when the user clicks the ``Clear`` button.
    auto_scroll_toggled : Signal(bool)
        Emitted whenever the ``Auto-scroll`` checkbox state changes.
    """

    filter_changed = Signal(str)
    open_requested = Signal()
    clear_requested = Signal()
    auto_scroll_toggled = Signal(bool)

    def __init__(self, parent: QWidget | None = None) -> None:
        """
        Initialize the toolbar controls and debounce timer.

        Parameters
        ----------
        parent : QWidget | None, optional
            Parent widget, by default ``None``.
        """
        super().__init__(parent)

        self._filter_timer = QTimer(self)
        self._filter_timer.setSingleShot(True)
        self._filter_timer.setInterval(150)  # Debounce filter input

        self._init_ui()
        self._setup_connections()

    def _init_ui(self) -> None:
        """Build the toolbar layout, filter input, buttons, and auto-scroll toggle."""
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(0, 0, 0, 0)
        self._layout.setSpacing(8)

        # Filter controls grouped in a sub-layout for future collapsible filter bar
        self._filter_layout = QHBoxLayout()
        self._filter_layout.setContentsMargins(0, 0, 0, 0)
        self._filter_layout.setSpacing(6)

        self._filter_lbl = QLabel("Filter:", self)
        self._filter_layout.addWidget(self._filter_lbl)

        self._filter_edit = QLineEdit(self)
        self._filter_edit.setPlaceholderText(
            "Type to filter log entries (supports regex)"
        )
        self._filter_edit.setToolTip(
            "Type plain text or a regular expression to filter rows in real time."
        )
        self._filter_edit.setClearButtonEnabled(True)
        self._filter_layout.addWidget(self._filter_edit)

        self._layout.addLayout(self._filter_layout, stretch=1)

        self._open_btn = QPushButton("Open", self)
        self._open_btn.setToolTip(
            "Asynchronously load and parse a .log, .txt, or .jsonl file."
        )
        self._layout.addWidget(self._open_btn)

        self._clear_btn = QPushButton("Clear", self)
        self._clear_btn.setToolTip("Clear all log entries from the table.")
        self._layout.addWidget(self._clear_btn)

        self._autoscroll_check = QCheckBox("Auto-scroll", self)
        self._autoscroll_check.setChecked(True)
        self._autoscroll_check.setToolTip(
            "Automatically scroll to show the latest log entry."
        )
        self._layout.addWidget(self._autoscroll_check)

    def _setup_connections(self) -> None:
        """Wire child widget signals to toolbar debounce and semantic signals."""
        self._filter_edit.textChanged.connect(self._on_filter_text_changed)
        self._filter_timer.timeout.connect(self.apply_filter_now)
        self._open_btn.clicked.connect(self.open_requested)
        self._clear_btn.clicked.connect(self.clear_requested)
        self._autoscroll_check.toggled.connect(self.auto_scroll_toggled)

    # =========================================================================
    # Properties & public slots
    # =========================================================================

    @property
    def can_open_file(self) -> bool:
        """Return ``True`` when the toolbar and its ``Open`` button are active."""
        return (
            not self.isHidden()
            and not self._open_btn.isHidden()
            and self._open_btn.isEnabled()
        )

    @Slot()
    def apply_filter_now(self) -> None:
        """Cancel any pending debounce delay and emit ``filter_changed`` immediately."""
        self._filter_timer.stop()
        self.filter_changed.emit(self._filter_edit.text())

    @Slot()
    def stop_timers(self) -> None:
        """Stop internal timers for clean teardown."""
        self._filter_timer.stop()

    @Slot(bool)
    def set_open_button_visible(self, visible: bool) -> None:
        """
        Show or hide the ``Open`` button.

        Parameters
        ----------
        visible : bool
            ``True`` to show the button, ``False`` to hide it.
        """
        self._open_btn.setVisible(visible)

    @Slot(bool)
    def set_open_button_enabled(self, enabled: bool) -> None:
        """
        Enable or disable the ``Open`` button.

        Parameters
        ----------
        enabled : bool
            ``True`` to enable the button, ``False`` to disable it while loading.
        """
        self._open_btn.setEnabled(enabled)

    @Slot(bool)
    def set_clear_button_visible(self, visible: bool) -> None:
        """
        Show or hide the ``Clear`` button.

        Parameters
        ----------
        visible : bool
            ``True`` to show the button, ``False`` to hide it.
        """
        self._clear_btn.setVisible(visible)

    @Slot(bool)
    def set_auto_scroll(self, enabled: bool) -> None:
        """
        Programmatically update the ``Auto-scroll`` checkbox without echoing signals.

        Blocks signals on ``_autoscroll_check`` while syncing state so methods
        flowing down into the toolbar never re-emit ``auto_scroll_toggled``
        back up to the viewer.

        Parameters
        ----------
        enabled : bool
            ``True`` to check auto-scroll, ``False`` to uncheck it.
        """
        with QSignalBlocker(self._autoscroll_check):
            self._autoscroll_check.setChecked(enabled)

    # =========================================================================
    # Internal slots
    # =========================================================================

    @Slot(str)
    def _on_filter_text_changed(self, _text: str) -> None:
        """Restart the debounce timer whenever the filter text changes."""
        self._filter_timer.start()
