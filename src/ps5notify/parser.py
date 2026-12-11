"""Rileva se una console è acquistabile dal HTML della pagina prodotto.

Il JSON-LD schema.org riporta availability InStock anche a prodotto esaurito,
quindi non viene usato. L'operazione GraphQL pubblica getWraithProductRetrieve
restituisce il prezzo di listino (€649,99) anche da esaurito, e la query con
i pulsanti (productRetrieveForCtasWithPrice) risponde «Query not whitelisted»
senza login. Il segnale affidabile è la cache Apollo già renderizzata nel
HTML: l'oggetto GameCTA del pulsante di acquisto.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from html import unescape

OOS_TEXT = "Scorte attualmente esaurite"
OOS_PRICE_OR_TEXT = "msgid_not_available_purchase"

PURCHASABLE_TYPES = frozenset({"ADD_TO_CART", "BUY_NOW", "PREORDER", "IN_CART"})
PURCHASABLE_ACTIONS = frozenset({"ADD_TO_CART", "BUY_NOW", "PREORDER", "OPEN_CART"})
BLOCKED_TYPES = frozenset(
    {"PURCHASED", "OWNED", "PREORDERED", "ANNOUNCED", "COMING_SOON", "UNAVAILABLE"}
)
BLOCKED_PREFIXES = ("UPSELL_", "DOWNLOAD_")

_SCRIPT_RE = re.compile(r"<script\b([^>]*)>(.*?)</script>", re.IGNORECASE | re.DOTALL)
_TYPE_RE = re.compile(r"""type\s*=\s*["']([^"']+)["']""", re.IGNORECASE)


@dataclass(frozen=True)
class ParseResult:
    state: str
    name: str | None
    price: str | None
    product_id: str | None
    reason: str


def parse_product_html(html: str) -> ParseResult:
    """Classifica la pagina: in_stock, out_of_stock oppure unknown."""
    if not html or not html.strip():
        return ParseResult("unknown", None, None, None, "empty")

    documents = _json_scripts(html)
    primary_ids = _primary_product_ids(documents)
    products = _products_with_ctas(documents, primary_ids)

    purchasable: list[tuple[str, dict, dict]] = []
    unavailable: list[tuple[str, dict]] = []
    for product_id, product, ctas in products:
        for cta in ctas:
            if is_purchasable(cta):
                purchasable.append((product_id, product, cta))
            elif is_unavailable(cta):
                unavailable.append((product_id, product))

    if purchasable:
        product_id, product, cta = _best_purchasable(purchasable)
        return ParseResult(
            "in_stock",
            _product_name(product),
            format_price(cta),
            product_id,
            signal_label(cta),
        )

    if unavailable:
        product_id, product = unavailable[0]
        return ParseResult(
            "out_of_stock",
            _product_name(product),
            None,
            product_id,
            "unavailable_cta",
        )

    if OOS_TEXT in html:
        name = _name_from_anywhere(documents)
        product_id = primary_ids[0] if primary_ids else None
        return ParseResult("out_of_stock", name, None, product_id, "oos_text")

    return ParseResult(
        "unknown",
        _name_from_anywhere(documents),
        None,
        primary_ids[0] if primary_ids else None,
        "no_recognized_markers",
    )


def is_unavailable(cta: dict) -> bool:
    ctype = _upper(cta.get("type"))
    action = _upper(_action_type(cta))
    local = cta.get("local") if isinstance(cta.get("local"), dict) else {}
    price_or_text = local.get("priceOrText") or ""
    cta_id = cta.get("id") or ""
    if ctype == "UNAVAILABLE" or action == "OPEN_ERROR_DIALOG":
        return True
    if price_or_text == OOS_PRICE_OR_TEXT:
        return True
    return isinstance(cta_id, str) and cta_id.startswith("UNAVAILABLE:")


def is_purchasable(cta: dict) -> bool:
    """Vero con un pulsante di acquisto esplicito, anche se nello stesso HTML c'è un CTA esaurito."""
    if not isinstance(cta, dict):
        return False
    if is_explicit_purchase(cta):
        return True
    if is_unavailable(cta):
        return False
    ctype = _upper(cta.get("type"))
    if ctype in BLOCKED_TYPES or ctype.startswith(BLOCKED_PREFIXES):
        return False
    local = cta.get("local") if isinstance(cta.get("local"), dict) else {}
    if local.get("hideCta") is True:
        return False
    return bool(_has_price(cta) and ctype)


def is_explicit_purchase(cta: dict) -> bool:
    ctype = _upper(cta.get("type"))
    action = _upper(_action_type(cta))
    cta_id = str(cta.get("id") or "")
    if ctype in PURCHASABLE_TYPES or action in PURCHASABLE_ACTIONS:
        return True
    return any(cta_id.upper().startswith(f"{name}:") for name in PURCHASABLE_TYPES)


def signal_label(cta: dict) -> str:
    ctype = str(cta.get("type") or "").strip() or "CTA"
    local = cta.get("local") if isinstance(cta.get("local"), dict) else {}
    msgid = str(local.get("priceOrText") or "").strip()
    if msgid:
        return f"{ctype}/{msgid}"
    return ctype


