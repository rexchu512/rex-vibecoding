import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi.testclient import TestClient

from app.db import Base, QAHistory, Feedback, get_session
from app.main import app, get_answerer


@pytest.fixture
def db():
    """In-memory SQLite engine + session bound to it, shared across the test."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    TestingSession = sessionmaker(bind=engine, expire_on_commit=False)
    session = TestingSession()
    yield session
    session.close()
    engine.dispose()


@pytest.fixture
def client(db):
    """TestClient with get_session overridden to use the test session."""
    def override_get_session():
        yield db
    app.dependency_overrides[get_session] = override_get_session
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_health_returns_ok(client):
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_ask_returns_answer_and_citations(client, db):
    def fake_answerer(question):
        return {"answer": f"回答：{question}", "citations": ["a.txt"]}
    app.dependency_overrides[get_answerer] = lambda: fake_answerer
    try:
        resp = client.post("/api/ask", json={"question": "測試問題"})
        assert resp.status_code == 200
        body = resp.json()
        assert body["answer"] == "回答：測試問題"
        assert body["citations"] == ["a.txt"]
        assert isinstance(body["id"], int)

        row = db.get(QAHistory, body["id"])
        assert row is not None
        assert row.question == "測試問題"
        assert row.answer == "回答：測試問題"
        assert row.citations == ["a.txt"]
    finally:
        app.dependency_overrides.pop(get_answerer, None)


def test_ask_rejects_empty_question(client):
    resp = client.post("/api/ask", json={"question": "  "})
    assert resp.status_code == 422


def test_index_serves_html(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert "text/html" in resp.headers["content-type"]
    assert "法規 RAG" in resp.text


def _create_qa(db):
    qa = QAHistory(
        question="q", answer="a", citations=["x.txt"], model="test-model", latency_ms=1
    )
    db.add(qa)
    db.commit()
    return qa.id


def test_feedback_valid(client, db):
    qa_id = _create_qa(db)
    resp = client.post(
        "/api/feedback", json={"qa_id": qa_id, "rating": "up", "comment": "讚"}
    )
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}

    fb = db.query(Feedback).filter_by(qa_id=qa_id).first()
    assert fb is not None
    assert fb.rating == "up"
    assert fb.comment == "讚"


def test_feedback_invalid_rating(client, db):
    qa_id = _create_qa(db)
    resp = client.post("/api/feedback", json={"qa_id": qa_id, "rating": "sideways"})
    assert resp.status_code == 422


def test_feedback_unknown_qa_id(client):
    resp = client.post("/api/feedback", json={"qa_id": 999999, "rating": "up"})
    assert resp.status_code == 404
