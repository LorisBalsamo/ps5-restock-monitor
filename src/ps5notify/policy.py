"""Decide quando scrivere su Telegram. Funzione pura, senza rete."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import datetime

from ps5notify.config import Settings
from ps5notify.messages import (
    failure_message,
    failure_recovered_message,
    in_stock_message,
    layout_message,
    layout_recovered_message,
    out_of_stock_message,
)


@dataclass
class Observation:
    kind: str
    url: str
    state: str | None = None
    name: str | None = None
    price: str | None = None
    label: str | None = None
    http_status: int | None = None
    error: str | None = None


@dataclass
class UrlMemory:
    state: str | None = None
    name: str | None = None
    price: str | None = None
    notices: int = 0
    last_notice_at: float | None = None
    last_wave_at: float | None = None
    last_seen_available_at: float | None = None
    oos_streak: int = 0
    alerted_for_current_wave: bool = False
    last_check_at: float | None = None
    unknown_streak: int = 0
    failure_streak: int = 0
    failure_alerted: bool = False
    unknown_alerted: bool = False

    def to_dict(self) -> dict:
        return {
            "state": self.state,
            "name": self.name,
            "price": self.price,
            "notices": self.notices,
            "last_notice_at": self.last_notice_at,
            "last_wave_at": self.last_wave_at,
            "last_seen_available_at": self.last_seen_available_at,
            "oos_streak": self.oos_streak,
            "alerted_for_current_wave": self.alerted_for_current_wave,
            "last_check_at": self.last_check_at,
            "unknown_streak": self.unknown_streak,
            "failure_streak": self.failure_streak,
            "failure_alerted": self.failure_alerted,
            "unknown_alerted": self.unknown_alerted,
        }

    @classmethod
    def from_dict(cls, raw: dict | None) -> UrlMemory:
        raw = raw or {}
        return cls(
            state=raw.get("state"),
            name=raw.get("name"),
            price=raw.get("price"),
            notices=int(raw.get("notices") or 0),
            last_notice_at=raw.get("last_notice_at"),
            last_wave_at=raw.get("last_wave_at"),
            last_seen_available_at=raw.get("last_seen_available_at"),
            oos_streak=int(raw.get("oos_streak") or 0),
            alerted_for_current_wave=bool(raw.get("alerted_for_current_wave")),
            last_check_at=raw.get("last_check_at"),
            unknown_streak=int(raw.get("unknown_streak") or 0),
            failure_streak=int(raw.get("failure_streak") or 0),
            failure_alerted=bool(raw.get("failure_alerted")),
            unknown_alerted=bool(raw.get("unknown_alerted")),
        )


@dataclass(frozen=True)
class Decision:
    memory: UrlMemory
    messages: tuple[str, ...]
    backoff_seconds: float | None
    log_note: str = ""
    skipped_reason: str = ""


def apply(
    memory: UrlMemory,
    observation: Observation,
    when: datetime,
    now_mono: float,
    settings: Settings,
) -> Decision:
    if observation.kind in {"error", "blocked"}:
        return _on_error(memory, observation, when, settings)
    if observation.state == "unknown":
        return _on_unknown(memory, observation, when, settings)
    if observation.state == "in_stock":
        return _on_in_stock(memory, observation, when, now_mono, settings)
    if observation.state == "out_of_stock":
        return _on_out_of_stock(memory, observation, when, now_mono, settings)
    return Decision(memory, (), None)


def backoff_seconds(streak: int, status: int | None, base: float, maximum: float) -> float:
    factor = 2 ** max(0, streak - 1)
    if status in (403, 429, 503):
        delay = max(60.0, base) * factor
    else:
        delay = base * factor
    return min(maximum, delay)


def _on_error(
    memory: UrlMemory,
    observation: Observation,
    when: datetime,
    settings: Settings,
) -> Decision:
    streak = memory.failure_streak + 1
    messages: list[str] = []
    alerted = memory.failure_alerted
    hard_block = observation.kind == "blocked" or observation.http_status in (403, 429, 503)
    # 403/429 e le pagine di blocco avvisano una volta sola dal ritmo globale, non da qui.
    if streak >= settings.failure_threshold and not alerted and not hard_block:
        messages.append(
            failure_message(
                observation.url,
                observation.http_status,
                observation.error,
                when,
                observation.label,
            )
        )
        alerted = True
    updated = replace(
        memory,
        failure_streak=streak,
        failure_alerted=alerted,
        unknown_streak=0,
    )
    delay = backoff_seconds(
        streak,
        observation.http_status,
        settings.backoff_base,
        settings.backoff_max,
    )
    return Decision(updated, tuple(messages), delay)


def _on_unknown(
    memory: UrlMemory,
    observation: Observation,
    when: datetime,
    settings: Settings,
) -> Decision:
    messages: list[str] = []
    failure_alerted = memory.failure_alerted
    if failure_alerted:
        messages.append(failure_recovered_message(observation.url, when, observation.label))
        failure_alerted = False
    streak = memory.unknown_streak + 1
    unknown_alerted = memory.unknown_alerted
    if streak >= settings.unknown_threshold and not unknown_alerted:
        messages.append(layout_message(observation.url, when, observation.label))
        unknown_alerted = True
    updated = replace(
        memory,
        failure_streak=0,
        failure_alerted=failure_alerted,
        unknown_streak=streak,
        unknown_alerted=unknown_alerted,
    )
    return Decision(updated, tuple(messages), None)


def prepare_loaded_memory(memory: UrlMemory, now_wall: float, recent_seconds: float) -> UrlMemory:
    """All'avvio il contatore di conferma riparte. Un'ondata vecchia non è un avviso di questa esecuzione."""
    recent = (
        memory.alerted_for_current_wave
        and memory.last_wave_at is not None
        and 0 <= now_wall - memory.last_wave_at <= recent_seconds
    )
    return replace(memory, oos_streak=0, alerted_for_current_wave=recent)


def _on_in_stock(
    memory: UrlMemory,
    observation: Observation,
    when: datetime,
    now_mono: float,
    settings: Settings,
) -> Decision:
    messages = _recovery_messages(memory, observation.url, when, observation.label)
    notices = memory.notices
    last_notice = memory.last_notice_at
    last_wave = memory.last_wave_at
    alerted = memory.alerted_for_current_wave
    skipped = ""
    if memory.state != "in_stock" or notices < 1:
        if _in_cooldown(memory, now_mono, settings):
            # Nessun Telegram: questa vista non apre un'ondata, quindi non avrà un «esaurita».
            notices = max(notices, settings.renotify_max)
            alerted = False
            skipped = "cooldown"
        else:
            messages.append(
                in_stock_message(
                    observation.name,
                    observation.price,
                    observation.url,
                    when,
                    repeat=False,
                    label=observation.label,
                )
            )
            notices = 1
            last_notice = now_mono
            last_wave = now_mono
            alerted = True
    elif (
        notices < settings.renotify_max
        and last_notice is not None
        and now_mono - last_notice >= settings.renotify_interval
    ):
        messages.append(
            in_stock_message(
                observation.name,
                observation.price,
                observation.url,
                when,
                repeat=True,
                label=observation.label,
            )
        )
        notices += 1
        last_notice = now_mono
    updated = UrlMemory(
        state="in_stock",
        name=observation.name or memory.name,
        price=observation.price or memory.price,
        notices=notices,
        last_notice_at=last_notice,
        last_wave_at=last_wave,
        last_seen_available_at=now_mono,
        oos_streak=0,
        alerted_for_current_wave=alerted,
        last_check_at=memory.last_check_at,
    )
    return Decision(
        updated,
        tuple(messages),
        None,
        _log_note(updated, settings, now_mono),
        skipped,
    )


def _on_out_of_stock(
    memory: UrlMemory,
    observation: Observation,
    when: datetime,
    now_mono: float,
    settings: Settings,
) -> Decision:
    messages = _recovery_messages(memory, observation.url, when, observation.label)
    if memory.state != "in_stock" or not memory.alerted_for_current_wave:
        updated = UrlMemory(
            state="out_of_stock",
            name=observation.name or memory.name,
            price=None,
            last_wave_at=memory.last_wave_at,
            last_seen_available_at=memory.last_seen_available_at,
            oos_streak=0,
            alerted_for_current_wave=False,
            last_check_at=memory.last_check_at,
        )
        return Decision(updated, tuple(messages), None, _log_note(updated, settings, now_mono))

    streak = memory.oos_streak + 1
    elapsed = _since_available(memory, now_mono)
    confirmed = streak >= settings.oos_confirm_checks and elapsed >= settings.oos_min_seconds
    if not confirmed:
        updated = replace(
            memory,
            name=observation.name or memory.name,
            oos_streak=streak,
            failure_streak=0,
            failure_alerted=False,
            unknown_streak=0,
            unknown_alerted=False,
        )
        # I messaggi di recupero rete restano; «esaurita» no.
        return Decision(updated, tuple(messages), None, _log_note(updated, settings, now_mono))

    messages.append(
        out_of_stock_message(
            observation.name or memory.name,
            observation.url,
            when,
            observation.label,
        )
    )
    updated = UrlMemory(
        state="out_of_stock",
        name=observation.name or memory.name,
        price=None,
        last_wave_at=memory.last_wave_at,
        last_seen_available_at=memory.last_seen_available_at,
        oos_streak=0,
        alerted_for_current_wave=False,
        last_check_at=memory.last_check_at,
    )
    return Decision(updated, tuple(messages), None, _log_note(updated, settings, now_mono))


def _in_cooldown(memory: UrlMemory, now_mono: float, settings: Settings) -> bool:
    if memory.last_wave_at is None or settings.restock_cooldown <= 0:
        return False
    return now_mono - memory.last_wave_at < settings.restock_cooldown


def _since_available(memory: UrlMemory, now_mono: float) -> float:
    if memory.last_seen_available_at is None:
        return settings_elapsed_unknown()
    return now_mono - memory.last_seen_available_at


def settings_elapsed_unknown() -> float:
    """Senza un orario salvato, conta solo il numero di controlli esauriti di fila."""
    return 10**9


def _log_note(memory: UrlMemory, settings: Settings, now_mono: float) -> str:
    shown = min(memory.oos_streak, settings.oos_confirm_checks)
    parts = [f"conferma_esaurita={shown}/{settings.oos_confirm_checks}"]
    if memory.state == "in_stock" and memory.oos_streak >= settings.oos_confirm_checks:
        remaining = settings.oos_min_seconds - _since_available(memory, now_mono)
        if remaining > 0:
            parts.append(f"attesa_esaurita={remaining:.0f}s")
    if memory.last_wave_at is not None and settings.restock_cooldown > 0:
        remaining_cool = settings.restock_cooldown - (now_mono - memory.last_wave_at)
        if remaining_cool > 0:
            parts.append(f"cooldown={remaining_cool:.0f}s")
    return " ".join(parts)


def _recovery_messages(
    memory: UrlMemory,
    url: str,
    when: datetime,
    label: str | None = None,
) -> list[str]:
    messages: list[str] = []
    if memory.failure_alerted:
        messages.append(failure_recovered_message(url, when, label))
    if memory.unknown_alerted:
        messages.append(layout_recovered_message(url, when, label))
    return messages
