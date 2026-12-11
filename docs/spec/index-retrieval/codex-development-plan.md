# Codex 分階段開發計畫

單檔 Collection 是索引改進後的獨立開發階段，見 [單檔 Collection 的 Codex 開發計畫](../collection-store/codex-development-plan.md)。

目前執行環境為 Codex。每次選擇單一階段，把對應的 `Codex Instructions` 區塊貼進此專案的 Codex 對話。技術要求及驗收依據見 [技術規格](technical-spec.md)。可用 [白話規格](nontechnical-spec.md) 核對使用者體驗。

在工作區根目錄依 `AGENTS.md` 作業。優先重用現有實作與測試環境，保留使用者已有修改。Stage 0 → 1 → 2 為詞彙主線。Stage 3 為本機語意試點，Stage 4 依量測決定是否進行 ANN 對照。Stage 5 與 6 以實際交付範圍驗收。階段結束時保留程式版本、語料版本、執行命令、結果及回滾點。開發計畫不含發布或部署步驟。

## Stage 0｜凍結基線與可重跑測例

前置條件為可讀取目前 checkout、固定測例和既有回放紀錄。風險為參考版本或執行環境混用。回滾點為目前的查詢實作，只增加測例及量測，語料放在既有測試或忽略輸出路徑。

~~~text
Codex Instructions
貼用方式　將本區塊貼到 Documa 根目錄的 Codex。
範圍　以 technical-spec.md 的 A0 產出基線。沿用 pyproject.toml、現有虛擬環境、pytest、Ruff、README 的入口、SQLite／sidecar 與固定種子語料。記錄版本及重建策略。
檔案　benchmarks/collection_scale/run_collection_scale.py、benchmarks/token_economy/replay_collection.py、tests/fixtures/、build/index-retrieval/。需要新的量測程式時放在既有 benchmarks 目錄。
步驟　用現行索引版本建立 PCB 與雙語集合，另取具足夠區塊的大文件。建立冷暖、過濾、Top-K、分組、分頁與舊索引案例，固定預期結果。記錄 SQLite 查詢計畫、完整列數、搜尋至回讀各段毫秒及查詢參數。凍結性能分層、部署資源預算與品質標註規則。記錄 dirty 工作樹對基線的影響。
輸出　build/index-retrieval 的版本化 JSON、摘要與重跑指令。區分實測值、建議門檻與已知未測項。
測試　執行 documa doctor、現有檢索／引用測試、1k scale smoke、PCB 與雙語回放。較大規模按同機計畫執行與留證。
DoD　A0 成立，可在同版資料與相同參數重現，能指出各慢路徑的量測範圍與回退基線。
~~~

## Stage 1｜加速 Collection Top-K 與過濾查詢

前置條件為 A0 基線及現行 metadata 版本的測例。風險集中在同分、過濾、去重與精確頁數。保留相容查詢可回退；擴欄與建置版本使用相容讀取與並行建置。

~~~text
Codex Instructions
貼用方式　將本區塊貼到 Documa 根目錄的 Codex。
範圍　依 technical-spec.md 的 R1 實作 Collection Top-K。保留 query_groups、精確分組、分頁、結果預算及既有 retriever 契約。
檔案　src/documa/collections/sqlite_index.py、src/documa/core/search_filters.py、src/documa/interfaces/compact_collection.py、tests/test_collection_index.py、tests/test_search_metadata_filters.py、benchmarks/collection_scale/。
步驟　分離候選 ID／分數與正文列讀取。依 EXPLAIN QUERY PLAN 驗證高頻條件索引與加權 rank。先確認領先結果穩定，再批次取得入選列的片段與引用。分組精確計數保留，透過窄欄候選減少成本。無法證明同分、去重或 has_more 等價時回退並記原因。沿用既有單次及批次查詢的一致讀取。
輸出　提交差異、使用前後查詢計畫、取回列數、每種查詢的分段時間與功能結果差異。
測試　以 pytest 跑 test_collection_index、test_collection_incremental、test_search_metadata_filters、test_topic_synthesis 及介面案例。包含高命中詞、帶頁碼且跨頁、同分、重複來源與穩定分頁。
DoD　A1、適用的 A3 與 A6 通過，高命中形態證明降低完整列回傳數。
~~~

