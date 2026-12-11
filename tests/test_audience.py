import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from ps5notify.messages import (
    blocked_message,
    failure_message,
    in_stock_message,
    is_public_stock_alert,
    layout_message,
    out_of_stock_message,
    pace_restored_message,
    split_notifications,
    startup_message,
)
from ps5notify.subscribers import Subscriber, audience

ROME = ZoneInfo("Europe/Rome")
WHEN = datetime(2026, 12, 11, 9, 20, tzinfo=ROME)
STATIC = ("111",)
SUBSCRIBERS = {"999": Subscriber("999", "Mario", "2026-12-11")}


def recipients(messages: list[str], static_ids: tuple[str, ...]) -> tuple[list[str], list[str]]:
    """Stesse destinazioni usate dal monitor: stock a tutti, servizio solo alle chat fisse."""
    public, admin = split_notifications(messages)
    public_to = audience(static_ids, SUBSCRIBERS) if public else []
    admin_to = list(static_ids) if admin else []
    return public_to, admin_to


class AudienceSplitTests(unittest.TestCase):
    def test_protection_startup_and_layout_never_reach_subscribers(self) -> None:
        operational = [
            blocked_message("HTTP 503", WHEN),
            blocked_message("HTTP 429", WHEN),
            blocked_message("HTTP 403", WHEN),
            startup_message([("PS5 Pro", "https://example.test/pro")], WHEN),
            layout_message("https://example.test/pro", WHEN, "PS5 Pro"),
            failure_message("https://example.test/pro", 503, "HTTP 503", WHEN, "PS5 Pro"),
            pace_restored_message(WHEN),
        ]
        for text in operational:
            self.assertFalse(is_public_stock_alert(text), text.splitlines()[0])

        public_to, admin_to = recipients(operational, STATIC)
        self.assertEqual(public_to, [])
        self.assertEqual(admin_to, ["111"])
        self.assertNotIn("999", admin_to)

        public_to, admin_to = recipients(operational, ())
        self.assertEqual(public_to, [])
        self.assertEqual(admin_to, [])

    def test_stock_alerts_still_reach_subscribers_and_the_static_chat(self) -> None:
        stock = [
            in_stock_message("PS5 Pro", "€899,99", "https://example.test/pro", WHEN, repeat=False, label="PS5 Pro"),
            in_stock_message("PS5 Pro", "€899,99", "https://example.test/pro", WHEN, repeat=True, label="PS5 Pro"),
            out_of_stock_message("PS5 Pro", "https://example.test/pro", WHEN, "PS5 Pro"),
        ]
        for text in stock:
            self.assertTrue(is_public_stock_alert(text), text.splitlines()[0])
        public_to, admin_to = recipients(stock, STATIC)
        self.assertEqual(public_to, ["111", "999"])
        self.assertEqual(admin_to, [])


if __name__ == "__main__":
    unittest.main()
