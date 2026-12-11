# 規格整理 v 1.2.0

## Codex 分階段開發計畫

本規格由 Codex 桌面工作區產出，採用 Codex instructions。每個階段從工作區根目錄執行。先讀 `AGENTS.md`、`DEVNOTE.md` 與同目錄的[技術規格](technical-spec.md)。每階段跑聚焦測試、`cargo fmt --all --check`、`cargo clippy --workspace --all-targets --locked -- -D warnings`，記錄命令、輸出、驗證狀態與回滾點。Stage 7 擴充到完整支援矩陣。工作區缺 Git metadata 時，以來源雜湊識別結果，使用已有授權的版本管理路徑交付。

### Stage 0 — 凍結問題與量測

```text
Codex instructions
前置條件 取得現有 Rust 工作區與公開驗收流程，確認已核准的資料來源和工作範圍。
目標 凍結 P0-01、P0-02、P1-01 三個失敗重現、P1-02、P1-03 的兩頁原生 PDF 試跑，以及 P2-01 的混合頁與舊入口輸出。
檔案 docs/specs/stage-12/p0-p1/technical-spec.md、docs/specs/stage-12/public-gold.md、tools/stage12_public_gold.py、target/stage12-public-gold/。
步驟 讀取 AGENTS.md 與相容規則，記錄原始碼識別、工具版本、資料與配對 SHA、各指標分母。重現三個小案例。執行公開試跑，將兩頁列為開發案例。另凍結可合法取得的驗收版型範圍和負例。原生圖像繪製與視覺圖形分開評估。若 P1-03 需要新增公開結果，先確定相容投影並提交擁有者核准，其他已授權階段可先行。
測試 使用現行 CLI 和評分工具重跑，保留可散佈的合成 fixtures 與受控的聚合報告。盤點核心 scoped 路徑和各入口，固定混合頁的座標、期望文字、模型版本及可用性。
DoD 可依固定輸入重現問題並有精確預期；資料或介面決策缺失有獨立 BLOCKED 記錄。
輸出 記錄輸入、版本、雜湊、可核對的期望與當前結果；私人來源只留受控紀錄。
風險 將試跑樣本和正式凍結集分開編目，避免把少量案例當成整體品質。
回滾 捨棄本輪衍生報告，沿用原有來源和歷史驗收。
```

### Stage 1 — P0-01 修正 PDF 文字字串

```text
Codex instructions
前置條件 Stage 0 已凍結 ActualText 失敗樣本及既有 BOM 行為。
目標 正確解碼 PDFDocEncoding 的 ActualText、Alt 和書籤 Title，保護 URI、名稱鍵和字型解碼。
檔案 crates/pdf-core/src/marked_content.rs、navigation.rs、text.rs；crates/pdf-core/tests/stage11_actual_text.rs、stage12_navigation.rs、stage12_tagged_structure.rs。
步驟 以規格表彙整單位元組映射及未定義值。在核心共用文字字串解碼。稽核每個呼叫點，保留 UTF-16 及各欄位的警告、原文退回行為。
測試 核對 café、PDF 專屬字元、空字串、未定義位元組、損壞 UTF-16、合法 BOM、URI／名稱鍵和字型資料，透過正常 CLI 入口重跑。
DoD 替代文字只出現一次，合法目標欄位完整，無效資料保留既有錯誤與退回行為。
輸出 提供通過的文字字串與各欄位退回案例。
風險 PDF text string 與字型或 URI 字串若共用錯誤路徑，既有文件可能讀出不同結果。
回滾 以本階段獨立變更還原解碼器與相關測試。
```

### Stage 2 — P0-02 修正內容串流範圍

```text
Codex instructions
前置條件 Stage 0 已凍結頁面及 Form 同 MCID 的失敗樣本，Stage 1 的字串契約已通過。
目標 將頁面、Form 和每次繪製的標記來源精確連到作者結構。
檔案 crates/pdf-core/src/text.rs、marked_content.rs、tagged_structure.rs、vector_paths.rs、layout_ir.rs、table_reconstruction.rs；對應 Stage 12 tagged_structure、table_reconstruction、image_placements、layout_events 測試。
步驟 定義含頁面物件、內容容器及 MCID 的核心私有鍵。核對 /Stm、/Pg、/StructParents 和 ParentTree，沿標記堆疊傳遞來源。重複 Form 的合法外層標記按每次 Do 辨識。檢查對文字、表格、圖像、角色與順序的所有消費點。歧義時保留可用資料與穩定警告。
測試 頁面內容陣列、兩個不同 Form、同 Form 重複繪製、巢狀、錯誤 /Stm、循環、限額與整頁／逐頁結果。
DoD 重複編號不串角色，頁面正文和所有 occurrences 可追溯，公開欄位相容。
輸出 提供各 Form 與頁面角色、來源、重複繪製及警告的精確測試結果。
風險 錯誤的父標記繼承或不明的重複繪製可能讓一筆標記影響多個節點。
回滾 依本階段提交還原具範圍的關聯實作，保留獨立的 P0-01 修正。
```

