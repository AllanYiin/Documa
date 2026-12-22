# Documa 現況架構與介面

<!-- documa:architecture-current -->

## 概覽

本頁對應 Documa 0.9.0 的可靠性改版工作樹，整理現有版本、介面、安裝與回復方式。正式發布狀態以同一候選提交的遠端檢查為準。 [安裝與交付](install-0.9.0.md) · [實作與驗收對照](../spec/reliability-p0-p2/implementation-evidence.md)

Documa 是供程式和 LLM 使用的文件理解套件。本階段提供 Python、CLI、MCP 與 OpenAI function calling。產品化 UI 屬於獨立專案範圍。

| 領域 | 原始資料與索引責任 |
| --- | --- |
| 文件 | Adapter 讀取授權來源並產生 parser-neutral DocumentIR。保留 raw 與 normalized 文字。文件 sidecar 和 Collection SQLite 都是可從 IR 重建的檢索資料。 |
| Code Graph | 同步授權工作區的來源和關係。SQLite v2 保存圖譜世代與引用雜湊，支援 v1 唯讀、遷移及核對備份後的復原。 |
| Agent Skills | 由明確設定的信任來源編譯 SkillIR 和衍生索引，按任務與 tokenizer 預算提供原文及 supporting resources。 |

ContextIR 將各領域資料投影成可組合的檢索與讀取介面。`documa.core` 提供 IR、查詢與驗證契約。文件解析器透過 `documa.adapters` 接入。Code Graph 的 repository document adapter 經同一正式入口讀取已授權的庫內文件。 [ContextIR 與 Skills](advanced-agent-usage.md) · [Code Graph](code-graph.md) · [解析器擴充](source-adapters.md)

## 版本與支援

Linux x86_64 與 ARM64 預建 wheel 對應 CPython 3.10、3.11、3.12 及 glibc 2.28 以上。Windows x64 預建 wheel 對應 CPython 3.10。Windows ARM64 的候選建置涵蓋 CPython 3.10、3.11、3.12，交付以原生 runner 的安裝結果為準。 [安裝與 wheel 選擇](install-0.9.0.md)

### 格式與 provider

| 格式 | 現行入口 |
| --- | --- |
| PDF | `pdf_provider=auto` 採 Rust-first，遇可回復的解析錯誤才回退 PyMuPDF。可指定 `rust` 或 `pymupdf`，OCR 需要對應的選用依賴。HTTP(S) PDF 和已授權 Drive PDF 沿用同一解析路徑。 |
| Office | `.docx`、`.pptx`、`.xls`、`.xlsx` 接入 Rust Office。DOCX 與 PPTX 可使用對應的 Python provider。自動回退限列出的能力／binding 錯誤。較舊或內含巨集的格式會給出轉換指引。 |
| 其他文件 | Markdown、純文字、HTML、EML、MSG、Jupyter Notebook 由各自的 adapter 接入。第三方格式須由宿主允許精確的 distribution 和 entry point。 |

[遠端 PDF 與快取](remote-pdf.md) · [Code Graph 同步與復原](code-graph.md) · [AdapterSpec](source-adapters.md)

## 參數、回應與錯誤

- `filters` 可用於單文件和集合搜尋。條件套用在順位與分頁之前。續讀時帶回 `next_cursor`，並保留原查詢和條件。 [Metadata 與篩選](metadata-and-filtering.md)
- 集合搜尋支援 `query_groups` 和命中欄位，`documa_search_collection_batch` 可一次查多題。引文、儲存格及公式定位可用 `documa_verify_citation_fragments` 核對。 [查詢與引用片段](collection-retrievers.md)
- 單檔 Collection 可用 `documa_query_passages` 同時定位及回讀證據。Python 另提供五種選用的 NoRAG 問答索引。[問答與補查](answer-index.md)
- `include_evidence_receipt` 可在文件讀取、引用與程式碼證據讀取取得來源、原文與索引摘要。回條使用 `fresh`、`stale`、`unknown`、`missing` 表示查核狀態。`documa_verify_evidence` 在 advanced／admin profile 逐筆驗證並彙整 claim。 [引用回條與重驗](code-graph.md)
- `retriever` 選用宿主已核准的候選檢索器。未指定時使用 lexical 路徑。選用檢索器回退時，`retrieval` 會提供原因。 [檢索器設定](collection-retrievers.md)

