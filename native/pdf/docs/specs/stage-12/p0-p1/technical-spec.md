# 規格整理 v 1.2.0

## 技術規格文件

### 背景、目標與優先級

本規格針對 2026-12-01 檢閱與公開驗收發現的未解問題。沿用既有規格的排序。P0 涵蓋兩個會改變文字或角色的錯誤。P1 涵蓋閱讀順序和原生 PDF 的表格及圖形品質。P2 完成局部影像文字辨識在各入口的接通與驗收。2026-10-12 已完成的濾鏡相容性、直排度量、逐頁 OCR、SDK 和 CI 沿用既有驗證。 [歷史工程追蹤](../../../priority-implementation-2026-10-12.md) · [公開驗收流程](../public-gold.md)

| ID | 問題與基準 | 交付成果 |
| --- | --- | --- |
| P0-01 | 合成 PDF 的 `/ActualText <636166E9>` 退回可見字形，並出現 `actual_text_invalid`。 | PDF 文字字串依規格解碼，適用於替代文字、圖像描述和書籤。每個欄位保留既有無效資料的退回路徑。 |
| P0-02 | 頁面標題與 Form 正文各用 `MCID 0` 時，正文也被標成標題。 | 內容串流範圍能沿著字形、節點、表格單元和圖像證據完成關聯。 |
| P1-01 | 跨欄標題下，左右欄正文交錯。純雙欄 fixture 已有測試。 | 在共用 Rust 核心改善跨欄區段的順序，並核對 Documa 的文件區塊組裝順序。 |
| P1-02 | PLOS ONE 第 6 頁公開標註有一張表格。Rust 此頁產生 0 張表格。 | 修正有文字層的原生表格漏抓。驗收涵蓋結構、合併格、表頭與原文來源。 |
| P1-03 | EY 第 17 頁的公開圖形沒有相交的原生點陣影像，Rust 的圖像擷取結果沒有配對。圖說附近已有文字節點。 | 建立可驗收的視覺圖形與圖說關聯，並保持原生影像繪製資料的原有語意。 |
| P2-01 | 混合頁可能同時含原生正文與影像表格。核心已有 `OcrImageScope::Region` 與 scoped producer，CLI、Python、WASM 和 OCR runner 的既有入口仍走整頁路徑。 | 沿用現有區域候選規則，提供可明確選用的局部影像 OCR 或候選輸出。驗收原生文字完整、辨識位置可查、兩種範圍的預設行為與拒絕理由一致。 |

