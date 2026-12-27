# 進度

追蹤你在大師課中的進度。完成模組後更新此文件 - Claude Code 會讀取此文件以了解你在項目中的位置。

## 慣例
- `[ ]` = 未開始
- `[-]` = 進行中
- `[x]` = 已完成

## 模組

### 模組 1：應用外殼 + 可觀測性
- [x] 1. 規劃並建立模組 1 實施計劃（`.agent/plans/1.應用外殼與可觀測性.md`）
- [x] 2. 建立 Supabase 資料表（`threads`、`messages`）與行級安全性（RLS）
- [x] 3. 建立 Python FastAPI 後端（`venv`、Supabase 認證驗證、Gemini SSE 串流對話、LangSmith 追蹤）
- [x] 4. 建立 React + Vite + Tailwind + shadcn/ui 前端（登入/註冊介面、對話線程列表、即時串流聊天室）
- [x] 5. 端到端驗證測試（認證、對話儲存、Gemini 回應、LangSmith 追蹤紀錄）

### 模組 2：自建檢索 + 文件導入
- [x] 1. 規劃並建立模組 2 實施計劃（`.agent/plans/2.自建檢索與文件導入.md`）
- [x] 2. 建立 Supabase `pgvector` 資料表（`documents`、`document_chunks`）、RLS 與 `match_document_chunks` 檢索函數
- [x] 3. 建立後端文件導入管道（PDF/文字解析、分塊、Gemini 768 維 Embedding）與 Agent 檢索工具調用
- [x] 4. 建立前端「文件導入」拖放上傳介面（含 Supabase Realtime 狀態更新）與聊天室檢索來源展示
- [x] 5. 端到端驗證測試（上傳 PDF 文件、向量檢索問答、LangSmith 追蹤檢視）

### 模組 3：記錄管理器（去重與增量更新）
- [x] 1. 規劃並建立模組 3 實施計劃（`.agent/plans/3.記錄管理器與增量更新.md`）
- [x] 2. 建立 SHA-256 內容雜湊指紋計算與現有文件指紋回填（`supabase/migrations/003_module3_record_manager.sql` + JSONB 向下兼容）
- [x] 3. 建立後端記錄管理器服務（`backend/app/services/record_manager.py`：完全重複檔案攔截、同名改版文件分塊 Diff 與增量更新）
- [x] 4. 升級前端「文件導入」介面（顯示 SHA-256 指紋、增量同步統計徽章，以及「一鍵體驗去重與增量更新」互動實驗室）
- [x] 5. 端到端驗證測試（測試重複上傳攔截與改版文件增量更新）

### 模組 4：元數據提取（Metadata Extraction 與過濾檢索）
- [x] 1. 規劃並建立模組 4 實施計劃（`.agent/plans/4.元數據提取與過濾檢索.md`）
- [x] 2. 建立元數據儲存結構（`supabase/migrations/004_module4_metadata_schema.sql` + `document_chunks.metadata` JSONB 零斷點相容）
- [x] 3. 建立 Pydantic 結構化元數據提取服務（`backend/app/services/metadata_extractor.py`：使用 `DocumentMetadataSchema` 自動提取標題、分類、年份/活動日期、核心摘要與關鍵標籤）
- [x] 4. 升級後端檢索工具（`backend/app/routers/chat.py`：支援依文件 `document_id` 與 AI 分類 `category` 過濾檢索，並自動去重跨版本相同內容分塊）
- [x] 5. 升級前端「文件導入」與「AI 聊天」介面（顯示 AI 結構化元數據卡片、重新提取按鈕，以及對話輸入框上方的元數據檢索過濾器）

### 模組 5：多格式文件支持與級聯刪除
- [x] 1. 規劃並建立模組 5 實施計劃（`.agent/plans/5.多格式文件支持與級聯刪除.md`）
- [x] 2. 安裝並建立多格式統一轉 Markdown 解析器（`backend/app/services/document_parser.py`：支援 PDF、DOCX Word 表格轉 Markdown、HTML 網頁雜訊濾除與表格轉換、CSV 結構化表格、Markdown、TXT）
- [x] 3. 升級文件導入管道與 API（`backend/app/services/ingestion.py` 與 `backend/app/routers/documents.py`：記錄 `parse_info` 解析器統計，並新增 `/api/documents/demo/docx` 真實 Word 測試端點）
- [x] 4. 實作完整級聯刪除與零孤兒驗證（`DELETE /api/documents/{document_id}`：同步清除 Storage 原檔、`documents` 主表與 `document_chunks` 向量分塊，並驗證 0 殘留）
- [x] 5. 升級前端「文件導入」介面（`frontend/src/components/IngestView.tsx`：新增「模組 5 多格式解析實驗室」、格式與解析引擎徽章，以及「級聯刪除完整性報告橫幅」）