### Stage 3 — P1-01 改善跨欄順序

```text
Codex instructions
前置條件 P0 已過聚焦測試，跨欄標題錯序和正常雙欄基準均可重現。
目標 依區段與欄位輸出閱讀順序，並驗證 Documa 組裝結果。
檔案 crates/pdf-core/src/reading_order.rs、layout_ir.rs；crates/pdf-core/tests/stage12_reading_order.rs、stage12_layout_events.rs；必要時調整 Documa adapter 的聚焦測試。
步驟 從正文空隙推定欄界，確認跨欄分隔，分區重用有界 XY-cut。固定 tie-break、深度與無足夠證據的退回。Chunkr 只用選版型。確認 source/tagged/inferred/main-flow 及終端 furniture patches 維持各自語意。
測試 跨欄標題、欄內小標、單欄轉多欄、跨欄圖說、旋轉文字和窄欄負例。驗證 Documa 文件區塊與表格插入的位置。
DoD 具名版型順序 exact，來源文字與字形完整，未影響頁維持 canonical parity。正式順序分數若缺證據，必須標記 BLOCKED。
輸出 保留來源順序、推定順序及 Documa 區塊組裝的對照結果。
風險 窄欄距、欄內小標及旋轉邊註可能造成錯誤分區。
回滾 還原跨欄判定及對應的整合變更，留存原基準與各 P0 修正。
```

### Stage 4 — P1-02 修正原生表格漏抓

```text
Codex instructions
前置條件 Stage 0 固定 PLOS 第 6 頁，P0-02 標記表格關聯合格，Stage 3 可用穩定的區段排序測試。
目標 讓有文字及向量證據的 PLOS 漏抓表格可正確抽取。
檔案 crates/pdf-core/src/table_reconstruction.rs、vector_paths.rs、layout_ir.rs；crates/pdf-core/tests/stage12_table_reconstruction.rs；tools/stage12_public_gold.py。
步驟 量測候選產生、文字分組、候選拒絕與輸出配對各階段，縮成自有 fixture 後修具體規則。維持 tagged、向量格線與文字對齊優先順序。保護正文、鍵值與圖說負例。
測試 exact 表頭、合併格、單元文字、來源、限額，以及 PLOS 試跑和凍結公開配對集的 TEDS-S、漏抓和誤抓。
DoD PLOS 表格配對 IoU ≥0.50 且 TEDS-S ≥0.90。精確 fixtures 保持通過，凍結配對集按既有門檻評分。
輸出 保留候選失敗點、PLOS 具名分數與凍結集評分。
風險 放寬候選可能誤把雙欄文章、鍵值欄或圖說組成表格。
回滾 移除新增的表格規則，保留量測與獨立的次序修正。
```

### Stage 5 — P1-03 補視覺圖形與圖說

```text
Codex instructions
前置條件 Stage 0 已確認或核准輸出契約，EY 第 17 頁已對齊，Stage 4 可區分表格與圖形候選。
目標 從原生向量／混合區域建立可追溯的視覺圖形和圖說，保留既有影像 occurrences。
檔案 crates/pdf-core/src/vector_paths.rs、figure_flow.rs、layout_ir.rs；crates/pdf-core/tests/stage12_figure_flow.rs、stage12_image_placements.rs、stage12_layout_events.rs；tools/stage12_public_gold.py 與相關測試。
步驟 執行作者證據優先、受界幾何群組、衝突退回。以核准的公開投影輸出，保留舊 consumer 的欄位和相容性。評分只消費解析結果，圖說連結的兩端必須都能配對。排除重複及裝飾。
測試 EY 具名案例、原生影像、純向量與混合圖、歧義圖說、Artifact、表格負例和逐頁／整頁等價。
DoD EY 圖與圖說 IoU 各 ≥0.50 且關聯正確。已知舊輸出正常。完整公開配對集的視覺區域 precision/recall 與圖說 F1 各 ≥0.95。
輸出 提供 EY 精確配對、正式投影契約、相容性測試及正式評分。
風險 繪製群組過度合併或重複投影可能造成誤報，圖說候選同分則保留歧義。
回滾 拆掉新增投影與規則即可還原舊輸出。跨端相容未確認時不提交契約變更。
```

