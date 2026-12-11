"""Chat che hanno scritto /start. Il file sta accanto allo stato, sul volume Docker."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass


@dataclass
class Subscriber:
    chat_id: str
    title: str
    subscribed_at: str

    def to_dict(self) -> dict[str, str]:
        return {
            "chat_id": self.chat_id,
            "title": self.title,
            "subscribed_at": self.subscribed_at,
        }


def load_subscribers(path: str) -> dict[str, Subscriber]:
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return {}
    except (OSError, json.JSONDecodeError):
        return {}
    items = raw.get("subscribers") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return {}
    found: dict[str, Subscriber] = {}
    for item in items:
        if not isinstance(item, dict) or not item.get("chat_id"):
            continue
        chat_id = str(item["chat_id"])
        found[chat_id] = Subscriber(
            chat_id=chat_id,
            title=str(item.get("title") or chat_id),
            subscribed_at=str(item.get("subscribed_at") or ""),
        )
    return found


def save_subscribers(path: str, subscribers: dict[str, Subscriber]) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    payload = {"subscribers": [item.to_dict() for item in subscribers.values()]}
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temporary, path)


def audience(static_ids: tuple[str, ...] | list[str], subscribers: dict[str, Subscriber]) -> list[str]:
    """Chat fisse più iscritti, senza duplicati. L'ordine tiene prima gli id statici."""
    found: list[str] = []
    for chat_id in list(static_ids) + list(subscribers):
        if chat_id and chat_id not in found:
            found.append(chat_id)
    return found
