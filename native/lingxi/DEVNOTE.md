# DEVNOTE

## SNAPSHOT — 當前狀態

最後更新：2026-11-25T02:52+08:00
交接狀態：verified

### 目標與授權範圍

讓 LingXi Lexicon Studio Windows 安裝包直接內含使用者指定的最新版主詞典，移除安裝時選擇來源的頁面。

### 目前進度

0.1.1 Windows x64 安裝包位於 dist/lexicon-studio/，內含 .corpus-work/legacy-ckip-canonical-v3/model/Dict.json。乾淨安裝自動建立 .lingxi/dictionaries/main/Dict.json，Studio 的「匯入 Dict」直接開啟。

### 下一步

可使用 dist/lexicon-studio/LingXi-Lexicon-Studio-0.1.1-windows-x64-setup.exe。

### DECISIONS

- 安裝只指定程式位置與 .lingxi 資料目錄。主詞典以安裝檔內附種子初始化，已有的主詞典會保留。
- 其他 .lingxi 目錄與數字樣板修訂流程沿用 0.1.0。

### LANDMINES

- 交付的安裝包未簽署。Windows 測試使用不同安裝識別碼，以保留電腦上既有的 0.1.0 安裝。

### 證據索引

- apps/dict-editor/desktop/build-windows.ps1
- apps/dict-editor/desktop/setup.iss
- apps/dict-editor/README.md#Windows-桌面版
- dist/lexicon-studio/LingXi-Lexicon-Studio-0.1.1-windows-x64-setup.exe
- dist/lexicon-studio-qa/verify-bundled-dict.mjs

### VALIDATION

- Studio 單元及回歸測試 — PASS：npm test 27 項通過，node --check app.js 通過。
- Windows 安裝及主詞典入口 — PASS：以只修改 AppId 的測試安裝包實測。乾淨安裝未提供來源檔參數，安裝後主詞典 SHA-256 與指定來源相同。桌面版直接開啟 107,570 筆詞條，未觸發選檔。
- 既有詞典保留及交付檔完整性 — PASS：測試重裝與卸載，已編輯詞典雜湊維持相同。0.1.1 交付安裝包 SHA-256 D40B61D39F2ECD9460AEA5715488839253FB9AC1A15EF3973DECC2D8865AEABE。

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
