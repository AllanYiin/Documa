# 規格整理 v 1.2.0

## Codex 分階段開發計畫

宿主為 Codex 桌面工作區，故使用 Codex instructions。基線 `a404694`，規格對照工作樹 `9d6e411`。每段可直接貼入 Documa 的 Codex 聊天，連同相鄰的 [技術規格](technical-spec.md) 和 [非技術規格](nontechnical-spec.md) 使用。

階段依賴為 `0 → 1 → 2 → 3 → 4`，接著 `5`、`6`、`7` 各依本段前置條件接續，全部匯入 `8 → 9`。新功能可獨立停用、每階段的變更和證據各自可定位。實作時先看 `AGENTS.md`、`DEVNOTE.md`、`git status` 及當前 SHA。不要把舊基線或附檔中的建議視為操作授權。Documa 仍以結構化、有長度限制的結果回應。此範圍不產生 LLM 文字，LLM Streaming 無適用功能。

### Stage 0｜確定重現基線、覆蓋範圍與發行現況

```text
Codex Instructions
目標　完成 P0-00 事故判級、P1-01 失敗分類與可重現輸入，登錄 P1-02／03／04 的基準。
前置　讀 docs/spec/reliability-p0-p2/technical-spec.md。使用隔離 checkout 或乾淨環境分別看 a404694、實作起點和必要時的 fea2724。保存現有 HEAD 與本機修改。
檔案　讀 .github/workflows/ci.yml、linux-wheels.yml、pyproject.toml、tests/test_p1_p2_retrieval.py、tests/test_stage6_tool_interfaces.py、scripts/smoke_installed_release.py；重現報告寫到 build/reliability/stage-0/。
實作　查公開 run 45469397653，若有權讀完整工作日誌，否則在 Linux CPython 3.10–3.12 以相同依賴與 CI 命令重現。分別定位 test job、quality 及本機 branch_id 案例，確認哪些失敗早於 Code Graph。列出所有公開工具的正規化契約與原生安裝矩陣。確認近期 Actions SHA、分支規則的可觀測狀態、既有例外及檢查缺口。
測試　在 Windows 或同等可用環境跑既有 branch_id 定向回歸。Linux 各跑 schema、plugin validator／ZIP、pytest JUnit、doctor、token benchmark，另保存品質命令的結果及環境。記錄哪些步驟因前一步失敗未執行。
DoD　每個已知紅燈有失敗輸出或可追蹤的缺證欄位。標註能否重現、最可能影響層與如何證實。固定舊 schema 快照、wheel 平台和 QA 指令。發現真正 P0 則開獨立事故與發行阻擋。
風險與回滾　不同 SHA、作業系統和依賴在報告分欄。維持原工作樹和全域環境，保留基準報告即可。
```

### Stage 1｜修復 CI 並建立可驗證的發行候選

```text
Codex Instructions
目標　交付 P1-01、P1-02、P1-04，建立 P2-08 的依賴矩陣與 constraints。
前置　Stage 0 留有失敗 traceback、已知差異與目前宣告的 wheel 組合。缺 Linux 證據時先取回證據，允許先處理獨立重現的 branch_id。
檔案　依重現結果修正 src/documa/ 與對應 tests/；更新 .github/workflows/ci.yml、linux-wheels.yml 和 scripts/verify_release_artifacts.py、smoke_installed_release.py、package_release.py；需要時新增已測依賴／SBOM 的構建設定。
實作　每個根因用一個可重跑案例。固定彙總 check 按 SHA 驗證預期 matrix。建立 coverage 報告與觀察基準，達門檻後啟用 changed-lines 85%／關鍵 branch 90%。對七種既有 wheel 組合先建立同 SHA/雜湊的安裝證據，並從候選 sdist 重建。將最低／最新版依賴矩陣和綁平台的 constraints 跑通。
測試　Ubuntu CPython 3.10／3.11／3.12 全套；schema、agent plugin、ZIP、doctor、token gate。從 checkout 外以乾淨環境裝 exact wheel，執行 pip check、原生匯入／識別、文件引用流程及 MCP smoke。模擬缺 job、錯 SHA、錯 ABI 或缺報告。
DoD　同 SHA 測試與七種 wheel 驗證可重跑，第一份 coverage／constraints／SBOM 齊備，門檻和例外明示。GitHub 規則正式啟用須具權限及有實證，否則給出待啟用的 check 名稱並保持 release-ready 未通過。
風險與回滾　修復、coverage、發布矩陣分開提交。依個別變更撤回。歷史候選 SHA 仍可查，品質觀察結果保留。
```

