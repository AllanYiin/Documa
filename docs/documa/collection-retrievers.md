# 選用集合檢索器

`search-collection` 預設保留 lexical 搜尋。宿主可登記候選檢索器，再在查詢提供 `--retriever NAME`。Python、MCP 和 function calling 使用 `retriever` 參數。

## 從查詢候選讀取原文

比較或因果問題可用 `--no-any-term-fallback` 要求全文索引同時找到所有查詢單位。Python、MCP 和 function calling 使用 `allow_any_term=false`。若同時選用 `retriever`，該檢索器仍依自己的規則提供候選。

以自訂 store 查詢後，`recommended_next.actions` 會帶上相同的 `store_dir`。也可將同文件的區塊 ID 一次傳入 `documa_read_blocks`。若需要圖表或局部上下文，可選用 `context_mode=related`。它先讀指定區塊，再沿既有圖說關係或相鄰同層區塊補充，每個指定區塊最多加兩筆，並共用讀取預算。

```powershell
documa search-collection --store-dir research/documa --query 'dielectric thickness impedance' --no-any-term-fallback --limit 3
documa read-blocks <document-id> --store-dir research/documa --id <block-id> --context-mode related
```

每筆讀取各有自己的區塊 ID 與頁面資訊。比對原文後，才用它支持對應的結論。

## 登記候選檢索器

已嵌入 Documa 的宿主可呼叫 `documa.search.retrievers.register_retriever(name, provider, external=..., allow_external_data=...)`。外部檢索器只有在宿主明確同意提供查詢及文件範圍時才可啟用，可用 `unregister_retriever(name)` 停用程序內的登記。

CLI 或 MCP 宿主也可透過 `DOCUMA_RETRIEVERS` 指定已安裝的 distribution。被選用的核准 entry point 位於 `documa.retrievers`，factory 回傳具有 `retrieve(request)` 的實例。

```json
{
  "local-synonyms": {
    "distribution": "example-documa-retriever",
    "entry_point": "local-synonyms",
    "external": false,
    "allow_external_data": false
  }
}
```

檢索器只提供排序後的文件 ID、區塊 ID、索引世代與來源 ID。Documa 依目前集合核對授權範圍、IR 原文、metadata 條件及來源，去除失效與重複候選。兩路最多各採 100 個候選，以 reciprocal rank fusion 合併；同分優先採用 lexical 路徑的順序。回傳的引用由 Documa 組裝。

檢索器逾時、忙碌或沒有可驗證候選時會回到 lexical 結果。查詢回應的 `retrieval` 欄位會記錄選用的檢索器、候選數量與回退原因。
