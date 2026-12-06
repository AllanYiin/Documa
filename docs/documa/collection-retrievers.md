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

## 詞組查詢與批次候選

`query_groups` 接受巢狀陣列。各組內的字詞或相鄰詞組擇一命中，各組之間全部必須命中。同時傳入 `query` 時，其中的所有查詢單位也必須命中。回應的 `match_mode` 為 `all_groups`，每筆命中的 `matched_groups` 按輸入順序列出各組命中的變體及 FTS 欄位（`title`、`heading_path`、`preview`、`body`、`keywords`）。此模式使用既有集合索引，停用任一詞回退，並要求省略 `retriever`。

以下 MCP 參數查詢 `("through via" OR "through hole vias") AND PCB`。CLI 將同一巢狀陣列傳給 `search-collection --query-groups-json`。

```json
{
  "query_groups": [["through via", "through hole vias"], ["PCB"]],
  "store_dir": "research/documa",
  "limit": 3
}
```

相互獨立的問題可以一次交給 `documa_search_collection_batch`。CLI 對應 `search-collection-batch --questions-json`，接受同樣的 `questions` 陣列，並可另指定 `--store-dir`。每批最多 20 題，每題最多 5 筆候選。A 題的零命中或查詢錯誤會保留在該題的結果，其他題照常回傳。

```json
{
  "questions": [
    {"question_id": "1", "query_groups": [["through via", "through hole vias"], ["PCB"]]},
    {"question_id": "10", "query": "relative permittivity"}
  ],
  "store_dir": "research/documa",
  "limit": 3
}
```

回應保留題序和 `hits`、`no_hits`、`error` 狀態。`read_refs` 是按文件去重的 `documa_read_blocks` 參數，呼叫端可挑出各題需要的區塊。每題的 `search_ms` 是檢索耗時，`completed_ms` 從批次起點計算。批次在所有查詢完成後回傳。首筆可引用證據的耗時從宿主開始查詢計到回讀及核對完成。

## 核對引用片段

`documa_verify_citation_fragments` 可在一次讀取同一份 IR 後檢查多個短引文。CLI 對應 `verify-citation-fragments <ir-or-document-id> --checks-json`。每項檢查回傳獨立狀態、可取得的實體區塊與頁面資訊。

- `text` 使用 `block_id` 與原樣的 `quote`。`locator` 的區塊內偏移按零起算的 Unicode code point 計算，結尾為開區間。可提供 `source_block_id` 縮小含多個實體來源的文件區塊，再以 `start_char`、`end_char` 指定位置。
- `table_cell` 使用 `row` 和 `column` 指定從 1 起算的抽取座標。加入 `quote` 以精確核對該儲存格。只有座標時，回傳 `located`、最多 600 字元的 `cell_preview` 及 `truncated`。若可用的 PyMuPDF 背景文字與儲存格有落差，回傳 `structure_uncertain`，並指出短引文是否出現在背景文字。
- `formula` 使用不帶括號的 `formula_number`。若只定位到號碼，回傳 `incomplete`。有結構化公式標記時，工具可核對標記為完整的單一來源區塊，並在指定 `quote` 時查核其原文。保留同一來源頁面供人工核對公式。

`verified` 表示指定字串與該定位的 IR 文字吻合。用它支持主張前，仍須人工或由宿主核對上下文、表格欄位的角色及公式條件。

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
