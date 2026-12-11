"""Il restock vero fa flappare la pagina: un controllo esaurito non deve spammare Telegram."""

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from ps5notify.config import Settings, Target
from ps5notify.policy import Observation, UrlMemory, apply, prepare_loaded_memory

ROME = ZoneInfo("Europe/Rome")
WHEN = datetime(2026, 12, 11, 9, 13, tzinfo=ROME)
MODELS = (
    ("https://www.playstation.com/it-it/ps5/1-tb-disc/", "PS5 1TB con lettore"),
    ("https://www.playstation.com/it-it/ps5/digital-edition-825-gb/", "PS5 Digital Edition"),
    ("https://www.playstation.com/it-it/ps5/ps5-pro/buy-now/", "PS5 Pro"),
)


def settings(**overrides: object) -> Settings:
    values: dict[str, object] = dict(
        telegram_bot_token="token",
        telegram_chat_id="1",
        targets=tuple(Target(url, label) for url, label in MODELS),
        poll_interval=12,
        poll_jitter=1,
        stagger_seconds=2,
        renotify_interval=60,
        renotify_max=2,
        heartbeat_enabled=False,
        heartbeat_hour=9,
        request_timeout=20,
        failure_threshold=5,
        unknown_threshold=3,
        backoff_base=30,
        backoff_max=900,
        state_path="/tmp/ps5-state.json",
        user_agent="test",
        hot_interval=6,
        oos_confirm_checks=5,
        oos_min_seconds=60,
        restock_cooldown=300,
    )
    values.update(overrides)
    return Settings(**values)  # type: ignore[arg-type]


def observe(url: str, label: str, available: bool) -> Observation:
    if available:
        return Observation(
            kind="stock",
            url=url,
            label=label,
            state="in_stock",
            name=label,
            error="ADD_TO_CART/msgid_sign_in_to_order",
        )
    return Observation(
        kind="stock",
        url=url,
        label=label,
        state="out_of_stock",
        name=label,
        error="UNAVAILABLE/msgid_not_available_purchase",
    )


class FlapTests(unittest.TestCase):
    def test_alternating_checks_do_not_spam_three_models(self) -> None:
        cfg = settings()
        memories = {url: UrlMemory(state="out_of_stock") for url, _label in MODELS}
        sent: list[str] = []
        # Come nei log: ogni modello, un controllo ogni 6 secondi, per diversi minuti.
        for step in range(0, 181):
            now = step * 6
            available = step % 2 == 0
            for url, label in MODELS:
                decision = apply(memories[url], observe(url, label, available), WHEN, now, cfg)
                sent.extend(decision.messages)
                memories[url] = decision.memory
                if not available:
                    self.assertEqual(decision.memory.state, "in_stock" if now > 0 else "out_of_stock")

        fresh = [text for text in sent if text.startswith("DISPONIBILE:")]
        reminders = [text for text in sent if text.startswith("Ancora disponibile")]
        sold_out = [text for text in sent if text.startswith("Di nuovo esaurita")]
        self.assertEqual(len(fresh), len(MODELS))
        self.assertLessEqual(len(reminders), len(MODELS))
        self.assertEqual(sold_out, [])
        self.assertLessEqual(len(sent), len(MODELS) * 2)

    def test_five_quick_out_of_stock_checks_do_not_confirm(self) -> None:
        cfg = settings()
        memory = UrlMemory(state="out_of_stock")
        decision = apply(memory, observe(MODELS[0][0], MODELS[0][1], True), WHEN, 0, cfg)
        self.assertTrue(decision.messages[0].startswith("DISPONIBILE:"))
        memory = decision.memory
        for index in range(5):
            decision = apply(memory, observe(MODELS[0][0], MODELS[0][1], False), WHEN, 10 + index, cfg)
            self.assertEqual(decision.messages, ())
            self.assertEqual(decision.memory.state, "in_stock")
            self.assertIn(f"conferma_esaurita={index + 1}/5", decision.log_note)
            memory = decision.memory

    def test_confirmed_out_of_stock_and_cooldown_block_a_new_wave(self) -> None:
        cfg = settings()
        url, label = MODELS[1]
        memory = UrlMemory(state="out_of_stock")
        decision = apply(memory, observe(url, label, True), WHEN, 0, cfg)
        self.assertEqual(len(decision.messages), 1)
        memory = decision.memory
        for index in range(5):
            decision = apply(memory, observe(url, label, False), WHEN, 61 + index, cfg)
            memory = decision.memory
        self.assertEqual(memory.state, "out_of_stock")
        self.assertTrue(any(text.startswith("Di nuovo esaurita") for text in decision.messages))

        decision = apply(memory, observe(url, label, True), WHEN, 120, cfg)
        self.assertEqual(decision.messages, ())
        self.assertEqual(decision.memory.state, "in_stock")
        self.assertIn("cooldown=", decision.log_note)
        memory = decision.memory

        for index in range(5):
            decision = apply(memory, observe(url, label, False), WHEN, 200 + index, cfg)
            memory = decision.memory
        self.assertEqual(memory.state, "out_of_stock")

        decision = apply(memory, observe(url, label, True), WHEN, 400, cfg)
        self.assertEqual(len(decision.messages), 1)
        self.assertTrue(decision.messages[0].startswith("DISPONIBILE:"))

    def test_counter_clamps_while_waiting_for_the_time_window(self) -> None:
        cfg = settings()
        url, label = MODELS[0]
        memory = UrlMemory(
            state="in_stock",
            alerted_for_current_wave=True,
            last_seen_available_at=0,
        )
        decision = None
        for index in range(7):
            decision = apply(memory, observe(url, label, False), WHEN, 10 + index, cfg)
            memory = decision.memory
        assert decision is not None
        self.assertEqual(memory.state, "in_stock")
        self.assertEqual(memory.oos_streak, 7)
        self.assertIn("conferma_esaurita=5/5", decision.log_note)
        self.assertIn("attesa_esaurita=", decision.log_note)
        self.assertNotIn("6/5", decision.log_note)
        self.assertNotIn("7/5", decision.log_note)

    def test_no_phantom_sold_out_after_cooldown_or_restart(self) -> None:
        cfg = settings()
        url, label = MODELS[2]
        memory = UrlMemory(state="out_of_stock", last_wave_at=0)
        decision = apply(memory, observe(url, label, True), WHEN, 10, cfg)
        self.assertEqual(decision.messages, ())
        self.assertFalse(decision.memory.alerted_for_current_wave)
        memory = decision.memory
        for index in range(6):
            decision = apply(memory, observe(url, label, False), WHEN, 80 + index, cfg)
            self.assertFalse(any(text.startswith("Di nuovo esaurita") for text in decision.messages))
            memory = decision.memory
        self.assertEqual(memory.state, "out_of_stock")

        restarted = prepare_loaded_memory(
            UrlMemory(
                state="in_stock",
                alerted_for_current_wave=True,
                oos_streak=6,
                last_wave_at=1_000,
            ),
            now_wall=1_000 + 10_000,
            recent_seconds=300,
        )
        self.assertEqual(restarted.oos_streak, 0)
        self.assertFalse(restarted.alerted_for_current_wave)
        decision = apply(restarted, observe(url, label, False), WHEN, 0, cfg)
        self.assertEqual(decision.messages, ())
        self.assertEqual(decision.memory.state, "out_of_stock")


if __name__ == "__main__":
    unittest.main()