### 模組 6：混合搜索與重排序（Hybrid Search + RRF + Reranking）
- [x] 1. 規劃並建立模組 6 實施計劃（`.agent/plans/6.混合搜索與重排序.md`）與 SQL 遷移檔（`supabase/migrations/006_module6_hybrid_search.sql`）
- [x] 2. 建立三階段混合檢索與重排序引擎（`backend/app/services/hybrid_search.py`：雙軌並行檢索 `lexical_keyword_search` + `dense_vector_search`、倒數排名融合 `reciprocal_rank_fusion` RRF $k=60$、以及 AI 語意重排序 `rerank_candidates` 含專有名詞零遺漏保護）
- [x] 3. 升級後端聊天檢索管道（`backend/app/routers/chat.py`：在 `run_agentic_rag_turn` 全面接入 `execute_hybrid_rerank_search` 並輸出完整混合檢索與重排序指標）
- [x] 4. 升級前端聊天室檢索來源卡片（`frontend/src/components/ChatView.tsx` 與 `frontend/src/App.tsx`：顯示 `🔥 雙軌命中` / `🎯 關鍵字命中` / `🧠 向量語意命中` 徽章、RRF 分數與雙軌排名、以及 `✨ Rerank 精準度` 與重排序依據）
- [x] 5. 端到端驗證測試（驗證 RRF 雙軌融合排名、AI Reranking 與前端 TypeScript 編譯）

### 模組 7：附加工具（Text-to-SQL 結構化數據查詢 ＋ 網路搜索回退 Web Search Fallback）
- [x] 1. 規劃並建立模組 7 實施計劃（`.agent/plans/7.附加工具與網路搜索.md`）與 SQL 結構化統計視圖（`supabase/migrations/007_module7_additional_tools.sql`）
- [x] 2. 建立多工具服務（`backend/app/services/additional_tools.py`：Pydantic `StructuredSqlQueryPlanSchema` + `execute_structured_sql_tool` 全表結構化統計查詢，以及 `execute_web_search_tool` 結合 DuckDuckGo / Google News RSS / 中文維基百科之即時網路搜索）
- [x] 3. 升級多工具代理路由（`backend/app/routers/chat.py`：支援 `search_knowledge_base`、`query_structured_database`、`search_web_fallback` 智慧分流，並在知識庫無結果時自動啟動優雅網路回退）
- [x] 4. 升級前端聊天介面（`frontend/src/components/ChatView.tsx` 與 `frontend/src/App.tsx`：顯示 `🗄️ Text-to-SQL 結構化統計` SQL 語法區塊、`🌐 外部網路搜尋來源` 可點擊外部連結與多工具範例提問按鈕）
- [x] 5. 端到端驗證測試與 GitHub 同步更新

### 模組 8：子代理（Sub-Agents — 具備隔離上下文的全文件深度分析代理與階層式推理展示）
- [x] 1. 規劃並建立模組 8 實施計劃（`.agent/plans/8.子代理與隔離上下文.md`）
- [x] 2. 建立隔離上下文全文件深度分析子代理服務（`backend/app/services/subagent.py`：Pydantic `SubAgentReasoningSchema` + 3 大嵌套工具 `subtool_inspect_document_scope`、`subtool_scan_full_document_structure`、`subtool_isolated_llm_synthesis`，支援全文件 51 分塊 68,013 字完整掃描與 87.6% 主對話上下文壓縮保護）
- [x] 3. 升級主代理四大工具智慧調度（`backend/app/routers/chat.py`：註冊 `delegate_to_document_subagent` 並串接混合檢索、Text-to-SQL、外部即時網路搜尋與全文件子代理）
- [x] 4. 升級前端階層式代理推理視圖（`frontend/src/components/ChatView.tsx` 與 `frontend/src/App.tsx`：新增「🤖 模組 8：階層式子代理推理與嵌套工具調用樹 (Hierarchical Sub-Agent Trace)」，展示主代理委派原因、上下文壓縮率、子代理逐步推理與 3 階段嵌套工具卡片）
- [x] 5. 端到端驗證測試與 GitHub 完整專案部署（全 8 模組完課 🎉）