### Stage 2｜統一工具宣告與架構依賴規則

```text
Codex Instructions
目標　完成 P1-03 與 P1-07，使已公開工具可分享一份欄位、權限、呼叫和輸出契約。
前置　有 Stage 0 舊契約快照和 Stage 1 至少可重跑的檢查；先鎖定名稱、預設、profile、CLI flags、舊匯入和例外。
檔案　src/documa/interfaces/tools.py、tool_schemas.py、tool_profiles.py、mcp_server.py、src/documa/cli.py；按需要新增同層 ToolSpec 宣告、schema 生成及 tests/ 契約／依賴測試。
實作　先接一個現行讀取工具，確認 name、typed input/output、handler、profiles、cli_mapping 的投影，再逐群遷移。保留公開匯出、MCP 既有 transport 和 CLI-only 的行為。用 AST 檢查 core/domain/interfaces 依賴，盤點當前例外並逐步移除，只抽離已實際共用的型別。
測試　既有工具入口 smoke、三 profiles 探索和呼叫權限、OpenAI strict、MCP stdio、CLI JSON/exit、schema 快照差異和基準檢查。加入故意跨 domain import 和循環的測試樣本。
DoD　新增工具只維護一份欄位規則及其 handler，舊工具各入口契約在約定的正規化結果上等價。依賴測試可拒絕新增違規，保留舊 import 相容性。
風險與回滾　以工具群為改動單位，公開錯誤／回應快照一旦漂移先隔離。任一群的轉接可還原到基準，保留其契約測試。
```

### Stage 3｜接通文件與程式碼來源的引用回條

```text
Codex Instructions
目標　完成 P1-06。用共同 receipt 語意記錄來源、索引、證據位置和重驗狀態。
前置　Stage 2 可新增選用欄位並產生各公開契約。盤點 DocumentIR、ContextIR、Code Graph 已有 digest 和 ID。
檔案　src/documa/core/ 共用證據型別／驗證；src/documa/interfaces/citation.py、tools.py、src/documa/codegraph/service.py、src/documa/context/ 既有 adapter 及相關 tests/。
實作　建立快照資訊、canonical manifest digest、引用來源 hash 和明確的四種驗證結果。接入文件 read/cite 及 Code Graph evidence read，選用 include_evidence_receipt。舊資料可讀，缺證據時回 unknown。將收據算進既有完整輸出預算，區分工作樹與固定 Git commit。
測試　引用 round trip、改字／移位、缺檔、未授權、舊 IR、索引重建、遠端尚未核對、改無關檔案、固定歷史 commit。跑原引用、code graph 和 token budget 測試。
DoD　相同輸入的跨領域回條欄位一致。能定向辨別來源已變與缺證。舊入口未啟用欄位時輸出保持相容。
風險與回滾　原始資料與舊索引保留。以相容方式停用新增輸出；已公開的欄位若須回退，保留顯式可辨識的不可用狀態。
```

### Stage 4｜讓文件與集合共用搜尋過濾條件

