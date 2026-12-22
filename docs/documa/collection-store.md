# 單檔 Collection 的匯入、查詢與搬移

單檔 Collection 包含文件清單、可重組的 IR、定位資料、詞彙與單文件索引、原有可攜資產，以及已建置的選用向量。它是可查詢、可逐文件更新的 SQLite 檔。存放區以 `--store-path` 顯式選擇。既有目錄仍用 `--store-dir`，兩個參數請擇一使用。

下例在 Documa 原始碼工作區用 PowerShell 執行。已含這些命令的 Documa 安裝，也可把 `python -m documa.cli` 換成 `documa`。

## 匯入舊集合

先讓舊集合寫入工作結束。下例讀取舊目錄，並發布新的單檔。目的檔若已存在，命令會要求選擇其他路徑。若來源在匯入時改變，請從一致的舊集合重新匯入到新的目的路徑。

```powershell
$env:PYTHONPATH = 'src'
$store = 'build/research.documa.sqlite3'
python -m documa.cli pack-collection --source-store-dir 'E:/PCB_Studio/research/papers/documa' --output $store
python -m documa.cli inspect-store --store-path $store
python -m documa.cli list-documents --store-path $store
```

預設保存完整 IR 和可攜資產。若需要在搬移後獨立核對來源原件，匯入時加上 `--source-root DIR`，明確指定允許讀取原件的根目錄。原件位元會比對既有來源摘要。若缺少原件，IR 中的文字、頁碼和已抽取結構仍可回讀。需要原件的來源收據會顯示相應的不可核對狀態。

## 搜尋與回讀

需要在同一個快照搜尋並回讀段落、限定 PDF 頁碼或查核表格比較組時，請見[文件問答與逐段查證](answer-index.md)。

```powershell
python -m documa.cli search-collection --store-path $store --query 'relative permittivity' --filters-json '{"page":{"min":1,"max":20}}' --limit 2
python -m documa.cli search-blocks DOC_ID --store-path $store --query 'permittivity'
python -m documa.cli read-blocks DOC_ID --store-path $store --id BLOCK_ID
python -m documa.cli export-collection-ir --store-path $store --document-id DOC_ID
```

用搜尋結果的 `document_id` 與 `block_id` 取代範例中的 ID。匯出回應中的 `document` 欄位是重組的完整 IR。批次搜尋、MCP 及 function calling 使用選用的 `store_path` 欄位。一般詞彙查詢、片段與引文定位沿用原有的結果契約。單檔的一般取證只還原命中的原文片段。含鄰近／相關區塊時先讀取結構，再還原所選片段；若要完整的來源收據，Documa 會檢查整份文件與可用原件。

若要建立選用本機向量，將 `DOCUMA_VECTOR_STORE` 指向這個檔案，沿用現有本機 E5 權重、tokenizer 和檢索器設定。向量建置也接受 `--store-path`。如需啟用本機主題索引，執行 `documa index-collection --store-path FILE --build-topics`。 [檢索器設定](collection-retrievers.md)

## 更新、備份與回退

```powershell
python -m documa.cli ingest note.md --store-path $store --keyword-provider ngram
python -m documa.cli snapshot-collection --store-path $store --output 'build/research-backup.documa.sqlite3'
```

文件新增、更新與索引在同一提交完成。寫入競爭或內容世代已變更時，重新讀取目前集合再執行。移除活躍文件時使用已驗證的文件 ID 和 `delete-document --store-path FILE --yes`。歷史修訂仍保留於工作檔。

用 `snapshot-collection` 取得已驗證的一致副本，再將副本搬到新位置。副本第一次寫入時會使用新的集合識別，請重新執行舊的查詢與分頁。復原時先把已驗證的快照移至新路徑，再以原有查詢和引文核對。若要回到遷移前的資料，可以指向原保留目錄。單檔後續的異動可透過快照與 IR 匯出保留。

[單檔 Collection 驗收與效能紀錄](../spec/collection-store/implementation-evidence.md)
