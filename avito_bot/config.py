from pathlib import Path
from typing import Any

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_STOP_WORDS = [
    "скупка",
    "куплю",
    "выкуп",
    "обмен",
    "трейд-ин",
    "trade-in",
    "ремонт",
    "услуга",
    "комиссия",
    "залог",
    "ломбард",
]


class Settings(BaseSettings):
    telegram_bot_token: SecretStr = Field(alias="TELEGRAM_BOT_TOKEN")
    admin_telegram_ids: list[int] = Field(default_factory=list, alias="ADMIN_TELEGRAM_IDS")

    avito_client_id: str | None = Field(default=None, alias="AVITO_CLIENT_ID")
    avito_client_secret: SecretStr | None = Field(default=None, alias="AVITO_CLIENT_SECRET")
    avito_user_id: int | None = Field(default=None, alias="AVITO_USER_ID")
    avito_base_url: str = Field(default="https://api.avito.ru", alias="AVITO_BASE_URL")

    database_path: Path = Field(default=Path("./data/avito_monitor.db"), alias="DATABASE_PATH")
    log_level: str = Field(default="INFO", alias="LOG_LEVEL")

    scheduler_tick_seconds: int = Field(default=15, ge=3, le=3600, alias="SCHEDULER_TICK_SECONDS")
    default_search_interval_minutes: int = Field(
        default=5, ge=1, le=1440, alias="DEFAULT_SEARCH_INTERVAL_MINUTES"
    )
    default_item_interval_minutes: int = Field(
        default=2, ge=1, le=1440, alias="DEFAULT_ITEM_INTERVAL_MINUTES"
    )
    max_results_per_search: int = Field(default=20, ge=1, le=100, alias="MAX_RESULTS_PER_SEARCH")

    http_proxy_url: str | None = Field(default=None, alias="HTTP_PROXY_URL")
    https_proxy_url: str | None = Field(default=None, alias="HTTPS_PROXY_URL")
    proxy_urls: list[str] = Field(default_factory=list, alias="PROXY_URLS")
    request_timeout_seconds: int = Field(default=20, ge=5, le=120, alias="REQUEST_TIMEOUT_SECONDS")
    min_request_delay_seconds: float = Field(default=2.0, ge=0.0, le=60.0, alias="MIN_REQUEST_DELAY_SECONDS")
    max_request_delay_seconds: float = Field(default=6.0, ge=0.0, le=120.0, alias="MAX_REQUEST_DELAY_SECONDS")
    user_agent: str = Field(default="AvitoMonitorBot/1.0 (+configured-by-owner)", alias="USER_AGENT")

    use_public_html_fetch: bool = Field(default=True, alias="USE_PUBLIC_HTML_FETCH")
    use_playwright_renderer: bool = Field(default=False, alias="USE_PLAYWRIGHT_RENDERER")
    stop_words: list[str] = Field(default_factory=lambda: DEFAULT_STOP_WORDS.copy(), alias="STOP_WORDS")

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        populate_by_name=True,
    )

    @field_validator("admin_telegram_ids", mode="before")
    @classmethod
    def parse_admin_ids(cls, value: Any) -> list[int]:
        if value in (None, ""):
            return []
        if isinstance(value, str):
            return [int(chunk.strip()) for chunk in value.split(",") if chunk.strip()]
        return value

    @field_validator("stop_words", mode="before")
    @classmethod
    def parse_stop_words(cls, value: Any) -> list[str]:
        if value in (None, ""):
            return DEFAULT_STOP_WORDS.copy()
        if isinstance(value, str):
            return [chunk.strip().lower() for chunk in value.split(",") if chunk.strip()]
        return value

    @field_validator("proxy_urls", mode="before")
    @classmethod
    def parse_proxy_urls(cls, value: Any) -> list[str]:
        if value in (None, ""):
            return []
        if isinstance(value, str):
            return [chunk.strip() for chunk in value.split(",") if chunk.strip()]
        return value

    @field_validator("max_request_delay_seconds")
    @classmethod
    def validate_delay_bounds(cls, value: float, info: Any) -> float:
        min_delay = info.data.get("min_request_delay_seconds", 0.0)
        if value < min_delay:
            raise ValueError("MAX_REQUEST_DELAY_SECONDS must be >= MIN_REQUEST_DELAY_SECONDS")
        return value

    @property
    def avito_secret_value(self) -> str | None:
        return self.avito_client_secret.get_secret_value() if self.avito_client_secret else None

    @property
    def bot_token_value(self) -> str:
        return self.telegram_bot_token.get_secret_value()
