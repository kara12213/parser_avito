import time
from typing import Any

import aiohttp
from loguru import logger

from avito_bot.config import Settings
from avito_bot.models import Listing
from avito_bot.utils import parse_price


class AvitoApiError(RuntimeError):
    pass


class AvitoApiClient:
    def __init__(self, settings: Settings):
        self.settings = settings
        self._access_token: str | None = None
        self._expires_at: float = 0.0
        self._session: aiohttp.ClientSession | None = None

    @property
    def configured(self) -> bool:
        return bool(self.settings.avito_client_id and self.settings.avito_secret_value)

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()
            self._session = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self._session is None:
            timeout = aiohttp.ClientTimeout(total=self.settings.request_timeout_seconds)
            self._session = aiohttp.ClientSession(timeout=timeout)
        return self._session

    async def access_token(self) -> str:
        if not self.configured:
            raise AvitoApiError("Avito API credentials are not configured")
        if self._access_token and time.time() < self._expires_at - 30:
            return self._access_token

        session = await self._get_session()
        url = f"{self.settings.avito_base_url.rstrip('/')}/token/"
        params = {
            "grant_type": "client_credentials",
            "client_id": self.settings.avito_client_id,
            "client_secret": self.settings.avito_secret_value,
        }
        async with session.get(url, params=params, headers=self._headers(auth=False)) as response:
            data = await self._read_json(response)

        token = data.get("access_token")
        if not token:
            raise AvitoApiError("Avito token response does not contain access_token")
        self._access_token = token
        self._expires_at = time.time() + int(data.get("expires_in", 3600))
        return token

    async def get_item_info(self, item_id: str) -> Listing | None:
        if not self.settings.avito_user_id:
            raise AvitoApiError("AVITO_USER_ID is required for item API calls")

        token = await self.access_token()
        session = await self._get_session()
        user_id = self.settings.avito_user_id
        url = f"{self.settings.avito_base_url.rstrip('/')}/core/v1/accounts/{user_id}/items/{item_id}/"
        async with session.get(url, headers=self._headers(token=token)) as response:
            if response.status == 404:
                return None
            data = await self._read_json(response)
        return self._listing_from_api(item_id, data)

    def _headers(self, token: str | None = None, auth: bool = True) -> dict[str, str]:
        headers = {
            "Accept": "application/json",
            "User-Agent": self.settings.user_agent,
        }
        if auth and token:
            headers["Authorization"] = f"Bearer {token}"
        return headers

    @staticmethod
    async def _read_json(response: aiohttp.ClientResponse) -> dict[str, Any]:
        text = await response.text()
        if response.status >= 400:
            logger.debug("Avito API error {}: {}", response.status, text[:500])
            raise AvitoApiError(f"Avito API returned HTTP {response.status}")
        try:
            return await response.json(content_type=None)
        except Exception as exc:
            raise AvitoApiError("Avito API returned non-JSON response") from exc

    @staticmethod
    def _listing_from_api(item_id: str, data: dict[str, Any]) -> Listing:
        title = data.get("title") or data.get("name") or f"Avito item {item_id}"
        price = parse_price(
            data.get("price")
            or data.get("price_value")
            or data.get("value")
            or data.get("stats", {}).get("price")
        )
        url = data.get("url") or data.get("uri") or f"https://www.avito.ru/items/{item_id}"
        return Listing(
            external_id=str(data.get("id") or data.get("item_id") or item_id),
            title=str(title),
            price=price,
            url=str(url),
            image_url=data.get("image_url") or data.get("image"),
            address=data.get("address"),
            published_at=data.get("created_at") or data.get("date_create"),
            description=data.get("description"),
            seller_name=data.get("seller_name"),
            seller_rating=str(data.get("seller_rating")) if data.get("seller_rating") else None,
            raw=data,
            source="avito_api",
        )
