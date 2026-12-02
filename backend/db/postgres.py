"""
Postgres async connection pool + sync session factory.
Uses SQLAlchemy 2.x with asyncpg driver for async ops
and psycopg2 for sync seed scripts.
"""
import asyncio
from contextlib import asynccontextmanager, contextmanager
from typing import AsyncGenerator, Generator

from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine, async_sessionmaker
from sqlalchemy.orm import Session, sessionmaker

from backend.config import settings
from backend.db.models import Base


# ── Async engine (used by agent + tools) ──────────────────────────────────────
_async_engine = None
_async_engine_loop = None


def get_async_engine():
    global _async_engine, _async_engine_loop
    try:
        current_loop = asyncio.get_running_loop()
    except RuntimeError:
        current_loop = None

    if _async_engine is None or (_async_engine_loop is not None and current_loop is not None and _async_engine_loop != current_loop):
        _async_engine = create_async_engine(
            settings.ASYNC_POSTGRES_URL,
            echo=False,
            pool_size=10,
            max_overflow=20,
            pool_pre_ping=True,
        )
        _async_engine_loop = current_loop
    return _async_engine


# Provide backward-compatibility module attribute
async_engine = create_async_engine(
    settings.ASYNC_POSTGRES_URL,
    echo=False,
    pool_size=10,
    max_overflow=20,
    pool_pre_ping=True,
)


@asynccontextmanager
async def get_async_session() -> AsyncGenerator[AsyncSession, None]:
    engine = get_async_engine()
    session_maker = async_sessionmaker(
        bind=engine,
        class_=AsyncSession,
        expire_on_commit=False,
    )
    async with session_maker() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


# ── Sync engine (used by seed scripts) ────────────────────────────────────────
sync_engine = create_engine(
    settings.SYNC_POSTGRES_URL,
    echo=False,
    pool_pre_ping=True,
)

SyncSessionLocal = sessionmaker(
    bind=sync_engine,
    autocommit=False,
    autoflush=False,
    expire_on_commit=False,
)


@contextmanager
def get_sync_session() -> Generator[Session, None, None]:
    session = SyncSessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


async def create_all_tables():
    """Create all tables if they don't exist."""
    async with async_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)


def create_all_tables_sync():
    """Sync version for init scripts."""
    Base.metadata.create_all(sync_engine)


async def ping_postgres() -> bool:
    """Health check."""
    try:
        async with async_engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
        return True
    except Exception as e:
        print(f"[Postgres] ping failed: {e}")
        return False
