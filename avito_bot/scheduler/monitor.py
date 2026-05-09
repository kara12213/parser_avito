import asyncio

from loguru import logger

from avito_bot.avito import AvitoService
from avito_bot.config import Settings
from avito_bot.db import Repository
from avito_bot.models import Listing, SubscriptionKind, SubscriptionRecord
from avito_bot.telegram.notifier import Notifier


class MonitorScheduler:
    def __init__(
        self,
        settings: Settings,
        repo: Repository,
        avito: AvitoService,
        notifier: Notifier,
    ):
        self.settings = settings
        self.repo = repo
        self.avito = avito
        self.notifier = notifier
        self._task: asyncio.Task | None = None
        self._stop = asyncio.Event()

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._stop.clear()
            self._task = asyncio.create_task(self._run(), name="avito-monitor-scheduler")
            logger.info("Monitor scheduler started")

    async def stop(self) -> None:
        self._stop.set()
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
            logger.info("Monitor scheduler stopped")

    async def _run(self) -> None:
        while not self._stop.is_set():
            try:
                due = await self.repo.due_subscriptions()
                if not due:
                    await asyncio.wait_for(self._stop.wait(), timeout=self.settings.scheduler_tick_seconds)
                    continue
                for subscription in due:
                    await self._process_subscription(subscription)
            except asyncio.TimeoutError:
                continue
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Scheduler loop error")
                await asyncio.sleep(self.settings.scheduler_tick_seconds)

    async def _process_subscription(self, subscription: SubscriptionRecord) -> None:
        try:
            listings = await self._fetch_subscription(subscription)
            for listing in listings:
                await self._handle_listing(subscription, listing)
            await self.repo.mark_run_complete(subscription.id, subscription.interval_seconds)
        except Exception as exc:
            logger.warning("Subscription #{} failed: {}", subscription.id, exc)
            await self.repo.mark_run_failed(subscription.id, subscription.interval_seconds, str(exc))

    async def _fetch_subscription(self, subscription: SubscriptionRecord) -> list[Listing]:
        if subscription.kind == SubscriptionKind.SEARCH:
            return await self.avito.search(subscription.search_filter())
        listing = await self.avito.fetch_item(subscription.item_watch())
        return [listing] if listing else []

    async def _handle_listing(self, subscription: SubscriptionRecord, listing: Listing) -> None:
        result = await self.repo.upsert_observation(subscription.id, listing)
        if result.event == "new":
            await self.notifier.send_new_listing(subscription.user_id, listing)
        elif result.event == "price_changed":
            await self.notifier.send_price_change(subscription.user_id, listing, result.previous_price)
