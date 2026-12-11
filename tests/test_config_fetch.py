import gzip
import unittest

from ps5notify.config import (
    DIGITAL_URL,
    DISC_URL,
    PRO_URL,
    ConfigError,
    load_settings,
)
from ps5notify.fetch import FetchError, decode_body


class ConfigTests(unittest.TestCase):
    def test_defaults_watch_three_new_models(self) -> None:
        settings = load_settings({})
        self.assertEqual(settings.urls, (DISC_URL, DIGITAL_URL, PRO_URL))
        self.assertEqual(
            tuple(target.label for target in settings.targets),
            ("PS5 1TB con lettore", "PS5 Digital Edition", "PS5 Pro"),
        )
        self.assertTrue(all("refurbished" not in url and "ricondizion" not in url for url in settings.urls))
        self.assertEqual(settings.poll_interval, 10)
        self.assertEqual(settings.poll_jitter, 1)
        self.assertEqual(settings.stagger_seconds, 3)
        self.assertEqual(settings.protection_alert_after, 3)
        self.assertEqual(settings.static_chat_ids, ())
        self.assertEqual(settings.renotify_interval, 60)
        self.assertEqual(settings.renotify_max, 3)
        self.assertFalse(settings.heartbeat_enabled)

    def test_legacy_disc_only_env_still_watches_all_three(self) -> None:
        settings = load_settings({"PRODUCT_URLS": DISC_URL})
        self.assertEqual(settings.urls, (DISC_URL, DIGITAL_URL, PRO_URL))

    def test_flags_disable_a_model(self) -> None:
        settings = load_settings({"WATCH_PRO": "false", "WATCH_DIGITAL": "no"})
        self.assertEqual(settings.urls, (DISC_URL,))

    def test_custom_url_list_replaces_the_catalog(self) -> None:
        settings = load_settings({"PRODUCT_URLS": "https://example.com/a, https://example.com/b"})
        self.assertEqual(settings.urls, ("https://example.com/a", "https://example.com/b"))

    def test_extra_urls_and_heartbeat(self) -> None:
        settings = load_settings(
            {
                "PRODUCT_URLS": "https://example.com/a, https://example.com/b",
                "HEARTBEAT_ENABLED": "sì",
                "POLL_INTERVAL_SECONDS": "30",
                "POLL_JITTER_SECONDS": "5",
                "HOT_WINDOWS": "non-valido",
            }
        )
        self.assertEqual(settings.urls, ("https://example.com/a", "https://example.com/b"))
        self.assertTrue(settings.heartbeat_enabled)
        self.assertEqual(settings.poll_interval, 10)

    def test_all_models_off_is_an_error(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings({"WATCH_DISC": "false", "WATCH_DIGITAL": "false", "WATCH_PRO": "false"})

    def test_old_timing_vars_do_not_override_the_steady_interval(self) -> None:
        settings = load_settings(
            {
                "POLL_INTERVAL_SECONDS": "25",
                "POLL_JITTER_SECONDS": "5",
                "HOT_INTERVAL_SECONDS": "6",
                "HOT_WINDOWS": "08:30-10:00",
                "STAGGER_SECONDS": "8",
            }
        )
        self.assertEqual(settings.poll_interval, 10)
        self.assertEqual(settings.poll_jitter, 1)
        self.assertEqual(settings.stagger_seconds, 8)

    def test_previous_fast_example_slows_to_ten_seconds(self) -> None:
        settings = load_settings(
            {
                "CHECK_INTERVAL_SECONDS": "5.5",
                "CHECK_JITTER_SECONDS": "0.5",
                "MIN_GAP_SECONDS": "1.5",
            }
        )
        self.assertEqual(settings.poll_interval, 10)
        self.assertEqual(settings.poll_jitter, 1)
        self.assertEqual(settings.stagger_seconds, 3)

    def test_check_interval_is_configurable(self) -> None:
        settings = load_settings({"CHECK_INTERVAL_SECONDS": "7", "CHECK_JITTER_SECONDS": "0.4"})
        self.assertEqual(settings.poll_interval, 7)
        self.assertEqual(settings.poll_jitter, 0.4)

    def test_chat_id_is_optional_and_can_list_several(self) -> None:
        self.assertEqual(load_settings({}).static_chat_ids, ())
        settings = load_settings({"TELEGRAM_CHAT_ID": "111, 222,111"})
        self.assertEqual(settings.static_chat_ids, ("111", "222"))

    def test_rejects_non_https_url(self) -> None:
        with self.assertRaises(ConfigError):
            load_settings({"PRODUCT_URLS": "http://www.playstation.com/it-it/ps5/1-tb-disc/"})


class FetchDecodeTests(unittest.TestCase):
    def test_gzip_body(self) -> None:
        raw = gzip.compress("Scorte attualmente esaurite".encode())
        self.assertEqual(decode_body(raw, "gzip"), "Scorte attualmente esaurite")

    def test_plain_body(self) -> None:
        self.assertEqual(decode_body(b"ok", ""), "ok")

    def test_bad_gzip_raises(self) -> None:
        with self.assertRaises(FetchError):
            decode_body(b"\x1f\x8bnot-gzip", "gzip")


if __name__ == "__main__":
    unittest.main()
