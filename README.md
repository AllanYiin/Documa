# Documa

<p align="center">
  <img src="documa_logo.png" alt="Documa logo" width="320">
</p>

**讓 AI agent 按需讀文件，取得可回溯的證據，而不必把全文塞進 context。**

Documa 是面向開發者的 **LLM-ready document understanding package**。它把 PDF、Office、網頁與文字文件轉成統一的文件中介表示（DocumentIR），提供結構導航、區塊搜尋、有界讀取、抽取式摘要與來源引用。你可以透過 Python、CLI、MCP 或現成插件，接到自己的 agent 與 RAG 工作流。

文件解析、索引、搜尋及預設抽取式摘要都在本機執行，不呼叫 LLM 或 embedding API。底層內建 Rust PDF、Rust Office 與 Rust LingXi；上層由 Documa 統一整理文件結構、來源與工具介面。

**版本：0.9.0｜Python：3.10+｜文件核對：2026-10-12**

本文以目前 repository 原始碼為準。既有 0.9.0 wheel 不一定包含後續整合的 native 增量；需要本頁最新 Rust 能力時，請從目前 checkout 建置。

- [概覽：定位與能力](#概覽定位與能力)
- [安裝](#安裝)
- [快速開始](#快速開始)
- [Python 與多文件使用方式](#python-與多文件使用方式)
- [native 中的 Rust 解析器](#native-中的-rust-解析器)
- [Tokens 與效能比較](#tokens-與效能比較)
- [插件安裝與使用](#插件安裝與使用)
- [限制與故障排除](#限制與故障排除)
- [開發與深入閱讀](#開發與深入閱讀)

## 概覽：定位與能力

Documa 負責把「原始文件」變成「agent 能逐步查讀的證據」。它保留原文與正規化文字，建立章節、段落、表格等區塊及其來源關係，再讓模型只接收與問題相關的內容。

```text
PDF / DOCX / XLS / XLSX / PPTX / HTML / Email / Notebook / Markdown
                              ↓ adapters
                         DocumentIR
                              ↓
                文件結構 → 搜尋候選 → 按預算讀取 → 引用
                              ↓
                    Python / CLI / MCP / Agent
```

| 能力 | 可以怎麼用 |
| --- | --- |
| 結構化文件理解 | 先看章節樹，再找段落、表格、圖說及相鄰內容。 |
| 按區塊搜尋 | 回傳候選、結構路徑、來源及建議下一步，避免一次載入全文。 |
| 有界讀取 | 用 `max_chars`／`max_tokens` 限制原文讀取量，截斷時可續讀。 |
| 可回溯引用 | PDF 可定位至頁碼與 bbox；Office 依段落、儲存格或投影片來源定位。 |
| 零 LLM 抽取式摘要 | LingXi 選取原文片段並保留來源，不生成新句子、不覆蓋原文。 |
| 多文件檢索 | 用本機 store 與 SQLite FTS5 集合索引，跨格式找證據。 |
| 多種輸出 | JSON、Markdown、RAG JSON、block JSON，共用 parser-neutral IR。 |
| 進階 agent 能力 | Repository Intelligence Graph、ContextIR 與 Dynamic Skill Loader。 |

適合長報告問答、多文件比較、可引用的 RAG 前處理，以及需要控制工具回應大小的 agent。第一階段聚焦套件與工具介面，不提供完整文件管理 UI，也不代替主模型生成最終答案。

## 安裝

### 前置條件（Prerequisites / Requirements）

- Python 3.10 或更新版本，建議使用獨立虛擬環境。
- 使用預建 wheel 時，作業系統、CPU 架構與 Python ABI 必須相符，不需要 Rust toolchain。
- 從原始碼安裝時需要 Rust 1.88+、Python 開發標頭及平台 linker；Windows 使用 MSVC C++ Build Tools。各 native workspace 的 `rust-toolchain.toml` 可能固定較新工具鏈，原生 ONNX OCR 的需求另見 PDF 文件。

### 從目前 repository 安裝

以下以 PowerShell 為例；後續命令皆從 repository 根目錄執行。

```powershell
git clone https://github.com/AllanYiin/Documa.git
cd Documa
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e .
documa doctor --no-benchmark
```

Linux／macOS 建立虛擬環境可用 `python3 -m venv .venv`，啟用改為 `source .venv/bin/activate`；其餘 Python 與 Documa 命令相同。

安裝會編譯 `rust_pdf._native`、`rust_office._core` 與私有的 `documa._vendor.lingxi._core`。預設包含非 OCR 文件 adapters、MCP 與 tiktoken；LingXi 必要模型隨套件提供，不需另裝 `lingxi`。

若要處理掃描 PDF，首次安裝時改用：

```powershell
python -m pip install -e ".[all]"
```

### 使用交付 wheel

取得交付包後，指定實際 wheel 路徑。例如 Windows x64／CPython 3.10：

```powershell
python -m pip install ./documa-0.9.0-cp310-cp310-win_amd64.whl
python -m pip check
python -m documa.cli --version
```

既有交付包含 Windows x64 cp310、Linux x86_64／ARM64 cp310–cp312。Windows ARM64 cp310–cp312 已加入候選建置矩陣。一般 Python 相依套件由 pip 安裝，離線安裝需使用相符平台的 wheelhouse。 [0.9.0 安裝文件](docs/documa/install-0.9.0.md)

### 升級已有環境

已有 Documa MCP server 執行時，使用受控安裝入口，先協調 server 退出再更新套件：

```powershell
python -m documa.install --upgrade ./documa-0.9.0-cp310-cp310-win_amd64.whl
```

將路徑換成實際新 wheel，完成後重新連線或重啟宿主。安裝插件與升級 Python runtime 是兩個獨立步驟。

## 快速開始

準備 `report.pdf`，完成「處理 → 搜尋 → 讀取 → 引用」。沒有自己的文件時，可將來源換成 repo 內的 `fixtures/pdf/real/financial-statement.pdf`，搜尋詞改成文件中的詞。

### 1. 解析並輸出文件

```powershell
documa process ./report.pdf --out ./out/report --export-format markdown --export-format block-json
```

成功回應為 JSON，`status` 為 `ok`。輸出目錄包含：

| 檔案 | 用途 |
| --- | --- |
| `documa.ir.json` | 完整 DocumentIR，供後續搜尋、讀取與引用。 |
| `documa.search.idx` | 可重建的本機搜尋 sidecar。 |
| `documa.md` | 適合人工閱讀的 Markdown。 |
| `documa.blocks.json` | 文件區塊匯出。 |
| `pipeline_report.json` | 處理階段與診斷。 |

### 2. 看結構、搜尋候選

```powershell
documa block-tree ./out/report/documa.ir.json --max-depth 2
documa search-blocks ./out/report/documa.ir.json --query "資本適足率" --limit 5
```

搜尋結果提供 `block_id`、snippet、來源及 `recommended_next`。結果為零時，先改用文件實際用詞或縮寫。

### 3. 只讀命中區塊並取得引用

將 `<block_id>` 換成上一個回應中的實際 ID：

```powershell
documa block ./out/report/documa.ir.json --id "<block_id>" --read --include-children --max-chars 1500
documa cite-block ./out/report/documa.ir.json --id "<block_id>"
```

讀取回應的 `content` 是證據原文；若 `truncated=true`，可依 `continuation` 繼續讀取。範例加上 `--include-children`，讓章節容器也能讀取其子節點正文，總回傳文字仍受 `--max-chars` 限制；已選定單一正文區塊時可省略。引用描述的是可回查來源，並不自動證明模型的所有結論正確。

### 4. 摘要、OCR 與網址來源

```powershell
# 抽取式摘要，不呼叫 LLM
documa summarize ./out/report/documa.ir.json --top-k 8

# 掃描 PDF；須先安裝 OCR extra
documa process ./scan.pdf --ocr --out ./out/scan

# 將下列示意網址換成實際 PDF 下載網址
documa process "https://example.org/report.pdf" --out ./out/web-pdf
```

摘要 `top_k` 是軟上限，保留結構或事實時可能超出。預設從 normalized text 選句，`--text-form raw` 可使用原文。

HTTP(S) PDF 與 Google Drive PDF 可沿用同一流程；私人檔案需由已授權 connector 物化成可讀檔案，或提供 Drive OAuth 環境設定。`--source-url` 可保留原始引用連結，詳見 [遠端 PDF 接入](docs/documa/remote-pdf.md)。

## Python 與多文件使用方式

### 在 Python 中執行同一條證據流程

`call_documa_tool` 與 CLI／MCP 共用工具實作。以下範例包含錯誤與無命中處理：

```python
from documa.interfaces import call_documa_tool


def call(name, **arguments):
    result = call_documa_tool(name, arguments)
    payload = result["structuredContent"]
    if payload.get("status") == "error":
        raise RuntimeError(payload)
    return payload


call("documa_process", source="report.pdf", out="out/report")
ir_path = "out/report/documa.ir.json"
search = call("documa_search_blocks", ir_path=ir_path, query="資本適足率", limit=5)
hits = search.get("results", [])
if hits:
    block_id = hits[0]["block_id"]
    evidence = call("documa_read_block", ir_path=ir_path, block_id=block_id, include_children=True, max_chars=1500)
    citation = call("documa_cite_block", ir_path=ir_path, block_id=block_id)
    print(evidence["content"])
    print(citation)
else:
    print("未找到證據，請調整查詢詞。")
```

需要 tool schemas 時，使用 `openai_tool_schemas(profile="agent")` 取得 function calling 定義。這只提供介面，LLM 的呼叫與費用由你的應用管理。

### 跨文件搜尋

```powershell
documa ingest ./contracts/master.docx --store-dir ./.documa
documa ingest ./contracts/amendment.pdf --store-dir ./.documa
documa index-collection --store-dir ./.documa
documa search-collection --store-dir ./.documa --query "違約金" --group-by-document
documa search-collection --store-dir ./.documa --query "違約金" --per-document-limit 2
```

新 store 第一次搜尋前，先執行 `index-collection` 建立索引；後續 ingest 會增量維護既有索引，需要修復時可再次重建。跨文件讀取以 `(document_id, block_id)` 識別來源，沿搜尋回應的建議動作繼續讀取。

## native 中的 Rust 解析器

Rust 元件位於 `native/`，透過 Python binding 與 adapter 接入。**Native parser 負責格式抽取；Documa 負責跨格式 IR、處理流程、檢索、摘要及 agent 工具。** Core 不依賴特定 parser 的原生物件。

| 元件 | 目前來源版本 | 責任與入口 |
| --- | --- | --- |
| [Rust PDF](native/pdf/README.md) | 0.2.1，含後續工程增量 | PDF 語法、字型／Unicode、座標、閱讀順序、表格與影像來源；提供 Rust、CLI、Python、WASM 介面。 |
| [Rust Office](native/office/README.md) | 0.2.1 | DOCX／XLS／XLSX／PPTX 結構化抽取，使用 `office-layout-v1` 事件契約；提供 Rust、CLI 與 Python 介面。 |
| [Rust LingXi](native/lingxi/Cargo.toml) | 0.4.6 | 中文關鍵詞與抽取式摘要；以私有 namespace 內建於 Documa。 |

### Rust PDF

Rust PDF core 自行解析 PDF syntax，不依賴 MuPDF、Poppler 或 PDFium 作為底層 parser。它提供 `content-order`、`layout`、`auto` 三種文字抽取模式，以及字形、合成空白、來源順序、warnings 與品質資訊。Layout stream 可逐頁產出，跨頁修正須等迭代結束才完整。

在 Documa 中選擇 provider：

```powershell
documa process ./report.pdf --pdf-provider rust --out ./out/rust-report
documa process ./report.pdf --pdf-provider pymupdf --out ./out/pymupdf-report
```

預設 `auto` 在可用時優先 Rust；`rust` 嚴格指定原生 provider，`pymupdf` 可用於比較或回退。Documa 的頁面預覽與 OCR pipeline 仍使用 PyMuPDF renderer；`--ocr` 搭配 `auto` 會改用 PyMuPDF。Native SDK 的可選 direct-image OCR 不等於 Documa 已全面採用原生 OCR。

只需要底層抽取時，也可直接呼叫已建置的 binding：

```python
from pathlib import Path
import rust_pdf

result = rust_pdf.extract_v2(Path("report.pdf").read_bytes(), mode="auto", quality=True)
print(result["text"])
print(result["warnings"])
```

目前不提供一般頁面渲染、PDF 編輯、密碼解密或完整 PDF 2.0 相容性。複雜欄位、重疊文字與缺字型映射仍需檢查 warnings 及原頁。詳見 [PDF 相容性](native/pdf/docs/compatibility.md)。

### Rust Office

本機內嵌 0.2.1 支援 Office Math。透過 Python 的 `office_options` 啟用公式收錄，以 LaTeX 或 Excel 原式搜尋，再從 `office_math_refs` 回查段落、投影片或儲存格。詳見[公式收錄與回滾](docs/office-math.md)。

| 格式 | 原生抽取內容 | 來源語意 |
| --- | --- | --- |
| DOCX | 段落、runs、標題、修訂檢視、巢狀表格、註腳／註解、連結與圖片關聯。 | Logical flow，使用結構引用，不虛構 Word 排版頁碼。 |
| XLS（BIFF8）／XLSX | 儲存格值、型別、顯示文字、公式與快取狀態、合併範圍及隱藏狀態；XLSX 另有 Tables、defined names、圖片 anchor、圖表資料。 | 工作表與儲存格來源。 |
| PPTX | 投影片順序、文字／表格／圖片 bbox、備註、圖表儲存數據與 SmartArt 文字。 | 投影片編號；實際 shape 有座標時可定位至 bbox。 |

```powershell
documa process ./report.docx --office-provider rust --out ./out/word
documa process ./budget.xlsx --office-provider rust --out ./out/budget
documa process ./slides.pptx --office-provider rust --out ./out/slides
```

`office_provider=auto` 是 Rust-first。僅 binding／契約能力缺失時，DOCX／PPTX 可回退 Python；損壞、加密、資源超限不會自動換 parser。XLS／XLSX 沒有 Python fallback。

需要原生進階參數時，直接使用 `rust_office`；這些選項未必全部暴露於 Documa CLI：

```python
import rust_office

for event in rust_office.open("budget.xlsx", sparse=True, batch_rows=500):
    print(event["event"])
```

Office 不啟動 Microsoft Office、不執行巨集、不重算公式，也不取得外部連結。公式快取可能過期；事件介面採原子解析後延遲序列化，不代表常數記憶體串流。舊式 `.doc`／`.ppt`、macro-enabled OOXML 與加密文件不支援。完整選項見 [Office API](native/office/docs/api-reference.md)。

### 其他文件格式

| 類型 | 副檔名 |
| --- | --- |
| HTML | `.html`、`.htm`、`.xhtml` |
| Email | `.eml`、`.msg` |
| Jupyter Notebook | `.ipynb` |
| Markdown／純文字 | `.md`、`.markdown`、`.txt` |

這些格式由對應 adapter 轉為相同 DocumentIR。Email 與 notebook 附件會保留資產／metadata，不自動遞迴解析成獨立文件。

## Tokens 與效能比較

### 使用與未使用 Documa：送進模型的內容量

以下是 **2026-10-12 以目前工具程式重跑既有 69 頁文件 IR** 的結果。使用 `tiktoken:o200k_base`，10 題固定查詢；未重新解析 PDF，也未呼叫 LLM。

| 閱讀方式 | 每題文件／工具回應 tokens 中位數 | 相對全文減少 |
| --- | ---: | ---: |
| 不使用 Documa 檢索：直接送入整份 Markdown | 49,570 | — |
| 不使用 Documa 檢索：模擬 grep 命中行＋前 3 個閱讀視窗 | 8,593 | 82.7% |
| 使用 Documa：搜尋＋建議動作＋top hit 有界讀取＋引用 | **2,035** | **95.9%** |

在這組案例中，Documa 回傳量比 grep 路徑少 **76.3%**，約為其 **1/4.2**。兩組共用同份已匯出的文件內容；這比較的是檢索方式，不是不同 parser 的抽取品質。

測量邊界：

- grep 對查詢詞依序嘗試，使用第一個有命中的詞，回傳全部命中行，再展開前 3 個各約 60 行視窗；不是所有 grep 策略的最佳化結果。
- Documa 計入搜尋、`recommended_next` 動作、額外一次 top hit 讀取及引用的 compact JSON；可能包含重複讀取。
- 不含 tool schema、system prompt、問題、歷史對話、最終答案或模型推理 tokens，也沒有衡量 prompt caching。
- 10 題中有 1 題兩條路徑皆無命中；低 token 數不代表找到正確答案。此測試不是答案品質評測，也不能直接換算 API 費用或延遲。

逐題結果、檔案雜湊與重跑方式見 [tokens 與效能量測紀錄](docs/documa/performance-2026-10-12.md)。使用自己的文件比較：

```powershell
# PowerShell；Bash 可用 export DOCUMA_TOKEN_COUNTER=tiktoken:o200k_base
$env:DOCUMA_TOKEN_COUNTER = "tiktoken:o200k_base"
python benchmarks/token_economy/compare_grep_vs_documa.py --ir ./out/report/documa.ir.json --markdown ./out/report/documa.md --query "資本適足率" --query "流動性"
```

**「0 LLM tokens」指 Documa 本機預處理與預設檢索／摘要不呼叫模型。** Agent 接收工具結果與生成答案仍然耗用 tokens；若自行配置遠端 token counter 或離線 skill enrichment provider，則需另計那些服務的使用量。

### 效能：解析速度與回答時間分開看

| 面向 | 未使用 Documa 檢索 | 使用 Documa |
| --- | --- | --- |
| 首次處理 | 先以其他方式取得可讀文字，或交由模型服務解析。 | 先解析、建 IR 與索引，有一次性本機處理成本。 |
| 後續問答 | 全文或自行管理 grep／閱讀視窗。 | 重用 IR／索引，搜尋後只回傳選定區塊。 |
| 模型輸入量 | 取決於全文或自行挑選的範圍。 | 可限制搜尋回應與每次讀取量。 |
| 端到端延遲 | 取決於 parser、模型、cache 與網路。 | 另有搜尋與工具往返成本；短文件、單次問題不保證更快。 |

目前沒有在相同模型、硬體與答案品質要求下完成「有／無 Documa」端到端問答延遲對照，因此不宣稱回答快幾倍。

另有一組 **Documa 內部 PDF provider 的歷史比較**：Stage 6D 使用 7 份文件、共 1,113 頁，暖機 1 次後量測 3 次。

| 完整 adapter 路徑 | 吞吐量 | 最大 RSS |
| --- | ---: | ---: |
| Documa + PyMuPDF | 5.976 頁／秒 | 612,139,008 bytes |
| Documa + Rust PDF | 34.705 頁／秒 | 646,643,712 bytes |

該次 Rust 路徑約快 **5.81 倍**，峰值記憶體約高 **5.6%**。這是歷史版本、特定語料的 adapter 量測，兩組都使用 Documa；不等於單獨 Rust parser 對所有 PDF 的速度保證，也不是 2026-10-12 原始碼的新測試。來源見 [Stage 6D 紀錄](native/pdf/docs/specs/stage-12/native-page-production.md#stage-6d-completion-evidence)。Rust Office 0.2.0 尚未在此提供可公開重現的跨 parser 速度倍數。

## 插件安裝與使用

**先裝 Documa runtime，再裝宿主插件。** 插件提供工具連線與工作流指引，不包含 Python runtime。宿主實際啟動的 `python` 必須能 `import documa`；在終端機啟用 `.venv`，不代表已開啟的桌面程式也會使用它。

| 宿主 | Repo 目錄 | 整合方式 |
| --- | --- | --- |
| Codex | [`plugins/codex-documa`](plugins/codex-documa/README.md) | MCP＋文件、code graph、維護與 skill loader 四個 skills。 |
| Claude Code | [`plugins/claude-code-documa`](plugins/claude-code-documa/README.md) | Plugin-provided MCP＋工作流 skills。 |
| Hermes Agent | [`plugins/hermes-documa`](plugins/hermes-documa/README.md) | Portable Agent Plugins v1，`plugin.json`＋`mcp.json`。 |
| OpenClaw | [`plugins/openclaw-documa`](plugins/openclaw-documa/README.md) | 原生 JavaScript plugin，呼叫本機 `documa` CLI。 |

以下以已 clone 本 repo 且 runtime 可用為前提，只需安裝你使用的宿主。

### Codex

Repo 已含 `.agents/plugins/marketplace.json`，市集名稱為 `documa-local`。支援以下子命令的 Codex CLI 可從 repo 根目錄執行：

```powershell
codex plugin marketplace add .
codex plugin add codex-documa@documa-local
codex plugin list
```

重新開啟聊天，確認 Documa MCP tools 可見。若桌面介面採插件目錄安裝流程，選取「Documa 本地外掛程式市集」中的 `codex-documa` 安裝；市集配置與相容 manifest 規則見 [OpenAI 官方插件文件](https://developers.openai.com/plugins/build/plugins)。CLI 指令另經本機 `--help` 核對，是否可用仍以你的宿主版本為準。

### Claude Code

從插件資料夾啟動本次 session：

```powershell
claude --plugin-dir ./plugins/claude-code-documa
```

進入後用 `/mcp` 確認 Documa server。這是本地 session 載入方式；後續啟動仍需帶此參數，或另依團隊的 marketplace 安裝流程管理。參考 [Claude Code 官方插件文件](https://code.claude.com/docs/en/plugins)。

### Hermes Agent

本 repo 的 Portable Agent Plugins v1 wrapper 曾以 Hermes v0.20.0 loader 驗證；以下沿用該介面。將 URL 換成插件的實際絕對路徑：

```powershell
# Windows 範例；Linux 可用 file:///home/you/Documa/plugins/hermes-documa
hermes plugins install file:///D:/projects/Documa/plugins/hermes-documa --enable
hermes plugins list
```

重新啟動 Hermes，確認 `documa` 已啟用且對話中可發現 MCP tools。Hermes 插件介面持續演進；若版本不接受此安裝方式，先核對 `hermes plugins install --help` 與 [Hermes 官方插件文件](https://hermes-agent.nousresearch.com/docs/user-guide/features/plugins)，不要將 portable manifest 改當 Python 原生插件。

### OpenClaw

在 Gateway 可存取的環境中安裝：

```powershell
openclaw plugins install --link ./plugins/openclaw-documa
openclaw plugins enable documa
openclaw gateway restart
openclaw plugins inspect documa --runtime --json
```

若 Gateway 找不到 `documa`，把插件設定 `documaCommand` 指向其絕對執行檔路徑。現有 wrapper 註冊 process、search/read、ingest、list documents、index/search collection 與 doctor 共 8 個工具，並非完整 MCP 工具集。命令參考 [OpenClaw 官方 Plugins CLI](https://docs.openclaw.ai/cli/plugins)。

### 安裝後如何使用

對 agent 提供實際可存取的檔案路徑與任務，例如：

> 請用 Documa 讀取 `/path/to/report.pdf`，找出流動性風險的定義。先搜尋再讀取相關區塊，回答請附來源頁碼；找不到證據時請直接說明。

多文件可要求「把這三份文件 ingest 到同一 collection，搜尋相同指標後比較」。完整 MCP 流程通常是 `documa_process` → `documa_search_blocks` → `documa_read_block` → `documa_cite_block`；OpenClaw 使用其已註冊工具回傳的來源資訊。

成功的判斷是 **工具實際可呼叫，且 process／search／read 能串起來**，不是只有插件清單顯示 enabled。

### 自行接入 MCP

其他支援 stdio MCP 的宿主可用以下 server 設定，`command` 換成已安裝 Documa 的 Python 絕對路徑：

```json
{
  "mcpServers": {
    "documa": {
      "command": "/absolute/path/to/.venv/bin/python",
      "args": ["-m", "documa.interfaces.mcp_server"],
      "env": {
        "DOCUMA_MCP_PROFILE": "agent",
        "DOCUMA_TOKEN_COUNTER": "tiktoken:o200k_base"
      }
    }
  }
}
```

Windows 的 `command` 例如 `D:/projects/Documa/.venv/Scripts/python.exe`。`agent` 提供精簡日常工具面；進階檢索與維護可依需要改為 `advanced` 或 `admin`，重啟 server 後生效。各宿主設定外層格式可能不同，Hermes 請沿用包內的 portable `mcp.json`。

## 限制與故障排除

| 情況 | 處理方式 |
| --- | --- |
| 插件有載入，但 `No module named documa` | 確認宿主實際使用的 Python，並以同一執行檔執行 `python -m documa.cli --version`。 |
| `TOKEN_COUNTER_UNAVAILABLE` | 確認 tiktoken 可用，設定 `DOCUMA_TOKEN_COUNTER=tiktoken:o200k_base`；需要下載 tokenizer cache 的環境須先備妥快取。 |
| 掃描 PDF 沒有文字 | 安裝 OCR extra 後加 `--ocr`，檢查 pipeline report；遠端來源回 `ocr_required`／`no_readable_text` 不代表已讀取內容。 |
| 搜尋零結果或未命中同義詞 | 先使用文件原詞、縮寫或較短詞組。預設不是跨語言 embedding search。 |
| PDF 表格、欄位順序或圖說不理想 | 對照原頁與 warnings，使用 `--pdf-provider pymupdf` 比較；解析速度不等於品質。 |
| 原始碼版本與已安裝 binary 不一致 | 重新建置／安裝對應 checkout；既有同版號 wheel 不會因拉取 Git 更新而自動改變。 |

短文件只問一次時，直接讀全文可能更簡單。需要理解印章、簽名或圖像內容時，仍須影像／多模態工具。搜尋結果的 citation 證明來源位置；最終回答是否受證據支持，仍應另外驗證。

Rust PDF 已完成本輪單人試評並獲准繼續開發，但不代表所有版型、影像 OCR 與表格品質均已通過；目前狀態以 [2026-10-12 驗收決定](native/pdf/docs/specs/stage-12/human-acceptance-2026-10-12.md) 為準。

## 開發與深入閱讀

```powershell
python -m pip install -e ".[dev]"
python -m pytest
python scripts/validate_agent_plugins.py
python scripts/package_plugins.py --check
python scripts/verify_current_documentation.py
```

Rust workspace 可分別驗證：

```powershell
cargo test --manifest-path native/pdf/Cargo.toml --workspace --locked
cargo test --manifest-path native/office/Cargo.toml --workspace --locked
```

新增 adapter 時，維持 parser-neutral IR，保留原始與正規化文字。新增 public tool 時，同步 Python、CLI、MCP、schemas 及測試。修改受管理插件目錄後，使用 `scripts/package_plugins.py` 重建對應 ZIP。

| 主題 | 文件／入口 |
| --- | --- |
| 架構與分層 | [現況架構與介面](docs/documa/architecture-current.md) · [歷史開發基線](docs/documa/architecture.md) |
| Metadata 與篩選能力 | [Metadata and filtering](docs/documa/metadata-and-filtering.md) |
| IR 相容性 | [IR compatibility](docs/spec/ir-compatibility.md) |
| 遠端 PDF／Drive | [接入與來源收據](docs/documa/remote-pdf.md) |
| Tokens 與效能證據 | [量測紀錄](docs/documa/performance-2026-10-12.md) |
| Runtime 與插件交付 | [安裝文件](docs/documa/install-0.9.0.md)、[Plugins](plugins/README.md) |
| Rust PDF／Office | [PDF SDK](native/pdf/README.md)、[Office SDK](native/office/README.md)、[Office 0.2 整合](docs/RUST_OFFICE_0_2_SYNC_20261012.md) |
| Code graph | [程式庫圖譜操作與驗收](docs/documa/code-graph.md) |
| ContextIR／Skill Loader | [進階 agent 使用方式](docs/documa/advanced-agent-usage.md) |
| 回答與引用驗證 | [Answer verification example](examples/answer_verification/README.md) |
| 選用檢索器與規模 | [檢索器設定](docs/documa/collection-retrievers.md) · [Collection 規模基準](benchmarks/collection_scale/README.md) |
| 單檔文件問答 | [NoRAG 問答、指定頁碼取證與補查](docs/documa/answer-index.md) · [單檔 Collection](docs/documa/collection-store.md) |
| 可靠性改版 | [P0／P1／P2 實作與驗收對照](docs/spec/reliability-p0-p2/implementation-evidence.md) |

## 授權

Documa 採 [MIT License](LICENSE)。內建 Rust 元件、模型及第三方依賴各自的授權與 notices，請參閱 `native/` 對應子目錄與 [LingXi 模型說明](native/lingxi/ASSETS.md)。
