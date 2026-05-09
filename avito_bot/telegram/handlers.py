from __future__ import annotations

from html import escape

from pydantic import ValidationError
from telegram import Update
from telegram.constants import ParseMode
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from avito_bot.config import Settings
from avito_bot.db import Repository
from avito_bot.models import ItemWatch, SearchFilter, SubscriptionKind, SubscriptionStatus
from avito_bot.utils import extract_avito_id

from .keyboards import (
    CB_ADD_ITEM,
    CB_ADD_SEARCH,
    CB_BACK,
    CB_HELP,
    CB_LIST,
    back_menu,
    main_menu,
    subscriptions_menu,
)

SEARCH_QUERY, SEARCH_CITY, SEARCH_PRICE_FROM, SEARCH_PRICE_TO, SEARCH_CATEGORY, SEARCH_INTERVAL = range(6)
ITEM_REF, ITEM_INTERVAL = range(6, 8)


def build_handlers() -> list:
    search_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(add_search_start, pattern=f"^{CB_ADD_SEARCH}$")],
        states={
            SEARCH_QUERY: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_search_query)],
            SEARCH_CITY: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_search_city)],
            SEARCH_PRICE_FROM: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_search_price_from)],
            SEARCH_PRICE_TO: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_search_price_to)],
            SEARCH_CATEGORY: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_search_category)],
            SEARCH_INTERVAL: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_search_interval)],
        },
        fallbacks=[CommandHandler("cancel", cancel), CallbackQueryHandler(cancel_callback, pattern=f"^{CB_BACK}$")],
        name="search_conversation",
        persistent=False,
    )

    item_conversation = ConversationHandler(
        entry_points=[CallbackQueryHandler(add_item_start, pattern=f"^{CB_ADD_ITEM}$")],
        states={
            ITEM_REF: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_item_ref)],
            ITEM_INTERVAL: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_item_interval)],
        },
        fallbacks=[CommandHandler("cancel", cancel), CallbackQueryHandler(cancel_callback, pattern=f"^{CB_BACK}$")],
        name="item_conversation",
        persistent=False,
    )

    return [
        CommandHandler("start", start),
        CommandHandler("cancel", cancel),
        search_conversation,
        item_conversation,
        CallbackQueryHandler(menu_callback),
        MessageHandler(filters.Regex(r"^(https?://)?(www\.)?avito\.ru/.+") | filters.Regex(r"^\d{5,}$"), direct_item_ref),
    ]


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_allowed(update, context):
        return
    repo = get_repo(context)
    user = update.effective_user
    await repo.touch_user(user.id)
    text = (
        "Бот мониторинга Avito готов.\n\n"
        "Через меню можно создать поиск, добавить отслеживание цены по ID/ссылке, "
        "посмотреть задачи и удалить лишнее."
    )
    if update.message:
        await update.message.reply_text(text, reply_markup=main_menu())
    elif update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=main_menu())


async def menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_allowed(update, context):
        return
    query = update.callback_query
    await query.answer()
    data = query.data or ""
    if data == CB_BACK:
        await query.edit_message_text("Главное меню.", reply_markup=main_menu())
    elif data == CB_LIST:
        await show_subscriptions(update, context)
    elif data == CB_HELP:
        await query.edit_message_text(help_text(), reply_markup=back_menu(), parse_mode=ParseMode.HTML)
    elif data.startswith("delete:"):
        await delete_subscription(update, context, int(data.split(":", 1)[1]))
    elif data.startswith("pause:"):
        await toggle_subscription(update, context, int(data.split(":", 1)[1]), SubscriptionStatus.PAUSED)
    elif data.startswith("resume:"):
        await toggle_subscription(update, context, int(data.split(":", 1)[1]), SubscriptionStatus.ACTIVE)
    else:
        await query.edit_message_text("Не понял действие. Вернулся в меню.", reply_markup=main_menu())


async def add_search_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_allowed(update, context):
        return ConversationHandler.END
    await update.callback_query.answer()
    context.user_data["search_draft"] = {}
    await update.callback_query.edit_message_text(
        "Что ищем? Например: iPhone 15 Pro 256",
        reply_markup=back_menu(),
    )
    return SEARCH_QUERY