### 模組 9：地區與社內權限分級（3523 地區扶輪社）
- [x] 1. 規劃並建立模組 9 實施計劃（`.agent/plans/9.地區與社內權限分級.md` + 子計劃 9a/9b/9c）
- [x] 2. 建立資料庫結構與 RLS（`supabase/migrations/009_module9_clubs_and_scopes.sql`：`clubs`、`profiles`、`documents.scope/club_id`、`can_view_document()` 可見性規則、81 筆社名種子）
- [x] 3. 後端權限與檢索過濾（`backend/app/services/visibility.py` 共用規則套用至混合檢索、Text-to-SQL、子代理與文件 API；`routers/clubs.py` 社內密碼加入／改密碼；`routers/admin.py` 管理員社與社友管理；bcrypt 密碼雜湊）
- [x] 4. 前端加入社與管理介面（`JoinClubPage`、`ClubSettingsView`、`AdminView`、`IngestView` 上傳範圍選擇與 🌐/🔒 徽章、`ChatView` 來源徽章）
- [x] 5. 端到端驗證（本機 45 項自動化測試全部通過：未加入社 403、跨社文件隔離、RLS 直連驗證、四條檢索路徑隔離、管理員刪社保護）

### 模組 10：社共用登入（社名 + 社密碼）與啟用碼註冊
- [x] 1. 規劃並建立模組 10 實施計劃（`.agent/plans/10.社共用登入.md`）
- [x] 2. 資料庫遷移（`supabase/migrations/010_module10_club_login.sql`：`clubs.auth_user_id / activation_code / activated_at`、啟用碼產生函數、為全部社配發啟用碼、移除 `password_hash`）
- [x] 3. 後端（`services/club_accounts.py` 每社一個 Supabase Auth 帳號＋登入節流；`routers/auth_router.py` 公開社名清單／登入／啟用碼註冊；`routers/clubs.py` 改密碼；`routers/admin.py` 啟用碼配發／重產、重設社密碼、刪社連同帳號）
- [x] 4. 前端（`AuthPage` 依參考圖重做：社名登入／首次進入(註冊)、記住社名、忘記密碼聯絡管理員；`AdminView` 顯示啟用狀態與一鍵複製啟用碼；移除 `JoinClubPage`）
- [x] 5. 端到端驗證與部署（`backend/tests/e2e_module10.py`：本機 60 項、正式網址 59 項全部通過；已部署至 https://agentic-rag-dusky.vercel.app ）
- [x] 6. 管理後台可查看各社目前社密碼（`services/club_secrets.py` 以 `CLUB_PASSWORD_SECRET` 加密存於 `clubs.password_enc`；`AdminView` 顯示／複製）
- [x] 7. 全部社以統一預設密碼直接啟用（`backend/scripts/activate_all_clubs.py`；新社預設自動啟用；仍用預設密碼的社登入後顯示更改提醒；改密碼後自動重新登入；測試增為 73 項）

### 模組 11：強制更改預設密碼（正式上線保險）
- [x] 1. 規劃並建立模組 11 實施計劃（`.agent/plans/11.強制更改預設密碼.md`）
- [x] 2. 後端（`config.py` 新增 `REQUIRE_PASSWORD_CHANGE` 開關，預設關閉；`auth.py` 於登入驗證時判斷是否仍為預設密碼，`require_club_member` 擋下未改密碼的社、新增 `require_bound_account` 供改密碼端點使用；`routers/clubs.py` 回傳 `must_change_password` 並拒絕以預設密碼作為新密碼）
- [x] 3. 前端（`App.tsx` 鎖定在「社設定」並顯示說明橫幅，改完密碼立即解鎖）
- [x] 4. 驗證（`backend/tests/test_module11_password_gate.py` 9 項單元測試通過；前端 TypeScript 檢查通過）
- [ ] 5. 正式上線當天：到 Vercel 將 `REQUIRE_PASSWORD_CHANGE` 設為 `true` 並重新部署，並在瀏覽器以一個仍用預設密碼的社實際登入確認

