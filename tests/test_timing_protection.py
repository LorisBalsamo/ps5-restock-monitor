import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from ps5notify.fetch import block_reason
from ps5notify.protection import Pace, note_block, note_success
from ps5notify.timing import in_hot_window, parse_windows, request_gap

ROME = ZoneInfo("Europe/Rome")
WHEN = datetime(2026, 12, 8, 9, 0, tzinfo=ROME)


def at(hour: int, minute: int) -> datetime:
    return datetime(2026, 12, 8, hour, minute, tzinfo=ROME)


class HotWindowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.windows = parse_windows("08:30-10:00,21:30-22:15")

    def test_default_windows(self) -> None:
        self.assertTrue(in_hot_window(at(8, 30), self.windows))
        self.assertTrue(in_hot_window(at(9, 59), self.windows))
        self.assertFalse(in_hot_window(at(8, 29), self.windows))
        self.assertFalse(in_hot_window(at(10, 0), self.windows))
        self.assertTrue(in_hot_window(at(21, 30), self.windows))
        self.assertTrue(in_hot_window(at(22, 14), self.windows))
        self.assertFalse(in_hot_window(at(22, 15), self.windows))
        self.assertFalse(in_hot_window(at(15, 0), self.windows))

    def test_window_can_cross_midnight(self) -> None:
        windows = parse_windows("23:00-01:00")
        self.assertTrue(in_hot_window(at(23, 30), windows))
        self.assertTrue(in_hot_window(at(0, 30), windows))
        self.assertFalse(in_hot_window(at(12, 0), windows))

    def test_gap_follows_the_interval_and_respects_the_floor(self) -> None:
        self.assertEqual(request_gap(12, 3, 2), 4)
        self.assertEqual(request_gap(6, 3, 2), 2)
        self.assertEqual(request_gap(3, 3, 2), 2)
        self.assertEqual(request_gap(12, 1, 2), 0)


class ProtectionTests(unittest.TestCase):
    def test_isolated_503_backs_off_without_telegram_or_recovery(self) -> None:
        pace = Pace()
        pace, delay, message = note_block(
            pace, base=30, maximum=900, detail="HTTP 503", when=WHEN, alert_after=3
        )
        self.assertEqual(delay, 60)
        self.assertIsNone(message)
        self.assertEqual(pace.strikes, 1)
        pace, delay, message = note_success(pace, WHEN)
        self.assertIsNone(message)
        self.assertEqual(pace.strikes, 0)
        pace, delay, message = note_block(
            pace, base=30, maximum=900, detail="HTTP 503", when=WHEN, alert_after=3
        )
        self.assertIsNone(message)
        self.assertEqual(pace.strikes, 1)

    def test_warning_only_after_repeated_blocks_and_recovery_follows_it(self) -> None:
        pace = Pace()
        for _ in range(2):
            pace, delay, message = note_block(
                pace, base=30, maximum=900, detail="HTTP 503", when=WHEN, alert_after=3
            )
            self.assertIsNone(message)
            self.assertGreaterEqual(delay, 60)
        pace, delay, message = note_block(
            pace, base=30, maximum=900, detail="HTTP 503", when=WHEN, alert_after=3
        )
        self.assertIn("bloccato temporaneamente", message or "")
        pace, delay, message = note_block(
            pace, base=30, maximum=900, detail="HTTP 503", when=WHEN, alert_after=3
        )
        self.assertIsNone(message)
        while pace.penalty > 0:
            pace, delay, message = note_success(pace, WHEN)
        self.assertIn("velocità solita", message or "")
        self.assertFalse(pace.alerted)


class BlockPageTests(unittest.TestCase):
    def test_http_status_and_captcha_page(self) -> None:
        self.assertEqual(block_reason(429, "slow down"), "HTTP 429")
        self.assertEqual(block_reason(403, ""), "HTTP 403")
        page = "<html><title>Access Denied</title><p>errors.edgesuite.net Reference #1.2</p></html>"
        self.assertEqual(block_reason(200, page), "access denied")

    def test_real_product_page_is_not_a_block(self) -> None:
        html = '<script type="application/json">{"webctas":[],"GameCTA":"x"} captcha mention</script>'
        self.assertIsNone(block_reason(200, html))


if __name__ == "__main__":
    unittest.main()
