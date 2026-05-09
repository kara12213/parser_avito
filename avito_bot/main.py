import sys
from pathlib import Path

from loguru import logger
from telegram import Update
from telegram.ext import Application, ApplicationBuilder

from avito_bot.avito import AvitoService
from avito_bot.config import Settings
from avito_bot.db import Repository
from avito_bot.scheduler import MonitorScheduler
from avito_bot.telegram import build_handlers
from avito_bot.telegram.notifier import Notifier


def configure_logging(settings: Settings) -> None:
    Path("logs").mkdir(parents=True, exist_ok=True)
    logger.remove()
    logger.add(sys.stderr, level=settings.log_level)
    logger.add("logs/avito-monitor.log", level=settings.log_level, rotation="10 MB", retention=5)


async def post_init(application: Application) -> None:
    settings: Settings = application.bot_data["settings"]
    repo = Repository(settings.database_path)
    await repo.init()
    avito = AvitoService(settings)
    notifier = Notifier(application.bot)
    scheduler = MonitorScheduler(settings, repo, avito, notifier)
    application.bot_data.update(
        {
            "repo": repo,
            "avito": avito,
            "notifier": notifier,
            "scheduler": scheduler,
        }
    )
    await scheduler.start()


async def post_shutdown(application: Application) -> None:
    scheduler: MonitorScheduler | None = application.bot_data.get("scheduler")
    avito: AvitoService | None = application.bot_data.get("avito")
    if scheduler:
        await scheduler.stop()
    if avito:
        await avito.close()


def build_application(settings: Settings) -> Application:
    application = (
        ApplicationBuilder()
        .token(settings.bot_token_value)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .concurrent_updates(False)
        .build()
    )
    application.bot_data["settings"] = settings
    for handler in build_handlers():
        application.add_handler(handler)
    return application


def main() -> None:
    settings = Settings()
    configure_logging(settings)
    app = build_application(settings)
    logger.info("Starting Avito monitor bot")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
