# DEVNOTE

## SNAPSHOT — 當前狀態

最後更新：2026-12-08T22:19+08:00
交接狀態：verified

### 目標與授權範圍

按時間線與功能整理 LingXi 與 Lexicon Studio 的未提交開發變更，建立可逐步查閱的本機 Git 記錄。

### 目前進度

本機 master 已依序提交樓層 Nc、共用數字診斷與有效詞典資產、語料建模、Studio 工作台與操作回修、六類單位。Studio 0.2.2 Windows x64 封裝保留在 dist。

### 下一步

本輪開發整理已完成。開發來源以本機 master 為準。

### DECISIONS

- 提交順序為 ecb8f6c、e3b1c2b、0884659、806e59a、8eec7b2。Studio 0.2.0 工作台到 0.2.1 操作回修的相依修改集中於同一個提交。
- 正式功能使用共用數字選路。有效詞典可保存人工核准的排除，並與模型綁定。單位表支援貨幣、科學及計數，個別單位變更會保留其他待審草稿。
- 使用端詞典、稽核報告、資料壓縮包和瀏覽器測試輸出保留在各自的本機位置。

### LANDMINES

- 含新增單位類別的資產須由相容的新版 CLI 或 WASM 載入。Windows 本機安裝包未簽署。
- 0.1.3 存在 revisions 的主詞典舊修訂仍需另外遷移。

### 證據索引

- ecb8f6c
- e3b1c2b
- 0884659
- 806e59a
- 8eec7b2
- apps/dict-editor/README.md
- dist/lexicon-studio/LingXi-Lexicon-Studio-0.2.2-windows-x64-setup.exe.sha256

### VALIDATION

- 最終工作樹回歸 — PASS：Rust workspace 89 項、Studio 31 項、Python 21 項通過，cargo fmt 與 git diff --check 通過。
- 拆分後的版本 — PASS：獨立快照的 0.1.3 樓層分詞測試與 Studio 31 項通過。0.2.1 Studio 31 項、JS 語法與 Rust 格式檢查通過。
- 0.2.2 Windows 安裝包 — PASS：已重新計算安裝包 SHA-256 7CAD9B59501AAECDE83621E5EF2463CCD0474AF17CE1299D01C8EAB9D5ECF16E 並與雜湊檔相符。

# HISTORY


## [2026-11-25T02:15+08:00] 自訂辭典表格與專業詞匯入

<!-- devnote-review:49fef6447c22a7aeb8e7653e -->

核對原 Studio 啟動指引和數字樣板規格，更新自訂辭典操作流程。輸入框改成詞條表格，Tab 文字改由檔案匯入。


## [2026-11-25T02:40+08:00] Lexicon Studio Windows 安裝包與資料目錄

<!-- devnote-review:3c8b535800580b90e5042a9e -->

核對表格與文字匯入的前一輪交接，將所有 Studio 功能打包為桌面程式，新增分開選擇程式與 .lingxi 的安裝流程和固定主詞典入口。


## [2026-11-25T02:52+08:00] Windows 安裝包內建最新版主詞典

<!-- devnote-review:052fc24c1b2ee5f0343e4d86 -->

把指定的 Dict.json 編入 0.1.1 安裝程式，移除安裝精靈的主詞典選檔頁，保留已存在的 .lingxi 主詞典。


## [2026-12-01T14:57+08:00] Studio 0.1.2 Windows 安裝包

<!-- devnote-review:715531ad38a524c85e094074 -->

將已推送的數字規則分頁、詞頻修正與附件配色打包為 0.1.2。重建 CLI 和 WASM，以隔離安裝、實際啟動、重裝及卸載查核 Windows 交付流程。


## [2026-12-01T15:49+08:00] Studio 0.1.3 樓層 Nc 樣板

<!-- devnote-review:90c06000581207d8cc4ff96e -->

新增地方詞樣板、選單及回歸驗證。重新封裝 Windows 版，實測從規則編輯、WASM 預覽到修訂保存，並確認封裝的 CLI 對已收錄與未收錄樓層都回傳 Nc。


## [2026-12-01T18:00+08:00] Studio 0.2.0 規則感知建模與有效詞典

<!-- devnote-review:6930037e61f15fe517b461af -->

完成 devloop 七階段。共用數字選路後，加入詞頻/訓練投影、排除核准、原子版本與回退，重構 Studio。以獨立語料、瀏覽器工作流及實際 Windows 安裝核對交付。


## [2026-12-08T17:43+08:00] Studio 0.2.1 恢復逐詞比對與單位表

<!-- devnote-review:5a44586fea9bc843605f2197 -->

恢復逐詞比對，加入工作區全量語料驗證與前後分詞證據。單位表復原為獨立入口，主詞典單位變更儲存後生效。用可預見的結果及例子重寫例外表單，修復一般新增詞條會卡住掃描的問題。


## [2026-12-08T18:01+08:00] Studio 0.2.2 擴充單位類別

<!-- devnote-review:e43b2b9cbe41f6e3407ea0ff -->

加入貨幣、科學與計數，計數支援 @num 貼入。保存獨立單位表時只同步本次變更，保留其他已預填的草稿單位。驗證舊版資產、CLI/WASM 與 Windows 安裝包。


## [2026-12-08T22:19+08:00] 按開發時間線整理數字規則與 Studio 提交

<!-- devnote-review:ae6d603b4a939e5a45d63992 -->

依功能相依拆成五個開發提交並重跑測試。審閱待處理 checkpoint 的開發部分，使用端詞典操作與稽核留在使用端。
