# Documa tokens 與效能量測紀錄

本文件是新版 README 的數字依據。Token 比較於 2026-10-12 重跑；PDF adapter 效能數字引用既有 Stage 6D 紀錄，未在本輪重新量測。

## Token 比較：本輪實跑

### 環境與輸入

- 原始碼基準：`fea27247689c37d8e4a1a92f0649162996c6d270`，Documa 0.9.0。
- Windows、Python 3.10.10、tiktoken 0.13.0，明確指定 `tiktoken:o200k_base`。
- 本機既有 Basel III 文件 IR：69 頁；對應 Markdown 1,988 行、49,570 tokens。
- IR SHA-256：`8e5ae6819ff6b4473a1bfb2664297f378dc919b37a603e1df400006c27807855`。
- Markdown SHA-256：`6d98e04928411e2020e98da399f4a66af29fa661d26b7538103a4e42a9452b7e`。
- 本輪沿用既有 IR／Markdown，未重新解析 PDF、未執行 OCR、未呼叫 LLM。未把本機語料或完整抽取內容加入本次文件變更。

### 方法

使用 repo 中的 [compare_grep_vs_documa.py](../../benchmarks/token_economy/compare_grep_vs_documa.py) 與其 10 題預設查詢。

1. 全文基準：計算 Markdown 全文 tokens，視為每題重送全文，不計快取折扣。
2. grep 基準：依空白分隔的查詢詞，選第一個有命中的詞；計算全部命中行（含 `file:line` 前綴），再加上前 3 個命中各約 60 行的閱讀視窗。各視窗未去重。
3. Documa：計算 `search_blocks` 回應、所有 `recommended_next.actions` 回應，再額外讀 top hit 一次並取得 citation；每份回應只計一次 compact JSON 的 `structuredContent`。建議動作若已讀取 top hit，仍可能重複計入。

這是兩種固定檢索策略的工具輸出比較，不是最佳 grep 策略與最佳 agent 策略的對決。兩組共用同份已匯出資料，因此沒有比較解析器或文件抽取品質。

### 逐題結果

| 查詢 | grep tokens | grep 命中行 | Documa tokens | Documa 回傳候選 |
| --- | ---: | ---: | ---: | ---: |
| 流動性覆蓋比率 | 11,498 | 40 | 1,979 | 10 |
| 淨穩定資金比率 | 8,699 | 16 | 2,091 | 10 |
| 高品質流動性資產 定義 | 2,373 | 1 | 1,842 | 10 |
| 存款 流失率 | 12,871 | 61 | 1,759 | 10 |
| 監控工具 | 0 | 0 | 97 | 0 |
| LCR | 15,323 | 44 | 2,665 | 10 |
| 壓力情境 假設 | 12,135 | 25 | 2,188 | 10 |
| 抵押品 交換 | 8,487 | 11 | 2,624 | 10 |
| 資金集中度 | 2,523 | 1 | 916 | 1 |
| 市場流動性 風險 | 6,088 | 4 | 2,344 | 10 |
| **中位數** | **8,593** | — | **2,035** | — |

- 對 grep 回應量減少：`1 - 2035 / 8593 = 76.3%`；grep／Documa 中位數比為約 4.2。
- 對全文回應量減少：`1 - 2035 / 49570 = 95.9%`。
- grep 相對全文減少：`1 - 8593 / 49570 = 82.7%`。
- 中位數包含無命中的題目；回傳候選數與 grep 命中行數不是相同單位，也不是正確證據數。

### 重跑方式

先安裝目前 checkout。對任意自備 PDF 產生 IR 與 Markdown，再指定與文件相符的問題：

```powershell
documa process ./report.pdf --out ./out/report --export-format markdown
$env:DOCUMA_TOKEN_COUNTER = "tiktoken:o200k_base"
python benchmarks/token_economy/compare_grep_vs_documa.py --ir ./out/report/documa.ir.json --markdown ./out/report/documa.md --query "資本適足率" --query "流動性"
```

