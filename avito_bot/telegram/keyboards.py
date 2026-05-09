from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from avito_bot.models import SubscriptionRecord, SubscriptionStatus


CB_ADD_SEARCH = "add_search"
CB_ADD_ITEM = "add_item"
CB_LIST = "list"
CB_HELP = "help"
CB_BACK = "back"


def main_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton("Добавить поиск", callback_data=CB_ADD_SEARCH)],
            [InlineKeyboardButton("Отслеживать цену по ID/ссылке", callback_data=CB_ADD_ITEM)],
            [InlineKeyboardButton("Мои задачи", callback_data=CB_LIST)],
            [InlineKeyboardButton("Справка", callback_data=CB_HELP)],
        ]
    )


def back_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("Назад", callback_data=CB_BACK)]])


def subscriptions_menu(subscriptions: list[SubscriptionRecord]) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for sub in subscriptions:
        action = "Пауза" if sub.status == SubscriptionStatus.ACTIVE else "Включить"
        action_code = "pause" if sub.status == SubscriptionStatus.ACTIVE else "resume"
        rows.append(
            [
                InlineKeyboardButton(f"#{sub.id} {action}", callback_data=f"{action_code}:{sub.id}"),
                InlineKeyboardButton("Удалить", callback_data=f"delete:{sub.id}"),
            ]
        )
    rows.append([InlineKeyboardButton("Назад", callback_data=CB_BACK)])
    return InlineKeyboardMarkup(rows)
