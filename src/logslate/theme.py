"""Severity color palette configuration and dark/light QColor resolution."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import TypeAlias

from PySide6.QtGui import QColor

from .types import LogSeverity

ColorValue: TypeAlias = str | QColor


def _to_qcolor(value: ColorValue) -> QColor:
    """Convert a hex/CSS string or ``QColor`` into a ``QColor`` instance."""
    return QColor(value)


@dataclass(frozen=True, slots=True)
class LogColors:
    """
    Immutable severity color palette configuration.

    All fields default to ``None``, so unspecified levels fall back to the
    active built-in dark or light palette. Use ``LogColors.dark()`` or
    ``LogColors.light()`` for complete built-in presets, or supply only the
    levels you wish to override (plus ``extra`` for custom level names such as
    ``"AUDIT"``).

    Attributes
    ----------
    trace : str | QColor | None, optional
        Color for ``TRACE`` entries.
    debug : str | QColor | None, optional
        Color for ``DEBUG`` entries.
    info : str | QColor | None, optional
        Color for ``INFO`` entries.
    success : str | QColor | None, optional
        Color for ``SUCCESS`` entries.
    warning : str | QColor | None, optional
        Color for ``WARNING`` entries.
    error : str | QColor | None, optional
        Color for ``ERROR`` entries.
    critical : str | QColor | None, optional
        Color for ``CRITICAL`` entries.
    marker : str | QColor | None, optional
        Color for ``MARKER`` session separator rows.
    custom : str | QColor | None, optional
        Fallback color for unregistered custom severity levels.
    extra : Mapping[str, str | QColor], optional
        Mapping of custom severity level names (e.g., ``{"AUDIT": "#7c3aed"}``)
        to their display colors.
    """

    trace: ColorValue | None = None
    debug: ColorValue | None = None
    info: ColorValue | None = None
    success: ColorValue | None = None
    warning: ColorValue | None = None
    error: ColorValue | None = None
    critical: ColorValue | None = None
    marker: ColorValue | None = None
    custom: ColorValue | None = None
    extra: Mapping[str, ColorValue] = field(default_factory=dict)

    @classmethod
    def dark(cls) -> LogColors:
        """
        Return the built-in dark-theme severity palette (Catppuccin Mocha).

        Returns
        -------
        LogColors
            Complete dark-mode severity palette.
        """
        return cls(
            trace="#b4befe",  # Lavender
            debug="#89b4fa",  # Blue
            info="#94e2d5",  # Teal
            success="#a6e3a1",  # Green
            warning="#f9e2af",  # Yellow
            error="#f38ba8",  # Red
            critical="#ef4444",  # Ruby Red
            marker="#fab387",  # Peach
            custom="#cba6f7",  # Mauve
        )

    @classmethod
    def light(cls) -> LogColors:
        """
        Return the built-in light-theme severity palette (Catppuccin Latte).

        Returns
        -------
        LogColors
            Complete high-contrast light-mode severity palette.
        """
        return cls(
            trace="#7287fd",  # Lavender
            debug="#1e66f5",  # Blue
            info="#179299",  # Teal
            success="#40a02b",  # Green
            warning="#df8e1d",  # Yellow
            error="#d20f39",  # Red
            critical="#b91c1c",  # Crimson
            marker="#fe640b",  # Peach
            custom="#8839ef",  # Mauve
        )

    def to_qcolor_map(self) -> tuple[dict[str, QColor], QColor | None]:
        """
        Convert configured fields and ``extra`` entries into ``QColor`` objects.

        Returns
        -------
        level_colors : dict[str, QColor]
            Mapping of normalized severity level names to ``QColor`` instances.
        custom_fallback : QColor | None
            Fallback color for unrecognized custom levels, or ``None`` if unset.
        """
        field_pairs: tuple[tuple[str, ColorValue | None], ...] = (
            (LogSeverity.TRACE, self.trace),
            (LogSeverity.DEBUG, self.debug),
            (LogSeverity.INFO, self.info),
            (LogSeverity.SUCCESS, self.success),
            (LogSeverity.WARNING, self.warning),
            (LogSeverity.ERROR, self.error),
            (LogSeverity.CRITICAL, self.critical),
            (LogSeverity.MARKER, self.marker),
        )
        level_colors: dict[str, QColor] = {
            name: _to_qcolor(val) for name, val in field_pairs if val is not None
        }
        for raw_name, val in self.extra.items():
            norm = LogSeverity.normalize(raw_name)
            level_colors[norm] = _to_qcolor(val)
        custom_fallback = _to_qcolor(self.custom) if self.custom is not None else None
        return level_colors, custom_fallback


ColorInput: TypeAlias = LogColors | Mapping[str, ColorValue]


def _coerce_colors(colors: ColorInput) -> tuple[dict[str, QColor], QColor | None]:
    """
    Normalize a ``LogColors`` instance or level-name mapping into ``QColor``s.

    Parameters
    ----------
    colors : LogColors | Mapping[str, str | QColor]
        Palette dataclass or raw mapping from severity level names (or
        ``"CUSTOM"``) to hex/CSS color strings or ``QColor`` instances.

    Returns
    -------
    level_colors : dict[str, QColor]
        Normalized level-name to ``QColor`` mapping.
    custom_fallback : QColor | None
        Optional fallback color for unknown custom levels.
    """
    if isinstance(colors, LogColors):
        return colors.to_qcolor_map()

    level_colors: dict[str, QColor] = {}
    custom_fallback: QColor | None = None
    for raw_name, val in colors.items():
        clean = raw_name.strip().upper()
        if clean == "CUSTOM":
            custom_fallback = _to_qcolor(val)
        else:
            level_colors[LogSeverity.normalize(raw_name)] = _to_qcolor(val)
    return level_colors, custom_fallback


_DARK_QCOLORS, _DARK_CUSTOM_OPT = LogColors.dark().to_qcolor_map()
_LIGHT_QCOLORS, _LIGHT_CUSTOM_OPT = LogColors.light().to_qcolor_map()
_DARK_CUSTOM_QCOLOR: QColor = _DARK_CUSTOM_OPT or QColor("#cba6f7")
_LIGHT_CUSTOM_QCOLOR: QColor = _LIGHT_CUSTOM_OPT or QColor("#8839ef")


def _resolve_level_color(
    level: str,
    *,
    dark: bool,
    overrides: Mapping[str, QColor],
    custom_override: QColor | None,
) -> QColor:
    """Resolve the display ``QColor`` for ``level`` using overrides then defaults."""
    if level in overrides:
        return overrides[level]
    base = _DARK_QCOLORS if dark else _LIGHT_QCOLORS
    if level in base:
        return base[level]
    norm = LogSeverity.normalize(level)
    if norm in overrides:
        return overrides[norm]
    if norm in base:
        return base[norm]
    if custom_override is not None:
        return custom_override
    return _DARK_CUSTOM_QCOLOR if dark else _LIGHT_CUSTOM_QCOLOR


class _ColorResolver:
    """
    Shared mutable severity-color palette state with an internal lookup cache.

    Holds the active light/dark mode flag, optional per-level and custom
    fallback overrides, and a ``dict[str, QColor]`` resolution cache that is
    invalidated whenever the theme or overrides change. Intended to be shared
    between ``LogTableModel`` and ``LogMetricsModel`` by ``LogViewerWidget``
    (or instantiated standalone when a model is used in isolation).
    """

    __slots__ = (
        "_cache",
        "_color_overrides",
        "_custom_color_override",
        "_dark_mode",
    )

    def __init__(self, *, dark_mode: bool = True) -> None:
        """
        Initialize the color resolver with default built-in severity colors.

        Parameters
        ----------
        dark_mode : bool, default=True
            Whether to start using ``LogColors.dark()`` (``True``) or
            ``LogColors.light()`` (``False``) as the fallback palette.
        """
        self._dark_mode: bool = dark_mode
        self._color_overrides: dict[str, QColor] = {}
        self._custom_color_override: QColor | None = None
        self._cache: dict[str, QColor] = {}

    @property
    def dark_mode(self) -> bool:
        """Return whether the active built-in fallback palette is dark mode."""
        return self._dark_mode

    @property
    def custom_level_names(self) -> frozenset[str]:
        """Return custom (non-standard) level names defined in color overrides."""
        if not self._color_overrides:
            return frozenset()
        return frozenset(self._color_overrides.keys() - LogSeverity.STANDARD_LEVELS)

    def resolve(self, level: str) -> QColor:
        """
        Resolve and cache the display ``QColor`` for ``level``.

        Parameters
        ----------
        level : str
            Severity level name (standard, alias, or custom).

        Returns
        -------
        QColor
            Resolved foreground color for ``level``.
        """
        cached = self._cache.get(level)
        if cached is not None:
            return cached
        color = _resolve_level_color(
            level,
            dark=self._dark_mode,
            overrides=self._color_overrides,
            custom_override=self._custom_color_override,
        )
        self._cache[level] = color
        return color

    def set_dark_mode(self, dark: bool) -> bool:
        """
        Switch the fallback built-in palette between dark and light.

        Parameters
        ----------
        dark : bool
            ``True`` for ``LogColors.dark()``, ``False`` for ``LogColors.light()``.

        Returns
        -------
        bool
            ``True`` if the mode changed (cache invalidated), ``False`` otherwise.
        """
        if self._dark_mode == dark:
            return False
        self._dark_mode = dark
        self._cache.clear()
        return True

    def set_colors(self, colors: ColorInput) -> None:
        """
        Apply severity color overrides and invalidate the lookup cache.

        Parameters
        ----------
        colors : LogColors | Mapping[str, str | QColor]
            Palette dataclass or mapping of severity names to colors.
        """
        self._color_overrides, self._custom_color_override = _coerce_colors(colors)
        self._cache.clear()

    def reset_colors(self) -> bool:
        """
        Clear all color overrides and invalidate the lookup cache.

        Returns
        -------
        bool
            ``True`` if any overrides were cleared, ``False`` if already default.
        """
        if not self._color_overrides and self._custom_color_override is None:
            return False
        self._color_overrides.clear()
        self._custom_color_override = None
        self._cache.clear()
        return True
