"""Rallentamento dopo un blocco. Un solo avviso, poi si riaumenta la velocità a metà per volta."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from ps5notify.messages import blocked_message, pace_restored_message

# Sotto questa attesa extra si torna al ritmo normale.
_RESTORE_UNDER_SECONDS = 20.0


@dataclass(frozen=True)
class Pace:
    penalty: float = 0.0
    alerted: bool = False


def note_block(
    pace: Pace,
    *,
    base: float,
    maximum: float,
    detail: str | None,
    when: datetime,
) -> tuple[Pace, float, str | None]:
    """Raddoppia l'attesa. Il primo evento produce l'unico messaggio."""
    if pace.penalty <= 0:
        penalty = max(60.0, base)
    else:
        penalty = pace.penalty * 2
    penalty = min(maximum, penalty)
    message = None if pace.alerted else blocked_message(detail, when)
    return Pace(penalty, True), penalty, message


def note_success(pace: Pace, when: datetime) -> tuple[Pace, float, str | None]:
    """Ogni pagina buona dimezza l'attesa extra, poi si torna al ritmo normale."""
    if pace.penalty <= 0:
        return pace, 0.0, None
    penalty = pace.penalty / 2
    if penalty < _RESTORE_UNDER_SECONDS:
        message = pace_restored_message(when) if pace.alerted else None
        return Pace(0.0, False), 0.0, message
    return Pace(penalty, pace.alerted), penalty, None