本輪實際執行命令如下，路徑是本機既有資料，不保證 fresh clone 含有這組輸入：

```powershell
$env:PYTHONPATH = "src"
$env:DOCUMA_TOKEN_COUNTER = "tiktoken:o200k_base"
python benchmarks/token_economy/compare_grep_vs_documa.py --ir out/basel3-documa/documa.ir.json --markdown out/basel3-documa/documa.md
```

省略 `--query` 使用上表預設題目。不同 IR、tokenizer、檔案路徑、查詢與工具回應版本均可能改變結果。若要研究完整 agent workflow，另見 [run_agent_benchmark.py](../../benchmarks/token_economy/run_agent_benchmark.py)；本次沒有重跑該 benchmark。

### 不涵蓋的指標

本次未計算 tool schema、system prompt、對話歷史、模型輸出／推理 tokens、API 實際帳單、prompt caching 或端到端延遲，也沒有人工判定每題答案的正確性與證據完整性。兩條路徑都有一題未命中，不能把少量回應解讀成成功回答。

## PDF provider 效能：歷史量測

來源：[Stage 6D completion evidence](../../native/pdf/docs/specs/stage-12/native-page-production.md#stage-6d-completion-evidence) 與 [shadow adapter 紀錄](../../native/pdf/docs/specs/stage-12/documa-shadow-adapter.md)。

測試為 7 份文件／1,113 頁、暖機 1 次後重複 3 次，比較完整 Documa adapter 路徑：

| Provider | 吞吐量（頁／秒） | 最大 RSS（bytes） |
| --- | ---: | ---: |
| PyMuPDF | 5.976338 | 612,139,008 |
| Rust PDF | 34.704637 | 646,643,712 |

歷史報告的速度比為 5.807007，記憶體比為 1.056367。這些數字不是獨立 parser microbenchmark，也不是有／無 Documa 的問答對照。該紀錄的版面品質門檻與速度門檻分開處理；速度結果不等於品質驗收。

本輪未取得可攜至任意硬體的速度保證，未重跑這組私人語料，也沒有提供 Rust Office 0.2.0 的跨 parser 公開速度倍數。歷史文件中的開發阻擋狀態可能已過時，現行開發驗收以 [2026-10-12 決定](../../native/pdf/docs/specs/stage-12/human-acceptance-2026-10-12.md) 為準。

## 如何評估自己的效益

對同一份來源、同一組問題，分別保存首次解析時間、後續搜尋／讀取時間、工具回應 tokens、LLM usage、完整回答延遲與人工正確率。固定模型、硬體與快取條件，將冷啟動與重複問答分開統計。

Documa 可能降低傳入模型的內容量，同時增加本機檢索與工具往返。只有在證據品質足夠且節省的模型成本超過新增成本時，才能說該工作流獲益；不能只由 token 減少比例推導回答加速倍數。

## 本次文件驗證

- README 結構檢查：`doc_quality_audit.py README.md --type readme`，100/100。
- README 目錄 anchors、四份新增／修改文件的相對連結、code fences、JSON 範例：通過。
- 使用公開 `financial-statement.pdf` 實跑 CLI process、五種預期輸出檔案、block tree、search、含子區塊的 bounded read、cite、summarize：通過。
- README 的 Python 工具範例改用同一 fixture 與 `Revenue` 查詢後執行：通過；`openai_tool_schemas(profile="agent")` 可取得 schemas。
- PDF 與 DOCX ingest、新 store 初次 index、兩種 collection search：通過。
- `scripts/validate_agent_plugins.py`、`scripts/package_plugins.py --check`、`git diff --check`：通過。
- Rust 直接呼叫範例完成語法與來源 API 核對；此 source checkout 缺少 `rust_pdf._native`／`rust_office._core`，執行驗證未完成。一般流程測試使用環境可用的 fallback providers，不代表最新 native binary 已驗證。
- 未重新安裝 runtime、編譯 native 模組、重載四宿主插件、測試網路 PDF／OCR 或執行完整 regression suite；本輪只更新文件。
