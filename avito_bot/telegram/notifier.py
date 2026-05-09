from telegram import Bot
from telegram.constants import ParseMode
from telegram.error import TelegramError

from avito_bot.models import Listing
from avito_bot.utils import escape_html


class Notifier:
    def __init__(self, bot: Bot):
        self.bot = bot

    async def send_new_listing(self, chat_id: int, listing: Listing) -> None:
        await self._send_listing(chat_id, listing, "Новое объявление")

    async def send_price_change(self, chat_id: int, listing: Listing, old_price: int | None) -> None:
        old = f"{old_price:,}".replace(",", " ") + " руб." if old_price is not None else "не было цены"
        new = f"{listing.price:,}".replace(",", " ") + " руб." if listing.price is not None else "цена скрыта"
        await self._send_listing(chat_id, listing, f"Цена изменилась: {old} -> {new}")

    async def _send_listing(self, chat_id: int, listing: Listing, header: str) -> None:
        message = self._format_listing(header, listing)
        if listing.image_url:
            try:
                await self.bot.send_photo(
                    chat_id=chat_id,
                    photo=listing.image_url,
                    caption=message[:1024],
                    parse_mode=ParseMode.HTML,
                )
                if len(message) > 1024:
                    await self.bot.send_message(
                        chat_id=chat_id,
                        text=message,
                        parse_mode=ParseMode.HTML,
                        disable_web_page_preview=True,
                    )
                return
            except TelegramError:
                pass
        await self.bot.send_message(
            chat_id=chat_id,
            text=message,
            parse_mode=ParseMode.HTML,
            disable_web_page_preview=False,
        )

    @staticmethod
    def _format_listing(header: str, listing: Listing) -> str:
        price = f"{listing.price:,}".replace(",", " ") + " руб." if listing.price is not None else "цена не указана"
        chunks = [
            f"<b>{escape_html(header)}</b>",
            f"<b>{escape_html(listing.title)}</b>",
            f"Цена: {escape_html(price)}",
        ]
        if listing.address:
            chunks.append(f"Адрес: {escape_html(listing.address)}")
        if listing.published_at:
            chunks.append(f"Опубликовано: {escape_html(listing.published_at)}")
        if listing.seller_name:
            seller = listing.seller_name
            if listing.seller_rating:
                seller += f" ({listing.seller_rating})"
            chunks.append(f"Продавец: {escape_html(seller)}")
        if listing.description:
            description = listing.description[:700]
            chunks.append(f"\n{escape_html(description)}")
        chunks.append(f'\n<a href="{escape_html(listing.url)}">Открыть на Avito</a>')
        return "\n".join(chunks)
