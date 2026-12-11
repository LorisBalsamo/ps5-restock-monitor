"""Ciclo di controllo: scarica, avvisa subito, poi aspetta."""

from __future__ import annotations

import logging
import random
import signal
import threading
import time
from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from ps5notify.commands import apply_command, chat_title, format_status, parse_command, state_label
from ps5notify.config import Settings, Target
from ps5notify.fetch import FetchError, PageClient
from ps5notify.messages import heartbeat_message, split_notifications, startup_message
from ps5notify.parser import parse_product_html
from ps5notify.policy import Decision, Observation, UrlMemory, apply, prepare_loaded_memory
from ps5notify.protection import Pace, note_block, note_success
from ps5notify.schedule import pick_due, seconds_until_next
from ps5notify.state_store import load_store, save_store
from ps5notify.subscribers import audience, load_subscribers, save_subscribers
from ps5notify.telegram_client import TelegramError, fanout, get_updates, is_chat_gone, send_message
from ps5notify.timing import request_gap

ROME = ZoneInfo("Europe/Rome")
LOG = logging.getLogger("ps5notify")


@dataclass
class _CachedPage:
    etag: str | None
    modified: str | None
    state: str
    name: str | None
    price: str | None
    reason: str


class Monitor:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.store = load_store(settings.state_path)
        self._stop = False
        self._startup_sent = False
        self._client = PageClient()
        self._cache: dict[str, _CachedPage] = {}
        self._last_check: dict[str, float | None] = {url: None for url in settings.urls}
        self._jitter: dict[str, float] = {url: 0.0 for url in settings.urls}
        self._initial_due: dict[str, float] = {}
        self._hold_until: dict[str, float] = {}
        self._global_hold = 0.0
        self._pace = Pace()
        self._schedule_started = False
        self._last_fetch_at: float | None = None
        self._rng = random.SystemRandom()
        self._lock = threading.Lock()
        self._subscribers = load_subscribers(settings.subscribers_path)
        now_wall = time.time()
        for url, memory in list(self.store.urls.items()):
            self.store.urls[url] = prepare_loaded_memory(
                memory, now_wall, settings.restock_cooldown
            )

    def request_stop(self, *_args: object) -> None:
        LOG.info("Arresto richiesto, chiudo dopo questo giro.")
        self._stop = True

    def run(self) -> None:
        signal.signal(signal.SIGTERM, self.request_stop)
        signal.signal(signal.SIGINT, self.request_stop)
        LOG.info(
            "Monitor avviato. Ogni modello circa ogni %.1fs ± %.1fs. "
            "Distanza minima tra richieste %.1fs. Modelli: %s. Iscritti: %d. Chat fisse: %d.",
            self.settings.poll_interval,
            self.settings.poll_jitter,
            self.settings.stagger_seconds,
            ", ".join(f"{target.label} ({target.url})" for target in self.settings.targets),
            len(self._subscribers),
            len(self.settings.static_chat_ids),
        )
        if not self.settings.telegram_bot_token:
            LOG.error(
                "Manca TELEGRAM_BOT_TOKEN: controllo la pagina e scrivo nei log, "
                "ma non posso inviare Telegram."
            )
        listener = threading.Thread(target=self._command_loop, name="telegram-updates", daemon=True)
        listener.start()
        while not self._stop:
            self._poll_due()
            if not self._stop:
                self._send_startup()
                self._maybe_heartbeat()
            try:
                save_store(self.settings.state_path, self.store)
            except OSError as exc:
                LOG.error("Non riesco a salvare lo stato su %s: %s", self.settings.state_path, exc)
            if self._stop:
                break
            self._sleep()
        self._client.close()
        LOG.info("Monitor PS5 fermato.")

    def _poll_due(self) -> None:
        self._arm_schedule()
        now_mono = time.monotonic()
        dues = self._due_map(now_mono)
        url = pick_due(now_mono, dues, self.settings.urls)
        if url is None or self._stop:
            return
        gap = self._gap()
        if self._last_fetch_at is not None and now_mono + 0.01 < self._last_fetch_at + gap:
            return
        if now_mono + 0.01 < self._global_hold:
            return
        observation = self._observe(self._target_for(url))
        self._last_fetch_at = time.monotonic()
        self._finish(url, observation)

    def _finish(self, url: str, observation: Observation) -> None:
        when = _now()
        decision = apply(
            self.store.memory_for(url),
            observation,
            when,
            time.monotonic(),
            self.settings,
        )
        messages = self._messages(decision, observation, when)
        # Il messaggio parte prima di log, stato su disco e heartbeat.
        if messages:
            self._broadcast(messages)
        elif decision.skipped_reason:
            LOG.info(
                "Telegram non inviato (%s) | %s",
                decision.skipped_reason,
                observation.label or observation.url,
            )
        self._log_observation(observation, decision)
        decision.memory.last_check_at = time.time()
        self.store.urls[url] = decision.memory
        self._last_check[url] = time.monotonic()
        self._jitter[url] = self._rng.uniform(-self.settings.poll_jitter, self.settings.poll_jitter)
        if decision.backoff_seconds is not None and observation.kind != "stock":
            self._hold_until[url] = time.monotonic() + decision.backoff_seconds
        else:
            self._hold_until[url] = 0.0
        if self._pace.penalty:
            LOG.warning(
                "Ritmo ridotto: attesa extra di circa %.0f secondi dopo questa risposta.",
                self._pace.penalty,
            )

    def _messages(self, decision: Decision, observation: Observation, when: datetime) -> list[str]:
        hard = observation.kind == "blocked" or observation.http_status in (403, 429, 503)
        repeated = (
            observation.kind == "error"
            and decision.memory.failure_streak >= self.settings.failure_threshold
        )
        success = observation.kind == "stock" and observation.state in {"in_stock", "out_of_stock"}
        if hard or repeated:
            detail = observation.error
            if not detail and observation.http_status in (403, 429, 503):
                detail = f"HTTP {observation.http_status}"
            self._pace, delay, pace_message = note_block(
                self._pace,
                base=self.settings.backoff_base,
                maximum=self.settings.backoff_max,
                detail=detail,
                when=when,
                alert_after=self.settings.protection_alert_after,
            )
            self._global_hold = time.monotonic() + delay
            if pace_message:
                return [pace_message]
            LOG.warning(
                "Protezione: %s, attesa circa %.0fs. Avviso Telegram non inviato (%d/%d).",
                detail or "errore",
                delay,
                self._pace.strikes,
                self.settings.protection_alert_after,
            )
            return []
        messages = list(decision.messages)
        if success:
            self._pace, delay, pace_message = note_success(self._pace, when)
            self._global_hold = time.monotonic() + delay if delay else 0.0
            if pace_message:
                messages.append(pace_message)
        return _urgent_first(messages)

    def _observe(self, target: Target) -> Observation:
        cached = self._cache.get(target.url)
        try:
            page = self._client.fetch(
                target.url,
                timeout=self.settings.request_timeout,
                user_agent=self.settings.user_agent,
                etag=cached.etag if cached else None,
                modified=cached.modified if cached else None,
            )
        except FetchError as exc:
            return Observation(
                kind="error",
                url=target.url,
                label=target.label,
                http_status=exc.status,
                error=str(exc),
            )
        if page.not_modified and cached is not None:
            return Observation(
                kind="stock",
                url=target.url,
                label=target.label,
                state=cached.state,
                name=cached.name,
                price=cached.price,
                error=cached.reason,
            )
        if page.blocked_reason:
            return Observation(
                kind="blocked",
                url=target.url,
                label=target.label,
                http_status=page.status,
                error=page.blocked_reason,
            )
        parsed = parse_product_html(page.body)
        if parsed.state in {"in_stock", "out_of_stock"}:
            self._cache[target.url] = _CachedPage(
                page.etag,
                page.last_modified,
                parsed.state,
                parsed.name,
                parsed.price,
                parsed.reason,
            )
        return Observation(
            kind="stock",
            url=target.url,
            label=target.label,
            state=parsed.state,
            name=parsed.name,
            price=parsed.price,
            error=parsed.reason,
        )

    def _arm_schedule(self) -> None:
        if self._schedule_started:
            return
        now = time.monotonic()
        gap = self._gap()
        for index, url in enumerate(self.settings.urls):
            self._initial_due[url] = now + index * gap
        self._schedule_started = True

    def _due_map(self, now_mono: float) -> dict[str, float]:
        interval = self._interval(_now())
        dues: dict[str, float] = {}
        for url in self.settings.urls:
            last = self._last_check[url]
            if last is None:
                due = self._initial_due.get(url, now_mono)
            else:
                due = last + interval + self._jitter.get(url, 0.0)
            dues[url] = max(due, self._hold_until.get(url, 0.0), self._global_hold)
        return dues

    def _interval(self, when: datetime) -> float:
        return self.settings.poll_interval

    def _gap(self) -> float:
        return request_gap(self._interval(_now()), len(self.settings.urls), self.settings.stagger_seconds)

    def _target_for(self, url: str) -> Target:
        for target in self.settings.targets:
            if target.url == url:
                return target
        return Target(url, url)

    def _send_startup(self) -> None:
        if self._startup_sent:
            return
        self._startup_sent = True
        if not self.settings.telegram_bot_token or not self.settings.static_chat_ids:
            LOG.info(
                "Avvio non annunciato: TELEGRAM_CHAT_ID è vuoto, "
                "gli iscritti con /start non ricevono «Monitor avviato» a ogni riavvio."
            )
            return
        text = startup_message(
            [(target.label, target.url) for target in self.settings.targets],
            _now(),
        )
        sent, _gone, _failed = self._deliver(text, list(self.settings.static_chat_ids), drop_dynamic=False)
        if sent:
            LOG.info("Messaggio di avvio inviato a %d chat fisse.", sent)

    def _maybe_heartbeat(self) -> None:
        if not self.settings.heartbeat_enabled or self._stop:
            return
        if not self.settings.telegram_bot_token or not self.settings.static_chat_ids:
            return
        current = _now()
        today = current.date().isoformat()
        if current.hour < self.settings.heartbeat_hour:
            return
        if self.store.last_heartbeat_date == today:
            return
        rows = []
        for target in self.settings.targets:
            memory = self.store.memory_for(target.url)
            rows.append((memory.name or target.label, memory.state, target.url))
        sent, _gone, _failed = self._deliver(
            heartbeat_message(rows, current),
            list(self.settings.static_chat_ids),
            drop_dynamic=False,
        )
        if sent:
            self.store.last_heartbeat_date = today
            LOG.info("Heartbeat giornaliero inviato a %d chat fisse.", sent)

    def _sleep(self) -> None:
        delay = self._sleep_seconds()
        deadline = time.monotonic() + delay
        while not self._stop and time.monotonic() < deadline:
            time.sleep(min(0.2, max(0.0, deadline - time.monotonic())))

    def _sleep_seconds(self) -> float:
        self._arm_schedule()
        now_mono = time.monotonic()
        return seconds_until_next(
            now_mono,
            self._last_fetch_at,
            self._due_map(now_mono),
            self.settings.urls,
            self._gap(),
        )

    def _broadcast(self, messages: list[str]) -> None:
        public, admin = split_notifications(messages)
        if public:
            with self._lock:
                targets = audience(self.settings.static_chat_ids, self._subscribers)
            self._send_group(public, targets, drop_dynamic=True, audience_name="iscritti")
        if admin:
            if not self.settings.static_chat_ids:
                for text in admin:
                    LOG.info(
                        "Avviso operativo solo nei log (TELEGRAM_CHAT_ID vuoto):\n%s",
                        text,
                    )
            else:
                self._send_group(
                    admin,
                    list(self.settings.static_chat_ids),
                    drop_dynamic=False,
                    audience_name="chat fisse",
                )

    def _send_group(
        self,
        messages: list[str],
        chat_ids: list[str],
        *,
        drop_dynamic: bool,
        audience_name: str,
    ) -> None:
        if not self.settings.telegram_bot_token or not chat_ids:
            for text in messages:
                LOG.info("Telegram non configurato, messaggio non inviato:\n%s", text)
            return
        for text in messages:
            sent, gone, failed = self._deliver(text, chat_ids, drop_dynamic=drop_dynamic)
            LOG.info(
                "Telegram inviato a %d %s | %s",
                sent,
                audience_name,
                text.splitlines()[0] if text else "",
            )
            for chat_id, error in failed:
                LOG.error("Invio Telegram non riuscito per %s: %s", chat_id, error)
            if gone:
                LOG.info("Chat rimosse perché il bot non può più scriverci: %s", ", ".join(gone))

    def _deliver(self, text: str, chat_ids: list[str], *, drop_dynamic: bool) -> tuple[int, list[str], list[tuple[str, str]]]:
        timeout = min(8.0, self.settings.request_timeout)

        def send(chat_id: str) -> None:
            send_message(self.settings.telegram_bot_token, chat_id, text, timeout=timeout)

        sent, gone, failed = fanout(chat_ids, send)
        if gone:
            removed: list[str] = []
            with self._lock:
                for chat_id in gone:
                    if drop_dynamic and chat_id in self._subscribers:
                        self._subscribers.pop(chat_id, None)
                        removed.append(chat_id)
                    elif chat_id in self.settings.static_chat_ids:
                        LOG.error(
                            "Chat fissa non raggiungibile, resta in TELEGRAM_CHAT_ID: %s",
                            chat_id,
                        )
                if removed:
                    save_subscribers(self.settings.subscribers_path, self._subscribers)
            for chat_id in removed:
                LOG.info("Iscritto rimosso (bot bloccato o chat inesistente): %s", chat_id)
        return sent, gone, failed

    def _command_loop(self) -> None:
        if not self.settings.telegram_bot_token:
            return
        offset: int | None = None
        while not self._stop:
            try:
                updates = get_updates(
                    self.settings.telegram_bot_token,
                    offset=offset,
                    timeout=self.settings.request_timeout,
                    long_poll=20,
                )
            except TelegramError as exc:
                LOG.warning("getUpdates non riuscito: %s", exc)
                if self._stop:
                    return
                time.sleep(2)
                continue
            for update in updates:
                update_id = update.get("update_id")
                if isinstance(update_id, int):
                    offset = update_id + 1
                self._handle_update(update)

    def _handle_update(self, update: dict) -> None:
        message = update.get("message") or update.get("channel_post") or {}
        if not isinstance(message, dict):
            return
        chat = message.get("chat") if isinstance(message.get("chat"), dict) else None
        if not chat or "id" not in chat:
            return
        command = parse_command(message.get("text") if isinstance(message.get("text"), str) else None)
        if command is None:
            return
        chat_id = str(chat["id"])
        title = chat_title(chat)
        with self._lock:
            reply, self._subscribers = apply_command(
                command,
                chat_id,
                title,
                self._subscribers,
                self._status_text(),
                _now().strftime("%Y-%m-%dT%H:%M:%S"),
            )
            save_subscribers(self.settings.subscribers_path, self._subscribers)
        try:
            send_message(
                self.settings.telegram_bot_token,
                chat_id,
                reply,
                timeout=min(8.0, self.settings.request_timeout),
            )
        except TelegramError as exc:
            if is_chat_gone(exc):
                with self._lock:
                    self._subscribers.pop(chat_id, None)
                    save_subscribers(self.settings.subscribers_path, self._subscribers)
                LOG.info("Iscritto rimosso (bot bloccato o chat inesistente): %s", chat_id)
            else:
                LOG.error("Risposta al comando non inviata a %s: %s", chat_id, exc)

    def _status_text(self) -> str:
        rows = []
        for target in self.settings.targets:
            memory = self.store.memory_for(target.url)
            checked = _format_check(memory)
            rows.append((memory.name or target.label, state_label(memory.state), checked))
        return format_status(rows)

    def _log_observation(self, observation: Observation, decision: Decision) -> None:
        if observation.kind == "blocked":
            LOG.warning(
                "Blocco su %s: %s",
                observation.label or observation.url,
                observation.error,
            )
            return
        if observation.kind == "error":
            status = (
                f"HTTP {observation.http_status}"
                if observation.http_status is not None
                else "rete"
            )
            LOG.warning(
                "Errore (%s) su %s: %s",
                status,
                observation.label or observation.url,
                observation.error,
            )
            return
        note = f" | {decision.log_note}" if decision.log_note else ""
        if observation.state == "in_stock":
            LOG.info(
                "DISPONIBILE | %s | %s | %s | segnale=%s%s",
                observation.name or observation.label or "prodotto",
                observation.price or "prezzo non indicato",
                observation.url,
                observation.error or "n/d",
                note,
            )
            return
        if observation.state == "out_of_stock":
            holding = decision.memory.state == "in_stock"
            title = "Esaurita (in conferma)" if holding else "Esaurita"
            LOG.info(
                "%s | %s | %s | segnale=%s%s",
                title,
                observation.name or observation.label or "prodotto",
                observation.url,
                observation.error or "n/d",
                note,
            )
            return
        LOG.warning(
            "Segnale non riconosciuto | %s | motivo=%s",
            observation.url,
            observation.error,
        )


def _urgent_first(messages: list[str]) -> list[str]:
    def rank(text: str) -> int:
        if text.startswith("DISPONIBILE") or text.startswith("Ancora disponibile"):
            return 0
        if text.startswith("Di nuovo esaurita"):
            return 1
        return 2

    return sorted(messages, key=rank)


def _format_check(memory: UrlMemory) -> str | None:
    if memory.last_check_at is None:
        return None
    when = datetime.fromtimestamp(memory.last_check_at, ROME)
    return when.strftime("%d/%m/%Y %H:%M:%S")


def _now() -> datetime:
    return datetime.now(ROME)
