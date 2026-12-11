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
    strikes: int = 0


def note_block(
    pace: Pace,
    *,
    base: float,
    maximum: float,
    detail: str | None,
    when: datetime,
    alert_after: int = 3,
) -> tuple[Pace, float, str | None]:
    """Rallenta subito. L'avviso Telegram parte solo dopo errori di fila, e una volta sola."""
    if pace.penalty <= 0:
        penalty = max(60.0, base)
    else:
        penalty = pace.penalty * 2
    penalty = min(maximum, penalty)
    strikes = pace.strikes + 1
    alerted = pace.alerted
    message = None
    if strikes >= max(1, alert_after) and not alerted:
        message = blocked_message(detail, when)
        alerted = True
    return Pace(penalty, alerted, strikes), penalty, message


def note_success(pace: Pace, when: datetime) -> tuple[Pace, float, str | None]:
    """Ogni pagina buona azzera gli errori di fila e dimezza l'attesa extra."""
    if pace.penalty <= 0 and pace.strikes <= 0:
        return pace, 0.0, None
    if pace.penalty <= 0:
        return Pace(0.0, pace.alerted, 0), 0.0, None
    penalty = pace.penalty / 2
    if penalty < _RESTORE_UNDER_SECONDS:
        message = pace_restored_message(when) if pace.alerted else None
        return Pace(0.0, False, 0), 0.0, message
    return Pace(penalty, pace.alerted, 0), penalty, None