`SEARCH_FILTERS_INVALID` 表示條件格式需要修正。`SEARCH_CURSOR_INVALID` 表示須從原查詢的第一頁重新開始。索引版本過舊時按回應指示重建，較新版圖譜則保留原檔。 [遠端快取清除](remote-pdf.md) · [圖譜復原](code-graph.md)

## 最小使用範例

請在 repo 根目錄使用已安裝 Documa 的 Python 環境執行。來源與輸出位於同一個父目錄，方便原文重驗。

```bash
mkdir -p example
cp fixtures/quality/retrieval-brief.md example/brief.md
python -m documa.cli process example/brief.md --out example/out --keyword-provider ngram
python -m documa.cli search-blocks example/out/documa.ir.json --query "最近二十四小時"
python -m documa.cli block example/out/documa.ir.json --id md_b0004 --include-evidence-receipt
python -m documa.cli tools --profile advanced
```

搜尋會回傳命中區塊。`block` 的 `content` 包含「最近二十四小時」，`evidence_receipt.verification_state` 應為 `fresh`。要用同一完整引用 ID 組裝引文，可將 `evidence_receipt.evidence_id` 傳入 `cite-block --id`。若改動來源後重新查核舊 IR，回條會指出來源變更。

## 現行公開契約

下表由 `ToolSpec`、實際 CLI parser 與 release wheel 合約核對。Profiles 欄描述 Python schema／function calling 的可見性。MCP 欄描述該工具的發布狀態，並套用相同的可見性。CLI 使用各自的命令入口。 [ToolSpec 原始碼](../../src/documa/interfaces/tool_catalog.py) · [文件一致性檢查](../../scripts/verify_current_documentation.py)

<!-- documa:runtime-inventory:start -->

套件 version `0.9.0`，Python 宣告 `>=3.10`。

### 預建 wheel

- `cp310-cp310-manylinux_2_28_aarch64`
- `cp310-cp310-manylinux_2_28_x86_64`
- `cp310-cp310-win_amd64`
- `cp310-cp310-win_arm64`
- `cp311-cp311-manylinux_2_28_aarch64`
- `cp311-cp311-manylinux_2_28_x86_64`
- `cp311-cp311-win_arm64`
- `cp312-cp312-manylinux_2_28_aarch64`
- `cp312-cp312-manylinux_2_28_x86_64`
- `cp312-cp312-win_arm64`

### CLI 指令

`benchmark`, `block`, `block-demo`, `block-tree`, `block-xref`, `blocks`, `cite-block`, `cite-chunk`, `code-graph-clear`, `code-graph-query`, `code-graph-read`, `code-graph-status`, `code-graph-sync`, `code-graph-watch`, `context-build`, `context-read`, `context-search`, `delete-document`, `diff`, `doctor`, `export`, `export-collection-ir`, `index-collection`, `ingest`, `ingest-mailbox`, `inspect`, `inspect-store`, `list-documents`, `pack-collection`, `parse`, `process`, `query-passages`, `read-blocks`, `search-blocks`, `search-collection`, `search-collection-batch`, `skills graph`, `skills load`, `skills read-resource`, `skills root-add`, `skills status`, `skills sync`, `snapshot-collection`, `source-window`, `summarize`, `tools`, `validate-ir`, `verify-citation-fragments`, `view`

### 工具與 profile

