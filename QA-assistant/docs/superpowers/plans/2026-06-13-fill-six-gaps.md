# 法規 RAG 問答 agent — 6 缺口實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 把 starter repo 的 6 個缺口補完，讓「法規 RAG 問答 agent」用 OpenAI file search（託管服務）跑通問答＋條文引用，並部署上 Railway。

**Architecture:** FastAPI 後端。問答完全交給 **OpenAI Responses API 的 `file_search` 託管工具**對一個 vector store 檢索（不自建 RAG／不裝向量資料庫）。`scripts/ingest.py` 預先把法規語料切塊上傳成 vector store；`app/rag.py` 在請求時呼叫 file_search 並解析出答案＋引用檔名；`app/main.py` 以 FastAPI 暴露 `/api/ask`。前端純靜態 HTML，E2E 用 Playwright，線上錯誤用 Sentry 監控。

**Tech Stack:** Python 3.12、FastAPI、uvicorn、openai（Responses API + Vector Stores）、pytest、Playwright、Sentry SDK、Railway（GitHub 連結式 CICD）。

---

## 研究摘要（context7 + 平行 agent 研究，2026-06-13）

這些是寫 code 前必須知道的事實，已逐項查證。**每個 Task 都建立在這些結論上。**

### A. Responses API `file_search` 呼叫與回應結構（缺口 1、2 的依據）
- 正確呼叫：`client.responses.create(model=, input=<str>, tools=[{"type":"file_search","vector_store_ids":[vs_id]}])`。`vector_store_ids` 放在 tool dict 內（不是 Assistants API 的 `tool_resources`）。
- 回應：`response.output` 是 list，通常含兩個 item：
  - `type=="file_search_call"`（檢索動作，無引用資訊，要略過）
  - `type=="message"`，其 `.content` 是 list，每片是 `output_text`，有 `.text`（答案）與 `.annotations`（list）。
- **引用**：Responses API 的 annotation 是 `type=="file_citation"`，**直接帶 `.filename`**（還有 `.file_id`、`.index`）。**不需要**再呼叫 `client.files.retrieve()` 拿檔名。
- 順序與存在性不保證：模型若沒呼叫工具就沒有 `file_search_call`、也沒 annotations → 引用為 `[]`。**永遠用迭代＋型別判斷，別 `output[0]` 硬取。**
- 來源：context7 `/openai/openai-python` + WebFetch `developers.openai.com/api/docs/guides/tools-file-search`（含逐字 JSON）。

### B. Vector store / chunking 參數（缺口 3 的依據）
- `client.vector_stores.create(name=...)` 與 `client.vector_stores.file_batches.upload_and_poll(vector_store_id=, files=, chunking_strategy=)`。
- `chunking_strategy`（static）兩顆旋鈕：
  - `max_chunk_size_tokens`：預設 800，**範圍 100–4096**。
  - `chunk_overlap_tokens`：預設 400，**必須 ≤ max/2**。
- `upload_and_poll` 回傳 `VectorStoreFileBatch`：`.status`（`completed`/`failed`/…）、`.file_counts`（`.total/.completed/.failed/...`）。
- 支援 `.txt`/`.md`；單檔上限 512MB；單批最多 500 檔。

### C. 法規 chunking 策略（缺口 3 的決策）
- 法規條文已**每條一檔、條號入檔名**做了結構前處理，所以 chunker 只要「別把單一條文切爛、把項/款留在一起」。
- 中文 token 密度高（同義內容約英文的 1.76×），但旋鈕本身是 token 計，已內含此因素；要裝下一整條，token 數要比英文直覺更大。
- **建議值（主）：`max_chunk_size_tokens = 1024`、`chunk_overlap_tokens = 256`（25% overlap，保護跨條引用）。** 備選（偏精準、條文偏短時）：`512 / 128`。兩者都優於 800/400 預設。
- 來源：CRUD-RAG（中文 RAG benchmark）、Milvus 法規 chunking 指南、CJK token 密度研究等。

### D. ⚠️ 關鍵相容性問題（必須先修，否則整個 app 跑不起來）
- starter 與 solution 兩個 branch 的 `requirements.txt` 都 pin **`openai==1.59.6`**。
- 經查證官方 `v1.59.6/api.md`：該版本**沒有 `client.responses`（Responses API 完全不存在）**，且 vector stores **只在 `client.beta.vector_stores`**，沒有 top-level `client.vector_stores`。
- 也就是 starter 的 `app/rag.py`（用 `client.responses.create`）與 `scripts/ingest.py`（用 `client.vector_stores`）在這個 pin 版本下會直接 `AttributeError`。
- **修法**：把 openai 升到同時擁有 Responses API（1.66.0+）與 top-level vector stores（1.68.0+）的版本。本計畫用 `openai>=1.68.0,<2`。升上去後，starter 既有的 `client.responses` 與 `client.vector_stores` 寫法即正確，**不需**改成 beta 命名空間。
- 註：`pytest` 用 fake client，不受版本影響仍會綠；版本只在「真的呼叫 OpenAI」（ingest 與線上）時咬人。

