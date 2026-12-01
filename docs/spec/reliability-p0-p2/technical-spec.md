# 規格整理 v 1.2.0

## 技術規格文件

Documa P0／P1／P2 修改規格｜2026-12-01｜附件基準 `a40469484205ef8b0cddee96ee08e59cfa4a5962`｜本機對照 `9d6e411`

[非技術規格](nontechnical-spec.md) · [Codex 分階段開發計畫](codex-development-plan.md)

### 背景、目標與範圍

這份規格整合附件《Documa 最新 `main` 唯讀架構與產品審查》的「結構性問題」「已確認問題」和「優先 backlog」。P0 目前 0 項，P1 共七項，P2 共九項。項目編號供實作、測試和發行證據共用。附件中的產品重定位、全新通用 IR、跨文件關係擴張和宿主生成文字屬另案決策。Documa 延續文件理解套件定位，涵蓋既有文件、技能和儲存庫工具。

主要使用者是需要穩定查找並核對原文的開發者與宿主代理、需從實際套件驗證發行品質的維護者，以及提供解析器或檢索擴充的整合者。支援面沿用 Python、CLI、MCP 和 function calling。資料維持本機優先，`DocumentIR` 保持 parser-neutral，原文與正規化文字分存，結構化輸出採 UTF-8。功能透過既有套件和入口交付。

這是套件與命令工具規格。圖形介面、工作台資訊架構、預覽、等比縮放、介面事件和 LLM Streaming 均無適用功能。現有 `max_response_tokens`、續讀 cursor 和單次結構化回應是這次變更的相容性契約。附件列出的 Python 3.10–3.12 支援與可交付 wheel 組合各用一張表驗證。

### 研究與證據