| Documa tool | Python | CLI | MCP | Profiles |
| --- | --- | --- | --- | --- |
| `documa_parse` | `parse_document_tool` | `parse` | 發布 | agent, advanced, admin |
| `documa_export` | `export_document_tool` | `export` | 發布 | admin |
| `documa_process` | `process_document_tool` | `process` | 發布 | agent, advanced, admin |
| `documa_ingest_mailbox` | `ingest_mailbox_tool` | `ingest-mailbox` | 發布 | admin |
| `documa_inspect` | `inspect_document_tool` | `inspect` | 發布 | advanced, admin |
| `documa_summarize` | `summarize_document_tool` | `summarize` | 發布 | agent, advanced, admin |
| `documa_view` | `view_document_tool` | `view` | 發布 | advanced, admin |
| `documa_list_blocks` | `list_blocks_tool` | `blocks` | 發布 | agent, advanced, admin |
| `documa_inspect_block` | `inspect_block_tool` | `block` | 發布 | advanced, admin |
| `documa_read_block` | `read_block_tool` | `block` | 發布 | agent, advanced, admin |
| `documa_read_blocks` | `read_blocks_tool` | `read-blocks` | 發布 | agent, advanced, admin |
| `documa_search_blocks` | `search_blocks_tool` | `search-blocks` | 發布 | agent, advanced, admin |
| `documa_block_tree` | `block_tree_tool` | `block-tree` | 發布 | agent, advanced, admin |
| `documa_block_xref` | `block_xref_tool` | `block-xref` | 發布 | agent, advanced, admin |
| `documa_benchmark` | `benchmark_tool` | `benchmark` | 發布 | admin |
| `documa_doctor` | `doctor_tool` | `doctor` | 發布 | admin |
| `documa_cite_block` | `cite_block_tool` | `cite-block` | 發布 | agent, advanced, admin |
| `documa_cite_chunk` | `cite_chunk_tool` | `cite-chunk` | — | agent, advanced, admin |
| `documa_render_citation` | `render_citation_tool` | — | 發布 | agent, advanced, admin |
| `documa_source_window` | `source_window_tool` | `source-window` | 發布 | agent, advanced, admin |
| `documa_verify_citations` | `verify_citations_tool` | — | 發布 | agent, advanced, admin |
| `documa_verify_citation_fragments` | `verify_citation_fragments_tool` | `verify-citation-fragments` | 發布 | agent, advanced, admin |
| `documa_verify_evidence` | `verify_evidence_tool` | — | 發布 | advanced, admin |
| `documa_ingest` | `ingest_document_tool` | `ingest` | 發布 | agent, advanced, admin |
| `documa_list_documents` | `list_documents_tool` | `list-documents` | 發布 | agent, advanced, admin |
| `documa_inspect_store` | `inspect_store_tool` | `inspect-store` | — | admin |
| `documa_index_collection` | `index_collection_tool` | `index-collection` | 發布 | advanced, admin |
| `documa_pack_collection` | `pack_collection_tool` | `pack-collection` | — | admin |
| `documa_export_collection_ir` | `export_collection_ir_tool` | `export-collection-ir` | — | admin |
| `documa_snapshot_collection` | `snapshot_collection_tool` | `snapshot-collection` | — | admin |
| `documa_search_collection` | `search_collection_tool` | `search-collection` | 發布 | agent, advanced, admin |
| `documa_search_collection_batch` | `search_collection_batch_tool` | `search-collection-batch` | 發布 | agent, advanced, admin |
| `documa_query_passages` | `query_passages_tool` | `query-passages` | 發布 | agent, advanced, admin |
| `documa_validate_ir` | `validate_ir_tool` | `validate-ir` | — | admin |
| `documa_load_skill` | `load_skill_tool` | `skills load` | 發布 | agent, advanced, admin |
| `documa_read_skill_resource` | `read_skill_resource_tool` | `skills read-resource` | 發布 | agent, advanced, admin |
| `documa_sync_skills` | `sync_skills_tool` | `skills sync` | 發布 | admin |
| `documa_skill_status` | `skill_status_tool` | `skills status` | 發布 | admin |
| `documa_inspect_skill_graph` | `inspect_skill_graph_tool` | `skills graph` | 發布 | admin |
| `documa_build_context` | `build_context_tool` | `context-build` | 發布 | admin |
| `documa_context_search` | `context_search_tool` | `context-search` | 發布 | advanced, admin |
| `documa_context_read_blocks` | `context_read_blocks_tool` | `context-read` | 發布 | advanced, admin |
| `documa_sync_code_graph` | `sync_code_graph_tool` | `code-graph-sync` | 發布 | admin |
| `documa_query_code_graph` | `query_code_graph_tool` | `code-graph-query` | 發布 | advanced, admin |
| `documa_read_code_evidence` | `read_code_evidence_tool` | `code-graph-read` | 發布 | advanced, admin |
| `documa_code_context` | `code_context_tool` | — | 發布 | agent, advanced, admin |

<!-- documa:runtime-inventory:end -->
