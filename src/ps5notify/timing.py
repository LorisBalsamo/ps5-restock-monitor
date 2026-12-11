"""Intervalli, finestre orarie (Roma) e distanza minima tra le richieste."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

DEFAULT_HOT_WINDOWS = "08:30-10:00,21:30-22:15"


@dataclass(frozen=True)
class TimeWindow:
    """Minuti da mezzanotte, inizio incluso e fine esclusa. Può attraversare la mezzanotte."""

    start_minute: int
    end_minute: int


def parse_windows(raw: str) -> tuple[TimeWindow, ...]:
    text = raw.strip()
    if not text:
        return ()
    windows: list[TimeWindow] = []
    for piece in text.split(","):
        part = piece.strip()
        if not part:
            continue
        if "-" not in part:
            raise ValueError(f"finestra non valida: {part}")
        start_text, end_text = part.split("-", 1)
        windows.append(TimeWindow(_minutes(start_text), _minutes(end_text)))
    return tuple(windows)


def in_hot_window(when: datetime, windows: tuple[TimeWindow, ...]) -> bool:
    minute = when.hour * 60 + when.minute
    for window in windows:
        if window.start_minute == window.end_minute:
            continue
        if window.start_minute < window.end_minute:
            if window.start_minute <= minute < window.end_minute:
                return True
        elif minute >= window.start_minute or minute < window.end_minute:
            return True
    return False


def request_gap(interval: float, model_count: int, min_gap: float) -> float:
    """Distanza tra due richieste. Con più modelli è l'intervallo diviso i modelli, mai sotto il minimo."""
    if model_count <= 1:
        return 0.0
    return max(min_gap, interval / model_count)


def _minutes(value: str) -> int:
    text = value.strip()
    parts = text.split(":")
    if len(parts) != 2:
        raise ValueError(f"orario non valido: {value}")
    try:
        hour = int(parts[0])
        minute = int(parts[1])
    except ValueError as exc:
        raise ValueError(f"orario non valido: {value}") from exc
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        raise ValueError(f"orario non valido: {value}")
    return hour * 60 + minute