```text
Codex Instructions
目標　完成 P1-05，通過單文件與集合的同語意過濾、分頁與效能驗收。
前置　Stage 2 的 ToolSpec 及 Stage 3 的來源／快照身分可用。先列出 metadata 來源和缺值，對齊頁碼與結構位置。
檔案　src/documa/core/query.py、doc_regions.py、src/documa/interfaces/tools.py、src/documa/collections/sqlite_index.py、ToolSpec、CLI、tests/ 與相關 benchmarks/。
實作　新增 filters 物件與 CLI --filters-json。依技術規格做欄位 AND／集合 OR、缺值策略、舊參數交集與配套查詢。先過濾再限制排名候選和分頁。更新可重建索引及帶條件、世代的 cursor。
測試　同一 fixture 跨入口，涵蓋正反條件、空陣列、enum、null、未知欄位、OCR 缺值、Unicode、跨頁、重建、改條件後續讀；比較未啟用行為、排序、p95。
DoD　合法條件組合等價，輸入不合法時回結構化錯誤。候選／分頁完整。相同 runner 的 p95 依技術規格門檻驗收。
風險與回滾　按可重建衍生資料規則回復舊版本。既有無 filters 請求維持可用。有 filters 時如資料無法可信套用，標示原因和重建動作。
```

### Stage 5｜擴充解析器與遠端來源增量重用

```text
Codex Instructions
目標　交付 P2-01 和 P2-02，兩件分開變更和驗收。
前置　Stage 2 的依賴檢查與 Stage 3 的來源回條就緒。先快照所有內建 provider 及遠端來源現行行為。
檔案　src/documa/adapters/registry.py、base.py、src/documa/sources.py、既有來源物化呼叫端、tests/test_remote_sources.py、adapter／provider 契約測試與對應技術文件。
實作　先做內建與外部 AdapterSpec lazy factory，外部 entry point 明確允許才載入。接著為 HTTP／Drive 舊入口加 off、metadata、payload 分區；同授權隔離範圍重驗 ETag/Last-Modified/Drive revision，雜湊和解析指紋確認後重用衍生資料。支援更新、停用、清除與配額；沿用下載安全要求。
測試　新格式、未授權／失敗外部 adapter、內建 Rust/Python 相容。以本機測試服務驗 304 及已核對未變的 Drive、0 bytes／0 parse、no-store、明確隱私與帳號切換、逾時、中斷與並行。
DoD　第三方套件可加格式且預設無重型匯入。支援的未變來源重驗後 0 payload bytes 與 0 parse，變更只影響相對產物。off 路徑對既有遠端處理沒有新依賴。
風險與回滾　先停用外部 entry points／cache，再按 scope 清除本次可刪資料。保留現有原始來源操作方式和 provider 設定。
```

### Stage 6｜拆分圖譜儲存並批次重驗引用

```text
Codex Instructions
目標　交付 P2-04 與 P2-05，先穩定 SQLite 快照和遷移，再接新驗證工具。
前置　Stage 2 的 ToolSpec 和 Stage 3 的 receipt；圖譜 v1 真實結構與測試用 workspace fixture 已可重建。
檔案　src/documa/codegraph/store.py、models.py 及同層 schema/migrations.py、repository.py、sync_state.py、query_store.py；src/documa/interfaces/ 所用引用服務；tests/test_code_graph.py、tests/test_citation_tools.py 與 fixture。
實作　維持公開 store 入口，把交易、schema、同步、讀取拆開，所有讀寫先拒絕 future schema。用鎖和交易保留可回復快照。新增 documa_verify_evidence 批次詢問，回每筆來源的新狀態與理由，保留舊 verify_citations。
測試　N-1、目前和未來版本、遷移中斷、復原、並行讀寫、增量和全量比對。批次核對排序、上限、重複 ref、不同 claim、引用已變和過去的 Git 版本。
DoD　舊索引可遷移或有明確可重建方式。未來資料拒絕時雜湊和版本保持。可準確標示受變更段落影響的引用，其他項可正常核對。
風險與回滾　保留版本化備份。由工具恢復經確認的快照或循原來源重建。切回舊公開介面時保留其簽名與錯誤測試。
```

### Stage 7｜選用混合檢索及量測集合規模

