"""Multi-format pure-Python log line parser converting raw lines into ``LogEntry``."""

from __future__ import annotations

import functools
import json
import re
from collections.abc import Collection, Iterable, Iterator, Sequence
from dataclasses import dataclass
from typing import Any

from .types import LogEntry, LogSeverity

_TIMESTAMP_PATTERN = (
    r"(?P<timestamp>\d{4}-\d{2}-\d{2}[T\s]\d{2}:\d{2}:\d{2}"
    r"(?:[.,]\d+)?(?:Z|[+-]\d{2}:?\d{2})?)"
)

_LEVEL_ALIASES: frozenset[str] = frozenset(
    alias for alias in LogSeverity._ALIASES if isinstance(alias, str)
)

# Loguru / pipe-delimited format: "TS | LEVEL | [origin - ]message"
_PATTERN_LOGURU_PIPE: re.Pattern[str] = re.compile(
    rf"^{_TIMESTAMP_PATTERN}\s*\|\s*"
    r"(?P<level>[A-Z][A-Z0-9_ ]{1,19}?)\s*\|\s*"
    r"(?:(?P<origin>\S*[:.]\S*)\s+-(?:\s+|$))?(?P<message>.*)$",
    re.IGNORECASE,
)


def _build_level_first_pattern(levels_alt: str) -> re.Pattern[str]:
    """Compile the ``TS sep LEVEL sep MSG`` and ``TS sep [LEVEL] sep MSG`` regex."""
    return re.compile(
        rf"^{_TIMESTAMP_PATTERN}"
        r"(?:\s*[-:|]\s*|\s+)"
        rf"(?P<level>\[[A-Z_]{{3,15}}\]|(?:{levels_alt}))"
        r"(?:\s*[-:|]\s*|\s+|$)"
        r"(?P<message>.*)$",
        re.IGNORECASE,
    )


def _build_origin_first_pattern(levels_alt: str) -> re.Pattern[str]:
    """Compile the ``TS sep ORIGIN (-|:||) LEVEL sep MSG`` regex."""
    return re.compile(
        rf"^{_TIMESTAMP_PATTERN}"
        r"(?:\s*[-:|]\s*|\s+)"
        r"(?P<origin>[\w.-]+)"
        r"\s*[-:|]\s*"
        rf"(?P<level>\[[A-Z_]{{3,15}}\]|(?:{levels_alt}))"
        r"(?:\s*[-:|]\s*|\s+|$)"
        r"(?P<message>.*)$",
        re.IGNORECASE,
    )


def _build_level_only_pattern(levels_alt: str) -> re.Pattern[str]:
    return re.compile(
        rf"^\[(?P<level>{levels_alt})\](?:\s+|$)(?P<message>.*)$", re.IGNORECASE
    )


def _build_origin_level_pattern(levels_alt: str) -> re.Pattern[str]:
    """Compile the timestamp-less ``ORIGIN - LEVEL - MSG`` regex."""
    return re.compile(
        r"^(?P<origin>[\w.-]+)\s+-\s+"
        rf"(?P<level>{levels_alt})"
        r"\s+-(?:\s+(?P<message>.*)|)$",
        re.IGNORECASE,
    )


@functools.lru_cache(maxsize=16)
def _compile_builtin_patterns(
    extra_levels: frozenset[str],
) -> tuple[re.Pattern[str], ...]:
    """
    Compile and cache the ordered built-in regex tuple for ``extra_levels``.

    Parameters
    ----------
    extra_levels : frozenset[str]
        Normalized custom severity level names to recognize alongside the
        built-in standard levels and aliases.

    Returns
    -------
    tuple[re.Pattern[str], ...]
        Compiled built-in regex patterns in evaluation priority order.
    """
    all_names = LogSeverity.STANDARD_LEVELS | _LEVEL_ALIASES | extra_levels
    levels_alt = "|".join(
        re.escape(name) for name in sorted(all_names, key=len, reverse=True)
    )
    return (
        _PATTERN_LOGURU_PIPE,
        _build_level_first_pattern(levels_alt),
        _build_origin_first_pattern(levels_alt),
        _build_level_only_pattern(levels_alt),
        _build_origin_level_pattern(levels_alt),
    )


