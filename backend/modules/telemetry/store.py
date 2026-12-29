"""Write once per message. Reused IDs with altered payloads are conflicts."""
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import JSON, DateTime, Index, String, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from shared.contracts import Telemetry
from backend.modules.events.projector import project
from backend.modules.events.rules import Policy


class Base(DeclarativeBase):
    pass


class Reading(Base):
    __tablename__ = "telemetry"
    __table_args__ = (Index("ix_asset_history", "site_id", "asset_id", "observed_at"),)

    message_id: Mapped[UUID] = mapped_column(primary_key=True)
    site_id: Mapped[str] = mapped_column(String(64))
    asset_id: Mapped[str] = mapped_column(String(64))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    payload: Mapped[dict] = mapped_column(JSON)


class MessageConflict(ValueError):
    pass


def postgres_engine(url: str) -> AsyncEngine:
    if not url.startswith("postgresql+asyncpg://"):
        raise ValueError("Expected a postgresql+asyncpg URL")
    return create_async_engine(url, pool_pre_ping=True, hide_parameters=True)


def insert_once(item: Telemetry, dialect: str):
    insert = {"postgresql": pg_insert, "sqlite": sqlite_insert}[dialect]
    return (
        insert(Reading)
        .values(message_id=item.message_id, site_id=item.site_id, asset_id=item.asset_id,
                observed_at=item.timestamp.astimezone(timezone.utc),
                payload=item.model_dump(mode="json"))
        .on_conflict_do_nothing(index_elements=[Reading.message_id])
        .returning(Reading.message_id)
    )


async def save(engine: AsyncEngine, item: Telemetry, policy: Policy | None = None) -> bool:
    async with engine.begin() as conn:
        result = await conn.execute(insert_once(item, engine.dialect.name))
        if result.scalar_one_or_none() is not None:
            if policy is not None:
                await project(conn, item, policy)
            return True
        existing = await conn.scalar(
            select(Reading.payload).where(Reading.message_id == item.message_id)
        )
        if existing != item.model_dump(mode="json"):
            raise MessageConflict("ID already used for a different reading")
        return False


async def history(engine: AsyncEngine, site_id: str, asset_id: str,
                  limit: int = 100) -> list[Telemetry]:
    if not 1 <= limit <= 1000:
        raise ValueError("Expected limit between 1 and 1000")
    query = (
        select(Reading.payload)
        .where(Reading.site_id == site_id, Reading.asset_id == asset_id)
        .order_by(Reading.observed_at.desc(), Reading.message_id.desc())
        .limit(limit)
    )
    async with engine.connect() as conn:
        return [Telemetry.model_validate(row) for row in await conn.scalars(query)]
