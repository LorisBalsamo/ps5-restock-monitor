"""Una sola richiesta alla volta, distanziata dalle altre."""

from __future__ import annotations


def pick_due(now: float, next_ok: dict[str, float], order: tuple[str, ...]) -> str | None:
    """La pagina in scadenza da più tempo, nell'ordine configurato a parità di tempo."""
    due = [url for url in order if now >= next_ok.get(url, 0.0)]
    if not due:
        return None
    return min(due, key=lambda url: (next_ok.get(url, 0.0), order.index(url)))


def seconds_until_next(
    now: float,
    last_fetch_at: float | None,
    next_ok: dict[str, float],
    order: tuple[str, ...],
    stagger: float,
) -> float:
    """Attesa fino al prossimo controllo, senza avvicinare due richieste più di `stagger`."""
    if not order:
        return stagger
    earliest = min(next_ok.get(url, now) for url in order)
    not_before = now if last_fetch_at is None else last_fetch_at + max(0.0, stagger)
    return max(0.0, max(not_before, earliest) - now)
