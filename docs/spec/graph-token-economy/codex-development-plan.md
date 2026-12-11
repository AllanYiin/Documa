# 規格整理 v 1.2.0

## Codex 分階段開發計畫

目前宿主為 Codex 桌面工作區，因此此計畫的 instructions 以 Codex 為唯一版本。以[技術規格](technical-spec.md)的參數、狀態和 AC-00 至 AC-06 為準。每階段先讀 `AGENTS.md` 與 `DEVNOTE.md`，確認目前 ref、使用者的既有變更、前置證據和允許修改範圍。下列 instructions 由維護者逐階段交付。必要 gate 失敗時記錄可重現證據，修復可處理的原因，再進下一階段。

### Stage 0 建立可重現基線

| 項目 | 內容 |
| --- | --- |
| 目標／前置 | 固定發布前的品質、工具用量及延遲。確認 Windows Python、SQLite、已快取的本機 tokenizer 與專案測試入口。 |
| 檔案 | `tests/fixtures/codegraph/queries.json`、`scripts/benchmark_code_graph.py`、`benchmarks/token_economy/`、`tests/fixtures/`、`build/graph-token-economy/`。 |
| 測試／DoD | 校對 12 題來源定位，保存校對前後差異與 ref。回放 PCB 14 題和可攜雙語小集。記錄來源版本、命中、引文通過、用量組成、耗時及冷暖條件。AC-00 有基線，且 Stage 1–2 已能重跑相同檢查。 |
| 風險／回滾 | 原始題庫或未跟蹤資料可能過期。保留原基線及校正理由，以獨立輸出隔離，來源不全時記錄完整重播所需資料。 |

**Codex Instructions**

```text
在 Documa 工作區執行 Stage 0。閱讀 docs/spec/graph-token-economy/technical-spec.md。依 HEAD 的實際定義、呼叫點與來源遷移校正 CodeGraph 題庫，分開保存舊路徑測試和新實作定義。查閱現有 PCB 回放並建立可攜 fixture 的對照方法。執行 python -B -m pytest tests/test_collection_index.py tests/test_code_graph.py，並使用 scripts/benchmark_code_graph.py 的 --query-suite 與 --query-intent explore。用可用的本機 tokenizer 記錄工具參數與最終回應，分離第二次讀取、工具 schema 和宿主用量。保存 ref、來源雜湊、題號、重現命令及實際結果至 build/graph-token-economy/，確認候選回放可沿用同一題庫。另查核一份可重建的本機 SCIP fixture 與現有宿主 Streaming 和計數能力，標明本階段不能驗證的項目。
```

### Stage 1 加入有界的集合批次取證

| 項目 | 內容 |
| --- | --- |
| 目標／前置 | 用同一工具完成短候選、可驗證引文及循序讀取。需要 Stage 0 的 fixture 和現有 legacy 契約。 |
| 檔案 | `src/documa/collections/sqlite_index.py`、`src/documa/interfaces/tools.py`、`tool_catalog.py`、`tool_spec.py`、`src/documa/core/token_counting.py`、集合及引文測試。 |
| 測試／DoD | Stage 0 報告可重跑。compact 同題序、原文去重、共同預算、續讀、已刪文件與 stale 競爭通過。legacy 回歸與 AC-01 通過，並完成文件側 AC-03 配對量測。 |
| 風險／回滾 | 初始上限壓掉足夠證據時保留可重現診斷。可單獨退回 legacy 完成原工作，原索引維持可讀。 |

**Codex Instructions**

```text
在 Documa 工作區執行 Stage 1，依 docs/spec/graph-token-economy/technical-spec.md 的 DOC-01 與 API 契約。重用已在 collection 中實作的篩選、generation 與原文核對。從現有 batch 入口加入選用 compact、共用預算和輪詢填充，保留每題的原文 locator、重複原文的引用對照和續讀。使用 ToolSpec 對齊 Python、CLI、MCP 與 function schema，逐一檢查舊呼叫。把整份最終 JSON 與續讀碼納入計數，核對未滿、剛好、超限、無 tokenizer、範圍錯誤及同步競爭。執行 python -B -m pytest tests/test_collection_index.py tests/test_collection_incremental.py tests/test_collection_hybrid.py tests/test_citation_fragments.py。用既有策略回放 PCB 基線，報告 AC-01、文件側 AC-03 及首筆可用證據的實測差值。
```

### Stage 2 加入任務符號地圖與短證據

