"""Core domain types for log severity levels, entries, and input protocols."""

from __future__ import annotations

import datetime
import logging
import traceback
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, ClassVar, Protocol, TypeAlias

LOG_COLUMNS: tuple[tuple[str, str], ...] = (
    ("Timestamp", "timestamp"),
    ("Level", "level"),
    ("Origin", "origin"),
    ("Message", "message"),
)


class LogSeverity:
    """Severity level constants and alias normalization."""

    TRACE = "TRACE"
    DEBUG = "DEBUG"
    INFO = "INFO"
    SUCCESS = "SUCCESS"
    WARNING = "WARNING"
    ERROR = "ERROR"
    CRITICAL = "CRITICAL"
    MARKER = "MARKER"

    DEFAULT_LEVELS: ClassVar[tuple[str, ...]] = (
        TRACE,
        DEBUG,
        INFO,
        SUCCESS,
        WARNING,
        ERROR,
        CRITICAL,
    )

    STANDARD_LEVELS: ClassVar[frozenset[str]] = frozenset((*DEFAULT_LEVELS, MARKER))

    # Synonyms/aliases and standard Python/Loguru integer level numbers
    _ALIASES: ClassVar[dict[str | int, str]] = {
        5: TRACE,  # Loguru TRACE
        logging.DEBUG: DEBUG,  # 10
        logging.INFO: INFO,  # 20
        25: SUCCESS,  # Loguru SUCCESS
        logging.WARNING: WARNING,  # 30
        logging.ERROR: ERROR,  # 40
        logging.CRITICAL: CRITICAL,  # 50
        "WARN": WARNING,
        "FATAL": CRITICAL,
        "CRIT": CRITICAL,
        "ERR": ERROR,
        "INFORMATION": INFO,
        "DBG": DEBUG,
    }

    @classmethod
    def normalize(cls, level: str | int | None) -> str:
        """
        Normalize aliases and numeric levels while preserving custom level names.

        Parameters
        ----------
        level : str | int | None
            Raw severity level name, synonym, or numeric level value.

        Returns
        -------
        str
            Normalized uppercase severity name (defaults to ``"INFO"`` when
            ``level`` is ``None`` or blank).
        """
        if level is None:
            return cls.INFO
        if isinstance(level, bool):
            return cls.INFO
        if isinstance(level, int):
            if level in cls._ALIASES:
                return cls._ALIASES[level]
            # Check if a custom level name was registered in Python's logging module
            custom_name = logging.getLevelName(level)
            if isinstance(custom_name, str) and not custom_name.startswith("Level "):
                return custom_name.strip().upper()
            return f"LEVEL {level}"
        if isinstance(level, str):
            clean = level.strip().upper()
            if not clean:
                return cls.INFO
            if clean.isdigit():
                return cls.normalize(int(clean))
            # If it's a known alias (e.g. "WARN" -> "WARNING"), map it;
            # otherwise KEEP the custom level name (e.g. "AUDIT" -> "AUDIT")!
            return cls._ALIASES.get(clean, clean)
        return cls.INFO


class LoguruMessage(Protocol):
    """Structural protocol matching a ``loguru.Message`` object."""

    @property
    def record(self) -> Mapping[str, Any]:
        """Return the structured loguru record mapping."""
        ...


