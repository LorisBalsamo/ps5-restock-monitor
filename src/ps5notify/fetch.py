"""Scarica la pagina prodotto con connessione riutilizzata, gzip e richieste condizionali."""

from __future__ import annotations

import gzip
import http.client
import ssl
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass

DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

MAX_BYTES = 5_000_000

BROWSER_HEADERS = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "it-IT,it;q=0.9,en-US;q=0.8,en;q=0.7",
    "Accept-Encoding": "gzip",
    "Cache-Control": "no-cache",
    "Pragma": "no-cache",
    "Upgrade-Insecure-Requests": "1",
    "Sec-Fetch-Dest": "document",
    "Sec-Fetch-Mode": "navigate",
    "Sec-Fetch-Site": "none",
    "Sec-Fetch-User": "?1",
    "Cookie": "country=IT",
    "Connection": "keep-alive",
}

# Frasi delle pagine di blocco. Non basta la parola «akamai»: compare anche negli URL dei CDN.
_BLOCK_MARKERS = (
    "access denied",
    "errors.edgesuite.net",
    "pardon our interruption",
    "bm-verify",
    "reference #",
    "you don't have permission to access",
    "request unsuccessful",
    "incapsula incident",
    "are you a human",
    "captcha",
    "bot manager",
)


class FetchError(Exception):
    def __init__(self, message: str, status: int | None = None) -> None:
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class PageResponse:
    status: int
    body: str
    etag: str | None
    last_modified: str | None
    not_modified: bool
    blocked_reason: str | None


def block_reason(status: int | None, body: str) -> str | None:
    """403, 429, oppure una pagina di captcha/Akamai al posto del prodotto."""
    if status in (403, 429):
        return f"HTTP {status}"
    if _looks_like_product(body):
        return None
    lowered = body.lower()
    for marker in _BLOCK_MARKERS:
        if marker in lowered:
            return marker
    return None


def _looks_like_product(body: str) -> bool:
    return "GameCTA" in body or "msgid_not_available_purchase" in body or "webctas" in body


class PageClient:
    """Tiene aperta la connessione HTTPS verso PlayStation e manda If-None-Match se può."""

    def __init__(self) -> None:
        self._conn: http.client.HTTPSConnection | None = None
        self._host: str | None = None
        self._context = ssl.create_default_context()

    def close(self) -> None:
        if self._conn is not None:
            try:
                self._conn.close()
            except OSError:
                pass
        self._conn = None
        self._host = None

    def fetch(
        self,
        url: str,
        timeout: float,
        user_agent: str = DEFAULT_USER_AGENT,
        etag: str | None = None,
        modified: str | None = None,
    ) -> PageResponse:
        last_error: Exception | None = None
        for attempt in (1, 2):
            try:
                return self._fetch_once(url, timeout, user_agent, etag, modified)
            except FetchError:
                raise
            except (http.client.HTTPException, TimeoutError, OSError) as exc:
                self.close()
                last_error = exc
                if attempt == 2:
                    raise FetchError(f"connessione non riuscita: {exc}") from exc
        raise FetchError(f"connessione non riuscita: {last_error}")

    def _fetch_once(
        self,
        url: str,
        timeout: float,
        user_agent: str,
        etag: str | None,
        modified: str | None,
    ) -> PageResponse:
        parts = urllib.parse.urlsplit(url)
        if parts.scheme != "https" or not parts.hostname:
            raise FetchError(f"URL non valido: {url}")
        host = parts.netloc
        if self._conn is None or self._host != host:
            self.close()
            self._conn = http.client.HTTPSConnection(
                parts.hostname,
                port=parts.port or 443,
                timeout=timeout,
                context=self._context,
            )
            self._host = host
        else:
            self._conn.timeout = timeout
        path = parts.path or "/"
        if parts.query:
            path = f"{path}?{parts.query}"
        headers = dict(BROWSER_HEADERS)
        headers["User-Agent"] = user_agent
        if etag:
            headers["If-None-Match"] = etag
        if modified:
            headers["If-Modified-Since"] = modified
        assert self._conn is not None
        self._conn.request("GET", path, headers=headers)
        response = self._conn.getresponse()
        raw = response.read(MAX_BYTES + 1)
        if response.getheader("Connection", "").lower() == "close":
            self.close()
        if len(raw) > MAX_BYTES:
            self.close()
            raise FetchError("risposta troppo grande", status=response.status)
        encoding = response.getheader("Content-Encoding", "") or ""
        etag_out = response.getheader("ETag")
        modified_out = response.getheader("Last-Modified")
        if response.status == 304:
            return PageResponse(304, "", etag_out or etag, modified_out or modified, True, None)
        body = decode_body(raw, encoding) if raw else ""
        reason = block_reason(response.status, body)
        if response.status != 200 and reason is None:
            raise FetchError(f"HTTP {response.status}", status=response.status)
        return PageResponse(response.status, body, etag_out, modified_out, False, reason)


def fetch_html(url: str, timeout: float, user_agent: str = DEFAULT_USER_AGENT) -> str:
    headers = dict(BROWSER_HEADERS)
    headers["User-Agent"] = user_agent
    request = urllib.request.Request(url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = getattr(response, "status", 200)
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise FetchError("risposta troppo grande", status=status)
            if status != 200:
                raise FetchError(f"HTTP {status}", status=status)
            encoding = response.headers.get("Content-Encoding", "")
            body = decode_body(raw, encoding)
            return body
    except FetchError:
        raise
    except urllib.error.HTTPError as exc:
        raise FetchError(f"HTTP {exc.code}", status=exc.code) from exc
    except urllib.error.URLError as exc:
        reason = getattr(exc, "reason", exc)
        raise FetchError(f"connessione non riuscita: {reason}") from exc
    except TimeoutError as exc:
        raise FetchError("timeout") from exc
    except OSError as exc:
        raise FetchError(f"errore di rete: {exc}") from exc


def decode_body(raw: bytes, content_encoding: str = "") -> str:
    if "gzip" in content_encoding.lower() or raw.startswith(b"\x1f\x8b"):
        try:
            raw = gzip.decompress(raw)
        except OSError as exc:
            raise FetchError("risposta gzip non valida") from exc
    return raw.decode("utf-8", "replace")
