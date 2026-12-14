# Office Layout IR v1

`rust_office.version_info()` 必須回傳套件版本與固定契約 `office-layout-v1`。事件順序為：

1. 一個 `document_start`
2. 零或多個 `unit`
3. 零或多個 `asset`
4. 一個成功的 `document_end`

每個 block 都有穩定 `id`、`order_index`、`source_refs`、`confidence` 與來源 metadata。所有 ID 與閱讀順序必須由文件內容及結構決定，不得依平行執行或雜湊表順序改變。

## 座標與引用

| 格式 | logical unit | coordinate space | citation |
| --- | --- | --- | --- |
| DOCX | 整份文件 flow | `logical_flow` | structural |
| XLS/XLSX | worksheet | `cell_grid` | worksheet/range structural |
| PPTX | slide | `slide_points` | slide + points bbox |

Word 與 worksheet 不具有可靠的渲染頁碼，因此不得產生虛構 bbox。PPTX bbox 為 `[x0,y0,x1,y1]`，單位 points。

## 安全與資源限制

Parser 不執行巨集、不啟動外部程序、不存取網路，external relationships 僅保留 metadata。預設限制涵蓋輸入大小、ZIP part 數、單一與累積展開大小、壓縮比、XML/文字大小、cell 與 shape 數量。超限、損壞、加密與不支援格式皆回傳穩定錯誤且不得部分成功。

主要錯誤碼：

- `LEGACY_OFFICE_NOT_SUPPORTED`：DOC/PPT。
- `MACRO_ENABLED_OFFICE_NOT_SUPPORTED`：DOCM/XLSM/PPTM。
- `ENCRYPTED_OFFICE_NOT_SUPPORTED`：內容加密；編輯保護不等同加密。
- `XLS_BIFF_VERSION_NOT_SUPPORTED`：非 BIFF8 XLS。
- `INPUT_LIMIT_EXCEEDED`、`ZIP_LIMIT_EXCEEDED`、`ZIP_PATH_TRAVERSAL`：資源/容器限制。
- `OOXML_*_INVALID`、`SPREADSHEET_OPEN_FAILED`：損壞或結構不合法。


## 0.2 擴充與序列化

事件結構維持 v1，完整 Schema 由 `rust_office.schema()` 或 CLI `schema` 提供；原始定義位於 `crates/office-core/src/schema.json`。
Python native stream 在完整解析成功後，逐筆序列化事件；不預先建立全部 JSON 字串。損壞來源或超限仍在第一筆事件交付前失敗。
CLI 亦逐筆轉換事件，單檔輸出 IO 失敗不能被視為成功完成。

- 合併表格的覆蓋格為 null；跨度與每格來源存於 `metadata.cells`。
- `sparse=true` 的 worksheet table `rows=[]`；實際值與來源存於 block `metadata.cell_records`。
- `batch_rows` 只切分 table blocks，不改變 unit event 的工作表語意。
- 圖片 metadata mode 保留 hash 與來源，`data_base64=""` 並設 `metadata.data_omitted=true`。
- 增加型別值、display/cache 狀態、圖片／超連結／註解關聯及 graphics metadata，詳見 [API reference](api-reference.md)。
- 同版 parser 對相同內容的 IDs 與順序穩定；0.2 修正解析語意後，不能假設與 0.1 的 IDs／閱讀順序相同。下游應以 parser version 使快取失效。

## 可選的數學表示

`unit.metadata.office_math` 按閱讀順序保存每個公式。區塊的 `metadata.math_ids`、`cell_records[].math_ids` 或表格格位的 `math_ids` 指向同單元的 `id`。引用可重複，內容只存一份。未開啟、沒有可選取的公式時，這些欄位省略。事件次序和 v1 原有必填欄位不變。

| 欄位 | 讀取規則 |
|---|---|
| `id`、`order` | `math_` 加來源身分 SHA-256，與檔名、輸出模式或列分批無關。序號在每個單元從 1 開始 |
| `source_format`、`source_part`、`source_ref`、`locator` | 區分 omml、xls_formula、xlsx_formula、mtef3、mtef5 及 ole_unknown。以原始結構定位，勿用文字搜尋推測位置 |
| `display`、`anchor` | inline、display、cell。`start` 與 `end` 依最終宿主文字的 Unicode 純量計算，左閉右開。row、column 從 1 起算，其他依物件提供 |
| `original`、`source_asset_id` | 可取得的文字或預覽資產 ID，缺少時為 null |
| `latex`、`mathml` | LaTeX 不帶美元符號，MathML 有完整 math 根元素。未要求 MathML 時為 null |
| `requested_mode`、`effective_mode` | 儲存格用 faithful 或 mathematical，原生方程式用 native。無有效結果時後者為 null |
| `status`、`codes` | converted 成功，fallback 保留忠實式。unsupported 或 invalid 兩種表示皆為 null，依 MATH／MTEF 診斷碼與來源回查 |

接收端先建立 `id` 對照表，再依宿主引用取值。資料超限時整份文件失敗。單一方程式不支援時，其餘項目仍可讀。舊讀取器可忽略新增欄位，切回 `math_output="off"` 時也須將 `math_mode` 還原為 `faithful`。
