"""Comandi del bot. Niente rete: il monitor manda la risposta."""

from __future__ import annotations

from ps5notify.subscribers import Subscriber

COMMANDS = ("/start", "/stop", "/status", "/help")


def parse_command(text: str | None) -> str | None:
    if not text:
        return None
    token = text.strip().split()[0] if text.strip() else ""
    if token.startswith("/") and "@" in token:
        token = token.split("@", 1)[0]
    token = token.lower()
    if token in COMMANDS:
        return token
    return None


def chat_title(chat: dict) -> str:
    title = chat.get("title") or chat.get("username")
    if title:
        return str(title)
    name = " ".join(part for part in (chat.get("first_name"), chat.get("last_name")) if part)
    return name or str(chat.get("id") or "")


def apply_command(
    command: str,
    chat_id: str,
    title: str,
    subscribers: dict[str, Subscriber],
    status_text: str,
    subscribed_at: str,
) -> tuple[str, dict[str, Subscriber]]:
    updated = dict(subscribers)
    if command == "/start":
        updated[chat_id] = Subscriber(chat_id, title or chat_id, subscribed_at)
        reply = (
            "Sei iscritto agli avvisi PS5.\n"
            "Ti scrivo quando una console torna acquistabile, e quando torna esaurita per davvero.\n"
            "Comandi: /status, /stop, /help\n\n"
            f"{status_text}"
        )
        return reply, updated
    if command == "/stop":
        updated.pop(chat_id, None)
        return "Iscrizione annullata. Non riceverai altri avvisi. Per ricominciare: /start", updated
    if command == "/status":
        return status_text, updated
    return (
        "Comandi:\n"
        "/start — iscriviti agli avvisi\n"
        "/stop — annulla l'iscrizione\n"
        "/status — stato delle console\n"
        "/help — questo elenco",
        updated,
    )


def format_status(rows: list[tuple[str, str, str | None]]) -> str:
    """Righe (nome, stato, ora ultimo controllo oppure None)."""
    if not rows:
        return "Nessun modello controllato."
    lines = ["Stato attuale:"]
    for label, state, checked in rows:
        when = f" (ultimo controllo {checked})" if checked else ""
        lines.append(f"- {label}: {state}{when}")
    return "\n".join(lines)


def state_label(state: str | None) -> str:
    if state == "in_stock":
        return "disponibile"
    if state == "out_of_stock":
        return "esaurita"
    return "non ancora controllata"
