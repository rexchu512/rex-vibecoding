"""DB-agnostic tests on SQLite.

These build their OWN in-memory SQLite engine from Base, so they never touch
the module-level engine, Postgres, or the DATABASE_URL env var.
"""

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.db import Base, Feedback, QAHistory


def _engine():
    e = create_engine("sqlite://")  # in-memory
    Base.metadata.create_all(e)
    return e


def test_qahistory_roundtrip_and_citations_list():
    engine = _engine()
    with Session(engine) as session:
        qa = QAHistory(
            question="What is FastAPI?",
            answer="A Python web framework.",
            citations=["a.txt", "b.txt"],
            model="gpt-4o",
            latency_ms=123,
        )
        session.add(qa)
        session.commit()

    with Session(engine) as session:
        row = session.scalars(select(QAHistory)).one()
        assert row.question == "What is FastAPI?"
        assert row.answer == "A Python web framework."
        assert row.model == "gpt-4o"
        assert row.latency_ms == 123
        # citations round-trips as a Python list via the JSON column on SQLite
        assert row.citations == ["a.txt", "b.txt"]
        assert isinstance(row.citations, list)


def test_feedback_roundtrip():
    engine = _engine()
    with Session(engine) as session:
        qa = QAHistory(
            question="q",
            answer="a",
            citations=[],
            model="gpt-4o",
        )
        session.add(qa)
        session.commit()
        qa_id = qa.id

        fb = Feedback(qa_id=qa_id, rating="up", comment="helpful")
        session.add(fb)
        session.commit()

    with Session(engine) as session:
        row = session.scalars(select(Feedback)).one()
        assert row.qa_id == qa_id
        assert row.rating == "up"
        assert row.comment == "helpful"


def test_created_at_auto_populated():
    engine = _engine()
    with Session(engine) as session:
        qa = QAHistory(question="q", answer="a", citations=[], model="m")
        session.add(qa)
        session.commit()
        assert qa.created_at is not None

        fb = Feedback(qa_id=qa.id, rating="down")
        session.add(fb)
        session.commit()
        assert fb.created_at is not None


def test_database_url_normalizes_postgres_scheme(monkeypatch):
    import app.db as db

    monkeypatch.setenv("DATABASE_URL", "postgresql://u:p@h/db")
    url = db._database_url()
    assert url.startswith("postgresql+psycopg://")
    assert url == "postgresql+psycopg://u:p@h/db"

    monkeypatch.setenv("DATABASE_URL", "postgres://u:p@h/db")
    url2 = db._database_url()
    assert url2.startswith("postgresql+psycopg://")
    assert url2 == "postgresql+psycopg://u:p@h/db"