---

## 檔案結構（這次會新增 / 修改的檔）

- 修改：`requirements.txt` — 升 openai 版本（Task 0），加 Playwright/Sentry（Task 5/6）。
- 修改：`app/rag.py` — 實作 `parse_response`（Task 1）與 `answer_question`（Task 2）。
- 修改：`scripts/ingest.py` — 填入 chunking 兩顆旋鈕（Task 3）。
- 修改：`app/main.py` — 接 Sentry init（Task 6）。
- 建立：`static/index.html` — 重做前端（Task 4，交給 frontend-design skill）。
- 建立：`tests/e2e/test_ask_flow.spec.ts`（或 `.py`）— Playwright E2E（Task 5）。
- 既有測試：`tests/test_rag.py`、`tests/test_main.py` 已存在，Task 1/2 以它們做 TDD 目標。

> 既有測試起點應為 **3 紅 4 綠**（`parse_response`/`answer_question` 的 3 個測試紅；其餘 4 綠）。

---

### Task 0: 修正 openai 版本相容性（前置，必做）

**Files:**
- Modify: `requirements.txt:3`

- [ ] **Step 1: 改版本 pin**

把 `requirements.txt` 第 3 行從：
```
openai==1.59.6
```
改成：
```
openai>=1.68.0,<2
```

- [ ] **Step 2: 安裝**

Run: `pip install -r requirements.txt`
Expected: 安裝成功，openai 升到 ≥1.68。

- [ ] **Step 3: 驗證兩個資源都存在（這就是這個 Task 的可驗證成功條件）**

Run:
```bash
python -c "from openai import OpenAI; c=OpenAI(api_key='x'); print('responses=', hasattr(c,'responses'), 'vector_stores=', hasattr(c,'vector_stores'))"
```
Expected: `responses= True vector_stores= True`
（若任一為 False，代表版本仍太舊，升到更新的版本再試。）

- [ ] **Step 4: 確認既有測試不受影響**

Run: `pytest -v`
Expected: 仍是 3 紅 4 綠（紅的是 `test_rag.py` 的 3 個）。

- [ ] **Step 5: Commit**

```bash
git add requirements.txt
git commit -m "fix: bump openai to a version with Responses API + top-level vector stores"
```

---

### Task 1: 實作 `parse_response`（缺口 1 · 核心 · 有測試）

**Files:**
- Modify: `app/rag.py:11-16`
- Test: `tests/test_rag.py`（已存在，勿改）

- [ ] **Step 1: 先跑既有失敗測試，確認紅**

Run: `pytest tests/test_rag.py -k parse_response -v`
Expected: FAIL — `NotImplementedError("缺口 1：請實作 parse_response …")`（2 個 parse 測試紅）。

- [ ] **Step 2: 實作最小可過版本**

把 `app/rag.py` 的 `parse_response` 換成（依研究 A 的穩健演算法；用 `getattr` 預設值，使其同時相容測試的 `SimpleNamespace` 與真實 SDK 物件；引用去重保序）：

```python
def parse_response(response):
    """把 Responses API 回應解析為 {"answer": str, "citations": [str]}。

    走訪 response.output，只處理 type=="message" 的 item，串接所有 output_text，
    並從 annotations[].filename 收集去重（保序）的引用檔名。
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
```

- [ ] **Step 3: 跑測試確認綠**

Run: `pytest tests/test_rag.py -k parse_response -v`
Expected: PASS（2 個 parse 測試綠）。
- `test_parse_response_extracts_answer_and_citations`：answer=="加班費依第24條計算。"、citations==["勞動基準法-第24條.txt"]。
- `test_parse_response_dedupes_and_handles_no_annotations`：answer=="無引用的回答。"、citations==[]。

- [ ] **Step 4: Commit**

```bash
git add app/rag.py
git commit -m "feat: implement parse_response (answer + deduped file citations)"
```

---

### Task 2: 實作 `answer_question`（缺口 2 · 核心 · 有測試）

**Files:**
- Modify: `app/rag.py:19-25`
- Test: `tests/test_rag.py`（已存在，勿改）