## Stage 2｜讓單文件搜尋直接使用區塊索引

前置條件為 Stage 0 單文件快照與 Stage 1 共用條件語義。風險為倒排詞彙與現行子字串語義不等價，或索引與獨立 IR 不同步。停用新版 sidecar 路徑即可回到既有掃描。

~~~text
Codex Instructions
貼用方式　將本區塊貼到 Documa 根目錄的 Codex。
範圍　依 technical-spec.md 的 R2 加入單文件索引候選查詢。保持單文件搜尋既有欄位、範圍、片段、排序及精確的 total_matches。
檔案　src/documa/search/sidecar.py、src/documa/pipeline/document_index.py、src/documa/pipeline/search_metadata.py、src/documa/interfaces/tools.py、src/documa/interfaces/search_ranking.py、tests/test_p1_p2_retrieval.py、tests/test_search_metadata_filters.py、tests/test_citation_tools.py。
步驟　沿用共用索引欄位與 metadata，具體設計版本、檔案身分、來源雜湊及快照核對。索引產生等價候選與評分資料後再回讀證據。針對短詞、標點、章節、正文開關及版本不相符建立相容分支。用分段計時確認搜尋提前到完整 IR 載入之前。
輸出　支援欄位、相容回退條件、索引建置與重建方式，以及成對效能收據。
測試　以 pytest 跑檢索、metadata、引用、CLI 與 MCP 介面測試。另覆蓋獨立 IR 變動、舊版 sidecar、寫入中斷和真實長文件。
DoD　A2、適用的 A3 和 A6 通過。快速路徑可證明跳過完整 IR 載入與逐區塊掃描。
~~~

## Stage 3｜試行本機多語語意搜尋

前置條件為詞彙路徑通過既有契約、有已核對的語意題組，以及可在目標環境使用的本機模型與授權資訊。風險為跨語言品質、附加耗時、安裝／資源成本及更新一致性。停用選用檢索器即回到詞彙搜尋。

~~~text
Codex Instructions
貼用方式　將本區塊貼到 Documa 根目錄的 Codex。
範圍　依 technical-spec.md 的 R3 和 A4 建立本機精確向量基準及選用混合檢索。查詢沿用現行 retriever 登記及選用方式。檢索回傳結構化證據，範圍不含 LLM 生成。
檔案　src/documa/search/retrievers.py、src/documa/search/e5.py、src/documa/collections/local_vectors.py、src/documa/collections/sqlite_index.py、tests/test_collection_hybrid.py、benchmarks/token_economy/。
步驟　凍結模型與權重、向量維度、距離、切分及內容簽章。先按集合及條件縮小範圍，搜尋精確向量，批次核對候選後沿用 RRF。保留 query_groups 相斥規則、引文核對、權限、世代及詞彙回退。以來源版本增量更新並能清除已刪候選。評估既有 provider 產生候選與驗證的耗時。
輸出　可重跑實驗及所選模型資訊、模型授權、離線安裝／資料路徑、分層召回、延遲及回退清單。
測試　先用固定向量和假 provider 走可重現回歸，再用實際本機模型跑 A4 雙語題組。測缺模型、逾時、模型換版、過濾範圍及刪除後立即搜尋。
DoD　A4、適用的 A3 與 A6 通過，才可列為選用試點。門檻未達時保留詞彙路徑並記錄試點未通過的項目。
~~~

## Stage 4｜依證據決定向量後端與規模

前置條件為 Stage 3 的精確向量品質基準與 Stage 0 凍結的資源預算。風險為 ANN 在窄條件漏召回及增加原生相依。回滾點為精確向量及詞彙模式。若實測未觸發門檻，交付暫緩導入的量測紀錄即完成此階段。

