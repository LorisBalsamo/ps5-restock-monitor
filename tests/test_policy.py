import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from ps5notify.config import Settings, Target
from ps5notify.policy import Observation, UrlMemory, apply, backoff_seconds

ROME = ZoneInfo("Europe/Rome")
WHEN = datetime(2026, 12, 8, 13, 0, 0, tzinfo=ROME)
URL = "https://www.playstation.com/it-it/ps5/1-tb-disc/"


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = dict(
        telegram_bot_token="token",
        telegram_chat_id="1",
        targets=(Target(URL, "PS5 1TB con lettore"),),
        poll_interval=25,
        poll_jitter=5,
        stagger_seconds=8,
        renotify_interval=60,
        renotify_max=3,
        heartbeat_enabled=False,
        heartbeat_hour=9,
        request_timeout=20,
        failure_threshold=5,
        unknown_threshold=3,
        backoff_base=30,
        backoff_max=900,
        state_path="/tmp/ps5-state.json",
        user_agent="test",
    )
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def stock(state: str, name: str = "Console PlayStation®5 - 1TB", price: str | None = None) -> Observation:
    return Observation(kind="stock", url=URL, state=state, name=name, price=price)


class PolicyTests(unittest.TestCase):
    def test_in_stock_message_names_the_model(self) -> None:
        observed = stock("in_stock", name="Console PlayStation®5 Pro - 2 TB", price="€899,99")
        observed.label = "PS5 Pro"
        decision = apply(UrlMemory(state="out_of_stock"), observed, WHEN, 0, settings())
        self.assertIn("PS5 Pro", decision.messages[0])
        self.assertIn("2 TB", decision.messages[0])
        self.assertNotIn("Digital", decision.messages[0])

    def test_out_of_stock_at_startup_does_not_notify(self) -> None:
        decision = apply(UrlMemory(), stock("out_of_stock"), WHEN, 0, settings())
        self.assertEqual(decision.messages, ())
        self.assertEqual(decision.memory.state, "out_of_stock")

    def test_transition_to_in_stock_notifies_once_then_repeats_with_a_cap(self) -> None:
        cfg = settings()
        memory = UrlMemory(state="out_of_stock", name="Console")
        first = apply(memory, stock("in_stock", price="€649,99"), WHEN, 100, cfg)
        self.assertEqual(len(first.messages), 1)
        self.assertIn("DISPONIBILE", first.messages[0])
        self.assertIn("€649,99", first.messages[0])
        self.assertIn(URL, first.messages[0])
        self.assertEqual(first.memory.notices, 1)

        quiet = apply(first.memory, stock("in_stock", price="€649,99"), WHEN, 130, cfg)
        self.assertEqual(quiet.messages, ())

        again = apply(quiet.memory, stock("in_stock", price="€649,99"), WHEN, 160, cfg)
        self.assertEqual(len(again.messages), 1)
        self.assertIn("Ancora disponibile", again.messages[0])
        self.assertEqual(again.memory.notices, 2)

        third = apply(again.memory, stock("in_stock", price="€649,99"), WHEN, 230, cfg)
        self.assertEqual(third.memory.notices, 3)
        capped = apply(third.memory, stock("in_stock", price="€649,99"), WHEN, 400, cfg)
        self.assertEqual(capped.messages, ())
        self.assertEqual(capped.memory.notices, 3)

    def test_return_to_out_of_stock_sends_short_message(self) -> None:
        memory = UrlMemory(
            state="in_stock",
            name="Console",
            notices=2,
            last_notice_at=10,
            last_seen_available_at=0,
            alerted_for_current_wave=True,
        )
        cfg = settings()
        for index in range(4):
            decision = apply(memory, stock("out_of_stock"), WHEN, 70 + index, cfg)
            self.assertEqual(decision.messages, ())
            self.assertEqual(decision.memory.state, "in_stock")
            memory = decision.memory
        decision = apply(memory, stock("out_of_stock"), WHEN, 80, cfg)
        self.assertEqual(len(decision.messages), 1)
        self.assertIn("Di nuovo esaurita", decision.messages[0])
        self.assertEqual(decision.memory.state, "out_of_stock")

    def test_failures_alert_once_and_back_off_harder_on_429(self) -> None:
        cfg = settings()
        memory = UrlMemory(state="out_of_stock")
        for _ in range(4):
            decision = apply(
                memory,
                Observation(kind="error", url=URL, http_status=429, error="HTTP 429"),
                WHEN,
                0,
                cfg,
            )
            memory = decision.memory
            self.assertEqual(decision.messages, ())
        decision = apply(
            memory,
            Observation(kind="error", url=URL, http_status=429, error="HTTP 429"),
            WHEN,
            0,
            cfg,
        )
        self.assertEqual(decision.messages, ())
        self.assertEqual(decision.backoff_seconds, backoff_seconds(5, 429, 30, 900))
        again = apply(
            decision.memory,
            Observation(kind="error", url=URL, http_status=429, error="HTTP 429"),
            WHEN,
            0,
            cfg,
        )
        self.assertEqual(again.messages, ())

    def test_recovered_page_does_not_pretend_it_sold_out(self) -> None:
        memory = UrlMemory(state="out_of_stock", failure_streak=5, failure_alerted=True)
        decision = apply(memory, stock("out_of_stock"), WHEN, 0, settings())
        self.assertEqual(len(decision.messages), 1)
        self.assertIn("risponde di nuovo", decision.messages[0])
        self.assertNotIn("esaurita", decision.messages[0].lower())

    def test_unknown_layout_alerts_once_without_dropping_stock_memory(self) -> None:
        cfg = settings()
        memory = UrlMemory(state="in_stock", notices=1, last_notice_at=0)
        for _ in range(2):
            decision = apply(memory, stock("unknown"), WHEN, 10, cfg)
            memory = decision.memory
            self.assertEqual(decision.messages, ())
        decision = apply(memory, stock("unknown"), WHEN, 10, cfg)
        self.assertEqual(len(decision.messages), 1)
        self.assertIn("possibile cambio del sito", decision.messages[0])
        self.assertEqual(decision.memory.state, "in_stock")
        again = apply(decision.memory, stock("unknown"), WHEN, 10, cfg)
        self.assertEqual(again.messages, ())

    def test_backoff_grows_and_is_capped(self) -> None:
        self.assertEqual(backoff_seconds(1, None, 30, 900), 30)
        self.assertEqual(backoff_seconds(2, 500, 30, 900), 60)
        self.assertEqual(backoff_seconds(1, 403, 30, 900), 60)
        self.assertEqual(backoff_seconds(2, 429, 30, 900), 120)
        self.assertEqual(backoff_seconds(10, 429, 30, 900), 900)


if __name__ == "__main__":
    unittest.main()