@dataclass(frozen=True, slots=True)
class LogEntry:
    """
    Standardized representation of a log record.

    Attributes
    ----------
    timestamp : str
        Formatted timestamp string of the log event.
    level : str
        Normalized severity level name (e.g., ``"INFO"``, ``"ERROR"``).
    message : str
        Log message text (may contain multiple lines for stack traces).
    origin : str, default=""
        Logger name or module identifier.
    raw : Any, optional
        Reference to original source object (e.g., mapping or raw line),
        or ``None`` when dropped to avoid retaining traceback frame references.
    """

    timestamp: str
    level: str
    message: str
    origin: str = ""
    raw: Any = None

    def __post_init__(self) -> None:
        """Normalize `self.level`."""
        object.__setattr__(self, "level", LogSeverity.normalize(self.level))

    @staticmethod
    def _first_present(mapping: Mapping[str, Any], keys: tuple[str, ...]) -> object:
        """
        Return the first non-empty, non-``None`` value for ``keys`` in ``mapping``.

        Preserves falsy numeric values such as ``0`` (e.g., ``logging.NOTSET``).

        Parameters
        ----------
        mapping : Mapping[str, Any]
            Source mapping to search.
        keys : tuple[str, ...]
            Candidate key names in lookup priority order.

        Returns
        -------
        object
            First matching value that is neither ``None`` nor ``""``, or ``""``
            if none match.
        """
        for key in keys:
            if key in mapping:
                value = mapping[key]
                if value is not None and value != "":
                    return value
        return ""

    @classmethod
    def from_object(cls, obj: LogInput) -> LogEntry:
        """
        Convert an incoming log object into a standardized ``LogEntry``.

        Supports ``LogEntry`` instances (pass-through), Loguru ``Message``
        objects, ``logging.LogRecord`` instances, ``dict``/``Mapping`` objects
        with common key aliases, and plain strings.

        Parameters
        ----------
        obj : LogInput
            Raw log record to convert.

        Returns
        -------
        LogEntry
            Standardized log entry.
        """
        if isinstance(obj, cls):
            return obj

        rec = getattr(obj, "record", None)
        if isinstance(rec, Mapping):
            # Loguru Message object is a str with a record mapping attribute
            # see https://loguru.readthedocs.io/en/stable/api/logger.html
            ts = rec["time"].strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            level = rec["level"].name
            origin = str(rec.get("name") or "")
            msg = str(rec.get("message") or "")

            exc = rec.get("exception")
            if exc and exc.type is not None:
                tb_str: str = "".join(
                    traceback.format_exception(exc.type, exc.value, exc.traceback)
                ).rstrip()
                msg = f"{msg}\n{tb_str}" if msg else tb_str

            return cls(timestamp=ts, level=level, origin=origin, message=msg, raw=None)

        elif isinstance(obj, logging.LogRecord):
            # Format timestamp from LogRecord created timestamp if possible
            dt = datetime.datetime.fromtimestamp(obj.created)
            ts = dt.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
            level = obj.levelname
            origin = obj.name
            msg = obj.getMessage()

            if obj.exc_info and obj.exc_info[0] is not None:
                tb_str: str = "".join(
                    traceback.format_exception(*obj.exc_info)
                ).rstrip()
                msg = f"{msg}\n{tb_str}" if msg else tb_str

            elif obj.exc_text:
                msg = f"{msg}\n{obj.exc_text}" if msg else str(obj.exc_text)

            if obj.stack_info:
                msg = f"{msg}\n{obj.stack_info}" if msg else str(obj.stack_info)

            return cls(timestamp=ts, level=level, origin=origin, message=msg, raw=None)

        elif isinstance(obj, Mapping):
            ts = str(
                cls._first_present(obj, ("timestamp", "time", "@timestamp", "date"))
            )
            level_raw = cls._first_present(
                obj, ("level", "levelname", "severity", "levelno")
            )
            level = LogSeverity.normalize(
                level_raw if isinstance(level_raw, str | int) else None
            )

            origin = str(cls._first_present(obj, ("origin", "logger", "name")))
            msg = str(cls._first_present(obj, ("message", "msg", "text", "content")))

            return cls(timestamp=ts, level=level, origin=origin, message=msg, raw=obj)

        # Fallback for raw string or other objects
        ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]
        return cls(
            timestamp=ts,
            level="INFO",
            message=str(obj),
            origin="",
            raw=obj,
        )


LogInput: TypeAlias = (
    LogEntry | logging.LogRecord | LoguruMessage | Mapping[str, Any] | str
)
