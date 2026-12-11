"""Stato persistente sul volume Docker, così un riavvio non perde il restock in corso."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field

from ps5notify.policy import UrlMemory


@dataclass
class Store:
    urls: dict[str, UrlMemory] = field(default_factory=dict)
    last_heartbeat_date: str | None = None

    def memory_for(self, url: str) -> UrlMemory:
        if url not in self.urls:
            self.urls[url] = UrlMemory()
        return self.urls[url]


def load_store(path: str) -> Store:
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except FileNotFoundError:
        return Store()
    except (OSError, json.JSONDecodeError):
        return Store()
    if not isinstance(raw, dict):
        return Store()
    urls_raw = raw.get("urls") if isinstance(raw.get("urls"), dict) else {}
    urls = {
        url: UrlMemory.from_dict(value if isinstance(value, dict) else {})
        for url, value in urls_raw.items()
    }
    heartbeat = raw.get("last_heartbeat_date")
    if not isinstance(heartbeat, str):
        heartbeat = None
    return Store(urls=urls, last_heartbeat_date=heartbeat)


def save_store(path: str, store: Store) -> None:
    directory = os.path.dirname(path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    payload = {
        "urls": {url: memory.to_dict() for url, memory in store.urls.items()},
        "last_heartbeat_date": store.last_heartbeat_date,
    }
    temporary = f"{path}.tmp"
    with open(temporary, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    os.replace(temporary, path)
