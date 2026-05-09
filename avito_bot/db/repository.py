import json
from datetime import timedelta
from pathlib import Path

import aiosqlite

from avito_bot.models import (
    Listing,
    ObservationResult,
    SubscriptionKind,
    SubscriptionRecord,
    SubscriptionStatus,
)
from avito_bot.utils import listing_hash, now_iso, parse_dt


SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS users (
    user_id INTEGER PRIMARY KEY,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS subscriptions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    title TEXT NOT NULL,
    interval_seconds INTEGER NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    next_run_at TEXT NOT NULL,
    last_error TEXT,
    FOREIGN KEY(user_id) REFERENCES users(user_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_due
ON subscriptions(status, next_run_at);

CREATE INDEX IF NOT EXISTS idx_subscriptions_user
ON subscriptions(user_id, status);

CREATE TABLE IF NOT EXISTS observed_items (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscription_id INTEGER NOT NULL,
    external_id TEXT NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    price INTEGER,
    content_hash TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    FOREIGN KEY(subscription_id) REFERENCES subscriptions(id) ON DELETE CASCADE,
    UNIQUE(subscription_id, external_id)
);

CREATE TABLE IF NOT EXISTS price_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    subscription_id INTEGER NOT NULL,
    external_id TEXT NOT NULL,
    old_price INTEGER,
    new_price INTEGER,
    created_at TEXT NOT NULL,
    FOREIGN KEY(subscription_id) REFERENCES subscriptions(id) ON DELETE CASCADE
);
"""


class Repository:
    def __init__(self, path: Path):
        self.path = path

    async def init(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        async with self._connect() as db:
            await db.executescript(SCHEMA)
            await db.commit()

    def _connect(self):
        return aiosqlite.connect(self.path)

    async def touch_user(self, user_id: int) -> None:
        now = now_iso()
        async with self._connect() as db:
            await db.execute(
                """
                INSERT INTO users(user_id, first_seen_at, last_seen_at)
                VALUES (?, ?, ?)
                ON CONFLICT(user_id) DO UPDATE SET last_seen_at=excluded.last_seen_at
                """,
                (user_id, now, now),
            )
            await db.commit()

    async def create_subscription(
        self,
        user_id: int,
        kind: SubscriptionKind,
        title: str,
        interval_seconds: int,
        payload: dict,
    ) -> int:
        await self.touch_user(user_id)
        now = now_iso()
        async with self._connect() as db:
            cursor = await db.execute(
                """
                INSERT INTO subscriptions(
                    user_id, kind, status, title, interval_seconds, payload_json,
                    created_at, updated_at, next_run_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    user_id,
                    kind.value,
                    SubscriptionStatus.ACTIVE.value,
                    title,
                    interval_seconds,
                    json.dumps(payload, ensure_ascii=False),
                    now,
                    now,
                    now,
                ),
            )
            await db.commit()
            return int(cursor.lastrowid)

    async def list_subscriptions(self, user_id: int) -> list[SubscriptionRecord]:
        async with self._connect() as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT * FROM subscriptions
                WHERE user_id = ?
                ORDER BY id DESC
                """,
                (user_id,),
            )
            rows = await cursor.fetchall()
        return [self._row_to_subscription(row) for row in rows]

    async def due_subscriptions(self, limit: int = 20) -> list[SubscriptionRecord]:
        async with self._connect() as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT * FROM subscriptions
                WHERE status = ? AND next_run_at <= ?
                ORDER BY next_run_at ASC
                LIMIT ?
                """,
                (SubscriptionStatus.ACTIVE.value, now_iso(), limit),
            )
            rows = await cursor.fetchall()
        return [self._row_to_subscription(row) for row in rows]

    async def delete_subscription(self, user_id: int, subscription_id: int) -> bool:
        async with self._connect() as db:
            cursor = await db.execute(
                "DELETE FROM subscriptions WHERE user_id = ? AND id = ?",
                (user_id, subscription_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def set_subscription_status(
        self,
        user_id: int,
        subscription_id: int,
        status: SubscriptionStatus,
    ) -> bool:
        async with self._connect() as db:
            cursor = await db.execute(
                """
                UPDATE subscriptions
                SET status = ?, updated_at = ?
                WHERE user_id = ? AND id = ?
                """,
                (status.value, now_iso(), user_id, subscription_id),
            )
            await db.commit()
            return cursor.rowcount > 0

    async def mark_run_complete(self, subscription_id: int, interval_seconds: int) -> None:
        async with self._connect() as db:
            next_run_at = now_iso_after(interval_seconds)
            await db.execute(
                """
                UPDATE subscriptions
                SET next_run_at = ?, updated_at = ?, last_error = NULL
                WHERE id = ?
                """,
                (next_run_at, now_iso(), subscription_id),
            )
            await db.commit()

    async def mark_run_failed(self, subscription_id: int, interval_seconds: int, error: str) -> None:
        async with self._connect() as db:
            next_run_at = now_iso_after(interval_seconds)
            await db.execute(
                """
                UPDATE subscriptions
                SET next_run_at = ?, updated_at = ?, last_error = ?
                WHERE id = ?
                """,
                (next_run_at, now_iso(), error[:1000], subscription_id),
            )
            await db.commit()

    async def upsert_observation(self, subscription_id: int, listing: Listing) -> ObservationResult:
        new_hash = listing_hash(listing)
        now = now_iso()
        async with self._connect() as db:
            db.row_factory = aiosqlite.Row
            cursor = await db.execute(
                """
                SELECT id, price, content_hash
                FROM observed_items
                WHERE subscription_id = ? AND external_id = ?
                """,
                (subscription_id, listing.external_id),
            )
            existing = await cursor.fetchone()
            if existing is None:
                await db.execute(
                    """
                    INSERT INTO observed_items(
                        subscription_id, external_id, url, title, price, content_hash,
                        first_seen_at, last_seen_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        subscription_id,
                        listing.external_id,
                        listing.url,
                        listing.title,
                        listing.price,
                        new_hash,
                        now,
                        now,
                    ),
                )
                await db.commit()
                return ObservationResult(event="new")

            previous_price = existing["price"]
            event = "same"
            if previous_price != listing.price:
                event = "price_changed"
                await db.execute(
                    """
                    INSERT INTO price_events(subscription_id, external_id, old_price, new_price, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (subscription_id, listing.external_id, previous_price, listing.price, now),
                )
            elif existing["content_hash"] != new_hash:
                event = "changed"

            await db.execute(
                """
                UPDATE observed_items
                SET url = ?, title = ?, price = ?, content_hash = ?, last_seen_at = ?
                WHERE id = ?
                """,
                (
                    listing.url,
                    listing.title,
                    listing.price,
                    new_hash,
                    now,
                    existing["id"],
                ),
            )
            await db.commit()
            return ObservationResult(event=event, previous_price=previous_price)

    @staticmethod
    def _row_to_subscription(row: aiosqlite.Row) -> SubscriptionRecord:
        return SubscriptionRecord(
            id=row["id"],
            user_id=row["user_id"],
            kind=SubscriptionKind(row["kind"]),
            status=SubscriptionStatus(row["status"]),
            title=row["title"],
            interval_seconds=row["interval_seconds"],
            payload=json.loads(row["payload_json"]),
            created_at=parse_dt(row["created_at"]),
            updated_at=parse_dt(row["updated_at"]),
            next_run_at=parse_dt(row["next_run_at"]),
            last_error=row["last_error"],
        )


def now_iso_after(seconds: int) -> str:
    return (parse_dt(now_iso()) + timedelta(seconds=seconds)).isoformat()