def format_price(cta: dict) -> str | None:
    price = cta.get("price") if isinstance(cta.get("price"), dict) else {}
    discounted = price.get("discountedPrice")
    base = price.get("basePrice")
    if isinstance(discounted, str) and discounted.strip():
        return discounted.strip()
    if isinstance(base, str) and base.strip():
        return base.strip()
    for key in ("discountedValue", "basePriceValue"):
        amount = price.get(key)
        if isinstance(amount, (int, float)) and not isinstance(amount, bool) and amount > 0:
            return _format_eur_minor(int(amount))
    local = cta.get("local") if isinstance(cta.get("local"), dict) else {}
    text = local.get("priceOrText") or ""
    if (
        isinstance(text, str)
        and text.strip()
        and not text.startswith("msgid_")
        and any(ch.isdigit() for ch in text)
    ):
        return text.strip()
    return None


def _json_scripts(html: str) -> list[dict]:
    found: list[dict] = []
    for match in _SCRIPT_RE.finditer(html):
        if _TYPE_RE.search(match.group(1) or "") is None:
            continue
        script_type = _TYPE_RE.search(match.group(1)).group(1).lower()
        if script_type != "application/json":
            continue
        body = unescape(match.group(2)).strip()
        if not body:
            continue
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            continue
        if isinstance(data, dict):
            found.append(data)
    return found


def _primary_product_ids(documents: list[dict]) -> list[str]:
    ids: list[str] = []
    for data in documents:
        args = data.get("args")
        if not isinstance(args, dict):
            continue
        product_id = args.get("productId")
        if isinstance(product_id, str) and product_id and product_id not in ids:
            ids.append(product_id)
    return ids


def _products_with_ctas(
    documents: list[dict], primary_ids: list[str]
) -> list[tuple[str, dict, list[dict]]]:
    grouped: dict[str, tuple[dict, list[dict]]] = {}
    for data in documents:
        cache = data.get("cache")
        if not isinstance(cache, dict):
            continue
        for product_id, product in _cache_products(cache).items():
            if primary_ids and product_id not in primary_ids:
                continue
            ctas = _ctas_for_product(cache, product)
            if product_id not in grouped:
                grouped[product_id] = (product, [])
            current_product, current_ctas = grouped[product_id]
            if _product_name(product) and not _product_name(current_product):
                current_product = product
            seen = {c.get("id") for c in current_ctas}
            for cta in ctas:
                if cta.get("id") not in seen:
                    current_ctas.append(cta)
                    seen.add(cta.get("id"))
            grouped[product_id] = (current_product, current_ctas)
    return [(pid, product, ctas) for pid, (product, ctas) in grouped.items()]


def _cache_products(cache: dict) -> dict[str, dict]:
    products: dict[str, dict] = {}
    for key, value in cache.items():
        if not isinstance(value, dict):
            continue
        if value.get("__typename") != "Product" and not str(key).startswith("Product:"):
            continue
        product_id = value.get("id")
        if not isinstance(product_id, str) or not product_id:
            product_id = str(key).split(":", 1)[-1]
        products[product_id] = value
    return products


def _ctas_for_product(cache: dict, product: dict) -> list[dict]:
    ctas: list[dict] = []
    seen: set[str] = set()

    def add(node: object) -> None:
        if not isinstance(node, dict):
            return
        key = str(node.get("id") or id(node))
        if key in seen:
            return
        seen.add(key)
        ctas.append(node)

    for ref in product.get("webctas") or []:
        add(_resolve(cache, ref))
    active = product.get("activeCtaId")
    if isinstance(active, str) and active:
        add(cache.get(f"GameCTA:{active}"))
    product_id = str(product.get("id") or "")
    sku_ids = _sku_ids(product)
    for key, value in cache.items():
        if not str(key).startswith("GameCTA:") or not isinstance(value, dict):
            continue
        ident = f"{key} {value.get('id') or ''}"
        if product_id and product_id in ident:
            add(value)
            continue
        if any(sku_id and sku_id in ident for sku_id in sku_ids):
            add(value)
    return ctas


def _sku_ids(product: dict) -> list[str]:
    found: list[str] = []
    for sku in product.get("skus") or []:
        if not isinstance(sku, dict):
            continue
        if isinstance(sku.get("id"), str):
            found.append(sku["id"])
        ref = sku.get("__ref")
        if isinstance(ref, str) and ":" in ref:
            found.append(ref.split(":", 1)[1])
    return found


def _resolve(cache: dict, node: object) -> object:
    if isinstance(node, dict) and isinstance(node.get("__ref"), str):
        return cache.get(node["__ref"])
    return node


def _best_purchasable(
    rows: list[tuple[str, dict, dict]],
) -> tuple[str, dict, dict]:
    for row in rows:
        if format_price(row[2]):
            return row
    return rows[0]


def _product_name(product: dict) -> str | None:
    for key in ("name", "invariantName"):
        value = product.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _name_from_anywhere(documents: list[dict]) -> str | None:
    for data in documents:
        cache = data.get("cache")
        if not isinstance(cache, dict):
            continue
        for product in _cache_products(cache).values():
            name = _product_name(product)
            if name:
                return name
    return None


def _has_price(cta: dict) -> bool:
    return format_price(cta) is not None


def _action_type(cta: dict) -> str:
    action = cta.get("action")
    if isinstance(action, dict):
        return str(action.get("type") or "")
    return ""


def _upper(value: object) -> str:
    return str(value or "").upper()


def _format_eur_minor(amount_minor: int) -> str:
    sign = "-" if amount_minor < 0 else ""
    minor = abs(amount_minor)
    whole, frac = divmod(minor, 100)
    digits = str(whole)
    groups: list[str] = []
    while digits:
        groups.append(digits[-3:])
        digits = digits[:-3]
    whole_fmt = ".".join(reversed(groups)) or "0"
    return f"{sign}€{whole_fmt},{frac:02d}"