- [ ] **Step 1: 先跑既有失敗測試，確認紅**

Run: `pytest tests/test_rag.py -k answer_question -v`
Expected: FAIL — `NotImplementedError("缺口 2：請實作 answer_question …")`。

- [ ] **Step 2: 實作最小可過版本**

把 `app/rag.py` 的 `answer_question` 換成（呼叫簽名嚴格對齊 `test_rag.py` 的斷言：`model`、`input`、`tools` 三個 kwargs，tools 形狀固定）：

```python
def answer_question(client, question, *, vector_store_id, model):
    """以 file_search tool 對 vector store 提問，回傳 answer + citations。"""
    response = client.responses.create(
        model=model,
        input=question,
        tools=[{"type": "file_search", "vector_store_ids": [vector_store_id]}],
    )
    return parse_response(response)
```

- [ ] **Step 3: 跑測試確認綠**

Run: `pytest tests/test_rag.py -v`
Expected: PASS（全部 3 個 rag 測試綠）。特別是 `test_answer_question_calls_file_search_with_vector_store` 驗證：
- `call["model"]=="gpt-4o-mini"`、`call["input"]=="加班費怎麼算?"`
- `call["tools"]==[{"type":"file_search","vector_store_ids":["vs_123"]}]`

- [ ] **Step 4: 跑全套，確認 7 綠**

Run: `pytest -v`
Expected: 7 passed（先前 3 紅已轉綠）。

- [ ] **Step 5: Commit**

```bash
git add app/rag.py
git commit -m "feat: implement answer_question via Responses file_search tool"
```

---

### Task 3: 決定並填入 chunking 參數（缺口 3 · 研究型 · 無測試）

**Files:**
- Modify: `scripts/ingest.py:15-16`

- [ ] **Step 1: 填入研究決定的值（研究 C）**

把 `scripts/ingest.py` 的：
```python
MAX_CHUNK_SIZE_TOKENS = None  # TODO: context7 研究後填入
CHUNK_OVERLAP_TOKENS = None   # TODO: context7 研究後填入
```
改成：
```python
# 研究結論（見 docs/superpowers/plans/2026-06-13-fill-six-gaps.md 研究摘要 C）：
# 法規每條一檔已做結構前處理，目標是「一條約一塊、別切爛、保護跨條引用」。
# 1024 足以裝下多數台灣法規條文（含中文 token 密度膨脹），256 為 25% overlap。
# 約束已滿足：100 <= 1024 <= 4096；256 <= 1024/2。
MAX_CHUNK_SIZE_TOKENS = 1024
CHUNK_OVERLAP_TOKENS = 256
```

- [ ] **Step 2: 靜態驗證約束（可驗證成功條件，不需呼叫 OpenAI）**

Run:
```bash
python -c "import scripts.ingest as i; assert 100<=i.MAX_CHUNK_SIZE_TOKENS<=4096; assert 0<=i.CHUNK_OVERLAP_TOKENS<=i.MAX_CHUNK_SIZE_TOKENS//2; print('chunking params OK:', i.MAX_CHUNK_SIZE_TOKENS, i.CHUNK_OVERLAP_TOKENS)"
```
Expected: `chunking params OK: 1024 256`

- [ ] **Step 3:（可選，需真 API key 與 data/ 語料）實跑 ingest 冒煙測試**

前置：`data/` 內放至少一個 `.txt`/`.md` 法規檔、已 `export OPENAI_API_KEY=sk-...`。
Run: `python scripts/ingest.py`
Expected: 印出 `上傳狀態: completed`、`檔案計數: ...`、`>>> VECTOR_STORE_ID=vs_...`。記下這個 `vs_...` 供本地與 Railway 用。
（無 key 時跳過此步，待部署前再做。）

- [ ] **Step 4: Commit**

```bash
git add scripts/ingest.py
git commit -m "feat: set legal-text chunking params (1024/256) for file search ingest"
```

---

### Task 4: 前端問答介面（缺口 4 · 設計 · 交給 frontend-design skill）

**Files:**
- Modify/Create: `static/index.html`

> 這是創意設計任務。**先用 superpowers:brainstorming + frontend-design skill（搭配 visual companion）邊聊邊出 mockup**，再落地。以下是不可妥協的「契約與驗收條件」，設計可以更好但必須滿足這些。

**API 契約（前端必須照這個串）：**
- `POST /api/ask`，body：`{"question": "<字串>"}`
- 成功回應：`{"answer": "<字串>", "citations": ["檔名1.txt", ...]}`
- 空問題會回 422（前端要擋空字串並提示）。

