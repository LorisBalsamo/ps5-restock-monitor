"""Invio messaggi e lettura di getUpdates. Il token non viene mai scritto nei log."""

from __future__ import annotations

import http.client
import json
import ssl


class TelegramError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


def is_chat_gone(exc: TelegramError) -> bool:
    """L'utente ha bloccato il bot, oppure la chat non esiste più."""
    text = str(exc).lower()
    if exc.status == 403:
        return True
    return exc.status == 400 and ("chat not found" in text or "chat_id is empty" in text)


def fanout(chat_ids: list[str], send) -> tuple[int, list[str], list[tuple[str, str]]]:
    """Manda lo stesso testo in parallelo. Ritorna (inviati, chat sparite, altri errori)."""
    from concurrent.futures import ThreadPoolExecutor, as_completed

    if not chat_ids:
        return 0, [], []
    sent = 0
    gone: list[str] = []
    failed: list[tuple[str, str]] = []
    workers = min(8, len(chat_ids))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(send, chat_id): chat_id for chat_id in chat_ids}
        for future in as_completed(futures):
            chat_id = futures[future]
            try:
                future.result()
            except TelegramError as exc:
                if is_chat_gone(exc):
                    gone.append(chat_id)
                else:
                    failed.append((chat_id, str(exc)))
            except Exception as exc:  # noqa: BLE001 — un invio non deve bloccare gli altri
                failed.append((chat_id, str(exc)))
            else:
                sent += 1
    return sent, gone, failed


def send_message(token: str, chat_id: str, text: str, timeout: float = 20) -> None:
    _api(
        token,
        "sendMessage",
        {"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
        timeout,
    )


def get_updates(
    token: str,
    offset: int | None = None,
    timeout: float = 20,
    long_poll: int = 0,
) -> list[dict]:
    body: dict[str, object] = {"limit": 100, "timeout": long_poll}
    if offset is not None:
        body["offset"] = offset
    payload = _api(token, "getUpdates", body, timeout + long_poll)
    result = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(result, list):
        return []
    return [item for item in result if isinstance(item, dict)]


def get_chats(token: str, timeout: float = 20) -> list[dict[str, str]]:
    payload = {"result": get_updates(token, timeout=timeout)}
    result = payload.get("result") if isinstance(payload, dict) else None
    if not isinstance(result, list):
        return []
    found: dict[str, dict[str, str]] = {}
    for update in result:
        if not isinstance(update, dict):
            continue
        chat = _chat_from_update(update)
        if not chat or "id" not in chat:
            continue
        chat_id = str(chat["id"])
        title = (
            chat.get("title")
            or chat.get("username")
            or " ".join(
                part for part in (chat.get("first_name"), chat.get("last_name")) if part
            )
            or "(senza nome)"
        )
        found[chat_id] = {
            "id": chat_id,
            "type": str(chat.get("type") or "private"),
            "title": str(title),
        }
    return list(found.values())


def _chat_from_update(update: dict) -> dict | None:
    message = update.get("message") or update.get("edited_message") or update.get("channel_post")
    if isinstance(message, dict) and isinstance(message.get("chat"), dict):
        return message["chat"]
    callback = update.get("callback_query")
    if isinstance(callback, dict):
        message = callback.get("message")
        if isinstance(message, dict) and isinstance(message.get("chat"), dict):
            return message["chat"]
    member = update.get("my_chat_member")
    if isinstance(member, dict) and isinstance(member.get("chat"), dict):
        return member["chat"]
    return None


class _TelegramConnection:
    """Connessione riutilizzata verso api.telegram.org, così l'avviso non rifà il TLS."""

    def __init__(self) -> None:
        self._conn: http.client.HTTPSConnection | None = None
        self._context = ssl.create_default_context()

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
        self._conn = None

    def post(self, path: str, data: bytes, timeout: float) -> tuple[int, bytes]:
        last_error: Exception | None = None
        for attempt in (1, 2):
            try:
                if self._conn is None:
                    self._conn = http.client.HTTPSConnection(
                        "api.telegram.org",
                        timeout=timeout,
                        context=self._context,
                    )
                else:
                    self._conn.timeout = timeout
                self._conn.request(
                    "POST",
                    path,
                    body=data,
                    headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                        "Connection": "keep-alive",
                    },
                )
                response = self._conn.getresponse()
                raw = response.read()
                if response.getheader("Connection", "").lower() == "close":
                    self.close()
                return response.status, raw
            except (http.client.HTTPException, TimeoutError, OSError) as exc:
                self.close()
                last_error = exc
                if attempt == 2:
                    raise
        raise TelegramError(f"connessione a Telegram non riuscita: {last_error}")


_TELEGRAM = _TelegramConnection()


def _api(token: str, method: str, body: dict, timeout: float) -> dict:
    data = json.dumps(body).encode("utf-8")
    try:
        status, raw = _TELEGRAM.post(f"/bot{token}/{method}", data, timeout)
    except TimeoutError as exc:
        raise TelegramError("timeout verso Telegram") from exc
    except OSError as exc:
        raise TelegramError(f"connessione a Telegram non riuscita: {exc}") from exc
    except http.client.HTTPException as exc:
        raise TelegramError(f"connessione a Telegram non riuscita: {exc}") from exc
    try:
        payload = json.loads(raw.decode("utf-8"))
    except json.JSONDecodeError as exc:
        raise TelegramError("risposta Telegram non valida") from exc
    if status >= 400 or not isinstance(payload, dict) or not payload.get("ok"):
        description = ""
        if isinstance(payload, dict) and payload.get("description"):
            description = str(payload["description"])
        raise TelegramError(description or f"HTTP {status}", status=status)
    return payload
