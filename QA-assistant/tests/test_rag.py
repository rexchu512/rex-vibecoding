from types import SimpleNamespace
from app.rag import parse_response

def _fake_response():
    annotation = SimpleNamespace(filename="勞動基準法-第24條.txt")
    content = SimpleNamespace(text="加班費依第24條計算。", annotations=[annotation])
    message = SimpleNamespace(type="message", content=[content])
    file_search_call = SimpleNamespace(type="file_search_call", content=None)
    return SimpleNamespace(output=[file_search_call, message])

def test_parse_response_extracts_answer_and_citations():
    result = parse_response(_fake_response())
    assert result["answer"] == "加班費依第24條計算。"
    assert result["citations"] == ["勞動基準法-第24條.txt"]

def test_parse_response_dedupes_and_handles_no_annotations():
    content = SimpleNamespace(text="無引用的回答。", annotations=[])
    message = SimpleNamespace(type="message", content=[content])
    result = parse_response(SimpleNamespace(output=[message]))
    assert result["answer"] == "無引用的回答。"
    assert result["citations"] == []

from app.rag import answer_question

class _FakeResponses:
    def __init__(self, response):
        self._response = response
        self.calls = []
    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self._response

class _FakeClient:
    def __init__(self, response):
        self.responses = _FakeResponses(response)

def test_answer_question_calls_file_search_with_vector_store():
    client = _FakeClient(_fake_response())
    result = answer_question(client, "加班費怎麼算?", vector_store_id="vs_123", model="gpt-4o-mini")
    assert result["answer"] == "加班費依第24條計算。"
    assert result["citations"] == ["勞動基準法-第24條.txt"]
    call = client.responses.calls[0]
    assert call["model"] == "gpt-4o-mini"
    assert call["input"] == "加班費怎麼算?"
    # file_search tool 指向正確的 vector store，並帶調校參數
    tool = call["tools"][0]
    assert tool["type"] == "file_search"
    assert tool["vector_store_ids"] == ["vs_123"]
    assert tool["max_num_results"] == 12
    assert tool["ranking_options"]["score_threshold"] == 0.3
    # 繁中系統指令與檢索結果 include
    assert "繁體中文" in call["instructions"]
    assert call["include"] == ["file_search_call.results"]