- [ ] **Step 1: 用 frontend-design skill 產出 `static/index.html`**

要求（驗收條件）：
1. 一個輸入框 + 送出鈕；Enter 可送出；送出中顯示 loading 狀態、禁用按鈕。
2. 對話以訊息氣泡呈現（使用者問題 / 助手回答）。
3. 回答下方以「來源卡片」列出 `citations`（每個檔名一張）；無引用時不顯示來源區。
4. 錯誤處理：非 200 或網路錯誤時顯示友善錯誤訊息（不要整頁壞掉）。
5. RWD：手機寬度可用。
6. 標題含「法規 RAG」字樣（`tests/test_main.py::test_index_serves_html` 會驗 `"法規 RAG"` 出現在頁面）。
7. Tailwind 走 CDN、免 build（符合專案約束）。

- [ ] **Step 2: 本地手動驗證**

前置：`export OPENAI_API_KEY=sk-... VECTOR_STORE_ID=vs_...`（Task 3 拿到的）。
Run: `uvicorn app.main:app --reload`，瀏覽器開 `http://localhost:8000`，問一題，確認看到答案＋來源卡片。

- [ ] **Step 3: 既有頁面測試仍綠**

Run: `pytest tests/test_main.py -v`
Expected: `test_index_serves_html` PASS（content-type 含 text/html 且頁面含「法規 RAG」）。

- [ ] **Step 4: Commit**

```bash
git add static/index.html
git commit -m "feat: redesign Q&A frontend with message bubbles, source cards, loading + RWD"
```

---

### Task 5: E2E 測試（缺口 5 · 驗證 · 用 playwright skill + MCP）

**Files:**
- Create: `tests/e2e/test_ask_flow.spec.ts`
- Modify: `requirements.txt`（若用 pytest-playwright）或新增 `package.json`（若用 TS runner）

> 用 superpowers playwright-skill 決定 runner（TS Playwright Test 或 pytest-playwright）。以下用 TS Playwright Test 為基準；若選 pytest-playwright，等價改寫。

- [ ] **Step 1: 安裝 Playwright**

Run（TS 版）: `npm init -y && npm i -D @playwright/test && npx playwright install chromium`
Expected: 安裝完成。

- [ ] **Step 2: 寫 E2E 測試（用 mock 後端隔離 OpenAI，確保 CI 穩定）**

建立 `tests/e2e/test_ask_flow.spec.ts`：
```ts
import { test, expect } from '@playwright/test';

// 假設 app 跑在 BASE_URL（預設 http://localhost:8000）。
// 用路由攔截 /api/ask，回傳固定答案，避免依賴真 OpenAI（CI 可重現）。
const BASE_URL = process.env.BASE_URL ?? 'http://localhost:8000';

test('問一題會看到答案與引用來源', async ({ page }) => {
  await page.route('**/api/ask', async (route) => {
    await route.fulfill({
      status: 200,
      contentType: 'application/json',
      body: JSON.stringify({ answer: '加班費依第24條計算。', citations: ['勞動基準法-第24條.txt'] }),
    });
  });

  await page.goto(BASE_URL);
  await page.getByRole('textbox').fill('加班費怎麼算?');
  await page.getByRole('button', { name: /送出|問|ask/i }).click();

  await expect(page.getByText('加班費依第24條計算。')).toBeVisible();
  await expect(page.getByText('勞動基準法-第24條.txt')).toBeVisible();
});
```
> 註：選擇器（textbox / button name）需與 Task 4 實際 HTML 對齊；用 playwright MCP `browser_snapshot` 實際點一次來校準選擇器。

- [ ] **Step 3: 跑 E2E**

前置：另一個終端 `uvicorn app.main:app` 已啟動（或在 config 裡用 webServer 自動起）。
Run: `npx playwright test`
Expected: 1 passed。

- [ ] **Step 4: Commit**

```bash
git add tests/e2e package.json package-lock.json
git commit -m "test: add Playwright E2E for ask→answer+citations flow"
```

---

### Task 6: 錯誤監控 Sentry（缺口 6 · 上線後 · 用 sentry-sdk-setup skill）

**Files:**
- Modify: `requirements.txt`、`app/main.py`、`.env.example`

> 用 superpowers sentry:sentry-sdk-setup skill 跑正式流程。以下為對齊本專案的具體步驟。

- [ ] **Step 1: 加依賴**

在 `requirements.txt` 追加：
```
sentry-sdk[fastapi]>=2.0.0
```
Run: `pip install -r requirements.txt`

- [ ] **Step 2: 在 app 啟動時 init（DSN 走環境變數，未設則不啟用，不影響本地）**

