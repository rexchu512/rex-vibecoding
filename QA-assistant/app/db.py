"""Database persistence layer.

Runs on Railway Postgres in production and SQLite for tests.

SQLAlchemy 2.0 idioms: DeclarativeBase + Mapped + mapped_column.
Railway provides DATABASE_URL as ``postgresql://...``; with psycopg v3 the
driver-qualified scheme ``postgresql+psycopg://`` is required, so we normalize.
"""

from __future__ import annotations

import os
from datetime import datetime, timezone
from typing import Iterator

from sqlalchemy import (
    JSON,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    create_engine,
    func,
)
from sqlalchemy.orm import (
    DeclarativeBase,
    Mapped,
    Session,
    mapped_column,
    relationship,
    sessionmaker,
)


class Base(DeclarativeBase):
    pass


class QAHistory(Base):
    __tablename__ = "qa_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    question: Mapped[str] = mapped_column(Text)
    answer: Mapped[str] = mapped_column(Text)
    citations: Mapped[list] = mapped_column(JSON, default=list)
    model: Mapped[str] = mapped_column(String)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
    )

    feedback: Mapped[list["Feedback"]] = relationship(
        back_populates="qa", cascade="all, delete-orphan"
    )


class Feedback(Base):
    __tablename__ = "feedback"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    qa_id: Mapped[int] = mapped_column(ForeignKey("qa_history.id"))
    rating: Mapped[str] = mapped_column(String(4))  # "up" or "down"
    comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        default=lambda: datetime.now(timezone.utc),
    )

    qa: Mapped["QAHistory"] = relationship(back_populates="feedback")


def _database_url() -> str:
    """Resolve the database URL, normalizing Railway's Postgres scheme.

    Defaults to local SQLite when DATABASE_URL is unset. psycopg v3 requires
    the ``postgresql+psycopg://`` scheme, so plain ``postgresql://`` and the
    legacy ``postgres://`` prefixes are normalized accordingly.
    """
    url = os.getenv("DATABASE_URL") or "sqlite:///./qa.db"
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    elif url.startswith("postgres://"):
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    return url


engine = create_engine(_database_url())
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


def init_db() -> None:
    Base.metadata.create_all(engine)


def get_session() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
