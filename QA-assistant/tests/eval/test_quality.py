"""真實問答品質評測（gold-set）。

這個測試會對「真的 vector store」發出「真的 OpenAI 請求」，用來驗證 RAG 的
問答與引用品質 —— 不是 mock。因此只有在環境變數齊全時才會執行：
    OPENAI_API_KEY、VECTOR_STORE_ID（可選 OPENAI_MODEL，預設 gpt-4o-mini）

執行方式（會花費 OpenAI 額度）：
    OPENAI_API_KEY=sk-... VECTOR_STORE_ID=vs_... python -m pytest tests/eval -v

設計（依 OpenAI file_search 研究結論）：
- 對每題斷言「預期的來源檔名」確實被『檢索』到（retrieval recall@k，最穩健的訊號），
- 並斷言答案包含關鍵事實字串（grounding）。
retrieval recall 與「模型是否選擇引用」分開看，能區分是『檢索失敗』還是『沒引用』。
"""
import os
import pytest
from openai import OpenAI

from app.rag import (
    FILE_SEARCH_MAX_RESULTS,
    FILE_SEARCH_SCORE_THRESHOLD,
    SYSTEM_INSTRUCTIONS,
    parse_response,
)

VECTOR_STORE_ID = os.getenv("VECTOR_STORE_ID", "")
MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")

pytestmark = pytest.mark.skipif(
    not (os.getenv("OPENAI_API_KEY") and VECTOR_STORE_ID),
    reason="需要 OPENAI_API_KEY 與 VECTOR_STORE_ID 才能跑真實問答評測",
)

# 每題：問題、預期應被檢索到的來源檔名（任一即可）、答案必含的關鍵事實字串。
# 預期檔名皆為 data/ 內真實存在的語料（條文最穩定，用來做硬斷言）。
GOLD = [
    {
        "id": "ot-rate-first-2h",
        "question": "勞工平日延長工作時間，前兩小時的加班費怎麼算？",
        "expected_filenames": ["勞動基準法-第024條.txt"],
        "must_include": ["三分之一"],
    },
    {
        "id": "advance-notice-3y",
        "question": "雇主資遣工作滿三年以上的勞工，預告期間是幾天？",
        "expected_filenames": ["勞動基準法-第016條.txt"],
        "must_include": ["三十日"],
    },
    {
        "id": "annual-leave",
        "question": "勞工的特別休假天數是怎麼規定的？",
        "expected_filenames": ["勞動基準法-第038條.txt"],
        "must_include": ["特別休假"],
    },
    {
        "id": "occupational-injury",
        "question": "勞工發生職業災害，雇主的補償責任有哪些？",
        "expected_filenames": ["勞動基準法-第059條.txt"],
        "must_include": ["補償"],
    },
]


def _ask(client, question):
    """與 app.rag.answer_question 相同的呼叫，但額外回傳原始 response 以檢視檢索結果。"""
    return client.responses.create(
        model=MODEL,
        instructions=SYSTEM_INSTRUCTIONS,
        input=question,
        tools=[{
            "type": "file_search",
            "vector_store_ids": [VECTOR_STORE_ID],
            "max_num_results": FILE_SEARCH_MAX_RESULTS,
            "ranking_options": {"score_threshold": FILE_SEARCH_SCORE_THRESHOLD},
        }],
        include=["file_search_call.results"],
    )


def _retrieved_filenames(response):
    names = []
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", None) == "file_search_call":
            for r in getattr(item, "results", None) or []:
                fname = getattr(r, "filename", None)
                if fname:
                    names.append(fname)
    return names


@pytest.fixture(scope="module")
def client():
    return OpenAI()


@pytest.mark.parametrize("case", GOLD, ids=lambda c: c["id"])
def test_quality(client, case):
    response = _ask(client, case["question"])
    parsed = parse_response(response)
    answer = parsed["answer"]
    retrieved = _retrieved_filenames(response)

    # (a) 檢索召回：預期來源檔名至少有一個真的被 file_search 檢索到
    assert any(f in retrieved for f in case["expected_filenames"]), (
        f"[{case['id']}] 預期來源 {case['expected_filenames']} 未被檢索到；"
        f"實際檢索到：{retrieved}"
    )

    # (b) 關鍵事實 grounding：答案需包含預期關鍵字
    for kw in case["must_include"]:
        assert kw in answer, f"[{case['id']}] 答案缺少關鍵事實 '{kw}'；答案：{answer}"