既有兩頁試跑的 TEDS-S、圖形區域 precision/recall 和圖說關聯 F1 都是 0.0。先前離線核對在 PLOS 標註區找到 2,782 個文字字元、771 個相交向量繪製及 0 個相交影像。EY 圖形區有 104 個相交向量繪製及 0 個相交影像，Rust 文字節點與標註圖說的最大 IoU 為 0.638。兩頁皆作為 P1 具名回歸。P2 使用含原生正文與點陣影像的獨立案例驗收。 [公開資料基準](../public-gold.md#本次基準)

### 使用者、前提與範圍

使用者是從 Rust、CLI、Python、瀏覽器 WASM 或 Documa 讀取 PDF 的整合者。維護者需要分辨內容抽取、語意標記、閱讀順序和公開品質分數，才能定位失敗。資料來源沿用本輪已核准的 OmniDocBench、Chunkr、既有單人試評及精確 fixtures。公開資料使用固定版本與配對 PDF 雜湊。各版型的實測分數和覆蓋率分開揭露。 [公開資料與配對規則](../public-gold.md)

PDF 規則歸 `crates/pdf-core`，Rust 核心維持唯讀、`#![forbid(unsafe_code)]`、有界且決定性。各繫結轉換資料及錯誤。Documa 依現行設定組裝文件，PyMuPDF 用於離線比對。交付範圍為既有 CLI、Rust、Python、WASM、Documa 整合驗證和本機評分。一般渲染、PDF 編輯、新模型、影像表格重新分格、發布和預設 provider 切換各屬獨立工作。 [PyMuPDF 頁面方法](https://pymupdf.readthedocs.io/en/latest/page.html#Page.get_textpage_ocr) · [OmniDocBench 評分](https://github.com/opendatalab/OmniDocBench#end-to-end-evaluation)

### 開發規則

#### P0-01 PDF 文字字串

1. 在 `marked_content.rs` 以共用函式解碼 PDF text string。有現行支援的 UTF-16 BOM 先走現有嚴格路徑，無 BOM 走標準 PDFDocEncoding 對照表。逐位元組核對標準與未定義值。保留既有 UTF-16LE 相容路徑。若實作中遇到 PDF 2.0 UTF-8 BOM 需求，另以明確支援規則和測試處理。
2. 稽核 `resolve_text` 目前呼叫點。將 `/ActualText`、`/Alt` 和 outline `/Title` 的語意與 URI、名稱鍵和字型 glyph 解碼分開檢查。保留 URI、名稱鍵、ToUnicode、WinAnsi 與字型 Differences 的現有契約。禁止用通用 Latin-1 或 Windows-1252 作為 PDFDocEncoding 對照表。
3. 無效替代文字沿用 `actual_text_invalid` 並保留可見字形。無效可選描述或書籤欄位按現有欄位策略回退。有效替代文字只出現一次，原先的來源可追溯性保持可用。解碼受現有字串和輸出限制約束。 [Adobe PDF 文字字串](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/pdfreference1.7old.pdf#page=158) · [PDFDocEncoding 對照表](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/pdfreference1.7old.pdf#page=1001) · [現行解碼器](../../../../crates/pdf-core/src/marked_content.rs#L152)

#### P0-02 Form 標記內容關聯

1. 建立核心私有的關聯鍵，由頁面物件、內容容器及 MCID 組成。頁面 `/Contents` 陣列保留頁面內容語意，Form 採間接物件 ID（物件號和 generation）。Form 的每次繪製沿用既有 occurrence 身分與順序。沿著 text、vector、marked-content stack 傳遞來源，退出 Form 時還原父上下文。
2. 結構樹 `/MCR` 的 `/Stm`、`/Pg` 與可取得的 `/StructParents` 交叉核對。無 `/Stm` 時使用合法的頁面關聯。核對圖像、表格 cell、角色、Alt、ActualText 與 tagged order 的每個查詢點。遇到未知、循環、衝突或無法確認的範圍保留內容及警告，停用該筆結構關聯。重複繪製保留各次來源與位置。
3. 同一 Form 有多次 `Do` 時，依標準使用每次呼叫外層的標記關聯。若重複繪製的 Form 同時含無法給各次呼叫判定所有權的內部標記，保留所有繪製與文字，對歧義關聯回退。公開 `mcids` 仍可用於查閱來源，內部以具範圍的關聯鍵做精確關聯。公開欄位、物件生命週期、錯誤 codes 保持相容。 [Adobe ISO 32000-1 標記內容參照](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf#page=569) · [現行結構樹解析](../../../../crates/pdf-core/src/tagged_structure.rs#L390) · [Layout 關聯](../../../../crates/pdf-core/src/layout_ir.rs#L1637) · [表格關聯](../../../../crates/pdf-core/src/table_reconstruction.rs#L1212)

#### P1-01 跨欄閱讀順序

先在相容的水平正文證據中找可重複的欄間空隙，再驗證疑似跨欄標題是否橫跨兩個以上實際欄區，並在垂直方向隔出區段。依區段由上到下排序，各區段內重用既有有界 XY-cut。證據不足、分隔候選衝突、旋轉或深度超限時回到現有局部規則。Tag 的作者角色保留，僅在 `inferred_order` 套用推定順序。`tagged_order` 與 `source_order` 保持其來源語意，`main_flow` 採既有文件附屬項排除及終端修補契約。

回歸應覆蓋跨欄標題、欄內小標、上方單欄下方多欄、正文後跨欄圖說、窄欄距和旋轉邊註。可用 Chunkr 版型參考生成自有 PDF 反例，預期順序由 fixture 的顯式建構決定。Chunkr COCO ID 僅用於定位資料。對未受影響頁做現行 canonical parity，受影響頁的字形與來源內容不增不減。Documa 層核對其既有 inferred/source 組裝，以及表格區塊的位置。 [現行 XY-cut](../../../../crates/pdf-core/src/reading_order.rs#L701) · Documa 的組裝順序見 `src/documa/adapters/rust_pdf_adapter.py`

#### P1-02 原生表格

從 PLOS 頁保留公開配對作失敗基準。先用診斷分出向量規則未形成候選、正文分組失去行列、候選被拒與候選輸出後配對失敗四種情況。建立最小可散佈 fixture，才調整具體規則。候選融合維持 tagged topology、向量格線、文字對齊的既有優先順序。對弱格線或無格線候選要求多列、一致欄界及 cell 指派證據，並保護雙欄文章、鍵值欄及圖說。原生表格和單元來源能回溯文字。以原有與新增正負例驗證。版型僅有影像時記為資料類型，依 P2 處理。

#### P1-03 視覺圖形與圖說

區分原生 Image XObject 繪製、向量／混合視覺圖形，以及圖說。先採作者 Figure 資訊，其次才做有界的圖形聚類。僅在連續的繪製區域、圖說文字、位置相容及無競爭證據時建立幾何關聯。區段含說明文字時保留文字來源與內容，排除已知表格、正文邊框、背景、重複裝飾和 Artifact。候選衝突時保留來源證據，圖說關聯維持未定，產出可追蹤規則 ID 和警告。

建議先在核心內建立視覺圖形結果與測試，並透過本次核准的公開契約輸出。若現有 DTO 無法容納，規格候選為可省略、具能力標記的新增結果，欄位含頁面區域、證據類別、來源 ID、圖說 ID、規則及信心。Stage 0 要求擁有者同意任何公開 IR 變更後才實作此投影。舊的 `image_placements` 仍只表示實際影像繪製。不得將向量圖形填成假 XObject，也不得在評分工具推定圖說後當成 parser 的預測。通過新增投影的契約驗證後，公開 scorer 才可消費正式輸出的視覺圖形，並防止複合圖重複計數。 [影像 DTO](../../../../crates/pdf-core/src/layout_ir.rs#L422) · [現行圖說配對](../../../../crates/pdf-core/src/figure_flow.rs#L24)

#### P2-01 混合頁面的局部影像 OCR

1. 先確認並重用 `OcrImageScope`、`PdfDocument::direct_ocr_pages_scoped` 和 `DirectOcrCandidate::map_block`。核心已匯出範圍型別。Stage 0 核對既有入口，再把選擇沿現有 runner 傳遞到 CLI、Python 與瀏覽器 WASM。舊入口、既有 Rust public struct literal、各入口省略選項時的行為與穩定錯誤 codes 都要通過相容性測試。建議對外值為 `full_page`、`region`，CLI 建議用 `--image-scope full-page|region`。未知值及超出 `[0,1]` 的 coverage 使用各入口現有的無效參數錯誤。 [核心範圍選擇](../../../../crates/pdf-core/src/ocr.rs#L25) · [OCR runner](../../../../crates/pdf-ocr/src/stream.rs)
2. 沿用 `full_page` 預設覆蓋率 0.90 與預設原生文字上限 0。明確選用 `region` 時，沿用核心的 0.05 預設和每頁至多一張完整位於可見頁面內的合格影像。頁面其他位置可有原生文字。候選區與非空白原生字形或其他影像重疊時跳過整個候選，沿用 `native_text_present`、`multiple_painted_images` 等原因。保留對 Artifact、遮罩、剪裁、透明／混合圖形狀態與不支援格式的既有保守判定。非矩形與旋轉候選以既有 quad 規則限制，無法證明安全選取時依既有原因回退。 [核心候選條件](../../../../crates/pdf-core/src/ocr.rs#L456)
3. CLI 與 Python/native 在既有 ONNX 能力啟用時執行辨識，WASM 交付同一組候選和座標映射，供瀏覽器端既有推論流程使用。維持選頁、逐頁輸出、terminal/finalization 契約與文件級上限。辨識結果保留 `page_index`、`placement_id`、像素來源及可比對的 LayoutSpace quad。原生文字保持可用，辨識文字以既有獨立結果傳回。驗證外加候選不會取代或重複輸出原生文字。Documa 可在既有整合測試中消費結果；如需改其合併政策或預設，另循授權。
4. 省略 OCR、引擎未配置、頁面跳過、辨識完成、文件級限額或引擎失敗各有可辨識結果。沿用現有預算及拒絕／錯誤分類，保存聚合計數，報告僅列版本、頁面統計、原因與實測指標。以假引擎測確定值、既有固定 ONNX 模型及公開可配對的混合頁測實際文字。缺少任一必要資源時，對應實測為 BLOCKED，仍可完成其餘測試。

### 專案目錄規劃、模組與資料流

沿用 workspace 的 crate 與繫結目錄。各 Stage 以既有模組和測試檔為入口，測試名稱描述 PDF 反例或正常行為。凍結資料與臨時驗收設定置於本機衍生輸出位置，對外文件收在本章目錄和既有相容性文件。文件連結沿用既有 `p0-p1/` 路徑。

| 檔案／模組 | 主要責任 |
| --- | --- |
| `crates/pdf-core/src/{marked_content,text,tagged_structure,vector_paths,layout_ir}.rs` | 文字字串、內容範圍、結構關聯與有界投影。 |
| `crates/pdf-core/src/{reading_order,table_reconstruction,figure_flow}.rs` | 次序、表格拓撲、圖形／圖說證據及警告。 |
| `crates/pdf-core/src/ocr.rs`、`crates/pdf-ocr/src/stream.rs`、`docs/ocr.md` | 局部候選、共用映射、逐頁推論預算及入口使用規則。 |
| `crates/pdf-core/tests/stage11_actual_text.rs`、`crates/pdf-core/tests/stage12_*.rs` | 正負例、既有 contracts、限額、逐頁事件等價。 |
| `bindings/python/`、`bindings/wasm/`、`crates/pdf-cli/` | 驗證相同核心、座標、DTO、事件和錯誤 codes。 |
| `tools/stage12_public_gold.py`、`tests/test_stage12_public_gold.py` | 固定資料對齊與聚合評分。PDF 與標註留在 `target/` 等受控位置。 |
| Documa 的 `src/documa/adapters/rust_pdf_adapter.py` | 在現有階段性整合驗證中確認文件區塊順序、表格與圖說。 |

```svg
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 710 154" role="img" aria-labelledby="title">
  <title id="title">PDF 解析與公開驗收資料流</title>
  <g stroke="#35526b" stroke-width="2" fill="#eef5fa">
    <rect x="15" y="37" width="112" height="65" rx="8"/><rect x="161" y="37" width="156" height="65" rx="8"/>
    <rect x="351" y="37" width="157" height="65" rx="8"/><rect x="542" y="37" width="150" height="65" rx="8"/>
    <path fill="none" d="M127 70h34m-8-5 8 5-8 5M317 70h34m-8-5 8 5-8 5M508 70h34m-8-5 8 5-8 5"/>
  </g>
  <g fill="#172d40" font-family="sans-serif" font-size="15" text-anchor="middle">
    <text x="71" y="75">原始 PDF</text><text x="239" y="66">Rust 共用核心</text><text x="239" y="87">文字與頁面結構</text>
    <text x="429" y="66">四種使用入口</text><text x="429" y="87">Documa 整合</text>
    <text x="617" y="66">固定資料評分</text><text x="617" y="87">門檻與覆蓋率</text>
  </g>
</svg>
```

### 核心資料模型與生命週期

| 資料 | 識別及欄位 | 生命週期 |
| --- | --- | --- |
| 結構關聯 | 頁面物件、內容容器、MCID、結構元素與來源證據。 | 於核心掃描時建立及查閱，Form 退出時還原父上下文，頁面完成後釋放頁面暫存。 |
| 頁面結果 | 現有節點和 span ID、四種順序、以 LayoutSpace 表示的表格與影像 occurrence，以及已核准的可選視覺圖形資料。 | 解析期間累積頁局部結果。流式輸出保留既有終端 patch，已送頁依既有契約處理更正。 |
| 局部 OCR 結果 | 範圍、現行頁碼與 placement ID、候選 quad、OCR 區塊及拒絕原因。 | 逐頁建立及釋放；以既有顯式輸出方式儲存。假引擎、實際模型各記一份驗證結果。 |
| 評分配對與報告 | 候選識別、資料版本、原始 PDF SHA、同頁映射、頁數、分母、規則 ID、警告與 PASS／FAIL／BLOCKED。 | 配對在試跑前凍結。重跑以新報告更新舊結果，改用暫存檔完成後再原子替換。清理限定衍生報告。 |

維護者從同一份 PDF、相同 SHA 與同一頁碼凍結基準，執行既有入口，核對語意後再做聚合評分。原始 PDF 一律唯讀。比較和評分留在受控本機區域，並記錄來源版本與條款。

### 介面、狀態與錯誤處理

行為一律由現有 Rust、CLI、Python、WASM 或批次驗收入口觸發。流程狀態由待驗證進入執行中，結束於 PASS、FAIL 或 BLOCKED。讀檔、解碼、解析或後段事件出錯時保持既有可機讀錯誤契約。使用者取消後依現有頁面迭代終止契約釋放資源，整體報告不視為已完成。重試從相同凍結輸入開始，既有成功報告可保留供比較。無通知服務與持久背景排程。UI、上傳、預覽、色彩、畫面元件、縮放、登入和 LLM 生成在此範圍不適用。既有 Layout 事件繼續逐頁產出與終端修補。

這一輪適用範圍是唯讀解析及離線驗收。可續編專案與內容新增、修改、刪除不適用。配對與報告的版本識別、重跑及本機清理方式見上節。既有座標投影維持頁面比例，供 OCR 四角映射驗收。

### 目標、門檻與量測（G3M）

| 對應 | 可判定的完成條件 |
| --- | --- |
| P0-01 | 合成 PDF 的 `café` 在 Rust 文字、Layout 及既有繫結可見且只出現一次，無不當警告。Alt 與 outline Title 成功。同時驗證非 Latin-1 的有效字元、未定義值、非法 UTF-16、空替代文字、NFC 選項及不變的名稱、URI、字型和可見文字退回行為。 |
| P0-02 | 頁面標題、兩個不同 Form、巢狀與重複 Form 可同時使用 MCID 0，角色與內容來源可精確核對。頁面內容陣列、錯誤 `/Stm`、ParentTree 缺失與循環、可選來源失敗及現有限額邊界皆有測試。 |
| P1-01 | 三種跨欄版型和負例的預期順序 exact。未影響頁的來源文字與結構一致，受影響頁的來源字形與文字完整。既有正式指標為人工 pairwise ≥0.95、tagged-order proxy ≥0.95、附屬項 main-flow 誤收率 ≤1%。證據不足的指標為 BLOCKED，單人試評與 Chunkr 版型統計分開呈現。 |
| P1-02 | PLOS 試跑頁的表格成功配對，IoU ≥0.50、單表 TEDS-S ≥0.90。合併格、表頭、單元文字、來源和不應產表的負例 exact。凍結的公開配對集 TEDS-S ≥0.90，誤抓表格在偵測 precision 中可見。 |
| P1-03 | EY 目標圖形與圖說各自 IoU ≥0.50，正確連結只有一組。保留真正的影像 occurrences，純向量圖在正式視覺圖形輸出中可驗證。以原生及合成 fixtures 驗證裝飾、表格、含點陣的複合圖和接近雙圖說。凍結配對集的視覺區域 precision/recall 與圖說 F1 各 ≥0.95。 |
| P2-01 | 一頁含原生正文和頁內局部點陣表格的正例，預設模式與舊輸出一致，選 `region` 時僅辨識該影像。以假引擎核對期望文字、quad 四頂點映射在 0.01 pt 內及原生文字結果 SHA 不變。重疊、影像裁出頁面、低於覆蓋率、候選歧義、受遮罩、預算達界／超界與取消有精確例。固定模型的正例關鍵字與非空文字需在 Stage 0 凍結；四入口候選身分和跳過原因一致。CLI/native Python 驗證真實推論；WASM 驗證候選與映射。 |
| 共同 | 現行 frozen corpus 字元 F1 ≥0.995，已達門檻的文件至多下降 0.0005，字序 bigram F1 ≥0.99，靜默遺失為零。三次 canonical 雜湊一致，完整 adapter peak RSS ≤1.2× 既有 PyMuPDF 基準，throughput ≥既有 Stage 6D 的 0.90×。Rust 預設／all-features、fmt、Clippy warnings denied、CLI、Python、Node WASM、Documa 聚焦測試及 Ruff 均有實際輸出。 [現行品質門檻](../quality-recovery-technical.md#驗收條件與測試) |

先將兩頁公開試跑固定為開發回歸，再於調整規則前凍結能涵蓋有標籤表格、格線／弱格線表格、正文負例、原生影像、向量／混合圖與圖說歧義的配對集合。公開標註可用性、精確配對及類型覆蓋各自驗證。兩頁可提供具名修正的 DoD，較廣的品質主張須依照凍結集合的實測。因此可交付獨立完成的修正。正式驗收仍依所有要求的證據與門檻。

### 邊界、風險與未決事項

風險包含誤把窄欄判成跨欄、將頁面邊框當作圖形、Form 範圍遺失、幾何重複投影、表格評分漏計未配對與重複偵測。每項改動以獨立測試與提交為回滾點。公開契約若經批准新增欄位，須用舊 consumer、空欄位省略、能力發現與串流／整頁等價測試驗證相容性。若新規則超過既有限額，使用現有錯誤或可診斷退回，保證文字仍可使用的範圍以案例驗證。技術規格的核對和後續實作的品質放行各有驗證紀錄。

### 研究與基準紀錄

2026-12-01 核對 Adobe ISO 32000-1 的內容串流 MCID、PyMuPDF 的局部 OCR，以及 OmniDocBench 的公開表格量測。官方標準決定 PDF 解碼與關聯規則；外部工具用於離線對照。Chunkr 仍採版型篩選用途。 [Adobe ISO 32000-1，§14.7.4](https://opensource.adobe.com/dc-acrobat-sdk-docs/pdfstandards/PDF32000_2008.pdf#page=569) · [PyMuPDF](https://pymupdf.readthedocs.io/en/latest/page.html#Page.get_textpage_ocr) · [OmniDocBench](https://github.com/opendatalab/OmniDocBench#end-to-end-evaluation) · [公開資料基準](../public-gold.md)

2026-12-01 規格檢核通過。白話版執行 spec-organizer 的 `check_plain_language.py`，程式檢查另核對三份文件、六個需求 ID、九個 Codex 階段、兩個 SVG 和本機連結。此紀錄驗證文件內容與對應關係。實作測試、模型試跑和正式品質放行依 Codex 計畫的 Stage 0–8 另行記錄。
