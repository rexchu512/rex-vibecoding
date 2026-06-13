import os
import time
from contextlib import asynccontextmanager

import sentry_sdk
from fastapi import FastAPI, Depends, HTTPException
from pydantic import BaseModel, field_validator
from openai import OpenAI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pathlib import Path
from sqlalchemy.orm import Session

from app import config
from app.db import QAHistory, Feedback, init_db, get_session
from app.rag import answer_question

_dsn = os.getenv("SENTRY_DSN", "")
if _dsn:
    sentry_sdk.init(dsn=_dsn, traces_sample_rate=0.1, send_default_pii=False)


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(title="法規 RAG 問答", lifespan=lifespan)

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html")

class AskRequest(BaseModel):
    question: str

    @field_validator("question")
    @classmethod
    def not_blank(cls, v):
        if not v or not v.strip():
            raise ValueError("question 不可為空")
        return v.strip()

def get_answerer():
    client = OpenAI(api_key=config.OPENAI_API_KEY)
    def answerer(question: str):
        return answer_question(
            client, question,
            vector_store_id=config.VECTOR_STORE_ID,
            model=config.OPENAI_MODEL,
        )
    return answerer

@app.get("/health")
def health():
    return {"status": "ok"}

class FeedbackRequest(BaseModel):
    qa_id: int
    rating: str
    comment: str | None = None

    @field_validator("rating")
    @classmethod
    def valid_rating(cls, v):
        if v not in ("up", "down"):
            raise ValueError("rating 必須是 'up' 或 'down'")
        return v


@app.post("/api/ask")
def ask(
    req: AskRequest,
    answerer=Depends(get_answerer),
    session: Session = Depends(get_session),
):
    start = time.perf_counter()
    result = answerer(req.question)
    latency_ms = int((time.perf_counter() - start) * 1000)

    row = QAHistory(
        question=req.question,
        answer=result["answer"],
        citations=result["citations"],
        model=config.OPENAI_MODEL,
        latency_ms=latency_ms,
    )
    session.add(row)
    session.commit()
    return {"answer": result["answer"], "citations": result["citations"], "id": row.id}


@app.post("/api/feedback")
def feedback(req: FeedbackRequest, session: Session = Depends(get_session)):
    qa = session.get(QAHistory, req.qa_id)
    if qa is None:
        raise HTTPException(status_code=404, detail="qa_id 不存在")
    session.add(Feedback(qa_id=req.qa_id, rating=req.rating, comment=req.comment))
    session.commit()
    return {"status": "ok"}
