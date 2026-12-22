# 單檔 Collection 的文件問答與逐段查證

已有[單檔 Collection](collection-store.md) 時，可以直接查原文，也可以在 Python 程序中建立問答索引。這兩條路徑都不呼叫 LLM、不用語意向量，不改動既有集合格式或預設搜尋。以下指令從本版原始碼執行。

## 找到可引用的段落

多題先按文件和版本分組。來源未知時，用型號、實體名或縮寫搭配 `search-collection --group-by-document` 取得文件 ID。來源確定後，以短詞定位。下例在同一篇論文核對兩頁實驗表格。

```powershell
$env:PYTHONPATH = 'src'
$store = 'build/research.documa.sqlite3'
python -m documa.cli search-collection --store-path $store --query 'PPO' --group-by-document
python -m documa.cli query-passages --store-path $store --query 'PPO' --document-id doc-8db8d11db48a7db3 --page 29
```

請替換路徑及文件 ID。MCP 與 function calling 使用 `documa_query_passages`。Python 使用 `documa.interfaces.query_passages_tool`。預設要求所有查詢詞命中，可用雙引號指定詞組。只取正文與附錄的段落和表格。每次回傳至多三筆，每筆上限 600 tokens，須有本機 tokenizer 和已快取的詞表。頁碼從 1 開始，必須同時給文件 ID，結構段號不當成 PDF 頁碼。

```python
from documa.interfaces import query_passages_tool

def passages(path, doc, term, page):
    offset, generation = 0, None
    while offset is not None:
        result = query_passages_tool(path, term, document_id=doc, page=page, offset=offset)
        if result["status"] != "ok":
            raise RuntimeError(result)
        if generation is not None and generation != result["generation"]:
            raise RuntimeError("集合已更新，請從第一筆重新查證")
        generation = result["generation"]
        yield from result["evidence"]
        offset = result["next_offset"]
```

每次查詢與依文件分組的回讀都在同一個唯讀交易中完成。用相同條件和 `next_offset` 翻頁。保留來源、文件 ID、完整區塊 ID、頁碼與題號。區塊內容沿用 IR 閱讀文字。若 `truncated=true`，用 `read_block_tool` 的 `start` 接續讀取。逐字引述前以 `documa_verify_citation_fragments` 核對原始字元或儲存格。需要查多題時，共用一個程序，亦可先用[批次搜尋](collection-retrievers.md)定位。

## 何時補查、何時停止

1. 零命中時拆短詞、查原文用語或拼法變體。例如 `transactional rollback` 可改查 `rollback`。同名詞偏題就限文件。已有段落但缺後果時，沿案例編號、表號、附錄和相鄰頁追查。PrimePCB 的回滾過程與剩餘錯誤分別在第 12、13 頁。
2. 比較實驗時核對基線、變體、資料集、取樣方式、分母、正負號和單位。PCBWorld 第 29、30 頁的 @5、@1 應分開核對，前三筆可能缺少原版 PPO。公式或表頭破碎時保留未知。證據足夠且無未解矛盾即可停止。
3. `--normalized` 將單一字串做 Unicode NFKC、大小寫、空白與斷行連字號處理，只在單一區塊內定位。若問題允許全庫補查，下列 Python 函式能一次掃描最多 64 個變體，包含標題及參考文獻。它忽略標點和空白，每詞最多列出十個位置。跨相鄰區塊線索另標 `previous_block_id`，不跨文件拼接。

```python
from documa.collections import CollectionStore, scan_collection_literals

with CollectionStore.open("build/research.documa.sqlite3") as store:
    report = scan_collection_literals(store, ["rigid-flex", "dynamic bend", "hatched"])
```

4. 補查只能定位。回讀後排除斷行誤接、同名異義與純引用。例如軟體預覽的斜線填色無法證明網格地平面的工程準則。若仍缺支持，逐項回答「不知道，指定索引未找到足夠證據」，註明範圍及排除理由。索引無法開啟、回讀失敗、資料缺頁則標記查證受阻。
5. 計時從首次載入前開始。每題記錄查詢詞、範圍、位置與採用理由。分列首次載入、搜尋與回讀、補查、複核及總經過時間。工具的 `search_ms` 含開檔，`read_ms` 含回讀，`scan_ms` 為補查時間。共享成本只計一次，暖機重播另列。

## 選用 NoRAG 問答索引

```python
from documa.collections import CollectionStore, FactIndex

with CollectionStore.open("build/research.documa.sqlite3") as store, FactIndex(store) as index:
    result = index.ask("額定電壓是多少？", ("doc-example",))
    print(result)
```

將範例 ID 換成同一集合的實際文件。索引在程序記憶體中建立，可用 `ask_batch` 或短暫的 `snapshot()` 共用查詢。讀到 `stale_index` 時關閉並重建。文件更新或刪除後不要沿用舊結果。區分有引文的 `answered`、證據不足或矛盾的 `unknown` 和呼叫失敗的 `error`。

| Python 類別 | 能力和限制 |
|---|---|
| [FactIndex](../spec/answer-index/live-results.md) | 原文事實、雙語詞彙、明確關係、量綱換算和差值 |
| [ReadingIndex](../spec/answer-index/reading-results.md) | 英文自然文章抽取及拒答，支援 Python 評分與選配 Rust 評分 |
| [CascadeIndex](../spec/answer-index/cascade-results.md) | 先篩選候選，再核對子句、條件與否定 |
| [IntervalIndex](../spec/answer-index/interval-method.md) | 依事件動態選擇候選區間，需要選配的 Rust `_intervals` |
| [CompetitionIndex](../spec/answer-index/competition-method.md) | 在相同候選內分兩階段排序，分開檢查證據與衝突。需本版的 Rust `_intervals` |

後四種使用隨套件提供的[統計資料與決策樹參數](../../src/documa/collections/reading_profile.NOTICE)。這些實驗功能需顯式選用。可將上例的 `FactIndex` 換成 `CompetitionIndex`。最終答案仍可能出錯，請核對引文，並參閱[第七版實測](../spec/answer-index/competition-results.md)。

可用 `python -m pytest -q tests/test_query_passages.py` 驗證合成案例。將環境變數 `DOCUMA_PCB_STORE` 指向含原六篇論文對應版本的單檔，再執行 `python -m pytest -q tests/test_pcb_passages.py` 重播 18 個片段、跨頁結果及兩組表格。這些檢查衡量證據找回能力，不把原第 19、20 題的未知結論寫成規則。
