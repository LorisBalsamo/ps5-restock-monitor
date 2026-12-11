import json
import unittest
from pathlib import Path

from ps5notify.parser import parse_product_html

FIXTURES = Path(__file__).parent / "fixtures"


def _page(payload: dict, extra: str = "") -> str:
    body = json.dumps(payload, ensure_ascii=False)
    return (
        "<!DOCTYPE html><html><head>"
        '<script type="application/ld+json">'
        '{"@type":"Product","offers":{"availability":"https://schema.org/InStock","price":"649.99"}}'
        "</script>"
        f'<script type="application/json">{body}</script>'
        "</head><body>"
        f"{extra}</body></html>"
    )


def _cache(cta: dict, product_id: str = "PROD-1") -> dict:
    cta_id = cta["id"]
    return {
        "args": {"productId": product_id},
        "cache": {
            f"GameCTA:{cta_id}": cta,
            f"Product:{product_id}": {
                "id": product_id,
                "__typename": "Product",
                "name": "Console PlayStation®5 - 1TB",
                "activeCtaId": cta_id,
                "webctas": [{"__ref": f"GameCTA:{cta_id}"}],
            },
        },
    }


class ParserTests(unittest.TestCase):
    def test_real_out_of_stock_page_ignores_jsonld_instock(self) -> None:
        html = (FIXTURES / "out_of_stock.html").read_text(encoding="utf-8")
        self.assertIn("https://schema.org/InStock", html)
        self.assertIn("Scorte attualmente esaurite", html)
        self.assertIn("msgid_not_available_purchase", html)

        result = parse_product_html(html)

        self.assertEqual(result.state, "out_of_stock")
        self.assertEqual(result.reason, "unavailable_cta")
        self.assertEqual(result.name, "Console PlayStation®5 - 1TB")
        self.assertEqual(result.product_id, "PSD001-PSDE01929_59-PS5CONSOLEHB2OYE")
        self.assertIsNone(result.price)

    def test_digital_edition_fixture_is_out_of_stock(self) -> None:
        html = (FIXTURES / "digital_edition_out_of_stock.html").read_text(encoding="utf-8")
        self.assertIn("https://schema.org/InStock", html)
        result = parse_product_html(html)
        self.assertEqual(result.state, "out_of_stock")
        self.assertEqual(result.reason, "unavailable_cta")
        self.assertEqual(result.name, "Console PlayStation®5 Edizione Digitale - 825 GB")
        self.assertEqual(result.product_id, "PSD001-PSDE01916_79-PS5DIGITALKKBAEE")

    def test_ps5_pro_fixture_is_out_of_stock(self) -> None:
        html = (FIXTURES / "ps5_pro_out_of_stock.html").read_text(encoding="utf-8")
        self.assertIn("Scorte attualmente esaurite", html)
        result = parse_product_html(html)
        self.assertEqual(result.state, "out_of_stock")
        self.assertEqual(result.reason, "unavailable_cta")
        self.assertEqual(result.name, "Console PlayStation®5 Pro - 2 TB")
        self.assertEqual(result.product_id, "PSD001-PSDE01942_39-PS5PROCHASASIRSE")

    def test_both_unavailable_and_add_to_cart_count_as_available(self) -> None:
        product_id = "PROD-1"
        sku = "PROD-1-SKU"
        unavailable = {
            "id": f"UNAVAILABLE:OPEN_ERROR_DIALOG:{sku}",
            "type": "UNAVAILABLE",
            "local": {"priceOrText": "msgid_not_available_purchase", "hideCta": True},
            "action": {"type": "OPEN_ERROR_DIALOG"},
        }
        available = {
            "id": f"ADD_TO_CART:ADD_TO_CART:{sku}",
            "type": "ADD_TO_CART",
            "local": {"priceOrText": "msgid_sign_in_to_order", "hideCta": False},
            "action": {"type": "ADD_TO_CART"},
        }
        html = _page(
            {
                "args": {"productId": product_id},
                "cache": {
                    f"GameCTA:{unavailable['id']}": unavailable,
                    f"GameCTA:{available['id']}": available,
                    f"Product:{product_id}": {
                        "id": product_id,
                        "__typename": "Product",
                        "name": "Console PlayStation®5 - 1TB",
                        "skus": [{"__ref": f"Sku:{sku}"}],
                        "webctas": [{"__ref": f"GameCTA:{unavailable['id']}"}],
                    },
                },
            }
        )
        result = parse_product_html(html)
        self.assertEqual(result.state, "in_stock")
        self.assertEqual(result.reason, "ADD_TO_CART/msgid_sign_in_to_order")

    def test_synthetic_in_stock_fixture(self) -> None:
        html = (FIXTURES / "in_stock.html").read_text(encoding="utf-8")
        self.assertIn("Scorte attualmente esaurite", html)
        self.assertIn("https://schema.org/OutOfStock", html)

        result = parse_product_html(html)

        self.assertEqual(result.state, "in_stock")
        self.assertEqual(result.reason, "ADD_TO_CART/€649,99")
        self.assertEqual(result.name, "Console PlayStation®5 - 1TB")
        self.assertEqual(result.price, "€649,99")

    def test_jsonld_instock_alone_is_not_a_buy_signal(self) -> None:
        html = (FIXTURES / "jsonld_instock_only.html").read_text(encoding="utf-8")
        result = parse_product_html(html)
        self.assertEqual(result.state, "unknown")
        self.assertEqual(result.reason, "no_recognized_markers")

    def test_layout_without_markers_is_unknown(self) -> None:
        html = (FIXTURES / "layout_changed.html").read_text(encoding="utf-8")
        result = parse_product_html(html)
        self.assertEqual(result.state, "unknown")

    def test_oos_sentence_without_cta_is_still_out_of_stock(self) -> None:
        html = "<html><body><p>Scorte attualmente esaurite. Torna a controllare presto.</p></body></html>"
        result = parse_product_html(html)
        self.assertEqual(result.state, "out_of_stock")
        self.assertEqual(result.reason, "oos_text")

    def test_price_value_in_minor_units(self) -> None:
        cta = {
            "id": "ADD_TO_CART:SKU",
            "type": "ADD_TO_CART",
            "action": {"type": "ADD_TO_CART"},
            "price": {"basePrice": None, "basePriceValue": 64999, "currencyCode": "EUR"},
        }
        result = parse_product_html(_page(_cache(cta)))
        self.assertEqual(result.state, "in_stock")
        self.assertEqual(result.price, "€649,99")

    def test_explicit_add_to_cart_wins_and_upsell_does_not(self) -> None:
        hidden = {
            "id": "ADD_TO_CART:SKU",
            "type": "ADD_TO_CART",
            "local": {"hideCta": True, "priceOrText": "msgid_sign_in_to_order"},
            "price": {"basePrice": "€649,99"},
        }
        result = parse_product_html(_page(_cache(hidden)))
        self.assertEqual(result.state, "in_stock")
        self.assertEqual(result.reason, "ADD_TO_CART/msgid_sign_in_to_order")

        upsell = {
            "id": "UPSELL_PS_PLUS:SKU",
            "type": "UPSELL_PS_PLUS_GAME_CATALOG",
            "price": {"basePrice": "€649,99"},
        }
        result = parse_product_html(_page(_cache(upsell)))
        self.assertEqual(result.state, "unknown")

    def test_empty_document_is_unknown(self) -> None:
        self.assertEqual(parse_product_html("").state, "unknown")
        self.assertEqual(parse_product_html("<html></html>").state, "unknown")


if __name__ == "__main__":
    unittest.main()
