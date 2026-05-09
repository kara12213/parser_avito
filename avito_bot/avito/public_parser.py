import asyncio
import json
import random
from urllib.parse import urljoin, urlencode

from bs4 import BeautifulSoup
from curl_cffi.requests import AsyncSession
from loguru import logger

from avito_bot.config import Settings
from avito_bot.models import Listing, SearchFilter
from avito_bot.utils import (
    category_to_slug,
    city_to_slug,
    contains_stop_word,
    extract_avito_id,
    normalize_space,
    parse_price,
    url_hash,
)


class PublicFetchBlocked(RuntimeError):
    pass


class PublicAvitoParser:
    BASE_URL = "https://www.avito.ru"

    def __init__(self, settings: Settings):
        self.settings = settings
        self._session: AsyncSession | None = None

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def search(self, search_filter: SearchFilter) -> list[Listing]:
        url = self._build_search_url(search_filter)
        html = await self._fetch(url)
        listings = self._parse_search_page(html)
        filtered = [item for item in listings if not contains_stop_word(item, self.settings.stop_words)]
        enriched: list[Listing] = []
        for listing in filtered[: self.settings.max_results_per_search]:
            try:
                enriched_listing = await self.fetch_item(listing.url, fallback=listing)
            except Exception as exc:
                logger.debug("Could not enrich listing {}: {}", listing.url, exc)
                enriched_listing = listing
            if not contains_stop_word(enriched_listing, self.settings.stop_words):
                enriched.append(enriched_listing)
        return enriched

    async def fetch_item(self, item_ref: str, fallback: Listing | None = None) -> Listing | None:
        url = item_ref if item_ref.startswith("http") else self._build_id_search_url(item_ref)
        html = await self._fetch(url)

        if not item_ref.startswith("http"):
            candidates = self._parse_search_page(html)
            exact = next((item for item in candidates if item.external_id == item_ref), None)
            if exact is None:
                return None
            await self._polite_delay()
            return await self.fetch_item(exact.url, fallback=exact)

        return self._parse_item_page(html, item_ref, fallback=fallback)

    async def _fetch(self, url: str) -> str:
        await self._polite_delay()
        session = self._get_session()
        headers = {
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "ru-RU,ru;q=0.9,en;q=0.7",
            "User-Agent": self.settings.user_agent,
        }
        response = await session.get(
            url,
            headers=headers,
            timeout=self.settings.request_timeout_seconds,
            proxies=self._proxies(),
        )
        text = response.text
        if response.status_code in {403, 429} or self._looks_blocked(text):
            if self.settings.use_playwright_renderer:
                return await self._fetch_with_playwright(url)
            raise PublicFetchBlocked(f"Avito returned protection page or HTTP {response.status_code}")
        if response.status_code >= 400:
            raise RuntimeError(f"Avito returned HTTP {response.status_code}")
        return text

    def _get_session(self) -> AsyncSession:
        if self._session is None:
            self._session = AsyncSession()
        return self._session

    def _proxies(self) -> dict[str, str] | None:
        if self.settings.proxy_urls:
            proxy = random.choice(self.settings.proxy_urls)
            return {"http": proxy, "https": proxy}
        proxies = {}
        if self.settings.http_proxy_url:
            proxies["http"] = self.settings.http_proxy_url
        if self.settings.https_proxy_url:
            proxies["https"] = self.settings.https_proxy_url
        return proxies or None

    async def _polite_delay(self) -> None:
        delay = random.uniform(
            self.settings.min_request_delay_seconds,
            self.settings.max_request_delay_seconds,
        )
        if delay > 0:
            await asyncio.sleep(delay)

    async def _fetch_with_playwright(self, url: str) -> str:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page(user_agent=self.settings.user_agent, locale="ru-RU")
            try:
                await page.goto(url, wait_until="domcontentloaded", timeout=self.settings.request_timeout_seconds * 1000)
                await page.wait_for_timeout(1500)
                content = await page.content()
            finally:
                await browser.close()
        if self._looks_blocked(content):
            raise PublicFetchBlocked("Browser renderer received a protection page")
        return content

    @staticmethod
    def _looks_blocked(html: str) -> bool:
        lowered = html.lower()
        markers = [
            "доступ ограничен",
            "подозрительная активность",
            "captcha",
            "recaptcha",
            "verify you are human",
            "too many requests",
        ]
        return any(marker in lowered for marker in markers)

    def _build_search_url(self, search_filter: SearchFilter) -> str:
        city = city_to_slug(search_filter.city)
        category = category_to_slug(search_filter.category)
        path = f"/{city}"
        if category:
            path += f"/{category}"
        query = {"q": search_filter.query}
        if search_filter.price_from is not None:
            query["pmin"] = str(search_filter.price_from)
        if search_filter.price_to is not None:
            query["pmax"] = str(search_filter.price_to)
        query["s"] = "104"
        return f"{self.BASE_URL}{path}?{urlencode(query)}"

    def _build_id_search_url(self, item_id: str) -> str:
        return f"{self.BASE_URL}/rossiya?{urlencode({'q': item_id})}"

    def _parse_search_page(self, html: str) -> list[Listing]:
        soup = BeautifulSoup(html, "lxml")
        from_json = self._parse_json_ld_search(soup)
        if from_json:
            return from_json

        listings: list[Listing] = []
        for card in soup.select('[data-marker="item"], [data-item-id]'):
            link = card.select_one('a[data-marker="item-title"], a[itemprop="url"], a[href*="/"]')
            if not link or not link.get("href"):
                continue
            url = urljoin(self.BASE_URL, link["href"])
            title = normalize_space(link.get_text(" ", strip=True)) or "Без названия"
            external_id = card.get("data-item-id") or extract_avito_id(url) or url_hash(url)
            price_node = card.select_one('[data-marker="item-price"], [itemprop="price"], meta[itemprop="price"]')
            price = self._node_price(price_node)
            address = self._text_from_first(card, ['[data-marker="item-address"]', '[itemprop="address"]'])
            published_at = self._text_from_first(card, ['[data-marker="item-date"]', "time"])
            image = card.select_one("img")
            image_url = image.get("src") or image.get("data-src") if image else None
            listings.append(
                Listing(
                    external_id=str(external_id),
                    title=title,
                    price=price,
                    url=url,
                    image_url=image_url,
                    address=address,
                    published_at=published_at,
                )
            )
        return listings

    def _parse_item_page(self, html: str, url: str, fallback: Listing | None = None) -> Listing | None:
        soup = BeautifulSoup(html, "lxml")
        json_listing = self._parse_json_ld_item(soup, url)
        if json_listing:
            return self._merge_listing(json_listing, fallback)

        title = self._text_from_first(soup, ["h1", '[data-marker="item-view/title-info"]'])
        if not title and fallback is None:
            return None
        price = self._node_price(
            soup.select_one('[data-marker="item-view/item-price"], [itemprop="price"], meta[itemprop="price"]')
        )
        image = soup.select_one('img[itemprop="image"], img[data-marker*="image"], img')
        description = self._text_from_first(
            soup,
            [
                '[data-marker="item-view/item-description"]',
                '[itemprop="description"]',
                '[class*="description"]',
            ],
        )
        address = self._text_from_first(
            soup,
            [
                '[data-marker="item-view/item-address"]',
                '[itemprop="address"]',
                '[class*="address"]',
            ],
        )
        seller = self._text_from_first(
            soup,
            [
                '[data-marker="seller-info/name"]',
                '[data-marker*="seller-name"]',
                '[class*="seller"]',
            ],
        )
        rating = self._text_from_first(
            soup,
            [
                '[data-marker*="seller-rating"]',
                '[class*="rating"]',
            ],
        )
        listing = Listing(
            external_id=extract_avito_id(url) or (fallback.external_id if fallback else url_hash(url)),
            title=title or fallback.title,
            price=price if price is not None else (fallback.price if fallback else None),
            url=url,
            image_url=(image.get("src") or image.get("data-src")) if image else (fallback.image_url if fallback else None),
            address=address or (fallback.address if fallback else None),
            published_at=fallback.published_at if fallback else None,
            description=description,
            seller_name=seller,
            seller_rating=rating,
        )
        return listing

    def _parse_json_ld_search(self, soup: BeautifulSoup) -> list[Listing]:
        listings: list[Listing] = []
        for payload in self._json_ld_payloads(soup):
            items = payload.get("itemListElement") if isinstance(payload, dict) else None
            if not isinstance(items, list):
                continue
            for item in items:
                data = item.get("item") if isinstance(item, dict) else None
                if not isinstance(data, dict):
                    continue
                url = data.get("url")
                if not url:
                    continue
                absolute_url = urljoin(self.BASE_URL, url)
                offers = data.get("offers") if isinstance(data.get("offers"), dict) else {}
                listings.append(
                    Listing(
                        external_id=extract_avito_id(absolute_url) or url_hash(absolute_url),
                        title=str(data.get("name") or "Без названия"),
                        price=parse_price(offers.get("price")),
                        url=absolute_url,
                        image_url=data.get("image"),
                        description=data.get("description"),
                    )
                )
        return listings

    def _parse_json_ld_item(self, soup: BeautifulSoup, url: str) -> Listing | None:
        for payload in self._json_ld_payloads(soup):
            if not isinstance(payload, dict):
                continue
            payload_type = payload.get("@type")
            if payload_type not in {"Product", "Offer", "Apartment", "Car", "Thing"} and not payload.get("offers"):
                continue
            offers = payload.get("offers") if isinstance(payload.get("offers"), dict) else {}
            image = payload.get("image")
            if isinstance(image, list):
                image = image[0] if image else None
            return Listing(
                external_id=extract_avito_id(url) or url_hash(url),
                title=str(payload.get("name") or payload.get("title") or "Без названия"),
                price=parse_price(offers.get("price") or payload.get("price")),
                url=url,
                image_url=image,
                description=normalize_space(payload.get("description")),
                address=normalize_space(str(payload.get("address"))) if payload.get("address") else None,
                raw=payload,
            )
        return None

    @staticmethod
    def _json_ld_payloads(soup: BeautifulSoup) -> list[dict]:
        payloads: list[dict] = []
        for script in soup.select('script[type="application/ld+json"]'):
            raw = script.string or script.get_text()
            if not raw:
                continue
            try:
                data = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(data, list):
                payloads.extend(item for item in data if isinstance(item, dict))
            elif isinstance(data, dict):
                payloads.append(data)
        return payloads

    @staticmethod
    def _text_from_first(root: BeautifulSoup, selectors: list[str]) -> str | None:
        for selector in selectors:
            node = root.select_one(selector)
            if node:
                return normalize_space(node.get_text(" ", strip=True))
        return None

    @staticmethod
    def _node_price(node) -> int | None:
        if node is None:
            return None
        if node.name == "meta":
            return parse_price(node.get("content"))
        return parse_price(node.get("content") or node.get_text(" ", strip=True))

    @staticmethod
    def _merge_listing(listing: Listing, fallback: Listing | None) -> Listing:
        if fallback is None:
            return listing
        return listing.model_copy(
            update={
                "price": listing.price if listing.price is not None else fallback.price,
                "image_url": listing.image_url or fallback.image_url,
                "address": listing.address or fallback.address,
                "published_at": listing.published_at or fallback.published_at,
            }
        )
