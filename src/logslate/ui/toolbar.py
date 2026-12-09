"""Top toolbar widget with debounced text filter and action controls."""

from __future__ import annotations

from PySide6.QtCore import QSignalBlocker, Qt, QTimer, Signal, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QToolButton,
    QWidget,
)

__all__ = ["LogToolbar"]


_DEFAULT_FILTER_TOOLTIP = "Type text to filter rows in real time (toggle .* for regex)."
_REGEX_ERROR_STYLE = "QLineEdit { border: 1px solid #ef4444; border-radius: 2px; }"


class LogToolbar(QWidget):
    """
    Top action and filter toolbar for ``LogViewerWidget``.

    Follows Qt's signals-up, methods-down pattern: user interactions emit
    semantic signals and external state updates flow in via explicit slots.
    Text input is debounced by ``150 ms`` before emitting ``filter_changed``.

    Attributes
    ----------
    filter_changed : Signal(str, bool, bool)
        Emitted with ``(text, use_regex, case_sensitive)`` after the debounce
        delay or an immediate ``apply_filter_now()`` / option toggle.
    open_requested : Signal()
        Emitted when the user clicks the ``Open`` button.
    clear_requested : Signal()
        Emitted when the user clicks the ``Clear`` button.
    auto_scroll_toggled : Signal(bool)
        Emitted whenever the ``Auto-scroll`` checkbox state changes.
    close_requested : Signal()
        Emitted when ``Esc`` is pressed while focus is inside the toolbar.
    """

    filter_changed = Signal(str, bool, bool)
    open_requested = Signal()
    clear_requested = Signal()
    auto_scroll_toggled = Signal(bool)
    close_requested = Signal()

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

        self._filter_layout = QHBoxLayout()
        self._filter_layout.setContentsMargins(0, 0, 0, 0)
        self._filter_layout.setSpacing(6)

        self._filter_lbl = QLabel("Filter:", self)
        self._filter_layout.addWidget(self._filter_lbl)

        self._filter_edit = QLineEdit(self)
        self._filter_edit.setPlaceholderText("Type to filter log entries.")
        self._filter_edit.setToolTip(_DEFAULT_FILTER_TOOLTIP)
        self._filter_edit.setClearButtonEnabled(True)
        self._filter_layout.addWidget(self._filter_edit)

        self._case_btn = QToolButton(self)
        self._case_btn.setText("Aa")
        self._case_btn.setCheckable(True)
        self._case_btn.setToolTip("Match Case")
        self._filter_layout.addWidget(self._case_btn)

        self._regex_btn = QToolButton(self)
        self._regex_btn.setText(".*")
        self._regex_btn.setCheckable(True)
        self._regex_btn.setToolTip("Use Regular Expression")
        self._filter_layout.addWidget(self._regex_btn)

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

        self._esc_shortcut = QShortcut(
            QKeySequence(Qt.Key.Key_Escape),
            self,
            context=Qt.ShortcutContext.WidgetWithChildrenShortcut,
        )

    def _setup_connections(self) -> None:
        """Wire child widget signals to toolbar debounce and semantic signals."""
        self._filter_edit.textChanged.connect(self._on_filter_text_changed)
        self._filter_edit.returnPressed.connect(self.apply_filter_now)
        self._filter_timer.timeout.connect(self.apply_filter_now)
        self._open_btn.clicked.connect(self.open_requested)
        self._clear_btn.clicked.connect(self.clear_requested)
        self._autoscroll_check.toggled.connect(self.auto_scroll_toggled)
        self._case_btn.toggled.connect(self._on_filter_option_toggled)
        self._regex_btn.toggled.connect(self._on_filter_option_toggled)
        self._esc_shortcut.activated.connect(self.close_requested)

    # =========================================================================
    # Properties & public slots
    # =========================================================================

    @property
    def filter_text(self) -> str:
        """Return the current text in the filter input."""
        return self._filter_edit.text()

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
        self.filter_changed.emit(
            self._filter_edit.text(),
            self._regex_btn.isChecked(),
            self._case_btn.isChecked(),
        )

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

    @Slot()
    def open_and_focus(self) -> None:
        """Show the toolbar, focus the filter input, and select any existing text."""
        self.show()
        self._filter_edit.setFocus()
        self._filter_edit.selectAll()

    def set_filter(
        self,
        text: str,
        *,
        use_regex: bool | None = None,
        case_sensitive: bool | None = None,
    ) -> None:
        """
        Programmatically sync the filter text and option toggles without echoing.

        Parameters
        ----------
        text : str
            Filter query string to display in the input box.
        use_regex : bool | None, optional
            When not ``None``, update the ``.*`` regex toggle state.
        case_sensitive : bool | None, optional
            When not ``None``, update the ``Aa`` case-sensitive toggle state.
        """
        self._filter_timer.stop()
        with QSignalBlocker(self._filter_edit):
            self._filter_edit.setText(text)
        if use_regex is not None:
            with QSignalBlocker(self._regex_btn):
                self._regex_btn.setChecked(use_regex)
        if case_sensitive is not None:
            with QSignalBlocker(self._case_btn):
                self._case_btn.setChecked(case_sensitive)

    @Slot(object)
    def set_regex_error(self, error: str | None) -> None:
        """
        Show or clear invalid-regex visual feedback on the filter input.

        Parameters
        ----------
        error : str | None
            Regex compilation error message, or ``None`` to clear error styling.
        """
        if error:
            self._filter_edit.setStyleSheet(_REGEX_ERROR_STYLE)
            self._filter_edit.setToolTip(f"Invalid regex (matching literally): {error}")
        else:
            self._filter_edit.setStyleSheet("")
            self._filter_edit.setToolTip(_DEFAULT_FILTER_TOOLTIP)

    # =========================================================================
    # Internal slots
    # =========================================================================

    @Slot(str)
    def _on_filter_text_changed(self, _text: str) -> None:
        """Restart the debounce timer whenever the filter text changes."""
        self._filter_timer.start()

    @Slot(bool)
    def _on_filter_option_toggled(self, _checked: bool) -> None:
        """Apply the filter immediately when Aa or .* is toggled."""
        self.apply_filter_now()
