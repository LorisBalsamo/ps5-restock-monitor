import unittest

from ps5notify.schedule import pick_due, seconds_until_next

DISC = "https://example.com/disc"
DIGITAL = "https://example.com/digital"
PRO = "https://example.com/pro"
ORDER = (DISC, DIGITAL, PRO)


class ScheduleTests(unittest.TestCase):
    def test_checks_one_model_at_a_time_in_order(self) -> None:
        pending = {DISC: 0.0, DIGITAL: 0.0, PRO: 0.0}
        self.assertEqual(pick_due(0, pending, ORDER), DISC)
        pending[DISC] = 25
        self.assertEqual(pick_due(0, pending, ORDER), DIGITAL)
        pending[DIGITAL] = 25
        self.assertEqual(pick_due(0, pending, ORDER), PRO)
        pending[PRO] = 25
        self.assertIsNone(pick_due(0, pending, ORDER))

    def test_stagger_keeps_requests_apart(self) -> None:
        # After the disc check at t=0, the others are already due, but the
        # next request waits out the stagger instead of firing immediately.
        wait = seconds_until_next(
            now=0,
            last_fetch_at=0,
            next_ok={DISC: 25, DIGITAL: 0, PRO: 0},
            order=ORDER,
            stagger=8,
        )
        self.assertEqual(wait, 8)

    def test_interval_wins_when_nothing_is_due_sooner(self) -> None:
        wait = seconds_until_next(
            now=10,
            last_fetch_at=0,
            next_ok={DISC: 25, DIGITAL: 33, PRO: 41},
            order=ORDER,
            stagger=8,
        )
        self.assertEqual(wait, 15)


if __name__ == "__main__":
    unittest.main()
