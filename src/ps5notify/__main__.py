"""Punto di ingresso: `python -m ps5notify` oppure `python -m ps5notify get-chat-id`."""

from __future__ import annotations

import logging
import sys
from datetime import datetime
from zoneinfo import ZoneInfo

from ps5notify.config import ConfigError, load_settings
from ps5notify.monitor import Monitor
from ps5notify.telegram_client import TelegramError, get_chats

HELP = """\
Uso:
  python -m ps5notify
      controlla le pagine e invia gli avvisi Telegram

  python -m ps5notify get-chat-id
      legge le chat che hanno scritto al bot e stampa il chat id

Prima di get-chat-id apri il bot su Telegram, premi Avvia e invia un messaggio.
"""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    _configure_logging()
    if args[:1] in (["-h"], ["--help"], ["help"]):
        print(HELP)
        return 0
    if args[:1] == ["get-chat-id"]:
        return _get_chat_id()
    if args:
        print(f"Comando sconosciuto: {args[0]}", file=sys.stderr)
        print(HELP, file=sys.stderr)
        return 2
    try:
        settings = load_settings()
    except ConfigError as exc:
        logging.error("%s", exc)
        return 2
    Monitor(settings).run()
    return 0


def _get_chat_id() -> int:
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    if not settings.telegram_bot_token:
        print(
            "Manca TELEGRAM_BOT_TOKEN. Copialo da @BotFather nel file .env.",
            file=sys.stderr,
        )
        return 1
    try:
        chats = get_chats(settings.telegram_bot_token, timeout=settings.request_timeout)
    except TelegramError as exc:
        print(f"Telegram ha risposto con un errore: {exc}", file=sys.stderr)
        print("Controlla che il token sia quello intero dato da @BotFather.", file=sys.stderr)
        return 1
    if not chats:
        print("Nessuna chat trovata.")
        print("Apri Telegram, cerca il tuo bot, premi Avvia e invia un messaggio (per esempio: ciao).")
        print("Poi rilancia: docker compose run --rm notifier get-chat-id")
        return 1
    print("Chat trovate. Copia l'id nel file .env come TELEGRAM_CHAT_ID.")
    for chat in chats:
        print(f"- id: {chat['id']}  tipo: {chat['type']}  nome: {chat['title']}")
    return 0


def _configure_logging() -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(_RomeFormatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(logging.INFO)


class _RomeFormatter(logging.Formatter):
    def formatTime(self, record: logging.LogRecord, datefmt: str | None = None) -> str:
        when = datetime.fromtimestamp(record.created, ZoneInfo("Europe/Rome"))
        return when.strftime("%Y-%m-%d %H:%M:%S")


if __name__ == "__main__":
    sys.exit(main())
