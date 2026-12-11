"""Configurazione da variabili d'ambiente."""

from __future__ import annotations

import os
from dataclasses import dataclass

from ps5notify.timing import TimeWindow

# Modelli nuovi su PlayStation Italia. Le pagine ricondizionate non ci sono.
DISC_URL = "https://www.playstation.com/it-it/ps5/1-tb-disc/"
DIGITAL_URL = "https://www.playstation.com/it-it/ps5/digital-edition-825-gb/"
PRO_URL = "https://www.playstation.com/it-it/ps5/ps5-pro/buy-now/"

# Il primo esempio di .env aveva solo il disco. Chi non l'ha cambiato
# passa ai tre modelli senza dover riscrivere il file.
LEGACY_DISC_ONLY = (DISC_URL,)


class ConfigError(Exception):
    pass


@dataclass(frozen=True)
class Target:
    url: str
    label: str


BUILTIN_TARGETS: tuple[Target, ...] = (
    Target(DISC_URL, "PS5 1TB con lettore"),
    Target(DIGITAL_URL, "PS5 Digital Edition"),
    Target(PRO_URL, "PS5 Pro"),
)

_WATCH_FLAGS = {
    DISC_URL: "WATCH_DISC",
    DIGITAL_URL: "WATCH_DIGITAL",
    PRO_URL: "WATCH_PRO",
}


@dataclass(frozen=True)
class Settings:
    telegram_bot_token: str
    telegram_chat_id: str
    targets: tuple[Target, ...]
    poll_interval: float
    poll_jitter: float
    stagger_seconds: float
    renotify_interval: float
    renotify_max: int
    heartbeat_enabled: bool
    heartbeat_hour: int
    request_timeout: float
    failure_threshold: int
    unknown_threshold: int
    backoff_base: float
    backoff_max: float
    state_path: str
    user_agent: str
    hot_interval: float = 6
    hot_windows: tuple[TimeWindow, ...] = ()
    oos_confirm_checks: int = 5
    oos_min_seconds: float = 60
    restock_cooldown: float = 300
    protection_alert_after: int = 3
    static_chat_ids: tuple[str, ...] = ()
    subscribers_path: str = "/data/subscribers.json"

    @property
    def urls(self) -> tuple[str, ...]:
        return tuple(target.url for target in self.targets)


def load_settings(environ: dict[str, str] | None = None) -> Settings:
    env = os.environ if environ is None else environ
    urls = _urls(env.get("PRODUCT_URLS") or env.get("PRODUCT_URL") or "")
    poll_interval, poll_jitter, hot_interval, stagger, hot_windows = _timing(env)

    renotify_interval = _float(env, "RENOTIFY_INTERVAL_SECONDS", 60)
    renotify_max = _int(env, "RENOTIFY_MAX", 3)
    if renotify_interval <= 0:
        raise ConfigError("RENOTIFY_INTERVAL_SECONDS deve essere maggiore di zero.")
    if renotify_max < 1:
        raise ConfigError("RENOTIFY_MAX deve essere almeno 1.")

    oos_confirm_checks = _int(env, "OUT_OF_STOCK_CONFIRM_CHECKS", 5)
    oos_min_seconds = _float(env, "OUT_OF_STOCK_MIN_SECONDS", 60)
    restock_cooldown = _float(env, "RESTOCK_COOLDOWN_SECONDS", 300)
    if oos_confirm_checks < 1:
        raise ConfigError("OUT_OF_STOCK_CONFIRM_CHECKS deve essere almeno 1.")
    if oos_min_seconds < 0:
        raise ConfigError("OUT_OF_STOCK_MIN_SECONDS non può essere negativo.")
    if restock_cooldown < 0:
        raise ConfigError("RESTOCK_COOLDOWN_SECONDS non può essere negativo.")
    protection_alert_after = _int(env, "PROTECTION_ALERT_AFTER", 3)
    if protection_alert_after < 1:
        raise ConfigError("PROTECTION_ALERT_AFTER deve essere almeno 1.")

    heartbeat_hour = _int(env, "HEARTBEAT_HOUR", 9)
    if not 0 <= heartbeat_hour <= 23:
        raise ConfigError("HEARTBEAT_HOUR deve essere tra 0 e 23.")

    timeout = _float(env, "REQUEST_TIMEOUT_SECONDS", 20)
    if timeout <= 0:
        raise ConfigError("REQUEST_TIMEOUT_SECONDS deve essere maggiore di zero.")

    failure_threshold = _int(env, "FAILURE_THRESHOLD", 5)
    unknown_threshold = _int(env, "UNKNOWN_THRESHOLD", 3)
    if failure_threshold < 1 or unknown_threshold < 1:
        raise ConfigError("FAILURE_THRESHOLD e UNKNOWN_THRESHOLD devono essere almeno 1.")

    backoff_base = _float(env, "BACKOFF_BASE_SECONDS", 30)
    backoff_max = _float(env, "BACKOFF_MAX_SECONDS", 900)
    if backoff_base <= 0 or backoff_max < backoff_base:
        raise ConfigError("BACKOFF_MAX_SECONDS deve essere maggiore o uguale a BACKOFF_BASE_SECONDS.")

    user_agent = (env.get("USER_AGENT") or "").strip()
    if not user_agent:
        from ps5notify.fetch import DEFAULT_USER_AGENT

        user_agent = DEFAULT_USER_AGENT

    return Settings(
        telegram_bot_token=(env.get("TELEGRAM_BOT_TOKEN") or "").strip(),
        telegram_chat_id=(env.get("TELEGRAM_CHAT_ID") or "").strip(),
        static_chat_ids=_chat_ids(env.get("TELEGRAM_CHAT_ID") or ""),
        subscribers_path=_subscribers_path(env),
        targets=_targets(env, urls),
        stagger_seconds=stagger,
        poll_interval=poll_interval,
        poll_jitter=poll_jitter,
        renotify_interval=renotify_interval,
        renotify_max=renotify_max,
        heartbeat_enabled=_bool(env.get("HEARTBEAT_ENABLED"), False),
        heartbeat_hour=heartbeat_hour,
        request_timeout=timeout,
        failure_threshold=failure_threshold,
        unknown_threshold=unknown_threshold,
        backoff_base=backoff_base,
        backoff_max=backoff_max,
        state_path=(env.get("STATE_PATH") or "/data/state.json").strip(),
        user_agent=user_agent,
        hot_interval=hot_interval,
        hot_windows=hot_windows,
        oos_confirm_checks=oos_confirm_checks,
        oos_min_seconds=oos_min_seconds,
        restock_cooldown=restock_cooldown,
        protection_alert_after=protection_alert_after,
    )


