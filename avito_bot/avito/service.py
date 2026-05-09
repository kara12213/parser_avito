from loguru import logger

from avito_bot.config import Settings
from avito_bot.models import ItemWatch, Listing, SearchFilter
from avito_bot.utils import contains_stop_word, extract_avito_id

from .api_client import AvitoApiClient, AvitoApiError
from .public_parser import PublicAvitoParser


class AvitoService:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.api = AvitoApiClient(settings)
        self.public = PublicAvitoParser(settings)

    async def close(self) -> None:
        await self.api.close()
        await self.public.close()

    async def search(self, search_filter: SearchFilter) -> list[Listing]:
        if not self.settings.use_public_html_fetch:
            logger.warning("Public HTML fetch is disabled; search cannot run without an official search API")
            return []
        listings = await self.public.search(search_filter)
        return [item for item in listings if not contains_stop_word(item, self.settings.stop_words)]

    async def fetch_item(self, watch: ItemWatch) -> Listing | None:
        item_id = extract_avito_id(watch.item_ref)
        if item_id and self.api.configured and self.settings.avito_user_id:
            try:
                listing = await self.api.get_item_info(item_id)
                if listing and not contains_stop_word(listing, self.settings.stop_words):
                    return listing
            except AvitoApiError as exc:
                logger.debug("Official Avito API item lookup failed, falling back to public fetch: {}", exc)

        if not self.settings.use_public_html_fetch:
            return None
        listing = await self.public.fetch_item(watch.item_ref)
        if listing and contains_stop_word(listing, self.settings.stop_words):
            return None
        return listing
