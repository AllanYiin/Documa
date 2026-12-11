# Codex 分階段開發計畫

宿主為 Codex。從 [單檔 Collection 技術規格](technical-spec.md) 的 C0–C5 驗收矩陣開展。按階段貼用以下指令並保存測試回條。舊 `research/papers/documa` 可作唯讀語料來源，開發及故障測試使用工作區隔離資料。保留目前工作樹的其他修改。

## Stage 0｜凍結基線與驗證 SQLite 發布流程

前置條件為現行 Documa 原始碼、PCB 40 份 IR 及既有雙語題庫可讀取。風險是使用舊 v4 查詢效能冒充新版基線。回滾只需移除本階段生成的測試副本。

~~~text
Codex Instructions
貼用方式　在 Documa 根目錄貼用本區塊。
範圍　完成 C0，固定 v4 遷移樣本與實作中的 v5 詞彙／混合查詢對照。沿用既有 pyproject、lint 與 pytest。
檔案　benchmarks/collection_scale/、tests/fixtures/、build/collection-store/。
步驟　記錄 same-corpus IR 摘要、檔案開啟、真實解碼量及候選／回讀分段時間。用最小 SQLite 資料庫驗證索引可用性、DELETE journal、backup、關閉後搬移與適用平台的不覆蓋原子發布。
輸出　環境及語料清單、效能門檻樣本、平台發布決策及可重跑基線。
測試　跑 documa doctor、既有 PCB 與雙語回放、現行遷移案例及 Windows／Linux 簡易 SQLite 快照測試。
DoD　C0 資料完整且可重跑。必要的發布能力缺失時，先確定可驗證的隔離發布機制。
~~~

## Stage 1｜建立單檔並重組完整 IR

前置條件為 C0 的資料清單與備份／發布試驗。風險為未知欄位、引用識別和多頁資料遺失。保留舊讀取入口，回退時指向原集合。

~~~text
Codex Instructions
貼用方式　在 Documa 根目錄貼用本區塊。
範圍　實作格式標頭、權威 IR 片段、逐文件遷移及匯出，完成一個可搬移的唯讀集合。
檔案　src/documa/collections/、src/documa/core/serialization.py、src/documa/pipeline/、src/documa/cli.py、tests/。
步驟　建立 CollectionStore、來源清單、逐文件匯入與往返還原。保留既有 ID、IR 未知欄位以及原始來源狀態。支援選用包入原件。寫入隔離檔，僅在驗證成功後原子發布。
輸出　可開啟的新檔、內容指紋、資料缺失與引用映射報告。沿用舊集合資料。
測試　覆蓋 Unicode、空值、額外欄位、跨頁、多區塊及表格／公式。測缺源、源變更、目的撞名和中斷後續跑。
DoD　C1 和 C4 的匯入與發布項目通過，40 份 PCB 文件都可匯回完整 IR。
~~~

## Stage 2｜接入搜尋、分頁與按區塊取證

前置條件為單檔可開啟與完整 IR 往返驗收。風險為排名、詞組或原文定位偏差。保留目錄式路徑供回退與對照。

~~~text
Codex Instructions
貼用方式　在 Documa 根目錄貼用本區塊。
範圍　用同一個集合物件完成一般交叉文件及單文件範圍搜尋、原文回讀與引用查驗。
檔案　src/documa/collections/sqlite_index.py、src/documa/pipeline/、src/documa/interfaces/tools.py、src/documa/interfaces/tool_catalog.py、src/documa/cli.py、tests/。
步驟　沿用 FTS5、過濾、分組、去重及續讀規則。接入 store_path 的顯式解析。只讀排名需用欄位，查詢回傳前按範圍取得必要的原文片段。仍需原始檔的查核依來源可用性回應。
輸出　公開呼叫範例、回應契約差異及按查詢步驟的讀取檔數和解碼量。
測試　逐項比對精確結果、分頁、欄位命中與引用，把單檔搬到遮蔽舊目錄的新位置再跑同一測試。
DoD　C2、C3 的詞彙與取證項目通過，搜索不依賴舊 IR 或 sidecar。
~~~

## Stage 3｜支援增量寫入及中斷復原

前置條件為可重組且可查詢的單檔。風險為新舊資料混在同一結果或同時寫入造成遺失。回退至最後驗證的單檔快照，舊目錄繼續可讀。

~~~text
Codex Instructions
貼用方式　在 Documa 根目錄貼用本區塊。
範圍　完成文件新增、修改、移除及重試，也使讀取快照及續讀綁定正確世代。
檔案　src/documa/collections/、src/documa/storage/continuation.py、src/documa/interfaces/、tests/。
步驟　顯式開啟寫入。解析先在交易外完成，開交易前記錄版本，交易內比對寫入條件並一次提交文件、投影及世代。相同版本重試去重，移除資料在新世代立即不可見。
輸出　交易生命週期、更新文件範圍、可重試原因及故障注入回條。
測試　測取消、磁碟不足、失效游標、雙寫、寫入前後讀取及重啟。核對未改文件的原文解碼數。
DoD　C4 的寫入項目通過，新舊已提交快照都完整，更新不重建整個集合。
~~~

