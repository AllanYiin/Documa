# 規格整理 v 1.2.0

## 技術規格文件

Documa Multi-docs Graph 與 Coding Graph｜2026-12-10

### 背景、假設與目標

Documa 以本機文件 IR 和版本化程式碼索引提供可引用證據。目標是讓代理用更少的往返和輸入取得足以回答問題的證據，優先處理跨文件比較、未知程式入口、公開匯出追蹤和變更影響。使用者包括查閱多份研究或規格的人、接手陌生程式庫的開發者，以及替模型配置工具與預算的維護者。

| 範圍 | 決策 |
| --- | --- |
| 整合面 | Python API、CLI、MCP 與 function calling 由現有 ToolSpec 對齊。新行為採選用參數。Documa 第一階段維持套件定位。上傳、預覽、縮放、圖形工作台與 UI 狀態保存不適用。 |
| 資料與來源 | 沿用本機 SQLite、FTS5、DocumentIR、原始文字、CodeGraph 世代與 Git 版本。衍生索引可重建。保留 Unicode `str`、UTF-8 和可追溯來源，不改寫原文或專案來源。 |
| 用量定義 | 零＝該流程完全在本機執行且輸出留在本機。低＝以本機運算篩選，只把短導航或原文證據交宿主。高＝宿主進行額外跨主題推理或多段綜合。零層對本機 tokenizer 計數與 CPU 成本另行記錄。 |
| 方向與門檻 | 沿用既有競品研究與本輪完整規格指示。本文的用量門檻是開發驗收目標，基線與候選必須用同一計數口徑實測。 |

### 功能取捨與技術可行性

