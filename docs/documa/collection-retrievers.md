# 選用集合檢索器

`search-collection` 預設保留 lexical 搜尋。宿主可登記候選檢索器，再在查詢提供 `--retriever NAME`。Python、MCP 和 function calling 使用 `retriever` 參數。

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
