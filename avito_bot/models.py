from datetime import datetime, timezone
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, field_validator


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class SubscriptionKind(StrEnum):
    SEARCH = "search"
    ITEM = "item"


class SubscriptionStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"


class SearchFilter(BaseModel):
    query: str = Field(min_length=2, max_length=120)
    city: str | None = Field(default=None, max_length=80)
    category: str | None = Field(default=None, max_length=120)
    price_from: int | None = Field(default=None, ge=0)
    price_to: int | None = Field(default=None, ge=0)
    interval_minutes: int = Field(default=5, ge=1, le=1440)

    @field_validator("query", "city", "category", mode="before")
    @classmethod
    def normalize_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = str(value).strip()
        return value or None

    @field_validator("price_to")
    @classmethod
    def validate_price_range(cls, value: int | None, info):
        price_from = info.data.get("price_from")
        if value is not None and price_from is not None and value < price_from:
            raise ValueError("price_to must be >= price_from")
        return value


class ItemWatch(BaseModel):
    item_ref: str = Field(min_length=2, max_length=500)
    interval_minutes: int = Field(default=2, ge=1, le=1440)

    @field_validator("item_ref")
    @classmethod
    def normalize_item_ref(cls, value: str) -> str:
        return value.strip()


class Listing(BaseModel):
    external_id: str = Field(min_length=1)
    title: str
    price: int | None = Field(default=None, ge=0)
    url: str
    image_url: str | None = None
    address: str | None = None
    published_at: str | None = None
    description: str | None = None
    seller_name: str | None = None
    seller_rating: str | None = None
    source: str = "avito"
    raw: dict = Field(default_factory=dict)

    model_config = ConfigDict(extra="ignore")


class SubscriptionRecord(BaseModel):
    id: int
    user_id: int
    kind: SubscriptionKind
    status: SubscriptionStatus
    title: str
    interval_seconds: int
    payload: dict
    created_at: datetime
    updated_at: datetime
    next_run_at: datetime
    last_error: str | None = None

    def search_filter(self) -> SearchFilter:
        return SearchFilter.model_validate(self.payload)

    def item_watch(self) -> ItemWatch:
        return ItemWatch.model_validate(self.payload)


class ObservationResult(BaseModel):
    event: str
    previous_price: int | None = None
