import tempfile
import unittest
from pathlib import Path

from ps5notify.commands import apply_command, format_status, parse_command
from ps5notify.subscribers import Subscriber, audience, load_subscribers, save_subscribers
from ps5notify.telegram_client import TelegramError, fanout, is_chat_gone
from ps5notify.timing import request_gap


class CommandTests(unittest.TestCase):
    def test_start_stop_status_persist_and_dedup(self) -> None:
        self.assertEqual(parse_command("/start@AvvisoBot ora"), "/start")
        self.assertIsNone(parse_command("ciao"))
        subscribers: dict[str, Subscriber] = {}
        status = format_status([("PS5 Pro", "esaurita", "11/12/2026 09:13:00")])
        reply, subscribers = apply_command("/start", "42", "Mario", subscribers, status, "2026-12-11T09:00:00")
        self.assertIn("iscritto", reply.lower())
        self.assertIn("esaurita", reply)
        self.assertIn("42", subscribers)
        reply, subscribers = apply_command("/status", "42", "Mario", subscribers, status, "")
        self.assertIn("PS5 Pro", reply)
        reply, subscribers = apply_command("/stop", "42", "Mario", subscribers, status, "")
        self.assertNotIn("42", subscribers)
        self.assertIn("annullata", reply.lower())

        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "subscribers.json")
            save_subscribers(path, {"7": Subscriber("7", "Anna", "2026-12-11")})
            loaded = load_subscribers(path)
            self.assertEqual(loaded["7"].title, "Anna")

        self.assertEqual(audience(("7", "8"), {"7": Subscriber("7", "Anna", "")}), ["7", "8"])

    def test_fanout_removes_blocked_chats_and_keeps_the_others(self) -> None:
        def send(chat_id: str) -> None:
            if chat_id == "blocked":
                raise TelegramError("Forbidden: bot was blocked by the user", status=403)
            if chat_id == "missing":
                raise TelegramError("Bad Request: chat not found", status=400)
            if chat_id == "slow":
                raise TelegramError("timeout verso Telegram")

        sent, gone, failed = fanout(["ok", "blocked", "missing", "slow"], send)
        self.assertEqual(sent, 1)
        self.assertCountEqual(gone, ["blocked", "missing"])
        self.assertEqual([item[0] for item in failed], ["slow"])
        self.assertTrue(is_chat_gone(TelegramError("Forbidden", status=403)))
        self.assertFalse(is_chat_gone(TelegramError("timeout", status=None)))

    def test_three_models_cycle_about_every_five_seconds(self) -> None:
        gap = request_gap(5.5, 3, 1.5)
        self.assertGreaterEqual(gap, 1.5)
        self.assertAlmostEqual(gap, 5.5 / 3)
        self.assertLess(gap * 3, 6)


if __name__ == "__main__":
    unittest.main()