### 模組 12：各社可發布地區公開文件（分區訊息併入地區公開）
- [x] 1. 規劃並建立模組 12 實施計劃（`.agent/plans/12.各社可發布地區公開文件.md`）；決策：不另設分區權限層級
- [x] 2. 後端（`routers/documents.py`：社帳號可上傳地區公開文件、同名改版只套用在自己上傳的文件以防覆蓋他社文件、地區公開文件回傳發布社名 `published_by`）
- [x] 3. 前端（`IngestView.tsx`：所有帳號皆可選「地區／分區公開」並顯示公開提醒；文件清單顯示發布的社）
- [x] 4. 資料庫遷移檔（`supabase/migrations/012_module12_clubs_publish_district.sql`：RLS 新增規則與後端一致）
- [x] 5. 驗證（`backend/tests/test_module12_club_publish.py` 9 項單元測試通過；前端 TypeScript 檢查通過）
- [ ] 6. 在 Supabase 執行 012 遷移檔，並以社帳號在瀏覽器實際上傳一份公開文件確認

### 模組 13：資料庫端混合檢索（搜尋加速與不漏資料）
- [x] 1. 規劃並建立模組 13 實施計劃（`.agent/plans/13.資料庫端檢索.md`）
- [x] 2. SQL 函數（`supabase/migrations/013_module13_db_side_search.sql`：`searchable_documents`、`search_chunks_by_vector`、`search_chunks_by_keywords`；可見性在 SQL 內套用，僅 `service_role` 可呼叫）
- [x] 3. 後端（`services/hybrid_search.py` 改為並行呼叫兩個 SQL 函數，資料庫未更新時自動退回舊版；`auth.py` 的管理連線改為共用）
- [x] 4. 驗證（`backend/tests/test_module13_db_search.py` 12 項整合測試於本機 PostgreSQL + pgvector 通過；本機量測 2 萬分塊下向量檢索由約 0.8 秒降至約 27 毫秒，且不再受 1000 筆上限截斷）
- [x] 5. 已在 Supabase（3523RAG）執行 013 遷移檔：四個函數建立成功，關鍵字與向量檢索可回傳結果，僅 service_role 可呼叫
- [ ] 6. 部署後以實際問題確認搜尋結果與速度

### 模組 14：改用 Claude 回答問題
- [x] 1. 規劃並建立模組 14 實施計劃（`.agent/plans/14.改用Claude回答.md`）
- [x] 2. 後端（`services/claude_agent.py`：官方 `anthropic` SDK、第一次呼叫即串流、最多 4 輪工具、查不到如實告知、伺服器端備援；`routers/chat.py` 依 `ANTHROPIC_API_KEY` 切換並保留 Gemini 流程；`config.py` 新增 `CLAUDE_MODEL`、`CLAUDE_EFFORT`）
- [x] 3. AI 指示改寫為適用一般公告查詢（不再只針對年會頒獎名單）
- [x] 4. 驗證（`backend/tests/test_module14_claude_agent.py` 15 項測試以模擬回應通過；前端 TypeScript 檢查通過）
- [x] 5. 預覽版以真正的 API 金鑰驗證：Claude 回答正確；伺服器改到新加坡、套用 013、移除 Gemini 規劃步驟後，單題由 30–60 秒降至 6–10 秒
- [x] 5b. 以型號比較頁實測 9 題（查人、口語、分區統計、查無資料）：Sonnet 5.6 答案皆正確、速度相當、費用為 Opus 5.6 的 1/2～1/4；預設改為 `claude-sonnet-5-6` + `low`
- [ ] 6. 在 Vercel 設定 `ANTHROPIC_API_KEY`、`CLAUDE_MODEL`、`CLAUDE_EFFORT` 後部署

### 模組 15：型號比較頁（管理員專用）
- [x] 1. 規劃（`.agent/plans/15.型號比較頁.md`）
- [x] 2. 後端（`services/model_compare.py`、`POST /api/admin/compare-models`；`run_claude_turn` 可指定型號、思考深度並回報用量）
- [x] 3. 前端（`components/ModelCompare.tsx`，位於「管理」分頁最上方）
- [x] 4. 驗證（2 項單元測試通過；瀏覽器以模擬回應操作畫面）
- [ ] 5. 在預覽版以實際問題跑一輪比較
- [x] 6. 整份文件分析不再呼叫 Gemini 潤飾摘要（實測該步驟讓單題超過 60 秒）
