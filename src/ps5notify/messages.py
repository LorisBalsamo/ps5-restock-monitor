"""Testi Telegram, in italiano."""

from __future__ import annotations

from datetime import datetime

ROME_LABEL = "Roma"


def format_when(when: datetime) -> str:
    return when.strftime("%d/%m/%Y %H:%M:%S")


def startup_message(pages: tuple[tuple[str, str], ...] | list[tuple[str, str]], when: datetime) -> str:
    lines = [
        "Monitor PS5 avviato.",
        "Modelli controllati:",
    ]
    lines.extend(f"- {label}: {url}" for label, url in pages)
    lines.append(f"Ora: {format_when(when)} ({ROME_LABEL})")
    lines.append("Se leggi questo messaggio, bot e chat sono configurati bene.")
    return "\n".join(lines)


def in_stock_message(
    name: str | None,
    price: str | None,
    url: str,
    when: datetime,
    *,
    repeat: bool,
    label: str | None = None,
) -> str:
    title = "Ancora disponibile" if repeat else "DISPONIBILE"
    lines = [f"{title}: {_model_name(label, name)}"]
    if price:
        lines.append(f"Prezzo: {price}")
    lines.append(url)
    lines.append(f"{format_when(when)} ({ROME_LABEL})")
    if not repeat:
        lines.append(
            "Apri il link da già loggato, con il pagamento salvato: le scorte durano poco."
        )
    return "\n".join(lines)


def out_of_stock_message(
    name: str | None,
    url: str,
    when: datetime,
    label: str | None = None,
) -> str:
    return "\n".join(
        [
            f"Di nuovo esaurita: {_model_name(label, name)}",
            url,
            f"{format_when(when)} ({ROME_LABEL})",
        ]
    )


def layout_message(url: str, when: datetime, label: str | None = None) -> str:
    return "\n".join(
        [
            "Attenzione: la pagina non contiene più i segnali di disponibilità che riconosco (possibile cambio del sito).",
            *([label] if label else []),
            url,
            f"{format_when(when)} ({ROME_LABEL})",
            "Il monitor continua, ma un silenzio adesso non significa che sia esaurita.",
        ]
    )


def failure_message(
    url: str,
    status: int | None,
    error: str | None,
    when: datetime,
    label: str | None = None,
) -> str:
    if status in (403, 429):
        head = (
            f"Attenzione: PlayStation sta limitando le richieste (HTTP {status}). "
            "Rallento i controlli per non far bloccare la connessione."
        )
    else:
        head = "Attenzione: non riesco a leggere la pagina da diversi tentativi."
    lines = [head]
    if label:
        lines.append(label)
    lines.append(url)
    if error:
        lines.append(f"Errore: {error}")
    lines.append(f"{format_when(when)} ({ROME_LABEL})")
    return "\n".join(lines)


def blocked_message(detail: str | None, when: datetime) -> str:
    lines = [
        "Attenzione: PlayStation potrebbe aver bloccato temporaneamente questo server "
        "(troppe richieste, captcha o errori ripetuti).",
        "Rallento i controlli. Dopo risposte normali la velocità torna su piano piano, non di colpo.",
    ]
    if detail:
        lines.append(f"Dettaglio: {detail}")
    lines.append(f"{format_when(when)} ({ROME_LABEL})")
    return "\n".join(lines)


def pace_restored_message(when: datetime) -> str:
    return "\n".join(
        [
            "PlayStation risponde di nuovo in modo normale. I controlli tornano alla velocità solita.",
            f"{format_when(when)} ({ROME_LABEL})",
        ]
    )


def failure_recovered_message(url: str, when: datetime, label: str | None = None) -> str:
    return "\n".join(
        [
            "La pagina risponde di nuovo.",
            *([label] if label else []),
            url,
            f"{format_when(when)} ({ROME_LABEL})",
        ]
    )


def layout_recovered_message(url: str, when: datetime, label: str | None = None) -> str:
    return "\n".join(
        [
            "I segnali di disponibilità sulla pagina sono di nuovo riconoscibili.",
            *([label] if label else []),
            url,
            f"{format_when(when)} ({ROME_LABEL})",
        ]
    )


def heartbeat_message(
    rows: list[tuple[str | None, str | None, str]],
    when: datetime,
) -> str:
    lines = [f"Controllo giornaliero: monitor PS5 attivo. {format_when(when)} ({ROME_LABEL})"]
    labels = {
        "in_stock": "disponibile",
        "out_of_stock": "esaurita",
        "unknown": "segnale non riconosciuto",
    }
    for name, state, url in rows:
        label = labels.get(state or "", "non ancora controllata")
        lines.append(f"- {name or url}: {label}")
    return "\n".join(lines)


def is_public_stock_alert(text: str) -> bool:
    """Solo gli avvisi di disponibilità. Tutto il resto è un messaggio di servizio."""
    first = text.splitlines()[0].strip() if text else ""
    return (
        first.startswith("DISPONIBILE:")
        or first.startswith("Ancora disponibile:")
        or first.startswith("Di nuovo esaurita:")
    )


def split_notifications(messages: list[str]) -> tuple[list[str], list[str]]:
    public: list[str] = []
    admin: list[str] = []
    for text in messages:
        if is_public_stock_alert(text):
            public.append(text)
        else:
            admin.append(text)
    return public, admin


def _model_name(label: str | None, name: str | None) -> str:
    if label and name and label.casefold() not in name.casefold():
        return f"{label} — {name}"
    return name or label or "PlayStation 5"