def _timing(
    env: dict[str, str],
) -> tuple[float, float, float, float, tuple[TimeWindow, ...]]:
    """Un solo ritmo. Il vecchio esempio 5,5 s / jitter 0,5 / distanza 1,5 diventa 10 / 1 / 3."""
    interval_raw = (env.get("CHECK_INTERVAL_SECONDS") or "").strip()
    jitter_raw = (env.get("CHECK_JITTER_SECONDS") or "").strip()
    gap_raw = (env.get("MIN_GAP_SECONDS") or "").strip()
    previous_fast = (
        interval_raw in {"", "5.5", "5.50"}
        and jitter_raw in {"", "0.5", "0.50"}
        and gap_raw in {"", "1.5", "1.50"}
        and not (env.get("STAGGER_SECONDS") or "").strip()
    )
    if previous_fast:
        poll_interval, poll_jitter, stagger = 10.0, 1.0, 3.0
    else:
        poll_interval = _float(env, "CHECK_INTERVAL_SECONDS", 10)
        poll_jitter = _float(env, "CHECK_JITTER_SECONDS", 1)
        if gap_raw:
            stagger = _float(env, "MIN_GAP_SECONDS", 3)
        elif (env.get("STAGGER_SECONDS") or "").strip():
            stagger = _float(env, "STAGGER_SECONDS", 3)
        else:
            stagger = 3.0
    if poll_interval <= 0:
        raise ConfigError("CHECK_INTERVAL_SECONDS deve essere maggiore di zero.")
    if poll_jitter < 0:
        raise ConfigError("CHECK_JITTER_SECONDS non può essere negativo.")
    if poll_jitter >= poll_interval:
        poll_jitter = poll_interval / 2
    if stagger < 0:
        raise ConfigError("MIN_GAP_SECONDS non può essere negativo.")
    # hot_interval resta uguale al ritmo unico: le finestre non cambiano più la cadenza.
    return poll_interval, poll_jitter, poll_interval, stagger, ()


def _chat_ids(raw: str) -> tuple[str, ...]:
    pieces = raw.replace("\n", ",").split(",")
    found: list[str] = []
    for piece in pieces:
        chat_id = piece.strip()
        if chat_id and chat_id not in found:
            found.append(chat_id)
    return tuple(found)


def _subscribers_path(env: dict[str, str]) -> str:
    explicit = (env.get("SUBSCRIBERS_PATH") or "").strip()
    if explicit:
        return explicit
    state_path = (env.get("STATE_PATH") or "/data/state.json").strip()
    directory = os.path.dirname(state_path) or "."
    return os.path.join(directory, "subscribers.json")


def _urls(raw: str) -> tuple[str, ...]:
    chunks = raw.replace("\n", ",").split(",")
    urls = tuple(piece.strip() for piece in chunks if piece.strip())
    for url in urls:
        if not url.startswith("https://"):
            raise ConfigError(f"URL non valido (serve https): {url}")
    return urls


def _targets(env: dict[str, str], custom_urls: tuple[str, ...]) -> tuple[Target, ...]:
    if custom_urls and _normalized(custom_urls) != _normalized(LEGACY_DISC_ONLY):
        return tuple(Target(url, _label_for(url)) for url in custom_urls)
    selected = tuple(
        target
        for target in BUILTIN_TARGETS
        if _bool(env.get(_WATCH_FLAGS[target.url]), True)
    )
    if not selected:
        raise ConfigError(
            "Nessun modello attivo. Accendi almeno uno tra WATCH_DISC, WATCH_DIGITAL e WATCH_PRO."
        )
    return selected


def _label_for(url: str) -> str:
    for target in BUILTIN_TARGETS:
        if _key(target.url) == _key(url):
            return target.label
    return url


def _normalized(urls: tuple[str, ...]) -> tuple[str, ...]:
    return tuple(_key(url) for url in urls)


def _key(url: str) -> str:
    return url.strip().rstrip("/")


def _float(env: dict[str, str], name: str, default: float) -> float:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} non è un numero: {raw}") from exc


def _int(env: dict[str, str], name: str, default: int) -> int:
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} non è un intero: {raw}") from exc


def _bool(raw: str | None, default: bool) -> bool:
    if raw is None or not str(raw).strip():
        return default
    value = str(raw).strip().lower()
    if value in {"1", "true", "yes", "si", "sì", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"Valore booleano non riconosciuto: {raw}")
