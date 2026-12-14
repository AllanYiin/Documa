# 在 Documa 查找 Office 公式

本次內嵌版使用 Rust Office 0.2.1 和 `office-layout-v1`。更新時一起建置原生核心及 `src/rust_office` 入口。獨立版 0.2.0 直接供 Office CLI 和 Python 使用，不能替換 Documa 的精確版本依賴。先在安裝 Documa 的環境確認 `rust_office.capabilities().get("office_math")`，再啟用轉換。

## 收錄與查詢

從 Documa 根目錄執行。示例在獨立的暫存集合中使用 XLSX 公開測試檔，離開範例即清理，不會改動既有索引。

```python
from tempfile import TemporaryDirectory
from documa.interfaces.tools import ingest_document_tool, search_blocks_tool

with TemporaryDirectory() as folder:
    doc = ingest_document_tool(
        "native/office/fixtures/xlsx-unicode-formula.xlsx",
        store_dir=folder, office_provider="rust", keyword_provider="ngram",
        office_options={"math_output": "both", "math_mode": "faithful", "sparse": True},
    )
    assert doc["status"] == "ok", doc
    hits = search_blocks_tool(doc["ir_path"], "B2*C2", limit=3)["results"]
    print([ref["source_ref"] for hit in hits for ref in hit.get("office_math_refs", [])])
```

結果應包含 D2 的來源。Word 可查詢 `r"\frac{x}{y}"`。每個可轉換的公式有一個獨立搜尋區塊。`office_math_refs` 保存 id、source_ref、locator、anchor、status，試算表的儲存格公式另保留 `office_cell_refs`。區塊與片段引用均可回查。搜尋可能同時找到上層文件或頁面，應以公式 ID 和格位判定是否為同一處。

## 操作限制與回滾

- 進階選項由 `RustOfficeAdapter.parse` 的 `ParseOptions.metadata`，或 `process_document`、`ingest_document_tool` 的 `office_options` 傳入。這些範例使用 Python，未假設 Documa CLI 或 MCP 已接受同名參數。
- 明確要求數學功能時，舊核心會回報 `RUST_OFFICE_MATH_UNAVAILABLE` 或版本錯誤。安裝匹配的核心及入口，或移除數學選項。`MATH_INDEX_LIMIT` 表示公式超過片段長度限制。調高 `max_chars` 後須重新收錄。圖片辨識候選不會自動進入索引。
- 已收錄的文件需用原始檔重建。要保留 Excel 結果並隱藏格級公式，重收錄時指定 `formula_mode="cached_value"`。即使重建失敗，也不得使舊格級公式重新成為可搜尋項目。這個設定不會刪除原檔或限制獨立繪圖方程式。
- 要停用數學轉換，將 `math_output` 設為 `off`、`math_mode` 設為 `faithful`，保留原先的可見性與格位限制。重收錄後確認舊公式不再命中。需要回退套件時應一起還原原生核心與 Python 入口。
- [整合測試](../tests/test_office_math_search.py) 覆蓋資料夾與單檔集合、刪除重建、精簡搜尋、引用與失敗回退。[Office 選項與限制](../native/office/docs/api-reference.md) 列出格式與診斷碼。