~~~text
Codex Instructions
貼用方式　將本區塊貼到 Documa 根目錄的 Codex。
範圍　驗證 technical-spec.md 的 A5，先比較本機精確向量成本。超出門檻時才試嵌入式 ANN；多程序、更新速率或過濾能力成為主要限制時，以本機 Qdrant 作選用對照。
檔案　benchmarks/collection_scale/、build/index-retrieval/、若證據支持採用則在 src/documa/search/ 與對應 tests/ 增加選用實作。
步驟　固定同模型與相同向量、距離、K、範圍。測不同規模、過濾通過率、併發、查詢 p95、匯入與增量耗時、索引體積與記憶體。用精確向量校驗 ANN Recall@10，再用原文標註校驗證據品質。外部服務比較只使用明確允許的環境與資料。
輸出　實測交叉點、採用或暫緩決定、量測條件、可回到精確搜尋的設定。若跑 Qdrant 對照，在相同的證據輸出條件下報告延遲比和召回差，依規格的 1.25 倍和 2 個百分點判定試行目標。
測試　跑至少 10k、100k 區塊和不同過濾範圍。若啟用 ANN，追加查詢、切代、刪除後立即搜尋及無後端時回退測試。
DoD　A5 的證據與決策齊備。只有通過 A5 全部採用條件的後端才列為候選能力。
~~~

## Stage 5｜完成整合、回歸與邊界驗收

前置條件為詞彙改進可實測，語意與 ANN 的範圍已有階段決策。風險為契約快照漏比較、平台差異或同時執行負載造成假性回歸。可個別停用改進路徑並重跑對應基準。

~~~text
Codex Instructions
貼用方式　將本區塊貼到 Documa 根目錄的 Codex。
範圍　驗收 technical-spec.md 的 A0–A6。詞彙能力須過 A1、A2、A3、A6，語意及 ANN 依前階段決策分別列出採用、未過門檻或未觸發。
檔案　tests/test_collection_index.py、tests/test_collection_incremental.py、tests/test_collection_hybrid.py、tests/test_search_metadata_filters.py、tests/test_citation_fragments.py、tests/test_interfaces_and_cli.py、tests/test_stage6_tool_interfaces.py、benchmarks/。
步驟　為 CLI、Python、MCP 與 function calling 實跑舊資料、續讀、空查詢、表格／公式引用、條件極窄、跨集合、重建損毀、並行更新和舊游標。優先重用既有測試，僅補漏掉的回歸。清楚區分測試與隔離效能量測。驗證 Windows 與專案支援的可攜環境。
輸出　品質矩陣、環境版本、全套測試及隔離回放回條、未支持組合與回滾證據。
測試　執行完整 pytest、Ruff、documa doctor、PCB／雙語回放及規模基準。依現有環境取得 Windows 和 Linux 證據，必要層級缺少環境時明示。
DoD　所有交付功能通過適用門檻。必要來源、效能或相容性驗證未過時標明阻礙並修正後再重跑。
~~~

## Stage 6｜更新文件並交付驗收證據

前置條件為 Stage 5 的實跑資料。風險為把試點寫成預設功能或將局部跑分寫成效能承諾。可透過既有相容索引或關閉檢索器回退，文件應交代對應方式。

~~~text
Codex Instructions
貼用方式　將本區塊貼到 Documa 根目錄的 Codex。
範圍　寫清楚已實作能力、如何建置、怎麼確認運作、怎麼回退，以及仍待量測的門檻。
檔案　docs/documa/collection-retrievers.md、對應的單文件搜尋文件、docs/spec/index-retrieval/implementation-evidence.md、必要時依專案 Devnote 流程更新 DEVNOTE.md。
步驟　使用實際 CLI/MCP 所支援的參數寫範例，附舊版索引、故障恢復、選用模型與規模資料。核對白話說明和程式輸出。若選用後端未採用，寫入量測決策。說明原文回讀及引用的驗證方法。
輸出　使用文件、回滾／升級步驟、可重跑的證據檔與驗收矩陣。引用實跑數據並列硬體、語料、查詢限制與量測邊界。
測試　執行 scripts/verify_current_documentation.py、git diff --check；對文件列出的每個新增命令做 smoke。檢查路徑與連結可用。
DoD　能由新接手者重跑基準、辨識目前索引世代、驗證引用並回退。不帶入任何未實測的效能保證。
~~~