| 項目 | 內容 |
| --- | --- |
| 目標／前置 | 對陌生 repo 先回傳任務相關入口，使所有新 proof view 受完整預算約束。需 Stage 0 的 校正後的基準題庫 與 Stage 1 的預算行為。 |
| 檔案 | `src/documa/codegraph/search.py`、`service.py`、`git_review.py`、`query_store.py`、`src/documa/interfaces/`、`tests/test_code_graph.py`。 |
| 測試／DoD | 12 題、4 精確符號與新增關係測例通過 AC-02。含 `git_diff` 在內的新 view 零上限違規。before/after 來源和 scope 正確，程式側 AC-03 有配對報告。 |
| 風險／回滾 | 熱門節點壓過精確錨點，或壓縮造成跨版本證據缺漏。以 legacy 路徑回滾並保留同庫可讀。 |

**Codex Instructions**

```text
在 Documa 工作區執行 Stage 2。依 docs/spec/graph-token-economy/technical-spec.md 的 CODE-01 增加 map 與 proof 選用 view。重用現有 exact/lexical seeds、source locator、generation/hash 驗證、Git 歷史取證和 Stage 1 的完整回應配額。對 scope 交集、排名穩定、呼叫／匯出位置、同名符號、POSSIBLE 關係和 stale cursor 建立回歸。按 commit 分開 before/after 並保留來源重新讀取方式。以 python -B -m pytest tests/test_code_graph.py tests/test_code_graph_migrations.py 回歸舊索引與新模式。從 scripts/benchmark_code_graph.py 回放 12 題並比較最新同型基線，輸出 AC-02 和程式側 AC-03 用量、品質與耗時證據。
```

### Stage 3 啟用本機多文件主題導航

| 項目 | 內容 |
| --- | --- |
| 目標／前置 | 用本機主題縮小查詢範圍，提升比較題的第二來源覆蓋。需 compact 路徑及鎖、世代回退均通過。 |
| 檔案 | `src/documa/collections/`、`src/documa/interfaces/tool_catalog.py`、`tests/test_collection_index.py`、主題 fixture 與配對回放。 |
| 測試／DoD | AC-04 對照同預算 lexical 取得至少一題新增支持。Rust/LingXi 能力變動、重複文本、不同文件、孤立主題、索引建到一半與 source 變動均有覆蓋。 |
| 風險／回滾 | 共現容易過度擴展，近似字詞易合錯。保留原始來源和原因，停用 route 或重建對應側索引即可回到原查詢。 |

**Codex Instructions**

```text
在 Documa 工作區執行 Stage 3。依 docs/spec/graph-token-economy/technical-spec.md 的 DOC-02，從現有 DocumentIR、metadata 和可用關鍵詞製作零模型取用的主題導航。每個共現及明示參照都帶著可查核的來源定位，保留共現只能導航。實作選用 build_topics 和 route=topics，共用 generations、原文證據預算與 scope。在網路關閉且沒有模型鍵的情況重播至少 6 題。用現有 lexical 路徑跑同上限對照，核對第二來源、單邊缺口及重複來源的 AC-04。執行 python -B -m pytest tests/test_collection_index.py tests/test_collection_incremental.py tests/test_collection_hybrid.py，保存索引大小、建置成本與不適合主題路由的題型。
```

### Stage 4 匯入版本一致的 SCIP 參照

| 項目 | 內容 |
| --- | --- |
| 目標／前置 | 以一種語言補強匯出、定義／引用和同名辨識。需 Stage 0 找到可重建的本機索引，且 Stage 2 來源世代校驗通過。 |
| 檔案 | `src/documa/codegraph/scip.py`、`sync_state.py`、`store.py`、`src/documa/interfaces/tool_catalog.py`、CodeGraph fixtures 與測試。必要選用解碼相依和說明隨同一切片驗證。 |
| 測試／DoD | AC-05 的 fixture 與一份真實索引均通過。驗證 commit、路徑範圍、blob、位置編碼、複用與 clear 語義。 |
| 風險／回滾 | 外部索引移動或 producer 的語義差異。未核對成功的引用降回本地圖。可停用匯入，現有語言 adapter 仍可用。 |

**Codex Instructions**

```text
在 Documa 工作區執行 Stage 4。依 docs/spec/graph-token-economy/technical-spec.md 的 CODE-02 補足現有 SCIP adapter 的明示本機匯入與歷史版次核對。以一種有真實索引輸入的語言實作最小切片。核對 producer、commit、來源清單、相對路徑、blob、來源 Unicode 位置及大型或無法讀取的索引。dirty worktree 的改動 blob 應重用目前 CodeGraph 證據，不能沿用舊精確引用。保留選用相依與未安裝時的提示。執行 python -B -m pytest tests/test_code_graph.py tests/test_code_graph_migrations.py，並保存真實版本的重現設定、命令和至少三種可核對關係。必要真實輸入缺失時回報 AC-05 尚待驗證及恢復條件。
```

### Stage 5 試行按需全局綜合