## Stage 4｜整合選用向量與入選後回讀

前置條件為單檔查詢等價、寫入可回復，以及現有本機 E5 固定回放。風險是過期向量、外部候選或回讀失敗影響召回。單檔可省略 retriever 使用相同詞彙入口。

~~~text
Codex Instructions
貼用方式　在 Documa 根目錄貼用本區塊。
範圍　在單檔保存既有選用精確向量與模型指紋，改善混合查詢讀取完整 IR 的成本。
檔案　src/documa/collections/local_vectors.py、src/documa/collections/、src/documa/search/retrievers.py、tests/test_collection_hybrid.py、benchmarks/token_economy/。
步驟　同一世代驗證 scope、來源 ID、原文雜湊及 metadata，採原 RRF。先融合候選，再按需回讀本頁。遇候選損毀重算該候選窗、補查或依既有契約回報。發布異步建置前重查內容世代，舊向量回退詞彙。
輸出　模型和向量格式、混合查詢結果、原文載入數、解碼位元組及分段延遲。
測試　跑固定雙語題庫與長檔取證，覆蓋刪除、舊世代、模型切換、壞候選、窄篩選與續讀。
DoD　C3 的混合檢索及 C5 的入選取證門檻通過。外部 provider 的原文驗證沒有縮減。
~~~

## Stage 5｜交付單檔快照、搬移與恢復

前置條件為單檔可讀寫與世代狀態已驗收。風險為沒有關閉目的連線或忽略 journal 影響備份一致性。保留使用中的來源檔及最近驗證的快照。

~~~text
Codex Instructions
貼用方式　在 Documa 根目錄貼用本區塊。
範圍　提供一致性快照及從副本繼續工作的流程。附不同格式、舊路徑的相容規則。
檔案　src/documa/collections/、src/documa/cli.py、src/documa/interfaces/、tests/。
步驟　用 SQLite backup API 產生隔離副本。驗證目的檔、確認 DELETE journal、關閉資料庫後不覆蓋發布。核對來源世代。唯讀搬移維持原定位，副本另行寫入時處理分支與舊續讀失效。
輸出　可搬移快照、驗證狀態、還原及切換回條。
測試　並行備份、反覆還原、目的重名、取消、損毀與沒有舊目錄的跨平台開啟。
DoD　C2 及 C4 的搬移與復原項目通過，帶走目的單檔即可取證。
~~~

## Stage 6｜完成整合、回歸與效能驗收

前置條件為 Stage 0–5 收據及目前範圍明確。風險為只比索引內時間或以只有一筆的測例推估整個產品。以基線資料和隔離副本重跑，異常可回退到對應功能階段。

~~~text
Codex Instructions
貼用方式　在 Documa 根目錄貼用本區塊。
範圍　用實際介面驗收 C0–C5，分別列出原生測試環境、選用模型和資產覆蓋。
檔案　tests/、benchmarks/collection_scale/、benchmarks/token_economy/、build/collection-store/。
步驟　用同一份 IR、模型、篩選、K、取證範圍交錯對照。重跑 PCB、雙語和各規模，記錄冷啟、暖機、四併發、已核對取證及檔案開啟數。執行異常讀寫、損毀、中斷、續讀及來源缺失驗收。
輸出　逐項 C0–C5 結果、重跑命令、版本與機器資訊，保留來源核對限度和未通過的門檻。
測試　完整 pytest、Ruff、Windows／Linux 可攜、CLI、Python、MCP stdio 與 function calling。
DoD　C0–C5 全部通過才結束。未達的效能門檻需留證並回到原因所在階段修正。
~~~

## Stage 7｜交付使用、遷移與回退文件

前置條件為 Stage 6 的驗收及量測回條。風險為文件示例不相容或使用者複製寫入中的主檔。以實際可用命令和安全的快照流程交付。

~~~text
Codex Instructions
貼用方式　在 Documa 根目錄貼用本區塊。
範圍　補上既有使用文件的單檔用法、舊集合匯入、選用語意、本機快照及復原說明。
檔案　docs/documa/、docs/spec/collection-store/implementation-evidence.md，必要時依 Devnote 流程更新 DEVNOTE.md。
步驟　以同一批已驗收資料逐條操作文件命令。標註源檔未入庫、模型缺失、格式不支援及搬移時應使用的快照。區隔架構選擇、實測結果和可攜邊界。
輸出　可執行的操作與回退文件、可重跑回條和驗收連結。
測試　執行 scripts/verify_current_documentation.py、git diff --check，驗證新增命令與路徑。
DoD　新接手者能獨立完成匯入、查詢、快照與還原，切換前後都能辨識集合版本和所需來源。
~~~
