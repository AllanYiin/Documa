# 擴充來源解析器

Documa 先依來源副檔名和既有 PDF／Office provider 選項選擇內建解析器。解析器實作按需載入，既有的匯入方式和 PDF／Office 回退規則可繼續使用。

第三方 Python distribution 在 `documa.source_adapters` 設定 entry point，提供 `documa.adapters.AdapterSpec` 宣告。宣告包含 `id`、`api_version=1`、`capabilities`、`suffixes`、`media_types`、`provider`、`priority` 與 `factory`。factory 建立 `ParserAdapter`，其 `parse()` 回傳 `DocumentIR`。可把重型相依的匯入放在 factory 或解析方法內，讓查找格式時只讀取宣告。

宿主以 `DOCUMA_SOURCE_ADAPTERS` 啟用精確的 distribution 和 entry point 組合。

```json
[
  {"distribution": "example-documa-adapter", "entry_point": "example-format"}
]
```

可透過 `adapter_for_source(source, media_type=..., adapter_id=...)` 提供已知媒體型別或選擇核准的 adapter ID。外部候選依媒體型別命中、最長副檔名和 priority 排序。同分或重複 ID 回傳結構化錯誤。已匹配內建格式時會採用內建解析器。

將項目從 `DOCUMA_SOURCE_ADAPTERS` 移除即可停用。整個環境變數未設定或設為空陣列時，Documa 採用內建宣告。套件的安裝與移除沿用目前 Python 環境的套件管理器。