在 `app/main.py` 最上方（`app = FastAPI(...)` 之前）加入：
```python
import os
import sentry_sdk

_sentry_dsn = os.getenv("SENTRY_DSN", "")
if _sentry_dsn:
    sentry_sdk.init(
        dsn=_sentry_dsn,
        traces_sample_rate=0.1,
        send_default_pii=False,
    )
```

- [ ] **Step 3: 在 `.env.example` 記錄新變數**

於 `.env.example` 追加一行：
```
SENTRY_DSN=
```

- [ ] **Step 4: 故意觸發一個錯誤驗證接線**

加一條臨時除錯路由（驗完即刪），啟動 app 後打它，再用 sentry MCP 確認 issue 進來：
```python
@app.get("/debug/boom")
def _boom():
    raise RuntimeError("sentry wiring test")
```
Run: `uvicorn app.main:app` → 瀏覽 `/debug/boom` → 用 sentry MCP（`search_issues` / `search_events`）查到該 issue。
驗證後**刪掉 `/debug/boom`**。

- [ ] **Step 5: 確認單元測試不受影響**

Run: `pytest -v`
Expected: 7 passed（Sentry 未設 DSN 時不啟用，不影響測試）。

- [ ] **Step 6: Commit**

```bash
git add requirements.txt app/main.py .env.example
git commit -m "feat: add optional Sentry error monitoring (env-gated DSN)"
```

---

### Task 7: 部署到 Railway（GitHub 連結式 CICD）

**Files:**（無 code 變更，操作為主；`railway.json` 已就緒）

- [ ] **Step 1: Push 到自己的 GitHub**

```bash
git push origin master
```

- [ ] **Step 2: Railway 連結 repo**

Railway → New Project → Deploy from GitHub repo → 選此 repo（**不要用 `railway up` 本地直推**）。

- [ ] **Step 3: 設定環境變數（Variables）**

在 Railway service 的 Variables 設：
- `OPENAI_API_KEY=sk-...`
- `VECTOR_STORE_ID=vs_...`（Task 3 ingest 印出的）
- `OPENAI_MODEL=gpt-4o-mini`
- `SENTRY_DSN=...`（可選）
> Secrets 一律走 Variables，**不要進 repo**。

- [ ] **Step 4: 驗證部署**

- 等 build & deploy 完成；`railway logs` 看啟動日誌。
- 開 healthcheck：`https://<your-app>.up.railway.app/health` 應回 `{"status":"ok"}`。
- 開首頁問一題，確認線上問答＋引用正常。

- [ ] **Step 5: （可選）對線上頁跑 E2E**

Run: `BASE_URL=https://<your-app>.up.railway.app npx playwright test`
Expected: 1 passed。

---

## 最終驗收清單

- [ ] `pytest -v` → 7 passed（缺口 1、2 完成）。
- [ ] `python -c "from openai import OpenAI; c=OpenAI(api_key='x'); print(hasattr(c,'responses'), hasattr(c,'vector_stores'))"` → `True True`（Task 0）。
- [ ] `scripts/ingest.py` 的 chunking 參數為 1024/256 且通過約束檢查（缺口 3）。
- [ ] 本地 `uvicorn` 問一題能看到答案＋來源卡片（缺口 4）。
- [ ] `npx playwright test` → 1 passed（缺口 5）。
- [ ] 故意觸發的錯誤能在 Sentry 看到 issue（缺口 6）。
- [ ] Railway `/health` 回 ok、線上問答正常（Task 7）。

---

## 自我檢查（writing-plans self-review）

- **Spec 覆蓋**：6 個缺口各對應 Task 1–6；Task 0 修正 starter 的 openai 版本相容性 bug（研究 D）；Task 7 部署。前述「整體流程」的 brainstorming/mockup 落在 Task 4 內，`spec.md`/`plan.md`→提案模板屬本計畫之後的提案階段，不在實作範圍。
- **Placeholder 掃描**：缺口 1/2/3/6 的 code 步驟皆為完整可貼上的內容；缺口 4/5 為「交給對應 creative/test skill」的設計/測試任務，已用「明確契約＋驗收條件＋確切檔案/指令」取代手寫死 code（屬合理的 skill 委派，非 placeholder）。
- **型別/簽名一致**：`answer_question` 的呼叫簽名與回傳 `{"answer","citations"}` 對齊 `test_rag.py` 與 `parse_response` 的輸出；前端/E2E/Sentry 用到的 `/api/ask` 契約全程一致（`{question}` → `{answer, citations}`）。
