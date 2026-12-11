# 選用集合檢索器

整合單檔的遷移、查詢和備份操作見 [單檔 Collection](collection-store.md)。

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

### 共用預算的批次取證

要限制整批回應時，設定 `response_profile=compact`。預設整批 2,400 tokens、每題 2 筆候選。任何候選尚未放入本頁時附續讀碼。`limited` 表示有候選留待續讀，`no_hits` 表示查詢無候選。可指定共用 metadata filters，過舊的索引需要重建後才可使用需要新版索引的條件。

```powershell
$questions = '[{"question_id":"q1","query":"relative permittivity"}]'
documa search-collection-batch --questions-json $questions --response-profile compact --include-evidence --max-response-tokens 2400
```

加上 `include_evidence=true` 時，回應按原文位置提供短引文。`items[].refs` 對應 `evidence[].id`，證據上的 `quote_id` 對應 `quotes[].id`。同樣的文字只傳一次，各來源保留自己的位置。`located` 的原文可用 `documa_read_blocks` 回讀。需要續讀時將 `continuation.cursor` 與相同參數一併送回。集合更新後，從原問題重新查詢。精簡模式以預先載入的本機 tokenizer 計算最終工具回應。

### 選用本機主題導航

`index-collection --build-topics` 從集合已有的章節、關鍵詞和明示參照建立主題索引。已啟用的集合會在文件增刪或重建時更新主題資料。要停用，執行 `index-collection --no-build-topics`。

```powershell
documa index-collection --build-topics
documa search-collection-batch --questions-json $questions --response-profile compact --route topics --include-evidence
```

主題路由會先查精確候選，再依有來源位置的共現或本機文件連結擴充。標為 `co_occurs_in_block` 或 `explicit_ref` 的結果是補讀候選，使用 `quotes` 查核是否支持結論。相同原文只算一個獨立來源。作者和出版日期有明確來源欄位時才採用。查詢條件同時約束主題見證和回傳原文。索引不可用時附上 `TOPIC_INDEX_UNAVAILABLE`，並在同一範圍使用詞彙查詢。

### 選用綜合試點

具備原生串流、硬性輸入和輸出限制及請求用量回條的宿主，可選用 `documa.interfaces.topic_synthesis.synthesize_collection`。每次最多 2 輪、每輪最多 3 個採用的主題，整批最多 6 筆原文。原文去重後上限 4,000 tokens，由宿主控制的輸入與輸出上限分別為 8,000 和 1,000 tokens。

呼叫需明示 `requested=True`，並提供具 `count_input_tokens` 與 `stream` 的 `SynthesisHost`。先消費 `evidence` 事件，再以宿主的原生串流呈現 `delta`。最後的 `result` 提供完成狀態及實際用量。使用者取消時傳入查詢取消狀態的函式，讓宿主停止生成。缺少宿主能力時，使用已核對的本機證據。這個模式維持試點，預設代理工作流使用一般取證。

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

## 升級 Collection 查詢路徑

有頁碼或語言條件的查詢會在索引具備對應資料時直接使用查找表。Top-K 和分組查詢先讀取候選所需的欄位，再取本頁的片段與引用。依文件分組時仍提供原條件的精確命中數。

既有 v5 集合可繼續查詢。用目前版本重建一次可啟用新的頁碼與語言查找。若以舊版程式寫入並發布新世代，新程式會在重建前使用既有條件查詢。

```powershell
documa index-collection --store-dir .documa
documa search-collection --store-dir .documa --query 'relative permittivity' --filters-json '{"page":{"min":1,"max":20}}' --limit 5
```

## 選用本機 E5 混合檢索

在 Documa 來源目錄用 `python -m pip install ".[vectors]"` 安裝選用依賴。準備與本機 ONNX Runtime 相容的 Multilingual E5 ONNX 權重與對應的 `tokenizer.json`，並把它們放在本機。在測過的 Windows x64 主機使用官方的 `model_qint8_avx512_vnni.onnx`。權重與 CPU 支援會影響啟動及查詢時間。建置及查詢讀取指定的本機檔案。 [Multilingual E5 模型卡](https://huggingface.co/intfloat/multilingual-e5-small) · [官方 ONNX 檔案](https://huggingface.co/intfloat/multilingual-e5-small/tree/ccc66d3/onnx)

在命令列或 MCP 啟動環境指定下列設定。先以目前版本建好詞彙索引，再建立向量資料。每個 `DOCUMA_VECTOR_STORE` 設定對應一個 Documa 存放區。查詢中的 `store_dir` 應與向量使用的存放區一致。

```powershell
$env:DOCUMA_VECTOR_STORE = (Resolve-Path .documa).Path
$env:DOCUMA_E5_ONNX = (Resolve-Path .\models\e5\model_qint8_avx512_vnni.onnx).Path
$env:DOCUMA_E5_TOKENIZER = (Resolve-Path .\models\e5\tokenizer.json).Path
$env:DOCUMA_RETRIEVERS = '{"local-e5":{"distribution":"documa","entry_point":"local-e5","external":false,"allow_external_data":false}}'

documa index-collection --store-dir "$env:DOCUMA_VECTOR_STORE"
python -m documa.collections.local_vectors --store-dir "$env:DOCUMA_VECTOR_STORE" --model "$env:DOCUMA_E5_ONNX" --tokenizer "$env:DOCUMA_E5_TOKENIZER"
documa search-collection --store-dir "$env:DOCUMA_VECTOR_STORE" --query '如何降低傳輸線的訊號損耗？' --filters-json '{"language":["en"]}' --retriever local-e5 --limit 10
```

同一請求在 Python、MCP 和 function calling 使用 `retriever="local-e5"` 與原有 `filters`。成功混合時 `retrieval.mode` 為 `hybrid`。來源以 Documa IR 回讀和定位。要核對精確詞組時，沿用 `query_groups`。要回到詞彙搜尋，省略 `retriever`。

文件增刪或索引世代改變後，再執行向量建置命令。內容與模型相同的向量可重用。新世代尚未備妥時，`retrieval.reason` 會說明詞彙回退原因。以不同模型建置時，會各自保存索引資料。模型初次載入與寬範圍過濾都可增加延遲。實測範圍、模型及後端採用決策見驗證紀錄。 [索引改進驗證紀錄](../spec/index-retrieval/implementation-evidence.md)