| 優先 | 需求 | 採用依據、收益與前提 |
| --- | --- | --- |
| P0 | **DOC-01 批次取證預算** | 既有 PCB 回放的 14 題中，每題上限 5 → 2 時，候選回應 4,650 → 3,521 tokens，已人工核對的 9 筆目標候選均保留。新增整批上限、證據配額與續讀，沿用既有批次查詢。LightRAG 的分項上限支持將導航與原文分配預算。 [PCB 基線交接](../../../DEVNOTE.md) · [LightRAG](https://github.com/HKUDS/LightRAG/blob/main/lightrag/base.py) |
| P0 | **CODE-01 任務符號地圖與短證據** | Aider 用符號地圖避免輸入完整檔案。Documa 已有節點、邊、驗證讀取與 `explore` 上限，適合先加入有預算的任務地圖及跨意圖緊湊模式。 [Aider Repository Map](https://aider.chat/docs/repomap.html) · [Documa CodeGraph](../../documa/code-graph.md) |
| P1 | **DOC-02 本機主題導航** | 以原文標題、關鍵詞和關係建可重建主題索引，優先解決用詞不一致和跨文件切入點。借鑑 LazyGraphRAG 的延後模型工作策略，沿用 Documa FTS、metadata filters 與可取得的 LingXi 資料。 [LazyGraphRAG](https://www.microsoft.com/en-us/research/blog/lazygraphrag-setting-a-new-standard-for-quality-and-cost/) · [Collection 檢索](../../documa/collection-retrievers.md) |
| P1 | **CODE-02 版本綁定的 SCIP 參照** | Sourcegraph 把索引綁到版本。Documa 已有解碼後的 SCIP adapter。先做一個支援語言的真實索引驗證，再擴展覆蓋。正確定義與引用的收益高於索引全面覆蓋。 [Sourcegraph Code Navigation](https://sourcegraph.com/docs/admin/architecture#code-navigation) · [SCIP](https://github.com/scip-code/scip) · [現有 adapter](../../../src/documa/codegraph/scip.py) |
| P2 | **SYN-01 選用全局綜合** | 透過已存在的宿主模型對不足的面向作有界追加，規定模型不確定時的停止條件。Microsoft 在單一資料集報告相同最大深度平均成本降 77%，更深展開反而增 34%。獨立驗證效益後才納入宿主選用流程。 [GraphRAG 實驗](https://www.microsoft.com/en-us/research/blog/graphrag-improving-global-search-via-dynamic-community-selection/) |

本期採本機增量資料與既有工具介面。全庫 LLM 實體抽取、向量服務、常駐代理、跨倉庫聯邦搜尋、視覺圖譜與自動索引器下載列為後續評估。跨來源的規格 ID 可以作已驗證導引，但統一文件與程式碼的物理儲存另案決定。

**Coding Graph 高用量決策。** 跨模組架構解說與變更評審採現有宿主的一般提問流程，由使用者選定範圍後逐步讀取 `proof` 和 Git 版本證據，模型輸出沿宿主原生 Streaming。評審先核對呼叫點、before/after 和候選測試，再生成說明。程式庫專用的自動模型展開待精確參照、低用量地圖與真實評審的用量基線齊備後另行評估。SYN-01 的自動綜合試點先涵蓋多文件題。

外部機制於 2026-12-10 查核 Aider 文件、SCIP 原始專案、LightRAG 原始碼及 Microsoft 技術報告。Documa 的 PCB 數字使用本機 `o200k_base` 計算候選 JSON。原 CodeGraph 12 題含舊檔名，將暫存題庫對齊現行程式碼後有 10 題同時命中前三及對應證據，基線由 Stage 0 重建並保存。 [CodeGraph 固定題庫](../../../tests/fixtures/codegraph/queries.json) · [回放程式](../../../scripts/benchmark_code_graph.py)

### 系統說明與專案目錄規劃

![Documa 資料來源、版本化索引、受預算約束的查詢與宿主](architecture.svg)

| 位置 | 責任 |
| --- | --- |
| `src/documa/collections/` | 查詢編排、集合快照、主題衍生索引與原文引用解析。維持既有 registry 與 FTS 查詢作為來源介面。 |
| `src/documa/codegraph/` | 地圖排序、短證據與續讀、Git/SCIP 版本綁定。重用來源讀取、scope、freshness 和現有 adapter。 |
| `src/documa/core/token_counting.py`、`src/documa/interfaces/` | 共用本機計數與回應配額，使用共用緊湊序列化。ToolSpec 是 Python、CLI、MCP 與 function calling 的欄位與錯誤契約來源。維持 CLI/MCP 各自的外部封套。 |
| `src/documa/storage/continuation.py` | 管理儲存位置的續讀簽章及檔案鎖，驗證游標後交由各查詢流程核對作用域和世代。 |
| `benchmarks/token_economy/`、`scripts/benchmark_code_graph.py`、`tests/` | 凍結案例、根據 ref 分別保存基線與候選、保留重播與驗證結果。 |
| `docs/documa/`、`plugins/` | 現有使用說明與宿主流程的選用方式。宿主使用既有模型做綜合及 Streaming。 |

```text
src/documa/
  collections/   FTS、集合世代、主題導航與短證據
  codegraph/     符號圖、Git、SCIP 與原始碼讀取
  core/          本機計數與可重用的預算邏輯
  interfaces/    ToolSpec、序列化與工具調度
tests/fixtures/  可攜題庫、固定原文與程式版本
benchmarks/      基線與候選的配對量測
```

資料與業務規則留在各索引模組，介面層負責收參數和裝配回應。新模組沿用 snake_case，公開欄位選定後由 ToolSpec 統一。既有 casing 在 legacy 形狀保留。

### DOC-01 批次候選、原文與共享引用

1. 用同一集合快照跑既有 FTS 詞組及 metadata 篩選。每題獨立維持查詢錯誤、無命中與候選。排序沿用單題規則，候選先計算一次，回讀只在 `include_evidence=true` 時按需執行。
2. 先保留所有題號與狀態，再依輸入題序輪詢，每題每輪至多放入一筆。預設候選上限 2 筆，明確要求時可設 1–5 筆。定位依來源、版本與原文位置去重。正文依原文雜湊與文字形式去重，每頁只放一份相同正文，不同來源各自保留 locator 並指向同一份正文。不同版本與重複來源在覆蓋統計中歸到同一來源組。
3. 短證據以完整句、表格欄名加單位和儲存格、或能核對的公式片段為單位。空間不足或抽取不完整時回傳短狀態與可重讀定位。已核對的引用片段沿用既有查核規則。只有圖表附近或替代文字時以 `incomplete` 或 `structure_uncertain` 標明。
4. 截止時保留每題 `limited`／`partial` 狀態及可續讀引用，不把缺少回應空間標成 `no_hits`。同一路徑恢復後延續確定性的候選順序。無原文時仍可用索引片段導航，但該片段不可當作正式引用。

### DOC-02 主題路由與查詢深度

- 以集合世代和設定版本衍生本機索引。對每份 IR 抽取章節路徑、標題詞與有原文定位的關鍵詞。邊型為 `heading_contains`、`co_occurs_in_block`、`explicit_ref`。`explicit_ref` 只接受可在授權集合中唯一對應的明示參照。共現邊只供導航，不作因果或引用主張。
- 主題用穩定詞組／標題 ID 表示。兩個詞在至少兩個不同區塊共現才成為跨段候選。以不同文件的支持數降低單篇長文壟斷，同一原文雜湊只算一次。每區塊留最多 8 個去除通用詞後的關鍵詞，每主題邊最多 32 個，依支持數、稀有詞與穩定 ID 排序。
- `route=topics` 先取詞彙錨點。明示術語變體沿用 `query_groups`，不同原詞維持各自 ID。再展開最相關的一跳，最多 3 個主題且每主題首輪最多 2 份文件。依章節層級、日期、來源多樣性及原文定位選候選，同一作者、來源版本或文字重複造成的覆蓋缺口單獨標示。比較題找不到另一方證據時保留缺口。側索引缺失或過期時以 `warnings[].code=TOPIC_INDEX_UNAVAILABLE` 標明回退，並在原授權範圍走同題 lexical 路徑。

### CODE-01 任務導向地圖與可核對關係

1. 錨點優先序為明示限定符號、明示路徑、使用者指定的 Git 變更範圍、自由文字命中。`anchor_from_diff=true` 時以 `base_ref`／`head_ref` 解析變更路徑作為錨點。錨點只能落在已同步 scope，同一請求中如有路徑限制應套用交集。
2. 精確錨點保證優先。其他節點以語彙排名和受錨點影響的圖關係排序。候選最多 100 筆、兩跳，沿定義、匯入、呼叫與測試關係。關係優先 `EXACT`、`RESOLVED`，明示 `include_possible=true` 時才另列 `POSSIBLE`，並標記其可信度。同分依相對路徑、起始行、穩定 ID 排序。無錨點回傳找不到入口和可縮小範圍的方式，避免填滿無關程式碼。
3. `view=map` 傳回檔案、限定符號、簽章、連接關係與續讀定位。`view=proof` 再附能核對關係的呼叫／匯入行，與必要的定義或測試行；每筆原文以完整行為單位且最多 24 行。`git_diff` 的 before/after 分別維持自己的 commit、blob 與證據參照，讓兩個版本都可重讀。語法解析缺口隨回應回傳。

### CODE-02 版本化精確索引

管理端在已授權本機 workspace 提供 SCIP 檔、完整 commit ID 和可重現的來源清單。匯入應核對 repo 根目錄、索引內相對路徑、版本、路徑授權、位置編碼、索引檔雜湊與來源 blob 清單。先以單一語言現有 fixture 及一份可重建真實輸入驗證定義、引用、匯出與同名符號。透過選用依賴解碼，缺解碼能力可用現有 decoded adapter 的測試輸入驗收基礎契約。

索引的精確定位資格取決於 producer 識別、來源版本和實際 span 核對。來源路徑和 blob 只要有一項不符就不發佈該引用。對目前 worktree 的查詢，只有來源 blob 未改變的參照能沿用 commit index，其他路徑回到當前 CodeGraph，標明 fallback。可靠定位、靜態推論、動態關係缺口分別沿用 `EXACT`／`RESOLVED`／`POSSIBLE` 和 coverage 訊號。

### SYN-01 選用全局綜合

宿主先用 DOC-02 取得分群與短證據。使用者明示選用，且問題含至少兩個需比較的面向或首輪尚缺指定面向時，才執行追加取證。原型限制每次任務最多 2 輪檢索、每輪 3 個主題、共 6 筆原文。只有宿主能強制執行輸入與輸出預算時才啟動。試點預設最多 4,000 不重複的證據輸入 tokens、8,000 可由該功能控制的累計輸入 tokens，以及 1,000 累計輸出 tokens。重送的證據與提示計入累計。宿主注入的前綴和歷史用量也要實測並納入 AC-06 的總量。已覆蓋問題面向、找不到新來源、取消或用完任一預算時停止。

模型使用既有宿主的 **Streaming**。工具結果仍是完整結構化回應。取消後宿主停止新增工具讀取，已輸出的文字標記未完成，引用尚未通過查核的段落保持待核對。綜合文字與明示引用供本次使用，模型生成結果不寫回正式 IR 或確定關係。不支援串流或預算控制的宿主回傳本機證據及限制，不啟動自動高用量模式。

### 任務模型、資訊優先級與揭露

| 角色任務 | 首次結果 | 再讀條件與內容 |
| --- | --- | --- |
| 取得可引用證據（主） | 問題／錨點、狀態、最短範圍的來源定位，有要求時附原文 | 追加例外條件、圖表必要欄位或程式呼叫行 |
| 了解研究或程式範圍（次） | 命中的主題、符號、可信度及來源覆蓋 | 使用者確認方向或證據不足時展開一個分支 |
| 比較版本或診斷（低頻） | 版本、待比較位置和失效訊號 | 歷史原文、完整 coverage、簽章、排序或相容性診斷 |

首輪必要欄位為狀態、可用定位、來源／關係類型及資料不足訊號。後續才揭露完整路徑、原文窗和歷史版本。錯誤回應只列錯誤碼、範圍與可執行下一步。除錯分數、完整候選和 index 統計保留在進階輸出。CLI 與宿主依這個順序呈現，人機介面色彩及 SVG 畫面稿不適用。

### API 契約與回應上限

| 介面 | 選用參數與限制 | 輸出及相容性 |
| --- | --- | --- |
| `documa_search_collection_batch`／`search-collection-batch` | `response_profile="legacy"\|"compact"`。compact 支援 `route="lexical"\|"topics"`，共用 `filters`、`include_evidence=false`、`cursor`。compact 缺省 `limit=2`、`max_response_tokens=2400`，1–20 題、每題 1–5 個候選。legacy 維持目前預設 3 與欄位形狀。 | 保留題序。`items` 引用同回應內的 `evidence` 陣列，`evidence` 引用 `quotes` 內的正文。`continuation` 指可繼續的題或頁。 |
| `documa_code_context`／`code-graph-query` | `view="legacy"\|"map"\|"proof"`。map 接 `lookup`／`explore`，缺省上限 600。proof 接既有包含取證的意圖，缺省上限 2,000。`scope_paths`、`anchor_from_diff=false` 與 `cursor` 選用且只在新 view 生效。CLI 或 MCP 的既有 intent 和上限語義沿用 legacy。 | 回傳 `entries`、帶可信度的必要關係、`evidence`、`coverage` 和 `continuation`。before/after 證據明示所在版本。 |
| `documa_index_collection`／`index-collection`、`documa_sync_code_graph`／`code-graph-sync` | 管理選項 `build_topics=true`；程式碼同步可指定 `scip_path`、`scip_commit`、`source_manifest_path`。選用設定的作用域為該 collection/workspace。CodeGraph 的 clear 與集合刪除沿用已有入口和確認語義。 | 返回世代、來源版本、能力與覆蓋。補充衍生索引的狀態診斷，舊使用者可照常查詢。 |

CLI 旗標與參數以 ToolSpec 統一轉換，例如 `--response-profile compact`、`--view map` 和 `--max-response-tokens 600`。新模式用 JSON，既有 Markdown tour 由 legacy 處理。新模式的上限範圍 256–8,192。未提供 `limit` 時由 handler 依模式套用預設，呼叫端傳入的值優先。legacy 與新模式混用專屬參數時回傳 `UNSUPPORTED_OPTION_COMBINATION`，已存在的 legacy 參數仍依各操作原本語義。標準化回應至少包含 `status`、作用域／世代、內容與預算回條。舊串接形狀及工具名稱維持相容。

```json
{"status":"partial","snapshot":{"kind":"collection","scope_id":"pcb","generation":"g24"},"items":[{"question_id":"q1","status":"hits","refs":["e1"]},{"question_id":"q2","status":"limited","refs":[]}],"evidence":[{"id":"e1","kind":"document","document_id":"doc-123","block_id":"p3_b10","page":3,"span":[12,30],"source_hash":"sha256:…","quote_id":"t1"}],"quotes":[{"id":"t1","text":"原文片段"}],"continuation":{"cursor":"…","question_ids":["q2"]},"budget":{"encoding":"o200k_base","limit":2400,"used":318,"truncated":true}}
```

上例是示意。真正契約由 ToolSpec、端到端測試與實際計數驗證。定位單位與現有 reader 一致，文件範例的 `span` 為零起算 Unicode code points 的開區間。

```powershell
# 下列旗標是本規格的驗收範例，須在切片實作後執行。
$questionsJson = Get-Content -Raw -Encoding UTF8 .\questions.json
$workspaceId = 'workspace-id-from-sync'
documa search-collection-batch --questions-json $questionsJson --response-profile compact --max-response-tokens 2400 --include-evidence
documa code-graph-query $workspaceId "parser provider fallback" --intent explore --view map --max-response-tokens 600
documa code-graph-query $workspaceId --intent git_diff --base-ref "HEAD~1" --head-ref HEAD --view proof --max-response-tokens 2000
```

### 核心資料模型

| 記錄 | 欄位與不變條件 |
| --- | --- |
| `Snapshot` | `kind` 為 collection 或 code。`scope_id`、`generation` 是既有 store 身分和快照世代，歷史 code 證據以完整 `revision` 確定版本。任何一頁只接受同一查詢快照，`git_diff` 在該快照中再區分兩個 commit。 |
| `EvidenceRef` | `id` 為當頁引用鍵，`source_hash` 用於重驗。文件含 `document_id`、`block_id`、原文 `span` 與可取得的 `page`／表格座標。程式碼含 `workspace_id`、既有 `block_id`、相對路徑、行區間與可取得的 commit/blob。歷史原文需固定 commit。可選的 `quote_id` 指 `quotes`，找不到可驗證正文回定位與狀態。 |
| `Topic`／`TopicEdge` | 主鍵含 `scope_id`、`generation`、`recipe_version` 和主題 ID。邊含兩端、種類、去重後支持數與代表定位。建立或更新時引用原文位置，覆蓋和排序依同一份集合快照。 |
| `PreciseIndex` | `workspace_id`、`commit`、`index_digest`、`producer`、`source_manifest_digest` 和覆蓋訊號。參照以相對路徑、blob、符號與原文 span 確定。失效只影響其版本／作用域。 |
| `Continuation` | 不含原文。以有版本的正規化 payload 表示 `scope_id`、`generation`、查詢指紋和下一個穩定位置。用該 store 本機密鑰簽署，重新啟動後可驗證。密鑰隨 store 的衍生狀態重置時，舊碼須重新取得。 |

總體狀態 `ok` 表示本次提交的範圍已完整回傳，`partial` 表示可用結果仍有截斷或覆蓋缺口，`error` 表示此次查詢無法產生可用頁。每題 `hits` 可附 `has_more`，`no_hits` 僅用於完成搜尋且無候選，`limited` 僅用於有剩餘結果但本頁無法放入，`error` 保留題級原因。零題無效輸入與世代失效保持短而可重試的錯誤。引用可讀取性和主張是否成立分開判斷。

### 回應配額、分頁與持久化

- compact／map／proof 用本機 tokenizer 數**最終緊湊 JSON**，包含狀態、題號、定位、預算回條與續讀欄位。MCP 外部傳輸及宿主再封裝的用量另計。先維持必要欄位，計入 `used` 欄位後再核對一次上限。沒有本機 tokenizer 時明示 `TOKEN_COUNTER_UNAVAILABLE`，不對外送出原文計數。
- 有要求原文時，導航最多先用可分配剩餘量的 35%。其餘先給完整原文單位。若不存在可回傳的原文，可把剩餘量返還導航。在來源位置無法核對時不把未驗證內容填進證據配額。最低契約裝不下時回固定短錯誤 `RESPONSE_BUDGET_TOO_SMALL`，建議縮小題數或調大上限。
- compact cursor 為不附原文的不可讀續讀碼，至少綁定 store/workspace 身分、generation、查詢正規化指紋、候選順序和格式版本。驗證簽章及原始查詢參數，續讀前重新驗證該 scope、索引世代和實際來源。任何查詢參數改動須重啟，避免換題後跳過結果。每頁自含其引用，跨頁的引用只有宿主確實保留該原文時才可以引用 ID 取代正文。
- ID 優先沿用 registry、block ID、node/evidence ID。主題側索引鍵為 `collection_id + generation + recipe_version`，SCIP 鍵為 `workspace_id + commit + index_digest`。衍生庫原子切換，查詢中途世代改變即拒絕混頁。以舊 reader 開現有庫確認相容。新資料獨立儲存並可失效或清除。

### CRUD、狀態與背景處理

| 對象 | 建立／讀取 | 更新／刪除／復原 |
| --- | --- | --- |
| 主題索引 | 明示建立，更新已解析文件時以相同配方重建該作用域的衍生世代。讀取只用完成且對應當前 IR 的世代。 | 文件新增、更新、移動、移除會使受影響的舊世代過期。刪除集合或對應文件只清相關衍生資料。中斷保留前一已發布世代，若來源已改動則標 stale 並回退。 |
| 版本化程式索引 | 明示同步，驗證後發布，可與現有圖同時查詢。 | ref 改名不改既有 commit 身分。來源雜湊不符則對目前查詢失效。clear 只清指定 workspace 衍生內容。重試同份索引應去重。 |
| 查詢與續讀 | 單次查詢形成版本化快照與續讀碼，無自動儲存問題正文。 | 續讀綁定原查詢。取消不產生新讀取，改題或世代更新後重新查。索引資料改動會自然淘汰舊 cursor。 |

建索引狀態 `missing → building → ready`，失敗保存前一世代與具體重試原因。`ready` 在來源改動後變 `stale`。並行寫入沿用現有 workspace/store lock，成功前不暴露暫存索引。首版同步與前景執行優先，已有 watcher 可觸發對應 scope。無常駐程序、定期通知或跨請求自動模型工作。實際完成首批才發布結構化結果，本機查詢不為模仿宿主 Streaming 分割 JSON。

### 錯誤、邊界與可觀測性

| 情況 | 可觀察結果和回復 |
| --- | --- |
| 題目找不到結果、找不到另一方或達上限 | 分別回 `no_hits`、`coverage.gaps`、`limited`。保留其他題結果與明確續讀方式。 |
| 文件變版、commit 變更、讀取途中同步 | 舊 cursor 回 `STALE_CURSOR`。直接舊證據重驗沿用現有驗證工具，引用新版本前重核源文。 |
| 同名符號、動態分派或精確來源缺失 | 提供可縮小範圍的定位與 coverage，還原到目前索引可驗證的關係。 |
| 路徑越界、跨 workspace 游標、錯誤索引或不當內容 | 驗證 realpath、版本與 scope 後才讀，拒絕越界或當成有效引用的假宣告。原文是資料。JSON 明示驗證狀態，不執行來源內的指令。 |
| 編碼、超長證據、OCR／公式抽取缺口 | 保留原文偏移與原始欄位，回定位或縮小到完整單位。至少回可操作的短狀態。 |
| 取消、鎖競爭、繼續時損毀 | 確定未完成的內容。重試限同一 scope，損毀的衍生物可透過管理命令重建。 |

診斷只記筆數、實際 budget、計數器、回退原因、首筆可用證據與總耗時。預設省略查詢、文件內容與絕對來源路徑。每個新模式的工具回應應在已發布快照上可重播。禁止新增同時吞下整個 repo 或文件集合的默認讀取路徑。追蹤構建耗時、記憶體與索引大小，p95 的首筆可引用證據時間相對基線允許最高 20% 增幅。若超出，保留既有工作流為建議路徑並記錄原因。

### 驗收矩陣（目標、量測與守門）

| ID | 情境與通過門檻 |
| --- | --- |
| AC-00 相容 | 現有 Python、CLI、MCP、function schema 及舊 store 回歸通過。省略新參數時維持欄位、搜尋、狀態與既有上限語義。無網路無模型鍵可執行全部低用量路徑。 |
| AC-01 文件品質 | 凍結 PCB 14 題的 9 筆目標候選及 8 筆已核對引文。候選仍可在有界續讀取回，8 筆仍通過。表格污染與不完整公式不升級為 verified。另以可攜雙語 fixture 驗證無 hits、異常分頁、刪除、同原文多來源及候選公平。 |
| AC-02 程式品質 | 凍結校正後的 12 題與來源版本。至少維持 10/12 同時命中前三與對應證據，4/4 精確符號首位。另固定 re-export、呼叫位置、同名與跨版本測例。`git_diff` 不混合各版本證據。 |
| AC-03 預算與淨效益 | compact／map／proof 上限違反 0、已驗證引文來源錯配 0。使用同一回答驗證與回讀策略逐題配對，文件工具參數加回應總量下降至少 20%，程式探索工具總量中位下降至少 20%。兩組首筆可引用證據時間 p95 都須 ≤ 基線的 1.2 倍。全宿主分別報告計數器、輸入／輸出、prefill cache、重試及高用量分流。取得真實宿主數據前將端到端用量標為未量測。 |
| AC-04 主題品質 | 人工標註至少 6 題跨文件比較，含術語變體、兩方不一致、同版重複和單邊缺證。相較同樣上限的 lexical 至少多 1 題可核對到所需第二來源，同時無虛假跨文關係和無單篇假覆蓋。 |
| AC-05 精確參照 | 一個真實可重現 SCIP 索引，含至少三種關係獨立測例。所有回傳的精確參照與實際 commit、blob、原文位置一致，版本過期全部可識別。缺依賴時清楚回退。未取得真實索引時只記 fixture 驗證。 |
| AC-06 綜合試點 | 以同題、同宿主模型、相同回答驗證比較固定範圍綜合與動態展開。至少 6 題，動態模式可支持的答案數不降、整體實測用量低至少 15%，Streaming、超限和取消測試全部通過。使用未達門檻或宿主數據缺失時保留試點狀態。 |

用量回放至少三次暖機及五組配對量測，記錄 ref、fixture 指紋、tokenizer、冷／暖態、實際 payload、呼叫次數、完整支持率、引用精確度及首筆可引證據時間。`tokens per supported answer = 所有測例消耗 ÷ 通過證據覆蓋驗證的題數`，失敗與重試也計入。低用量的相對數字以工具範圍估計，整體改善才使用宿主回條資料。建索引節省和每次查詢節省分開，模型試點另記負淨效益。Windows 是首驗環境，Linux 可跑 fixture 和同型回歸。既有未跟蹤實驗資料不作唯一重現依賴。

```gherkin
Scenario: 同一集合多題共用完整回應上限
  Given 兩題共享一段可驗證原文，第三題沒有命中，第四題命中另一段原文
  When compact 查詢的空間只夠放一份該原文
  Then 回應保留四題狀態，第一、二題共享同一份已傳回的原文
  And 第三題為 no_hits，第四題為 limited 且可續讀

Scenario: 來源在 CodeGraph 續讀前改版
  Given 取得一份帶來源世代的符號地圖
  When 指定的原始碼已改變且重新同步
  Then 舊游標回傳 STALE_CURSOR
  And 新版原文在重新查詢並核對雜湊後才可引用
```

### 風險、驗證狀態與恢復條件

過度壓縮容易掩蓋來源差異或測試路徑。提高證據額度、調整候選排序與回退 legacy 都可在各切片獨立處理。匯入 SCIP 的首支語言、可攜 PCB fixture 可用性，以及宿主用量與 Streaming adapter 的實際能力於 Stage 0 核對。資料或能力缺失時回報該測試範圍及恢復條件。回滾用停用選項或對應獨立衍生資料，保持舊公開工具、原文件及 source hash 規則。本文所列功能門檻尚待實作驗收。
