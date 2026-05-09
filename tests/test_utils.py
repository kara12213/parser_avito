from avito_bot.models import Listing
from avito_bot.utils import contains_stop_word, extract_avito_id, parse_price


def test_parse_price_russian_format() -> None:
    assert parse_price("1 234 567 ₽") == 1234567
    assert parse_price("Цена не указана") is None


def test_extract_avito_id_from_url() -> None:
    assert extract_avito_id("https://www.avito.ru/moskva/telefony/iphone_1234567890") == "1234567890"
    assert extract_avito_id("12345") == "12345"


def test_stop_words() -> None:
    listing = Listing(
        external_id="1",
        title="Куплю iPhone дорого",
        price=1000,
        url="https://example.test",
    )
    assert contains_stop_word(listing, ["куплю"])
