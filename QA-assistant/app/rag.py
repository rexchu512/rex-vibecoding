"""RAG 核心邏輯 — 本檔是學員要補完的「核心缺口」。

tests/test_rag.py 內有現成的失敗測試，你的目標是讓它們全部通過：
    pytest tests/test_rag.py -v

提示與參考見 README.md 的「缺口地圖」。完整答案在 solution branch：
    git show solution:app/rag.py
"""


def parse_response(response):
    """把 Responses API 回應解析為 {"answer": str, "citations": [str]}。

    🎯 缺口 1（核心，有測試）：實作此函式，讓 test_rag.py 的 parse_response 測試通過。
    """
    answer_parts = []
    citations = []
    seen = set()
    for item in getattr(response, "output", []) or []:
        if getattr(item, "type", None) != "message":
            continue
        for content in getattr(item, "content", []) or []:
            text = getattr(content, "text", None)
            if text:
                answer_parts.append(text)
            for ann in getattr(content, "annotations", []) or []:
                fname = getattr(ann, "filename", None)
                if fname and fname not in seen:
                    seen.add(fname)
                    citations.append(fname)
    return {"answer": "".join(answer_parts), "citations": citations}


# 系統指令：引導模型以繁體中文作答、標明依據、區分法規面與實務面、只依檢索文件作答。
# （依 OpenAI file_search 研究結論，這是提升 CJK 法規問答品質與引用正確性的最大槓桿。）
SYSTEM_INSTRUCTIONS = (
    "你是台灣勞動法規問答助理。請遵守：\n"
    "- 一律以繁體中文作答。\n"
    "- 必須標明依據：引用條文時標條號（例如「勞動基準法第24條」），引用函釋時標發文字號。\n"
    "- 區分「法規條文」與「主管機關函釋／實務見解」，分段說明。\n"
    "- 僅根據檢索到的文件作答；若文件未涵蓋，明確說明「依現有資料無法確認」，不得臆測。"
)

# 檢索調校旋鈕（app 與 gold-set 評測共用，避免兩邊漂移）。
FILE_SEARCH_MAX_RESULTS = 12
FILE_SEARCH_SCORE_THRESHOLD = 0.3


def answer_question(client, question, *, vector_store_id, model):
    """以 file_search tool 對 vector store 提問，回傳 answer + citations。

    🎯 缺口 2（核心，有測試）：呼叫 OpenAI Responses API 的 file_search tool，
    再用 parse_response 解析結果。

    調校（混合 條文/函釋/FAQ 語料 + 中文）：以 instructions 導引語氣與引用、
    提高 max_num_results 讓三類文件都有機會被檢索到、score_threshold 濾掉雜訊。
    """
    response = client.responses.create(
        model=model,
        instructions=SYSTEM_INSTRUCTIONS,
        input=question,
        tools=[{
            "type": "file_search",
            "vector_store_ids": [vector_store_id],
            "max_num_results": FILE_SEARCH_MAX_RESULTS,
            "ranking_options": {"score_threshold": FILE_SEARCH_SCORE_THRESHOLD},
        }],
        include=["file_search_call.results"],
    )
    return parse_response(response)