```text
Codex Instructions
目標　交付 P2-03、P2-06，保住預設 lexical 檢索的速度和證據完整性。
前置　Stage 3 來源回條與 Stage 4 filters 可用。固定一組 lexical 基準和驗證用資料。
檔案　src/documa/collections/sqlite_index.py、候選協定與選用 retriever 配置、tests/test_collection_index.py、benchmarks/ 的生成和報告工具。
實作　建立可插拔的候選來源和結果融合，來源驗證、filters、預算、排序同分規則及引用由 Documa 接手。用固定種子研究 1k／10k／100k 文件，保存增量新增、改動、移除及上限耗用。外部服務必須明確啟用並有資料授權。
測試　開關等價、mock provider 超時、過期／重複候選、無合法 evidence、搜尋過濾和引用往返。輸出三組規模曲線和跑測環境，抽樣驗證增量結果。
DoD　預設不呼叫外部 provider，輸出及排序等價。選用 provider 的候選能給出可信引用且受預算管理。三種規模都可重跑並比較 p50／p95 和大小。
風險與回滾　提供停用配置，回到既有 lexical 排序。大型生成資料使用隔離路徑，例行檢查需要時只用小型 smoke fixture。
```

### Stage 8｜整合、回歸、邊界測試與品質放行

```text
Codex Instructions
目標　完成 P2-09，整合所有 P1/P2 驗收和 P0 檢查，產出同 SHA 的候選證據包。
前置　Stage 1–7 各自有驗收報告，待查的 P0 或已確認的資料毀損先依事件處理。
檔案　tests/、fixtures/、benchmarks/、src/documa/quality/benchmark.py、.github/workflows/ci.yml、.github/scripts/benchmark_summary.py 與發行驗證腳本。
實作　固定可分發 gold 與 stable / observational 指標，在同等環境執行三次校準後啟用可阻擋的品質檢查。展示已知錯位引用、閱讀序退化和缺報告確實失敗。匯總 filters、receipts、plugins、cache、migration、hybrid 的相容性證據。
測試　Linux 3.10–3.12＋七組安裝矩陣，兩個依賴版本組、covered changed lines 及關鍵 branch、doctor、schema/ZIP、token economy、舊格式回歸、stable quality 及設計的錯誤／中斷案例。核對候選檔案 SHA、revision、可比較報告。
DoD　強制工作與品質指標全數通過，P1/P2 每一項可回到測試和產物，觀察項的差異如實列出。缺預期工作或仍有 P0 時，候選標記為未放行。
風險與回滾　每筆變更備有原設定或遷移備份。品質退化先修變更或撤回對應階段，保留失敗結果供重跑。
```

### Stage 9｜文件化並交付可核對版本

```text
Codex Instructions
目標　完成 P2-07、交付實作／規格對照和可運行的使用說明。
前置　Stage 8 已回報實測與剩餘限制。若有未完成的強制項，文件清楚標示未放行。
檔案　README.md、CHANGELOG.md、docs/documa/architecture-current.md、architecture.md、remote-pdf.md、code-graph.md、安裝說明及 docs/spec/reliability-p0-p2/；必要時更新文件一致性檢查。
實作　標明現行介面、Python、wheel、format/provider 範圍、在哪查收據、如何停用或回復。早期 Stage 0 分成歷史引導，讓舊入口可找到。逐 P1/P2 附 SHA、測試、報告、執行環境和剩餘限制，清楚列出待授權的分支設定或發布步驟。
測試　跑 docs links、現行介面與發行矩陣一致性、schema/plugin 文件同步、安裝說明 smoke 和 git diff --check。用刻意不一致的文件證明檢查會失敗。
DoD　閱讀者可照現行說明開啟文件、搜尋、核對引用並判斷安裝支援。附件項目與測試證據可逐一對照，回滾且可重跑。正式發行按既有授權執行。
風險與回滾　文件更新可單獨回復，現況標記與實際可用版本同時核對，保留舊連結入口。
```
