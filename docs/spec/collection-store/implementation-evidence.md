# 單檔 Collection 實作驗證

## Stage 0｜基線與發布

- 工作區副本從 40 份 PCB IR 建立 v5 索引，22,494 區塊，來源 IR 共 505,528,908 bytes。全量重建約 10.14 秒，強制重建目標文件的 965 區塊約 1.07 秒。回條為 `build/collection-store/stage-0-windows.json` 和 `stage-0-update.json`。
- Windows SQLite 3.39.4 使用同目錄 rename，Linux WSL SQLite 3.45.1 使用同檔案系統 link，均完成 DELETE journal、回滾、不覆寫發布及唯讀快照試驗。Linux 測例使用 `/dev/shm`。
- 相同長文件的 100 筆暖機重播，詞彙候選／首筆證據 p95 為 4.61／6.26 ms。固定候選混合路徑為 1,157.42／1,159.38 ms，每次完整解碼 53,181,621 bytes。回條為 `stage-0-io.json`，獨立記憶體收據為 `stage-0-memory.json`。
- PCB、雙語引文回放及 71 項既有測試通過。實際 E5 的固定題組詞彙／混合 Evidence Recall@10 為 20.0%／91.7%，回條為 `stage-0-semantic.json`。

基準的混合 I/O 使用固定候選以隔離原文核對成本。語意品質另用同一批已固定的實際 E5 題目核對。

## Stage 1–3｜封裝、查詢與增量寫入

- 對 PCB 原集合執行唯讀匯入，隔離檔中 40 份 IR 逐份重組並比對語意摘要後發布。測試涵蓋未辨識欄位、空值、跨頁、資產、可選原件、不覆寫及重新續做。
- 單檔 PCB 的五次 legacy 與五次 compact 回放全部通過。以搬移後的實體單檔回讀並查驗來源。回條為 `build/collection-store/stage-2-pcb-replay.json`。另測續讀在同一快照搬移後仍有效。
- 增量寫入測試涵蓋預期世代不符、磁碟寫入失敗後回滾、精確搜尋和刪除可見性。實際 CLI 測例依序匯入、用 `ingest --store-path` 更換同源文件及 `delete-document --store-path --yes` 移除，世代由 1 增至 3。

## Stage 4｜向量與入選原文

- 相同 60 題的詞彙搜尋與本機 E5 精確混合重播，召回仍為 20.0%／91.7%。向量與世代存在集合庫內。失效快照會回退詞彙搜尋。回條為 `build/collection-store/stage-4-final-semantic.json`。
- 固定長文件的 100 筆重播，混合候選／首筆證據 p95 為 146.02／249.45 ms，解碼 5,103,265 bytes。詞彙候選 p95 為 5.50 ms。兩種路徑都無需開啟舊 IR、registry 和 sidecar。回條為 `build/collection-store/stage-4-final-io.json`。
- 外部候選在排名前依文件批次查核原文。正式本機精確向量在排名及篩選後才回讀命中區塊。匯入發布前合併 FTS 段以維持查詢延遲。

## Stage 5｜可搬移快照

SQLite backup 完成後比對來源世代、資料完整性及日誌模式，再以不覆寫發布。40 份 PCB 工作集合與快照使用相同內容世代。測試涵蓋原目錄遮蔽、寫入時分出去新的集合識別、唯讀限制、目的撞名，以及中斷時沒有部分快照發布。

## Stage 6｜整合證據與最終量測

| PCB 長文件形態 | v5 目錄暖機 p95 | 單檔暖機 p95 |
| --- | ---: | ---: |
| 詞彙候選 | 4.61 ms | 4.89 ms |
| 詞彙首筆引文 | 6.26 ms | 8.57 ms |
| 固定候選混合搜尋 | 1,157.42 ms | 148.62 ms |
| 固定候選混合首筆引文 | 1,159.38 ms | 183.46 ms |

混合路徑每輪解碼 53,181,621→5,103,265 bytes，降低約 90.4%。單檔階段舊資料夾檔案開啟數為零。另保留新程序第一筆的取證 188.08 ms（詞彙）及 132.71 ms（混合），作業系統檔案快取未清空。四併發時詞彙候選／首筆引文 p95 為 9.96／17.60 ms，混合為 535.71／645.15 ms。回條為 `build/collection-store/stage-6-final-io.json`、`stage-6-cold-io.json` 及 `stage-6-concurrent-io.json`。

固定 60 題實際 E5 重播維持原 20.0% 詞彙及 91.7% 混合 Evidence Recall@10。這組合成題庫只用於跨語言相容性。長 PCB I/O 對照則重播同一個固定候選集合，以隔離候選驗證成本。實際 MCP stdio 和 function calling 已搜尋最終單檔並核對第 6 頁原文偏移 391–440。既有 PCB 批次題庫用單檔快照完成 legacy／compact 各 5 次引文回放。回條為 `stage-6-final-semantic.json`、`stage-6-transport.json` 及 `stage-6-final-pcb-replay.json`。

最終快照約 681 MiB，含 40 份完整 IR、索引及可攜資產，原始 PDF 未包入。Windows 產出的同檔成功在 Linux 唯讀搜尋。單檔仍保有既有 SQLite 衍生資料與原文，以支援引用查核和重建，不承諾儲存體積小於分散的舊目錄。

最終保真回條 `stage-6-roundtrip.json` 逐份比對真正的研究 IR 和快照中的重組結果，40 份全部一致，並驗證 DELETE 日誌、完整性及 40 份章節路由。檔案摘要在 `stage-6-snapshot-integrity.json`。

完整 Windows 回歸曾捕捉舊目錄匯入競態。兩個程序會同時發布同一內容摘要的 `documa.ir.json`，其中一方在 Windows 原子替換時收到 `WinError 5`。已讓相同文件 ID 的匯入共用一把寫入鎖，保留不同文件並行解析。

修正後 Windows 完整回歸 799 項通過，Linux WSL 可攜回歸 149 項通過。另實測寫入鎖持有期間回傳 `LOCK_TIMEOUT`，釋放後匯入成功，重試可去重。回條為 `stage-6-windows-release.txt`、`stage-6-linux-final.json`、`stage-6-linux-portable-final.json` 和 `stage-6-ingest-content-lock.json`。

## Stage 7｜操作與交付

[單檔 Collection 操作指南](../../documa/collection-store.md) 說明匯入、取證、逐文件寫入、選用向量、備份和回退。隔離副本已實跑匯入、檢查、列出文件、集合／單文件搜尋、回讀、匯出、主題與向量建置、寫入、快照及刪除。回條為 `build/collection-store/stage-7-guide-smoke.json`。文件一致性、連結、Ruff 與 `git diff --check` 通過。

可搬移的 PCB 示例為 `build/collection-store/final-pcb-snapshot.documa.sqlite3`。工作副本與可搬移快照均位於 Documa 工作區。正式研究目錄仍沿用 v4。
