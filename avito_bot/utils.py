import hashlib
import html
import re
from datetime import datetime, timezone
from urllib.parse import quote_plus

from .models import Listing


PRICE_RE = re.compile(r"\d+")
AVITO_ID_RE = re.compile(r"_(\d+)(?:\?|$|#)")


CITY_SLUGS = {
    "вся россия": "rossiya",
    "россия": "rossiya",
    "москва": "moskva",
    "санкт-петербург": "sankt-peterburg",
    "спб": "sankt-peterburg",
    "екатеринбург": "ekaterinburg",
    "казань": "kazan",
    "нижний новгород": "nizhniy_novgorod",
    "новосибирск": "novosibirsk",
    "краснодар": "krasnodar",
    "ростов-на-дону": "rostov-na-donu",
    "самара": "samara",
    "уфа": "ufa",
    "челябинск": "chelyabinsk",
    "пермь": "perm",
}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_dt(value: str) -> datetime:
    parsed = datetime.fromisoformat(value)
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed


def parse_price(value: str | int | None) -> int | None:
    if value is None:
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    digits = "".join(PRICE_RE.findall(value))
    return int(digits) if digits else None


def normalize_space(value: str | None) -> str | None:
    if value is None:
        return None
    text = " ".join(value.split())
    return text or None


def escape_html(value: str | None) -> str:
    return html.escape(value or "")


def listing_hash(listing: Listing) -> str:
    payload = "|".join(
        [
            listing.external_id,
            listing.title,
            str(listing.price),
            listing.address or "",
            listing.description or "",
            listing.seller_name or "",
            listing.seller_rating or "",
        ]
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def url_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]


def extract_avito_id(value: str) -> str | None:
    value = value.strip()
    if value.isdigit():
        return value
    match = AVITO_ID_RE.search(value)
    return match.group(1) if match else None


def city_to_slug(city: str | None) -> str:
    if not city:
        return "rossiya"
    lowered = city.strip().lower()
    if lowered.startswith("http") or "/" in lowered:
        return lowered.strip("/")
    return CITY_SLUGS.get(lowered, quote_plus(lowered.replace(" ", "_")))


def category_to_slug(category: str | None) -> str | None:
    if not category:
        return None
    lowered = category.strip().lower()
    if lowered.startswith("http") or "/" in lowered:
        return lowered.strip("/")
    return quote_plus(lowered.replace(" ", "_"))


def contains_stop_word(listing: Listing, stop_words: list[str]) -> bool:
    haystack = " ".join(
        part.lower()
        for part in [
            listing.title,
            listing.description or "",
            listing.seller_name or "",
        ]
    )
    return any(word and word.lower() in haystack for word in stop_words)


def compact_listing_title(listing: Listing) -> str:
    price = f"{listing.price:,}".replace(",", " ") + " руб." if listing.price is not None else "цена не указана"
    return f"{listing.title} - {price}"
