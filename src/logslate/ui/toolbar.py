"""Top toolbar widget with debounced text filter and action controls."""

from __future__ import annotations

import functools
import importlib.resources

from PySide6.QtCore import (
    QByteArray,
    QEvent,
    QRectF,
    QSignalBlocker,
    Qt,
    QTimer,
    Signal,
    Slot,
)
from PySide6.QtGui import (
    QAction,
    QIcon,
    QKeySequence,
    QPainter,
    QPalette,
    QPixmap,
    QShortcut,
)
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import (
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QWidget,
)

__all__ = ["LogToolbar"]


_DEFAULT_FILTER_TOOLTIP = "Type text to filter rows in real time (toggle .* for regex)."
_REGEX_ERROR_STYLE = "QLineEdit { border: 1px solid #ef4444; border-radius: 2px; }"


@functools.lru_cache(maxsize=8)
def _load_svg(filename: str) -> str:
    """Load an SVG icon template from ``logslate/resources/icons``."""
    return (
        importlib.resources.files("logslate")
        .joinpath("resources", "icons", filename)
        .read_text(encoding="utf-8")
    )


def _render_toggle_icon(filename: str, palette: QPalette, *, checked: bool) -> QIcon:
    """Render a HiDPI toggle ``QIcon`` tinted from ``palette``."""
    size = 18
    dpr = 2.0
    px = int(size * dpr)
    pixmap = QPixmap(px, px)
    pixmap.fill(Qt.GlobalColor.transparent)
    pixmap.setDevicePixelRatio(dpr)

    stroke_role = (
        QPalette.ColorRole.Highlight if checked else QPalette.ColorRole.PlaceholderText
    )
    tinted_svg = _load_svg(filename).replace(
        "currentColor", palette.color(stroke_role).name()
    )
    renderer = QSvgRenderer(QByteArray(tinted_svg.encode("utf-8")))

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    renderer.render(painter, QRectF(2.0, 2.0, size - 4.0, size - 4.0))
    painter.end()
    return QIcon(pixmap)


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
        self._filter_layout.addWidget(self._filter_edit)

        self._regex_action = QAction("Use Regular Expression", self)
        self._regex_action.setCheckable(True)
        self._regex_action.setToolTip("Use Regular Expression (.*)")
        self._filter_edit.addAction(
            self._regex_action, QLineEdit.ActionPosition.TrailingPosition
        )

        self._case_action = QAction("Match Case", self)
        self._case_action.setCheckable(True)
        self._case_action.setToolTip("Match Case (Aa)")
        self._filter_edit.addAction(
            self._case_action, QLineEdit.ActionPosition.TrailingPosition
        )

        self._refresh_toggle_icons()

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
        self._case_action.toggled.connect(self._on_filter_option_toggled)
        self._regex_action.toggled.connect(self._on_filter_option_toggled)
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
            self._regex_action.isChecked(),
            self._case_action.isChecked(),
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
            with QSignalBlocker(self._regex_action):
                self._regex_action.setChecked(use_regex)
        if case_sensitive is not None:
            with QSignalBlocker(self._case_action):
                self._case_action.setChecked(case_sensitive)
        self._refresh_toggle_icons()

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
        self._refresh_toggle_icons()
        self.apply_filter_now()

    def changeEvent(self, event: QEvent) -> None:
        """Re-render inline toggle icons when the widget palette changes."""
        super().changeEvent(event)
        if event.type() in (
            QEvent.Type.PaletteChange,
            QEvent.Type.ApplicationPaletteChange,
        ):
            self._refresh_toggle_icons()

    def _refresh_toggle_icons(self) -> None:
        """Update inline toggle action icons from current state and palette."""
        palette = self.palette()
        self._case_action.setIcon(
            _render_toggle_icon(
                "case-sensitive.svg", palette, checked=self._case_action.isChecked()
            )
        )
        self._regex_action.setIcon(
            _render_toggle_icon(
                "regex.svg", palette, checked=self._regex_action.isChecked()
            )
        )