| 日期與基準 | 查核結果 | 規格影響 |
| --- | --- | --- |
| 2026-12-01，公開 Actions `45469397653` | 公開工作流程清單最新的 `main` push CI 指向 `a404694`，結論為 `failure`。3.11／3.12 test job 與 quality 失敗來自附件的 job 摘要。這次查核取得 run 結論，未取得完整 job stack trace。 | 以「已知紅燈、各 job 根因待重現」立案。 [Actions run](https://github.com/AllanYiin/Documa/actions/runs/45469397653) |
| 2026-12-01，本機 `9d6e411` | `git diff --stat a404694 HEAD` 只有四個文件。Windows CPython 3.10.10 強制從 `src` 載入，41 項定向測試通過。同環境獨立重現 `test_search_uses_hierarchical_route_sidecar_for_large_outline` 的 `KeyError: 'branch_id'`，此症狀亦見先前 Code Graph 驗收。 | 納入 P1-01，分開記錄本機重現及 Linux CI 根因。 [本機回歸案例](../../../tests/test_p1_p2_retrieval.py#L259) · [既有驗收](../codegraph-development-plan.md#L385) |
| 2026-12-01，GitHub Docs | GitHub 依規則檢查狀態，略過或中立也可能被平台視為符合要求。 | 設固定名稱的彙總檢查，只在所有預期 job 明確成功時回報成功。 [GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) |
| 2026-12-01，Docling 官方文件和原始碼 | `DocumentConverter` 提供格式選項，外部模型擴充需要明確啟用。 | 借鏡格式選擇、延遲載入和外部擴充啟用。 [Plugins](https://docling-project.github.io/docling/concepts/plugins/) · [Converter 原始碼](https://github.com/docling-project/docling/blob/main/docling/document_converter.py) |
| 2026-12-01，Unstructured 官方套件 | 將文件分割成結構元素，格式所需依賴可分開選裝。 | 區分基本安裝、選裝相依和原生安裝驗證，保留 Documa 的來源位置與回應預算。 [Unstructured README](https://github.com/Unstructured-IO/unstructured/blob/main/README.md#quick-start) |

本次測試證明本機的特定結果。Linux 3.11／3.12、完整品質與發行矩陣是後續實作的驗收工作。附件建議的 85%／90% 和本規格新增的效能、容量門檻是預定驗收值，基線必須由 Stage 0 或各指標首次可比較執行產生。

### 優先級與追溯

| 編號 | 附件項目 | 現況與修改決策 | 階段 |
| --- | --- | --- | --- |
| P0-00 | 已確認的安全、資料毀損或核心不可用事件 | 附件無實證。若在開發發現符合定義的事件，以獨立事件記錄受影響版本、重現、修復及回歸，暫停該發行候選。 | 0、8 |
| P1-01 | `main` 紅燈，3.11／3.12 失敗 | 重現並修復各 job 根因，補上已確認的 `branch_id` 回歸及同提交合併、發行檢查。 | 0、1 |
| P1-02 | Coverage 基線與 changed-lines 檢查 | CI 已裝 `pytest-cov`。補報告、比較基準和可重跑門檻。 | 1、8 |
| P1-03 | 單一 `ToolSpec` | 現行工具、schema、MCP、CLI 分別維護。統一契約來源，分批接上既有入口。 | 2 |
| P1-04 | 原生 release artifact matrix | 已有 Linux wheel workflow、Windows／Linux 交付組合和驗證腳本。把實際交付物驗證設為 release gate。 | 1、8 |
| P1-05 | 通用 metadata 過濾 | 兩條文件搜尋路徑都有部分中繼資料。統一型別及比對規則，補齊衍生索引欄位。 | 4 |
| P1-06 | Evidence／Freshness Receipt | 文件引用目前驗證區塊和來源位置。Code Graph 已查雜湊，ContextIR 也有來源驗證。抽出共用回條語意，先接文件與 Code Graph。 | 3 |
| P1-07 | 架構依賴邊界 | 依現有模組劃責任圖。只抽離實際共用契約，新增依賴測試。 | 2、8 |
| P2-01 | Adapter registry 與 lazy factories | 有集中式 `adapter_for_source`。以延遲載入描述接手 dispatch，保留 provider 預設與錯誤語意。 | 5 |
| P2-02 | HTTP／Google Drive 條件式重用與增量更新 | 現行每次物化來源。新增可關閉的重驗和衍生結果重用。 | 5 |
| P2-03 | 可插拔混合檢索 | 沿用 lexical 及本機既有路由。加入選用候選來源和可驗證的合併排序。 | 7 |
| P2-04 | Code Graph 儲存拆層與 migrations | `store.py` 混合儲存、同步和解析。現有查詢會拒絕 schema 版本不符。補安全升級，令寫入路徑也提早拒絕未來版本。 | 6 |
| P2-05 | 批次 claim 證據與舊引用重驗 | 在共同回條上新增單獨工具，保留舊 `verify_citations` 行為。 | 6 |
| P2-06 | 大型 collection 基準 | 以固定種子量測 1k／10k／100k。 | 7、8 |
| P2-07 | Architecture 文件漂移 | 現行文件仍含 Stage 0 的 MCP 非目標，也列出已實作的 MCP。拆出現況與歷史並檢查連結和介面。 | 9 |
| P2-08 | Dependency policy | 套件依賴多為下界。增加可安裝最低組、最新版組、經測試約束和 SBOM。 | 1、8 |
| P2-09 | Quality benchmark 為觀察項 | 現行 quality job 使用 `continue-on-error`。建立穩定案例強制檢查與新指標觀察期。 | 8 |

現況參照放在各修改契約中。P2-08、P2-09 來自附件問題主表，兩項皆有獨立驗收。附件的跨領域錯誤分類與預算控制納入 P1-03／P1-07 的共用規則。

### 專案目錄與模組邊界

```text
src/documa/
  core/                  IR、共同錯誤、查詢與證據契約
  adapters/              文件解析 dispatch 與 factory
  sources.py             來源物化的現行入口
  collections/           文件集合、SQLite/FTS 與過濾
  context/               文件、技能、儲存庫轉接與多來源組裝
  codegraph/             程式碼檢索與圖譜儲存
  skills/                授權技能來源與衍生索引
  interfaces/            ToolSpec、Python tool、MCP、function schema 及引用
  cli.py                 既有命令列入口
  quality/               指標、benchmark、doctor
.github/workflows/       合併、矩陣、發行檢查
scripts/                 產物檢查、驗證與可重跑工具
schema/                  已提交的結構契約和生成輸出
tests/                   契約、回歸和可分發 fixtures
fixtures/、benchmarks/    品質基準、生成器與量測
docs/documa/、docs/spec/  現行操作契約與變更規格
```

![Documa 模組、證據與交付流程](architecture.svg)

核心層沿用 `documa.core`，採小寫 `snake_case`，檔名對應責任。`core` 依賴標準庫及既有底層契約，不依賴 domain、介面或第三方 parser。文件域由現有 core/document pipeline、adapters、collections 等實作。`adapters`、`sources`、`codegraph`、`skills` 透過 core 型別互通。組合邏輯落在既有 `context` 或介面服務，允許文件域經正式 source/adapter 入口取資料。`interfaces` 和 CLI 依賴共用契約與公開服務；`ToolSpec` 留在介面層。依賴測試解析 AST 的絕對匯入和相對匯入（含 `TYPE_CHECKING`）。對既有例外逐條列出模組、理由、負責人及移除階段，基準只可縮減，新增違規與跨域循環立即失敗。舊 import path 需要移動時保留原址轉接、可調用簽名及回歸測試。 [現行架構](../../documa/architecture.md) · [Context 轉接](../../../src/documa/context/adapters.py)

### P1 修改契約與驗收

#### P1-01、P1-02、P1-04｜CI、覆蓋率與安裝檢查

1. 以 `a404694` 和修正版各跑 Linux CPython 3.10／3.11／3.12。記錄 OS、SHA、Python、依賴解析結果、失敗測試或步驟、JUnit 和 traceback。若需比對前一個綠版，用同一依賴組重跑 `fea2724`。`branch_id` 回歸保留原測試所驗的語意，即 debug 裡每個命中有可對回階層路由的分支 ID。若 default 預算會縮減 debug 結果，同時測定完整 debug、預算內縮減及不足時的既有行為。更正範圍由重現決定。全部 job 保留 schema、plugin manifest／ZIP、pytest、doctor，token economy 使用既有檢查命令。
2. 新增穩定名稱的 `documa-ci-required` 彙總 job，檢查三版本 test、現有 token gate 及後續強制 quality job。預期 job 缺席、取消、略過或證據 SHA 不符即失敗。發行候選驗證同一 SHA 的 required checks 和 artifact evidence。分支保護規則須由有權者啟用並用測試 PR 或等價設定證據確認，此設定狀態可獨立記為 `pending`，release-ready 在確認前不成立。
3. 做兩個乾淨 CI run 的 coverage 觀察基線，Linux 三版本產 `coverage.xml`（line＋branch）、PR 摘要及 SHA。CPython 3.12 作比較基準，對 PR merge-base diff 中實際可執行的新增／修改行計算命中百分比，依 coverage 資料排除註解、刪除及不可執行行。無可執行改動記 `not_applicable`，缺 coverage/merge-base 視為驗證缺失。強制門檻為 changed-lines ≥85%、IR／共用錯誤／公開工具契約／儲存遷移的相關 Python 模組合計 branch ≥90%。鎖定檔案清單、以原始分支計數加總，缺測量資料視為失敗。未達標先補對應失敗路徑並記錄缺口，再啟用正式 gate。
4. 初始預建 wheel 必測矩陣沿用現有宣告：Windows x64 cp310、Linux x86_64／ARM64 cp310／cp311／cp312 共七組。Windows 3.11／3.12 和 macOS 的預建 wheel 狀態標為「未提供」，原生建置支援須有 runner 實測才能列為支援。Office/PDF 獨立原生元件的 CI 不等同 Documa 整包的交付證據。每個宣告組用全新 venv 從 checkout 外裝實際候選 wheel，核對 wheel/tag/產物 SHA、模組路徑與原生架構、三個原生模組和 LingXi 資產雜湊，跑 `pip check`、`documa doctor`、文件 parse→search→read→cite、MCP stdio smoke 與相應核心測試。從候選 sdist 另建 wheel 並做安裝 smoke，包含打包資產。封存同 SHA 的 manifest、測試報告和失敗證據。

驗收用同一候選 SHA 的成功證據，並加入故障注入的彙總檢查測試（例如少一組 ABI、安裝載入原始碼、錯候選 SHA、無 coverage 或 PR 缺預期 Python job）。 [CI](../../../.github/workflows/ci.yml) · [Linux wheels](../../../.github/workflows/linux-wheels.yml) · [Release verifier](../../../scripts/verify_release_artifacts.py) · [Installed smoke](../../../scripts/smoke_installed_release.py)

#### P1-03、P1-07｜工具契約與依賴檢查

`ToolSpec` 定義 `name`、`description`、typed `input`／`output`、`handler`、`profiles`、Python binding 和 `cli_mapping`。共用宣告提供 required、nullable、defaults、型別／enum、輸出與錯誤；輸入正規化後進入同一 handler。MCP 探索／呼叫共用 profile allow-list，保留 stdio 格式及 Windows watchdog；OpenAI strict 投影處理額外屬性和 required nullable；CLI 保留既有命令、flags、aliases、說明與 exit codes。原來未分配 CLI 的工具可標 `cli_mapping=None`，現有 CLI-only 操作可繼續由 CLI 管理。輸出等價依工具語意比較，CLI 正文和 tool transport envelope 按各自契約保留。

Stage 0 先為所有已公開工具保存名稱、順序、input/output schema、有效值與錯誤、profile 清單、預設與 transport snapshot。Stage 2 逐工具替換，以舊匯出函式 `documa_tool_schemas`、`openai_tool_schemas`、`create_mcp_server`、`call_documa_tool` 及既有命令做比較。每個工具只有一處定義欄位規則，各 transport 投影應有表格及契約測試。基準包含 `agent`／`advanced`／`admin`、無參數、null／空值、未知工具、錯誤訊息、ASCII/Unicode 與嚴格型別；既有回覆含文字預算時測實際序列化結果。建築測試要以違規 fixture 證明能偵測 import 和循環。 [工具執行](../../../src/documa/interfaces/tools.py) · [公開 schema](../../../src/documa/interfaces/tool_schemas.py) · [MCP](../../../src/documa/interfaces/mcp_server.py) · [CLI](../../../src/documa/cli.py)

#### P1-06｜Evidence／Freshness Receipt

文件沿用 `(document_id, block_id)`、既有 `chunk_id`、來源頁碼或結構位置。Code Graph 沿用 `workspace_id`、既有 evidence ID、檔案相對路徑和行範圍，歷史引用再帶 resolved commit。原始檔和 Git 物件是來源事實，DocumentIR／SQLite 代表建立時的證據，索引清冊描述已發布的衍生資料。`source_digest` 記來自索引快照的 SHA-256 原始 bytes，`observed_source_digest` 是本次可核對到的原始來源 SHA-256。`index_digest` 以版本化的 canonical manifest 算出，含 schema、來源清冊、範圍、解析器／設定版本和穩定排序，排除時間戳、絕對路徑與 SQLite WAL。`content_digest` 綁引用的原文 Unicode 區段，明載 UTF-8 編碼或 Git 原始證據種類。缺歷史來源雜湊的舊資料保留可讀，回條為 `unknown` 並附可執行原因。

```json
{
  "receipt_version": 1,
  "source_kind": "document",
  "source_id": "doc-123",
  "evidence_id": "block-24",
  "locator": {"kind": "page", "page": 4},
  "source_digest": "sha256:<hex>",
  "observed_source_digest": "sha256:<hex>",
  "content_digest": "sha256:<hex>",
  "index_digest": "sha256:<hex>",
  "schema_version": "0.2",
  "generated_at": "2026-12-01T00:00:00Z",
  "checked_at": "2026-12-01T00:10:00Z",
  "verification_state": "fresh",
  "stale_reason": null
}
```

`fresh` 表示已核對預期來源或固定 commit、證據位置／文字及索引身分一致。`stale` 表示可確認不一致，原因例 `source_changed`、`evidence_changed`、`index_changed`。`unknown` 表示來源不可取得、打開失敗、缺舊快照或無權重驗。`missing` 只用在已確認來源或引用不存在。使用 `stale_reason` 存機器可辨識字串，非 `fresh` 必填。整體索引已換代時，回條可透過原文雜湊和定位重驗這一項證據，讓 P2-05 分辨「索引更新但證據仍有效」與「引用真的過期」。對目前工作樹和固定 Git commit 分開驗證，已刪除於工作樹的舊行仍可由可用 Git 物件核對。

在支援的 read/cite 路徑新增可選 `include_evidence_receipt`，未指定時回應形狀維持現有契約。啟用後，單筆放 `evidence_receipt`，批次放在相應 item。單一接收端要能在文件讀取、引用和 Code Graph 證據取得一致欄位。遠端 proof 用已授權的重驗結果，單純重讀舊 IR 不會把來源升為 `fresh`；一般 read/cite 不開啟額外網路。回條納入整個回傳預算，放不下時使用既有續讀或預算錯誤路徑，保留每筆已回傳證據的查核狀態。 [現有引用](../../../src/documa/interfaces/citation.py) · [Code Graph evidence read](../../../src/documa/codegraph/service.py#L516)

驗收涵蓋同來源不變、來源改一字、位置移動、只重建索引、多檔圖譜非引用檔改動、固定 Git 歷史、本機檔案消失、遠端未重驗、無法讀取、舊 IR 缺雜湊和一次操作中來源變更。收據的時間不同不能令來源／索引摘要變動。

#### P1-05｜文件搜尋 metadata predicate

`documa_search_blocks`、`documa_search_collection` 及其既有 Python／CLI 接面新增可選 `filters`（CLI `--filters-json`）。沿用 query、`any_of`、原來的頁面／範圍參數，既有篩選條件和新條件取交集。初版採結構化物件，外層一層 AND，每個集合欄位內為 OR；不接受 expression 或自訂運算。嚴格拒絕未知鍵、空陣列、無效 enum、反向範圍、布林充當數字、無效語言或非有限數值。實作統一正規化後再建立參數化查詢。

| 欄位 | 型別與比對 |
| --- | --- |
| `page` | `{min, max}` 至少一端，各端須為一以上的整數，包含端點。命中任一有真實頁碼的頁面。章節或投影片的結構編號在這個欄位不算頁碼，仍可透過原有位置讀取。 |
| `block_type` | IR enum 陣列，依現有序列化值比對。 |
| `doc_region` | 既有 region enum 陣列，由單文件與 collection 的同一規則產生。 |
| `min_confidence` | 0 至 1 的閉區間。只有已記錄且可規範化的同類信心值可比對。 |
| `language` | 文件既有的語言標籤陣列，大小寫正規化後精確比對。缺欄位者不命中此條件。 |
| `ocr` | `true` 匹配有 OCR 來源的區塊，`false` 匹配已知非 OCR，未知來源永不猜測。 |

兩條路徑都在候選排序的限制筆數及分頁之前過濾。Collection 衍生資料採可重建版本，缺欄位的舊索引回傳過期及重建方式。單文件可用原 IR 評估，也可用已驗證同版索引。無 `filters` 或為 `null` 時沿用既有路徑；空物件等價於無條件。Cursor 綁規範化條件及索引世代，有變動要重新搜尋。驗收以共用 fixture 比對兩入口的命中集合、未知欄位、各欄位及組合、空結果、跨頁、中文、含 Unicode 引號、分頁不中斷。固定 fixture 和 runner，暖機後以同一 query 集各 30 次交錯量測相同命中集，過濾方案 p95 ≤ 舊路徑 p95 × 1.10 或增加 ≤ 5 ms，取較寬容上限，並報觀察值。無 filter 亦套用同一退化上限。 [查詢語意](../../../src/documa/core/query.py) · [Collection 搜尋](../../../src/documa/collections/sqlite_index.py#L594)

### P2 修改契約與驗收

#### P2-01｜解析器 registry

新增 `AdapterSpec(id, api_version, capabilities, suffixes, media_types, provider, priority, factory)`。既有 `adapter_for_source` 仍是入口，內建 adapter 以 lazy factory 登記。先套用既有格式及明確 provider 規則，對仍可選擇的候選在同 trust 層依明確媒體型別、suffix 和 priority 判定；同分歧義和重複 `id` 明確報錯。維持現在 PDF／Office `auto` 的 Rust-first、限定可回退錯誤，以及特殊格式的既有錯誤。外部擴充透過 `importlib.metadata` entry-point group `documa.source_adapters`，須由本機設定允許的 distribution＋entry point 啟用，且 input 只可選已允許的 `id`。明確允許後才讀取擴充程式，預設不得覆蓋已匹配的內建格式／provider。外部擴充可由設定停用與清除，安裝和移除由套件管理處理。

驗收以獨立安裝的玩具擴充辨識一種新格式，覆蓋重複 ID、同 priority、版本不合、factory 失敗、第三方不啟用時不載入、未用格式無重型模組載入。內建格式和 provider 跑與重構前相同的資料，比對 DocumentIR 與錯誤。核心或預設操作不用新增第三方依賴。 [現行 adapter dispatch](../../../src/documa/adapters/registry.py)

#### P2-02｜遠端來源條件式重用

以既有 `materialize_source` 及受控下載流程實作。支援 `off`（預設）、`metadata`、`payload` 三種本機設定。`metadata` 只保存消毒來源識別、授權隔離識別、validator、內容雜湊和已存在衍生檔指標；需有相符且完整的衍生檔才能在 304 略過下載和解析。`payload` 另外允許持久保存原始 bytes；使用同 scope 下依內容 SHA-256 的物件，舊產物校驗完成才可重用。各模式都沿用現有 HTTPS／redirect、目的地驗證、授權限制與下載資源限額。

在同一安全授權範圍與最終表示身分下重驗。HTTP 優先送 ETag，無 ETag 時再用 Last-Modified；Drive 以授權下的 file ID 搭配穩定 revision/version，只有 `modifiedTime` 時仍須確認可用驗證條件或退回讀取。授權分區由本機可信宿主提供，無穩定代表值時停用跨請求重用。`no-store` 不寫持久記錄，`Vary` 的表示差異不得共用。傳輸失敗、驗證拒絕、401／403 或缺衍生檔，不得宣告現有結果 `fresh`。304 遇到缺失衍生物或對不到權限時重新取得可驗證 bytes。無可信 validator 時容許重下載，若 bytes 雜湊和 parser/settings 相同則可略過解析。OAuth 續期由宿主處理。

儲存鍵須隔離租戶／授權、來源身分及表示差異，衍生物再綁 parser、選項、schema。持久記錄只用不含秘密的 opaque key，日誌／IR／receipt 不保存授權 header、完整簽章查詢或原始 payload。寫入採短暫 staging、雜湊驗證和互斥發布。首次啟用建議預設 7 天 / 1 GiB 每個本機 store，兩者可配置；過期記錄視作 miss，按 scope 清除卸載內容與無主物件。清除後重新匯入可建立新記錄。網路或程序中斷時仍可保留舊衍生檔供明確歷史讀取。

驗收以本機合成 HTTP／Drive fake server 模擬成功 304／授權 metadata 未變更，第二次來源 payload 下載 0 bytes 且 parser 呼叫 0 次；另外覆蓋異動、無 validator、失敗重試、no-store、切換帳號、不持久保存原檔、部分下載、並行清除／寫入。只改 A 不逐出無關 B；`off` 模式走原流程且沒有快取讀寫。 [現有來源物化](../../../src/documa/sources.py) · [使用文件](../../documa/remote-pdf.md)

#### P2-03｜選用的混合檢索

在候選來源邊界定義 `Retriever.retrieve(request) -> Iterable[RetrievalCandidate]`。候選至少含 `document_id`、`block_id`、index generation 和 source ID。外部 provider 明確設定啟用，候選只使用授權 collection 快照，不接受 provider 回傳的文字或引用為證據。Documa 用原 IR 檢查候選與 filters、去重、排序、取原文和引用；空白或未知候選忽略並加計數。候選融合初版採 reciprocal rank fusion，`k=60`、每一路候選最多 100、各路等權重，穩定同分規則為 lexical rank 優先再以 `document_id`／`block_id` 排序；未安裝或未啟用維持既有預設排序。選用 provider 受設定上限和 deadline，初始外部時間預算 1 秒，錯誤或逾時可用 lexical fallback，另給結構化原因；取消不保留半頁新結果。外送資料的 provider 必須由宿主明確設定及授權，預設不執行 embedding 或網路呼叫。

驗收以假 provider 在不更動 core 的情況接入，量測中英文固定集 Recall@k 和引用 round trip，證明可增加同義搜尋案例及不破壞既有 lexical baseline。涵蓋未知／過期 block、跨 collection、重複候選、結果預算、逾時，並檢查停用時的排序和輸出快照。 [現有 collection ranking](../../../src/documa/collections/sqlite_index.py#L550)

#### P2-04｜Code Graph 持久化與遷移

沿用 `store.py` 作公開相容層，把 SQLite 連線／version、repository 讀寫、同步與查詢分到 `schema/migrations.py`、`repository.py`、`sync_state.py`、`query_store.py` 或現有相同責任模組。授權 workspace/source root、路徑、locking、graph evidence ID 與既有代數保留在原來的公開語意。現在 schema v1 是 fixture 基準。第一次需要改資料走 v1→v2；若拆層本身不需改 DDL，用同版資料驗證及真實遷移 fixture 驗證首次升版。既有 v1 fixture 保持可重建。

讀寫在打開時先判定版本，再做 DDL、WAL 設定或交易寫入；較新版本統一拒絕且資料不變。可遷移版本在既有 workspace 鎖下重查，使用 SQLite 備份／暫存副本或單交易，轉換與檢查成功後才提交 schema 版本和索引世代。讀者看見前一或新完整快照。失敗保持舊快照、可重試；資料較舊但無版本路徑時提供明確受控重建。回滾使用遷移前備份或來源重建，並核對 workspace 識別和備份雜湊。清除索引沿用 `clear_code_graph` 的操作範圍，重開時由來源重建。

驗收覆蓋 N-1→N、同版 no-op、future-schema 讀／寫拒絕不碰原檔、同步一半中斷、同時讀與寫、一致 ID 和 SQLite 完整性、回復舊快照及乾淨全量重建比對。 [現行 Code Graph store](../../../src/documa/codegraph/store.py) · [使用契約](../../documa/code-graph.md)

#### P2-05｜Claim 證據批次重驗

新增 `documa_verify_evidence`，接到 `ToolSpec`，由 `advanced`／`admin` profile 先提供。請求是 `items`（1 至 50），每項有呼叫方提供的非空 `claim_id` 和 1 至 20 個既有 evidence refs／receipts。整批上限 200 refs。依輸入順序回 `claim_id`、`evidence_state`（`valid`、`stale`、`unknown`、`missing`、`mixed`）和逐筆 `verification_state`、`reason`、ref。先查證舊 receipt 所指快照，再以同一來源的新快照精確比對位置與原文。若整份來源或索引已換代，但引用位置及原文仍一致，舊 receipt 保留原世代，回覆這一筆可核對且記錄世代變更。移位、引用文字變更或定位歧義則個別列明。格式不合法時回請求層錯誤；有效批次的一筆不存在不影響其他項。重複 `claim_id` 拒絕，合法重複 ref 可共用同一查驗結果並保持原回傳位置。

核對內容是引用有效性，宿主自行判斷這些證據是否足以支持論述。資料與結果只在請求生命週期保留，呼叫方可保存回條。重新送出同一引用可取得新狀態。測試覆蓋引用來源精準失效、同一批新舊混合、不相關檔案更新、已刪除來源、Git 歷史和遠端未知，及未啟用新工具時舊 `verify_citations` 快照。 [現有引用驗證](../../../src/documa/interfaces/citation.py#L295)

#### P2-06、P2-08、P2-09｜規模、依賴與品質

| 項目 | 修改規格 | 驗收 |
| --- | --- | --- |
| 規模 | 固定生成器版本、種子、1k／10k／100k 文件、中英文配比、單檔大小與重複詞比例。每組測冷啟首次 ingest、暖機後固定 30 題搜尋各 5 次、1% 新增／更新／刪除和磁碟體積。記錄 CPU、OS、Python、SQLite、commit、參數、記憶體峰值和 wall time，輸出 JSON／可讀表格。 | 報 ingest docs/s、p50/p95、DB/sidecar bytes、增量耗時及成功計數。更新後抽樣等同乾淨全量索引。首次三組產出基線。後續在同 runner／資料上以三次獨立重複的中位數比較，p95 或體積增幅超過 15% 要附比較報告，待維護者決定下次基線。100k 在定期或手動工作執行，小規模可跑 PR smoke。 |
| 依賴 | 每版輸出逐 Python／平台及 extras profile 的已測試 constraints、解析快照和含原生 components 的 SBOM。CI 獨立跑可滿足宣告下界的 minimum-deps 與無舊 constraints 的 latest-deps，記錄共用、文件、MCP、原生和 `code` extra 狀態。 | 3.10–3.12 的兩組 `pip check` 和 core smoke 成功。宣告下界互斥或無對應平台須列明 resolver 證據並修正 metadata／constraints。以 exact wheel、對應 constraints 和可用 wheelhouse 在無網路環境定向重跑，核對相依版本與產物 SHA。 |
| 品質 | 以可分享、固定 SHA gold 量測 heading／閱讀序／引用位置、Recall@k、stale detection、回應長度與語種／格式切片。重用 readiness 和 quality harness，另建 stable gate／observational 清單。 | 每個 stable fixture 對應明確 floor：引用位置／原文往返及已知過期辨識 100%，heading、reading order 和各已啟用切片 Recall@5 ≥0.85。已啟用的 stable 指標不得低於該 fixture 固定基線（浮點誤差容差 0.001）。樣本曾失敗或不穩定者列觀察項及原因。升為 hard gate 前要有重複三次結果和核對差異；缺 stable fixture、未產出分數或分數低於門檻皆失敗。上傳 fixture ID、gold／actual 差異和摘要。 |

門檻為本次規格設定，既有 9/18 PDF 品質歷史與新 clean baseline 以各自執行結果呈現。觀察組的波動仍會在 CI 顯示，穩定組的測試需用刻意造成的閱讀序或引用失效驗證阻擋確實生效。 [現有 benchmark](../../../src/documa/quality/benchmark.py) · [依賴宣告](../../../pyproject.toml)

#### P2-07｜現況架構文件

新增 `docs/documa/architecture-current.md`，列明支援 Python、wheel、現行 Python／CLI／MCP／function calling、三個領域及非目標。`architecture.md` 保留既有連結和歷史章節入口，將早期 Stage 0 說法明確標歷史，README／安裝說明導向現況。需要決策紀錄時附變更版本、理由和受影響使用者，不新增強制的歷史搬遷。CI 檢查現況 marker、相對連結、公開介面清單和安裝矩陣是否一致，以刻意變造一個介面或壞連結測試會失敗。獨立原生模組的文件只在需要澄清整包與元件支援差異時引用。 [現行架構](../../documa/architecture.md) · [README](../../../README.md)

### 對外介面、狀態、持久化及恢復

| 物件／操作 | 建立／讀取 | 更新／清除或保留 | 狀態與存放 |
| --- | --- | --- | --- |
| Evidence Receipt | 讀／引用時由可信快照產生，可隨工具結果送回；無須建立額外資料表。 | 同一 ref 重驗產新回條，歷史由呼叫方持有；刪除衍生索引沿現有工具與 scope。 | `fresh`／`stale`／`unknown`／`missing`；舊回條是過去觀察，不會覆寫。 |
| Filters／候選 | 同步查詢輸入和暫存候選，cursor 綁規則與快照。 | 改條件重新查詢；清除 cursor 從第一頁開始，請求完成釋放。 | 未指定／合法／非法；候選移除計數只入觀測。 |
| Adapter／retriever 啟用 | 由本機設定登記、讀取允許清單。 | 更新設定新建 registry snapshot；停用令新請求不選用，執行中使用已取用的快照。 | `disabled`／`available`／`failed`；失敗原因在單次請求與診斷。 |
| 遠端來源快取與衍生物 | 受控匯入建立鍵與驗證後指標，讀取時重驗來源。 | 來源或解析設定變動時更新對應收據，操作終止清理暫存，過期／配額／明確清除移除可刪內容。 | `off`／`miss`／`revalidating`／`hit`／`stale`／`failed`；檔案與 metadata 交易式發布。 |
| Collection／Code Graph 快照 | 走既有 build/sync；開始查詢取目前已發布快照。 | 更新以事務提交新世代，清除既有衍生資料需符合原操作授權；可從來源重建。 | `ready`／`stale`／`building`／`failed`；舊資料維持可辨識。 |
| Checks／發行候選 | 以 SHA、平台、依賴組和產物 SHA 登錄。 | 重新跑保留分開 attempt。同 SHA 的較新 attempt 必須滿足完整矩陣，保存日前依 CI artifact retention 到期。 | `pending`／`running`／`passed`／`failed`／`cancelled`；取消可重跑。只有 `passed` 可用於放行。 |

查詢、重驗和遠端匯入由既有同步入口觸發。既有 Code Graph watch／CI jobs 沿用背景執行機制，遠端初版只在請求觸發重驗。可重試的 I/O 用原動作重新執行並清理暫存；無效輸入、權限拒絕及未支援版本需要修正原因。若已發布，重跑同一輸入應為 no-op 或產生相同穩定 ID。日誌只傳事件、計數、代碼、時間、遮罩識別；CI check summary、CLI JSON／stderr 或工具 warning 回傳完成、過期／待核對與錯誤。試評以可分享範例，避免發行報告收錄私人原文和完整來源網址。

Python 保留現行 typed error 入口和例外邊界；CLI 保留各命令的退出慣例，MCP／function 回現有 structured error envelope。新增情境以現有錯誤模型承載穩定 `code`、`message`、`suggested_action`。對無效 filter、來源雜湊不符、過期 cursor、過新資料版本、provider 不可用，分別能給修正條件、重建或停用動作。既有錯誤代碼持續適用。附輸入長度上限、綁定參數、隔離 scope、合理計時與不保存祕密；不以通用 `except` 隱藏解析或遷移錯誤。

### 交付驗收、測試邊界與未決事項

| 測試層 | 放行要件 |
| --- | --- |
| CI／安裝 | P1-01 到 P1-04、P2-08 的候選 SHA、Python/platform、依賴及已安裝產物證據齊備，required checks 生效。任何 P0 都用獨立關閉證據處理。 |
| 公開契約 | P1-03、P1-05、P1-06、P1-07、P2-01、P2-03、P2-05 用基準 snapshot＋新輸入 fixture 驗證，特別核對舊 schema、錯誤、呼叫方式和停用行為。 |
| 一致性 | P2-02、P2-04 的重試、取消、並行、越權隔離、新舊快照、隱私模式與回滾以固定合成資料重跑。 |
| 品質與文件 | P2-06、P2-07、P2-09 產出可比較指標、已知觀察差異、文件一致性和能阻擋失敗的測試證據。 |

```gherkin
Scenario: 引用來源在索引之後被改動
  Given 文件與程式碼各有可核對的引用回條
  When 只改動文件引用的原文並重驗兩筆
  Then 文件引用為 stale 且指出 source_changed 或 evidence_changed
  And 程式碼引用仍為 fresh

Scenario: 已啟用重用的遠端來源回傳 304
  Given 同授權範圍的衍生物已完整發布
  When 來源重驗成功且表示未變更
  Then 第二次匯入的來源內容下載和解析次數皆為 0
  And 產生可辨識為重新核對的狀態

Scenario: 舊版程式遇到未來圖譜資料版本
  Given 現有 workspace 的資料版本大於程式支援版本
  When 以讀取或同步入口開啟
  Then 回傳可行動的版本錯誤且資料雜湊與版本不變
```

已驗證的是現況證據、附件項目對照及規格交付。正式修改須在擁有 Linux 3.11／3.12、矩陣 runner、完整工作日誌和合併設定權限的實作環境重跑。若 CI 或品質基準仍失敗，保留候選證據並繼續隔離各自根因。原生安裝矩陣擴張、改變產品定位、外部服務資料傳送、分支規則套用及實際發布，皆由維護者按原有權限流程另行決定。
