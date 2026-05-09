# Avito Monitor Telegram Bot

Асинхронный Telegram-бот для мониторинга Avito: поисковые задачи, отслеживание цены по ID/ссылке, дедупликация, уведомления и Docker-развертывание.

Дата подбора зависимостей: 09.05.2026. Из-за актуальных версий пакет `python-telegram-bot==22.7` требует Python 3.10+, поэтому проект собран под Python 3.12.

## Что реализовано

- Telegram-меню через `/start`: добавить поиск, отслеживать цену, посмотреть/удалить/поставить на паузу задачи.
- Фильтры поиска: ключевое слово, город, категория, цена от/до, интервал проверки.
- Отслеживание конкретного объявления по ID или ссылке.
- SQLite через `aiosqlite`, WAL-режим, таблицы задач, найденных объявлений и истории изменения цен.
- Дедупликация: новое уведомление отправляется только для нового объявления или изменения цены.
- Фильтр стоп-слов: скупка, выкуп, обмен, услуги и другие слова из `.env`.
- Официальный Avito API-клиент для доступных методов аккаунта.
- Public HTML parser как запасной режим, с паузами, таймаутами и лимитами.
- Опциональный Playwright renderer для страниц, где нужен JS-рендеринг. Капчу он не решает.
- Dockerfile и `docker-compose.yml` для VPS.

## Важное ограничение

В проект намеренно не добавлены обход капчи, антидетект-стелс, покупка/подстановка чужих cookies и инструкции по обходу защит Avito. Это рискованно юридически и технически. Бот использует официальный API там, где он доступен, и аккуратные публичные запросы с настраиваемыми интервалами.

## Зависимости

Основные версии закреплены в `requirements.txt`:

- `python-telegram-bot==22.7`
- `curl_cffi==0.15.0`
- `aiohttp==3.13.5`
- `playwright==1.59.0`
- `pydantic==2.13.4`
- `pydantic-settings==2.14.0`
- `aiosqlite==0.22.1`
- `beautifulsoup4==4.14.3`
- `lxml==6.1.0`
- `loguru==0.7.3`

## Быстрый запуск через Docker

1. Создай `.env`:

```bash
cp .env.example .env
```

2. Заполни минимум:

```env
TELEGRAM_BOT_TOKEN=токен_от_BotFather
ADMIN_TELEGRAM_IDS=твой_telegram_id
```

3. Запусти:

```bash
docker compose up -d --build
```

Логи:

```bash
docker compose logs -f
```

## Локальный запуск

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
playwright install chromium
cp .env.example .env
python -m avito_bot.main
```

На Windows:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install chromium
Copy-Item .env.example .env
python -m avito_bot.main
```

## Настройки `.env`

- `TELEGRAM_BOT_TOKEN` - токен от `@BotFather`.
- `ADMIN_TELEGRAM_IDS` - один или несколько Telegram ID через запятую. Если пусто, бот не ограничивает доступ.
- `AVITO_CLIENT_ID`, `AVITO_CLIENT_SECRET`, `AVITO_USER_ID` - опциональные ключи официального API Avito.
- `DATABASE_PATH` - путь к SQLite базе.
- `DEFAULT_SEARCH_INTERVAL_MINUTES` - интервал новых поисков.
- `DEFAULT_ITEM_INTERVAL_MINUTES` - интервал отслеживания цены.
- `MAX_RESULTS_PER_SEARCH` - сколько объявлений максимум обрабатывать за один проход.
- `HTTP_PROXY_URL`, `HTTPS_PROXY_URL`, `PROXY_URLS` - прокси, если у тебя есть разрешенная сетка/шлюз.
- `USE_PUBLIC_HTML_FETCH` - включить публичный HTML parser.
- `USE_PLAYWRIGHT_RENDERER` - включить JS-рендеринг Playwright, если обычного HTML недостаточно.
- `STOP_WORDS` - стоп-слова через запятую.

## Как пользоваться в Telegram

1. Открой бота и отправь `/start`.
2. Нажми `Добавить поиск`, введи запрос, город, цены и категорию.
3. Нажми `Отслеживать цену по ID/ссылке` или просто отправь боту ссылку/ID объявления.
4. В `Мои задачи` можно поставить задачу на паузу, включить обратно или удалить.

## Проверка проекта

```bash
python -m compileall avito_bot tests
pytest
ruff check .
```

## Структура

```text
avito_bot/
  avito/          Avito API и public parser
  db/             SQLite repository
  scheduler/      Фоновый мониторинг
  telegram/       Кнопки, handlers и уведомления
  config.py       Настройки .env
  models.py       Pydantic-модели
  main.py         Точка входа
```