async def add_search_query(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["search_draft"]["query"] = update.message.text.strip()
    await update.message.reply_text("Город? Например: Москва. Можно отправить '-' для всей России.")
    return SEARCH_CITY


async def add_search_city(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    value = clean_optional(update.message.text)
    context.user_data["search_draft"]["city"] = value
    await update.message.reply_text("Цена от? Число или '-' без нижней границы.")
    return SEARCH_PRICE_FROM


async def add_search_price_from(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    value = parse_optional_int(update.message.text)
    if value == "invalid":
        await update.message.reply_text("Нужно число или '-'. Попробуй еще раз.")
        return SEARCH_PRICE_FROM
    context.user_data["search_draft"]["price_from"] = value
    await update.message.reply_text("Цена до? Число или '-' без верхней границы.")
    return SEARCH_PRICE_TO


async def add_search_price_to(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    value = parse_optional_int(update.message.text)
    if value == "invalid":
        await update.message.reply_text("Нужно число или '-'. Попробуй еще раз.")
        return SEARCH_PRICE_TO
    context.user_data["search_draft"]["price_to"] = value
    await update.message.reply_text("Категория/раздел Avito? Можно '-' если не важно.")
    return SEARCH_CATEGORY


async def add_search_category(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["search_draft"]["category"] = clean_optional(update.message.text)
    settings = get_settings(context)
    await update.message.reply_text(
        f"Интервал проверки в минутах? По умолчанию {settings.default_search_interval_minutes}. "
        "Можно отправить '-'."
    )
    return SEARCH_INTERVAL


async def add_search_interval(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings = get_settings(context)
    draft = context.user_data.get("search_draft", {})
    interval = parse_optional_int(update.message.text)
    if interval == "invalid":
        await update.message.reply_text("Нужно число минут или '-'. Попробуй еще раз.")
        return SEARCH_INTERVAL
    draft["interval_minutes"] = interval or settings.default_search_interval_minutes
    try:
        search_filter = SearchFilter.model_validate(draft)
    except ValidationError as exc:
        await update.message.reply_text(
            f"Не смог сохранить поиск: {escape(str(exc))}",
            reply_markup=main_menu(),
            parse_mode=ParseMode.HTML,
        )
        return ConversationHandler.END

    repo = get_repo(context)
    title = f"Поиск: {search_filter.query}"
    sub_id = await repo.create_subscription(
        user_id=update.effective_user.id,
        kind=SubscriptionKind.SEARCH,
        title=title,
        interval_seconds=search_filter.interval_minutes * 60,
        payload=search_filter.model_dump(),
    )
    await update.message.reply_text(
        f"Готово. Задача #{sub_id} создана и начнет проверку в ближайшие секунды.",
        reply_markup=main_menu(),
    )
    return ConversationHandler.END


async def add_item_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if not await ensure_allowed(update, context):
        return ConversationHandler.END
    await update.callback_query.answer()
    await update.callback_query.edit_message_text(
        "Отправь ID объявления Avito или полную ссылку.",
        reply_markup=back_menu(),
    )
    return ITEM_REF


async def add_item_ref(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data["item_draft"] = {"item_ref": update.message.text.strip()}
    settings = get_settings(context)
    await update.message.reply_text(
        f"Интервал проверки цены в минутах? По умолчанию {settings.default_item_interval_minutes}. "
        "Можно отправить '-'."
    )
    return ITEM_INTERVAL


async def add_item_interval(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    settings = get_settings(context)
    draft = context.user_data.get("item_draft", {})
    interval = parse_optional_int(update.message.text)
    if interval == "invalid":
        await update.message.reply_text("Нужно число минут или '-'. Попробуй еще раз.")
        return ITEM_INTERVAL
    draft["interval_minutes"] = interval or settings.default_item_interval_minutes
    await create_item_watch(update, context, draft)
    return ConversationHandler.END


async def direct_item_ref(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await ensure_allowed(update, context):
        return
    settings = get_settings(context)
    await create_item_watch(
        update,
        context,
        {
            "item_ref": update.message.text.strip(),
            "interval_minutes": settings.default_item_interval_minutes,
        },
    )


async def create_item_watch(update: Update, context: ContextTypes.DEFAULT_TYPE, draft: dict) -> None:
    try:
        watch = ItemWatch.model_validate(draft)
    except ValidationError as exc:
        await update.message.reply_text(
            f"Не смог сохранить отслеживание: {escape(str(exc))}",
            reply_markup=main_menu(),
            parse_mode=ParseMode.HTML,
        )
        return

    repo = get_repo(context)
    item_id = extract_avito_id(watch.item_ref)
    label = item_id or watch.item_ref[:80]
    sub_id = await repo.create_subscription(
        user_id=update.effective_user.id,
        kind=SubscriptionKind.ITEM,
        title=f"Цена: {label}",
        interval_seconds=watch.interval_minutes * 60,
        payload=watch.model_dump(),
    )
    await update.message.reply_text(
        f"Готово. Отслеживание цены #{sub_id} создано.",
        reply_markup=main_menu(),
    )


async def show_subscriptions(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    repo = get_repo(context)
    subs = await repo.list_subscriptions(update.effective_user.id)
    query = update.callback_query
    if not subs:
        await query.edit_message_text("Пока нет задач.", reply_markup=main_menu())
        return

    lines = ["Твои задачи:"]
    for sub in subs:
        status = "активна" if sub.status == SubscriptionStatus.ACTIVE else "пауза"
        lines.append(f"#{sub.id} {escape(sub.title)} - {status}")
        if sub.last_error:
            lines.append(f"Ошибка: {escape(sub.last_error[:160])}")
    await query.edit_message_text(
        "\n".join(lines),
        reply_markup=subscriptions_menu(subs),
        parse_mode=ParseMode.HTML,
    )


async def delete_subscription(update: Update, context: ContextTypes.DEFAULT_TYPE, subscription_id: int) -> None:
    repo = get_repo(context)
    deleted = await repo.delete_subscription(update.effective_user.id, subscription_id)
    text = f"Задача #{subscription_id} удалена." if deleted else "Не нашел такую задачу."
    await update.callback_query.edit_message_text(text, reply_markup=main_menu())


async def toggle_subscription(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    subscription_id: int,
    status: SubscriptionStatus,
) -> None:
    repo = get_repo(context)
    ok = await repo.set_subscription_status(update.effective_user.id, subscription_id, status)
    text = "Статус обновлен." if ok else "Не нашел такую задачу."
    await update.callback_query.edit_message_text(text, reply_markup=main_menu())


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("search_draft", None)
    context.user_data.pop("item_draft", None)
    await update.message.reply_text("Ок, отменил.", reply_markup=main_menu())
    return ConversationHandler.END


async def cancel_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    context.user_data.pop("search_draft", None)
    context.user_data.pop("item_draft", None)
    await update.callback_query.answer()
    await update.callback_query.edit_message_text("Ок, отменил.", reply_markup=main_menu())
    return ConversationHandler.END


async def ensure_allowed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    settings = get_settings(context)
    user = update.effective_user
    if user is None:
        return False
    if not settings.admin_telegram_ids or user.id in settings.admin_telegram_ids:
        return True

    text = "Доступ закрыт. Добавь свой Telegram ID в ADMIN_TELEGRAM_IDS."
    if update.message:
        await update.message.reply_text(text)
    elif update.callback_query:
        await update.callback_query.answer("Доступ закрыт", show_alert=True)
    return False


def clean_optional(value: str) -> str | None:
    value = value.strip()
    if value in {"", "-"}:
        return None
    return value


def parse_optional_int(value: str) -> int | None | str:
    value = value.strip().replace(" ", "")
    if value in {"", "-"}:
        return None
    if value.isdigit():
        return int(value)
    return "invalid"


def help_text() -> str:
    return (
        "<b>Как пользоваться</b>\n\n"
        "1. Добавить поиск: бот спросит ключевое слово, город, цену и категорию.\n"
        "2. Отслеживать цену: отправь ID объявления или ссылку Avito.\n"
        "3. Мои задачи: пауза, включение и удаление.\n\n"
        "Бот отправляет только новые объявления и изменения цены. "
        "Защиты Avito, капчи и чужие cookies бот не обходит."
    )


def get_settings(context: ContextTypes.DEFAULT_TYPE) -> Settings:
    return context.application.bot_data["settings"]


def get_repo(context: ContextTypes.DEFAULT_TYPE) -> Repository:
    return context.application.bot_data["repo"]