### Stage 6 — P2-01 完成可選的局部影像 OCR

```text
Codex instructions
前置條件 Stage 0 已凍結含正文與局部影像的正負例及公開入口相容性。可獨立驗證 OCR，P1 視覺圖形的公開投影授權不影響此項。
目標 重用核心已存在的 Region 候選，接通原生推論與四入口契約。
檔案 crates/pdf-core/src/ocr.rs、lib.rs，crates/pdf-ocr/src/stream.rs，crates/pdf-cli/src/main.rs，bindings/python/、bindings/wasm/，crates/pdf-core/tests/stage13_ocr.rs、crates/pdf-ocr/tests/streaming.rs、對應 CLI、Python 與 Node WASM 測試，docs/ocr.md。
步驟 沿 scoped producer 傳遞範圍，保留舊入口與 Rust 既有 options 結構。Region 在非空白原生字形或其他影像重疊、候選歧義、越界或無法安全直接取樣時跳過。使用既有像素映射、逐頁預算與取消契約。WASM 交付候選及映射，CLI/native Python 用既有能力路徑執行推論。保留原生抽取與獨立 OCR 結果。
測試 預設輸出與錯誤碼逐項比對；Region 正例核對單一候選、來源、0.01 pt 座標容差和原生文字 SHA。以重疊、遮罩、多候選、越界、覆蓋率、限額與取消做負例。跑假引擎、固定模型及各入口一致性；真模型缺資源時標記 BLOCKED。
DoD 各入口明確選用時能力相當，省略時與既有輸出相容。正式模型結果和候選／映射的驗收各有可重跑證據。
輸出 提供既有與新增入口的對照、拒絕碼、座標驗證及實際推論結果。
風險與回滾 將各入口的 Region 接通及增量測試放同一主題變更。發現誤收原生文字或退回差異時，回退接通層，沿用核心和整頁 OCR 的原有路徑。
```

### Stage 7 — 整合、回歸與邊界驗證

```text
Codex instructions
前置條件 具名 P0、P1、P2 修正已完成聚焦測試，全部凍結的資料、SHA、版型和模型狀態已登錄。
目標 從所有支援入口重跑，逐項列出正式品質結果。
檔案 .github/workflows/ci.yml、既有 Rust／CLI／Python／WASM 測試入口、tests/test_stage12_public_gold.py、Documa 聚焦測試及 target 下的證據。
步驟 依技術規格驗證 exact、條件退回、惡劣輸入、穩定 codes 與取消。凍結資料重跑三次，核對 canonical SHA 與量測門檻。資料不足用 BLOCKED，真實失敗用 FAIL。只做為驗證失敗所需的根因修正。
測試 cargo test --workspace --locked、cargo test --workspace --all-features --locked、cargo fmt --all --check、預設及 --all-features 的 Clippy -D warnings、Python wheel 測試、wasm-pack test --node bindings/wasm、Documa 聚焦測試、Ruff、公開評分及 P2 固定模型試跑。
DoD 每項均有執行命令、版本、結果、分母。技術規格內的 gate 有正式狀態；任何缺資源或未執行項須可辨識。
輸出 提供獨立測試與正式品質矩陣，包含兩份的執行範圍。
風險 測試資料、引擎能力或量測方式若混用，結果失去可比較性。
回滾 將問題退回所屬階段的獨立改動，重跑它與受影響的整合檢查。
```

### Stage 8 — 文件化與交付

```text
Codex instructions
前置條件 Stage 7 有完整驗證矩陣，獨立通過與尚未通過的項目可辨識。
目標 交付可重跑的 P0、P1、P2 結果，讓維護者能確認版本、品質與回滾方式。
檔案 README.md、docs/compatibility.md、docs/ocr.md、docs/specs/stage-12/public-gold.md、對應驗收紀錄以及必要的 DEVNOTE.md。
步驟 更新支援行為、警告、公開資料版本、證據範圍與精確重跑命令。記錄 provider 切換維持現行授權流程。只有已通過的修正標記完成，未達條件者給出 FAIL 或 BLOCKED 和恢復條件。
測試 驗證相對連結、範例命令、文件與實作一致，確認任何相容性新增均有舊 consumer 測試及回滾點。
DoD 交付物可重跑，不含私人語料或未授權資產。正式放行僅依所有要求的驗收結果。
輸出 交付文件、可重現的驗證紀錄與回滾點。
風險 文件若把局部測試寫成正式放行，會使下游誤判支援範圍。
回滾 依 Stage 1 至 6 紀錄回退獨立變更，保留已發生的驗證紀錄。
```