@dataclass(slots=True)
class _ParsedLine:
    """Intermediate single-line parse result before creating a frozen ``LogEntry``."""

    timestamp: str
    level: str
    message: str
    origin: str = ""
    raw: Any = None
    is_continuation: bool = False

    def to_entry(self, continuations: Sequence[str] = ()) -> LogEntry:
        """Build a frozen ``LogEntry``, joining any stitched continuation lines."""
        msg = (
            "\n".join([self.message, *continuations]) if continuations else self.message
        )
        return LogEntry(
            timestamp=self.timestamp,
            level=self.level,
            message=msg,
            origin=self.origin,
            raw=self.raw,
        )


class LogParser:
    """
    Instance-scoped multi-format parser converting raw lines into ``LogEntry``.

    Lines are evaluated in priority order:

    1. **JSON / NDJSON:** Standard flat JSON objects and Loguru serialized JSON
       lines (``logger.add(..., serialize=True)``).
    2. **Instance custom patterns:** Regular expressions supplied via
       ``custom_patterns`` (evaluated in the order provided).
    3. **Built-in structured patterns:**
       - Loguru pipe format:
         ``YYYY-MM-DD HH:MM:SS.mmm | LEVEL | module:func:line - Message``
       - Level-first timestamped format (including ISO-8601 and bracketed levels):
         ``YYYY-MM-DD HH:MM:SS - LEVEL - Message``,
         ``YYYY-MM-DD HH:MM:SS [LEVEL] Message``,
         ``YYYY-MM-DDTHH:MM:SS.mmmZ LEVEL Message``
       - Origin-first timestamped format (standard Python logging / ``LogExporter``):
         ``YYYY-MM-DD HH:MM:SS,mmm - origin - LEVEL - Message``
       - Origin-level format without timestamp (``LogExporter``):
         ``origin - LEVEL - Message``
       - Bracketed level without timestamp:
         ``[LEVEL] Message``
    4. **Unstructured fallback:** Any other non-blank line becomes an ``INFO``
       entry with an empty timestamp, flagged as a continuation candidate when
       streaming files.
    """

    def __init__(
        self,
        *,
        extra_levels: Collection[str] | None = None,
        custom_patterns: Sequence[str | re.Pattern[str]] = (),
        keep_raw: bool = False,
    ) -> None:
        """
        Initialize a parser instance with optional custom levels and regexes.

        Parameters
        ----------
        extra_levels : Collection[str] | None, optional
            Custom severity level names (e.g., ``{"AUDIT"}``) to recognize in
            built-in timestamped patterns without brackets or pipe delimiters.
        custom_patterns : Sequence[str | re.Pattern[str]], optional
            Ordered sequence of custom regular expressions evaluated before
            built-in patterns. Each pattern may define any subset of the named
            groups ``(?P<timestamp>...)``, ``(?P<level>...)``,
            ``(?P<origin>...)``, and ``(?P<message>...)``. String patterns are
            compiled with ``re.IGNORECASE``.
        keep_raw : bool, default=False
            Whether to retain the original raw line or parsed JSON dict on
            ``LogEntry.raw``. Defaults to ``False`` to roughly halve memory
            usage when reading large log files.
        """
        self._keep_raw: bool = keep_raw
        normalized_extra: frozenset[str] = (
            frozenset(LogSeverity.normalize(lvl) for lvl in extra_levels)
            if extra_levels
            else frozenset()
        )
        compiled_custom: tuple[re.Pattern[str], ...] = tuple(
            re.compile(pattern, re.IGNORECASE) if isinstance(pattern, str) else pattern
            for pattern in custom_patterns
        )
        self._patterns: tuple[re.Pattern[str], ...] = (
            *compiled_custom,
            *_compile_builtin_patterns(normalized_extra),
        )

    def _parse_raw_line(self, line: str) -> _ParsedLine | None:
        """Parse a single line into an intermediate ``_ParsedLine``, or ``None``."""
        stripped = line.rstrip("\r\n")
        if not stripped.strip():
            return None

        json_parsed = self._parse_json_line(stripped)
        if json_parsed is not None:
            return json_parsed

        for pattern in self._patterns:
            match = pattern.match(stripped)
            if match:
                groups = match.groupdict()
                ts = (groups.get("timestamp") or "").strip()
                origin = (groups.get("origin") or "").strip()
                level = (groups.get("level") or "").strip().strip("[]")
                msg = groups.get("message") or ""
                return _ParsedLine(
                    timestamp=ts,
                    level=level,
                    message=msg,
                    origin=origin,
                    raw=stripped if self._keep_raw else None,
                    is_continuation=False,
                )

        # Fallback: unstructured line (e.g., traceback or multi-line continuation)
        return _ParsedLine(
            timestamp="",
            level=LogSeverity.INFO,
            message=stripped,
            raw=stripped if self._keep_raw else None,
            is_continuation=True,
        )

    def parse_lines(self, lines: Iterable[str]) -> Iterator[LogEntry]:
        """
        Stream parsed ``LogEntry`` objects from ``lines``, stitching continuations.

        Unstructured continuation lines (such as Python tracebacks) are stitched
        onto the preceding structured entry and each frozen ``LogEntry`` is
        constructed once when complete.

        Parameters
        ----------
        lines : Iterable[str]
            Iterable of raw log lines (e.g., an open file handle or list).

        Yields
        ------
        LogEntry
            Complete, immutable log entries in stream order.
        """
        pending: _ParsedLine | None = None
        continuations: list[str] = []

        for line in lines:
            parsed = self._parse_raw_line(line)
            if parsed is None:
                continue

            if (
                parsed.is_continuation
                and pending is not None
                and not pending.is_continuation
            ):
                continuations.append(parsed.message)
            else:
                if pending is not None:
                    yield pending.to_entry(continuations)
                    continuations.clear()
                pending = parsed

        if pending is not None:
            yield pending.to_entry(continuations)

    def _parse_json_line(self, stripped: str) -> _ParsedLine | None:
        """
        Attempt to parse a JSON / NDJSON log line.

        Supports both flat JSON log objects and Loguru's serialized format
        (``logger.add("file.jsonl", serialize=True)``).

        Parameters
        ----------
        stripped : str
            Single log line with trailing newline characters removed.

        Returns
        -------
        _ParsedLine | None
            Parsed ``_ParsedLine`` if ``stripped`` is a valid JSON object, or
            ``None`` otherwise.
        """
        candidate = stripped.strip()
        if not (candidate.startswith("{") and candidate.endswith("}")):
            return None
        try:
            data = json.loads(candidate)
        except json.JSONDecodeError:
            return None

        # Support Loguru's `logger.add("file.jsonl", serialize=True)` structure
        if "record" in data and isinstance(data["record"], dict):
            rec = data["record"]
            time_val = rec.get("time", {})
            lvl_val = rec.get("level", {})
            lvl_name = lvl_val.get("name") if isinstance(lvl_val, dict) else lvl_val
            msg = str(rec.get("message") or "")

            exc = rec.get("exception")
            if isinstance(exc, dict) and exc.get("type"):
                raw_text = str(data.get("text") or "")
                msg = f"{msg} | {exc.get('type')}: {exc.get('value')}"
                if "\n" in raw_text:
                    traceback_str = raw_text.split("\n", 1)[1].rstrip()
                    msg = f"{msg}\n{traceback_str}"

            return _ParsedLine(
                timestamp=str(
                    time_val.get("repr", "") if isinstance(time_val, dict) else time_val
                ),
                level=str(lvl_name) if lvl_name is not None else LogSeverity.INFO,
                origin=str(rec.get("name") or ""),
                message=msg,
                raw=data if self._keep_raw else None,
            )

        # Standard flat JSON log dictionary -> reuse LogEntry.from_object(dict)
        entry = LogEntry.from_object(data)
        return _ParsedLine(
            timestamp=entry.timestamp,
            level=entry.level,
            message=entry.message,
            origin=entry.origin,
            raw=entry.raw if self._keep_raw else None,
        )