| 項目 | 內容 |
| --- | --- |
| 目標／前置 | 驗證全局問題在有界擴展下是否值得交宿主綜合。需 AC-04 的來源覆蓋及宿主量測、預算、取消與 Streaming 能力。 |
| 檔案 | `plugins/` 現行 agent workflow、`benchmarks/token_economy/`、SYN-01 replay fixture。優先使用既有工具與宿主接口。 |
| 測試／DoD | 自動化驗證不超輪數、按取消停止、不支援時回傳來源。執行 AC-06。通過才列入選用說明，未達門檻或缺宿主資料則保留試點狀態及原因。 |
| 風險／回滾 | 搜尋擴張反而拉高總用量，或長回應壓低引用品質。用同題、同模型與同評分計量，停用綜合流程可回到本機證據。 |

**Codex Instructions**

```text
在 Documa 工作區執行 Stage 5。依 docs/spec/graph-token-economy/technical-spec.md 的 SYN-01，以宿主既有模型及 Streaming 執行選用試點。明示使用者啟用、查詢輪數、主題、證據、累計輸入與輸出配額，驗證重送資料有計入。模型邊生成邊顯示，取消即停止追加讀取，未完成只能標示為未完成。以可以本機重播的記錄測試選用、來源不足、預算耗盡與取消，再對相同宿主做固定範圍和動態範圍兩條路徑配對量測。報告 AC-06、未取得的實際宿主用量、被取消請求及停止原因。保留宿主無 Streaming 或預算能力時的來源回傳路徑。
```

### Stage 6 完成整合、回歸與邊界測試

| 項目 | 內容 |
| --- | --- |
| 目標／前置 | 驗證兩個圖譜在正常入口、歷史資料、範圍隔離、預算與錯誤方面可共同交付。需要前一階段的可重跑結果。 |
| 檔案 | `tests/`、`benchmarks/token_economy/`、`scripts/benchmark_code_graph.py`、`build/graph-token-economy/`。 |
| 測試／DoD | 主要功能 AC-00 至 AC-05 按 stage 查驗。SYN-01 只接受有 AC-06 實證的選用交付。跑完整 pytest、Ruff、工具契約、真實 MCP smoke、Windows 回放及可攜 Linux fixture。 |
| 風險／回滾 | fixture 過度貼合、測量方法不一致或並行重建不穩定。依失敗切片回退各選用模式，保留原始來源與已完成的獨立功能。 |

**Codex Instructions**

```text
在 Documa 工作區執行 Stage 6。逐項依 docs/spec/graph-token-economy/technical-spec.md 的 AC-00 至 AC-06 查驗 Python、CLI、MCP 與 function schemas。執行 python -B -m pytest tests、python -B -m ruff check src tests、git diff --check 和真實 MCP smoke。驗證多題共用證據、被截斷題續讀、資源不足、跨 scope、狀態過期、索引並行和不同版本的 before/after。將高用量試點的 Streaming、取消、超限與用量替代回應分開記錄。用相同 fixture/ref/計數器完成暖機後配對，分開記錄工具用量、真正宿主用量、首筆時間、失敗和未執行檢查。任何必要 gate 未過時保留具體復現步驟與修復範圍。
```

### Stage 7 文件化與交付

| 項目 | 內容 |
| --- | --- |
| 目標／前置 | 將通過的功能、用量邊界、啟用與回退步驟交給維護者和使用者。使用 Stage 6 的實證。 |
| 檔案 | `docs/documa/collection-retrievers.md`、`docs/documa/code-graph.md`、`plugins/` 對應說明，必要時更新 `DEVNOTE.md` 的狀態與實測證據。 |
| 測試／DoD | 真跑命令範例並檢查輸出。核對工具名稱、旗標、預算值、來源定位相容性及已知限制。執行文件和插件檢查，提供不可重現、未驗證與回退標記。 |
| 風險／回滾 | 文字承諾超過實際啟用範圍。同步更正實作對應的文件與 skill 片段，保留既有使用方式。 |

**Codex Instructions**

```text
在 Documa 工作區執行 Stage 7。依通過的 Stage 6 證據更新 Collection 與 CodeGraph 的使用說明、可貼用範例、已知限制、恢復與回滾流程。分開列出實測工具範圍與實測宿主範圍，清楚標示零、低與高模型用量的操作。對試點合格的使用方式解釋宿主 Streaming 和停止條件，缺少證明的工作保留試點狀態。讓 Python 載入此工作區 src，再執行 python -B scripts/verify_current_documentation.py、python -B scripts/validate_agent_plugins.py、git diff --check 並重跑短範例。列出實際輸出、驗收命令及結果，依專案慣例記錄 handoff。
```
