# 索引改進實作與驗證紀錄

本輪依 [Codex 開發計畫](codex-development-plan.md) 執行。量測檔位於 Git 忽略的 `build/index-retrieval/`。

## Stage 0｜基線

已將目前工作樹的產品來源保存到 `build/index-retrieval/baseline-src/`。Git HEAD 為 `fb770e4ccd1d62a2ba9a40b7b168445b4ad6a899`，基線包含當時已存在的工作樹修改。硬體、Python、SQLite、語料摘要與快照資訊以量測回條為準。

以 `build/pcb-query-replay/paired-structured-store/registry.json` 的 40 份 active 文件為固定集合。索引重建使用 8 份既有回放 IR，其餘 32 份從 `E:/PCB_Studio/research/papers/documa` 複製相同文件 ID 的 IR 到隔離 store 對應路徑。工作副本的 `documa index-collection --store-dir build/index-retrieval/pcb-store` 等價 Python 入口建出 v5 索引，包含 22,494 個區塊。大型單文件測例為同次回放的 43 頁、1,034 個區塊 IR，另建立獨立 sidecar。

Windows sandbox 的 hard link 建立受限。規模基準改用檔案複製準備乾淨對照，合成內容、索引建置及更新後比對仍使用同一套流程。

| 驗證 | 結果 | 回條 |
| --- | --- | --- |
| Doctor、既有檢索與引用測試 | Doctor 9 項、pytest 78 項通過。 | 下列指令 |
| PCB、雙語取證 | 兩份語料、兩種回應模式，各 5 次核對均通過。 | `stage-0-pcb-replay.json`、`stage-0-bilingual-replay.json` |
| 規模基準 | 1k／10k／100k 的 p95 為 2.43／4.34／17.57 ms。每層執行加入、更新、移除並和乾淨重建比較 10 題。 | `stage-0-scale.json` |
| PCB 高命中詞加寬頁碼條件 | 2,864 筆去重前命中。暖機搜尋 p95 85.39 ms、首筆引文 p95 87.37 ms。查詢計畫有 `json_each` 及排序暫存 B-tree。 | `stage-0-query.json` |
| 長文件加寬頁碼條件 | 暖機搜尋 p95 234.60 ms、首筆引文 p95 236.01 ms。此查詢走原始 IR 搜尋路徑。 | `stage-0-query.json` |
| 長文件缺少 sidecar | 一般查詢暖機 p95 219.64 ms，帶寬頁碼條件 238.48 ms。帶條件的主要慢路徑在有無 sidecar 時都存在。 | `stage-0-no-sidecar.json` |
| 四併發 | Collection 寬頁碼條件暖機 p95 486.23 ms，單文件同形態 950.33 ms。 | `stage-0-concurrent.json` |

以上效能數字是本機量測。逐查詢回放使用程序內工具，另以批次回放驗證原文證據。冷啟採新 Python 程序且保留作業系統頁面快取。契約摘要排除不透明游標值，分頁續讀及源資料更新由既有測試逐項驗證。

```powershell
$env:PYTHONPATH = (Resolve-Path src).Path
$env:TIKTOKEN_CACHE_DIR = (Resolve-Path 'build/reliability/stage-1/windows-cp310/temp/data-gym-cache').Path
python -B -m documa.cli doctor
python -B -m pytest -q tests/test_collection_index.py tests/test_collection_incremental.py tests/test_collection_hybrid.py tests/test_search_metadata_filters.py tests/test_p1_p2_retrieval.py tests/test_citation_fragments.py
python -B -X utf8 benchmarks/collection_scale/run_collection_scale.py --sizes 1000 10000 100000 --output build/index-retrieval/stage-0-scale.json
python -B -X utf8 benchmarks/token_economy/replay_collection.py --fixture benchmarks/token_economy/collection_fixtures/pcb.json --store build/index-retrieval/pcb-store --paired --output build/index-retrieval/stage-0-pcb-replay.json
python -B -X utf8 benchmarks/token_economy/replay_collection.py --paired --output build/index-retrieval/stage-0-bilingual-replay.json
python -B -X utf8 benchmarks/collection_scale/replay_index_queries.py --store build/index-retrieval/pcb-store --ir build/index-retrieval/long-ir/documa.ir.json --output build/index-retrieval/stage-0-query.json
python -B -X utf8 benchmarks/collection_scale/replay_index_queries.py --store build/index-retrieval/pcb-store --ir build/index-retrieval/long-ir/documa.ir.json --output build/index-retrieval/stage-0-concurrent.json --cold-samples 0 --concurrency 4
python -B -X utf8 benchmarks/collection_scale/replay_index_queries.py --store build/index-retrieval/pcb-store --ir build/index-retrieval/long-ir-no-sidecar/documa.ir.json --case document-top --case document-wide-filter --output build/index-retrieval/stage-0-no-sidecar.json
```

## Stage 1｜Collection 候選與正文分離

- 寬頁碼過濾的暖機搜尋 p95 85.39→14.01 ms，首筆引文 p95 87.37→15.82 ms。取 10 筆時，階段一先掃描窄候選，完整列只在該頁批次讀取。
- 分組搜尋 p95 413.75→20.20 ms。指定查詢由逐列 FTS 比對改為先走 FTS，再按主鍵查區塊。精確 `hit_count` 仍用原條件的視窗統計。
- v5 強化版索引以世代核對頁碼和語言關聯。查詢計畫使用 `block_filter_pages` 複合主鍵。舊 v5 或舊程式寫入後，使用原有 JSON 條件。重建可啟用新查詢路徑。查詢連線只讀，不在查詢中建表。
- 7 個逐查詢案例的公開回應摘要一致。Offset 初次候選 p95 為 10.88 ms，超過舊次 9.56 ms 的容許量。以同一查詢、資料庫與 100 次樣本交錯重跑三對，p95 中位為基線 10.66 ms、候選 10.35 ms。相關回條為 `stage-1-query.json` 和 `stage-1-offset-*.json`。
- 集合、增量、過濾、混合、主題與介面合計 92 項 pytest 通過。這組測試含舊寫入者發布新世代後的回退、重新建置及逐頁比對。PCB 和雙語回放的兩路各 5 次原文核對均通過。

## Stage 2｜單文件區塊索引

- 43 頁測例由 sidecar 三字元索引從 1,034 區塊挑出 116 個候選。排序和原先的欄位匹配沿用同一路徑，完整原文由回讀工具從 IR 取得。投影失效、候選條件不足或舊 sidecar 仍走原始 IR 路徑。
- 單文件帶頁碼條件的暖機搜尋 p95 234.60→38.00 ms，首筆引文 p95 236.01→39.94 ms。有 sidecar 的一般查詢 p95 18.31→12.01 ms。兼容路徑也共用已準備的來源區塊文字，並只計算分頁所需的 MMR 排名。缺少 sidecar 時，帶條件搜尋 p95 238.48→105.40 ms。
- 上述四個比較的回應摘要與基線一致。針對帶頁碼、中文詞組、只查區塊類型、過短詞與來源變動的測試確認，投影可用時不載入完整 IR。
- 檢索、過濾、引用、CLI 與介面共 75 項 pytest 通過。回條為 `stage-2-final-query.json`、`stage-2-final-no-sidecar.json`。

## Stage 3｜本機多語語意試點

使用 Intfloat Multilingual E5 Small，官方 CPU 量化 ONNX `model_qint8_avx512_vnni.onnx`，模型來源 revision `ccc66d3`，384 維、256 個模型輸入單位、L2 正規化後以內積精確搜尋。模型與 tokenizer 皆由本機檔案載入。權重 SHA-256 為 `dd476dd0c2514e9b9be83aeb3853fac0763e0bdf4a71645407587d77c48a2d88`。上游模型卡標示 MIT。 [模型卡](https://huggingface.co/intfloat/multilingual-e5-small) · [ONNX 資產](https://huggingface.co/intfloat/multilingual-e5-small/tree/ccc66d3/onnx)

| 指標 | 詞彙 | 混合 |
| --- | ---: | ---: |
| 20 題英文 Evidence Recall@10 | 60.0% | 75.0% |
| 20 題繁中 Evidence Recall@10 | 0.0% | 100.0% |
| 20 題跨語言 Evidence Recall@10 | 0.0% | 100.0% |
| 宏平均 Evidence Recall@10 | 20.0% | 91.7% |
| 暖機搜尋 p95 | 6.15 ms | 46.83 ms |
| 兩路皆有可核對結果的首筆證據 p95 | 11.07 ms | 50.41 ms |

題組為先固定的合成知識案例，使用 20 個主題的雙語文件與原文註記。每題兩次交錯回放，命中須核對原文。首筆證據延遲使用同一對中兩路皆取到可核對結果的樣本。此試點未據此推估真實 PCB 語意召回。回條為 `stage-3-final-semantic.json`。

77 項 Collection／retriever／來源與介面測試通過。固定向量測試查驗條件先於排名、未變內容不重新向量化、世代不合回退及刪除後重建。新程序的 CLI 入口以從 `pyproject.toml` 產出的隔離 entry-point metadata 讀取本機權重，跨語言查詢返回原始英文區塊，回條為 `stage-3-cold-cli.json`。

## Stage 4｜規模與近似搜尋決策

本階段以固定種子的標準化 384 維語料向量和實際 E5 查詢向量驗證向量後端。每個條件保留 100 筆暖機樣本。下列數字含先套條件、查詢向量化和候選排名，可與同階段的其他後端比較。證據召回和回讀延遲另見 Stage 3。

| 區塊數／併發 | 無條件 | 1% 通過 | 10% 通過 | 50% 通過 | 90% 通過 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 10k／1 | 9.72 ms | 5.42 ms | 6.35 ms | 10.21 ms | 12.05 ms |
| 100k／1 | 22.57 ms | 9.04 ms | 14.28 ms | 48.38 ms | 66.00 ms |
| 100k／4 | 20.91 ms | 7.63 ms | 18.70 ms | 63.27 ms | 121.24 ms |

預先將重複 metadata 編為可重用的區塊集合，信心篩選用陣列比對，為 Top-K 才排序候選。向量索引資料頁改為 8 KiB，100k 區塊的 SQLite 檔案由 446.44 MiB 降至 195.39 MiB。暖機常駐記憶體增量約 204 MiB，四併發約 231 MiB。

100k 的寬過濾超出 50 ms 的候選延遲參考值，已試跑嵌入式 Faiss HNSW。在本隨機高維語料、設定 `M=24`、`efSearch=192` 下，100k 各過濾形態相對精確 Top-10 的召回為 18–32%，低於 95% 採用門檻。保留本機精確候選後端，ANN 設定只保留在規模基準，Qdrant 未納入對跑。多使用者服務部署及寬過濾延遲可用此基準繼續比較。

回條為 `stage-4-final-exact.json`、`stage-4-concurrent-exact.json`、`stage-4-ann.json`。重跑使用 `benchmarks/collection_scale/run_vector_scale.py`，設定 `OPENBLAS_NUM_THREADS=1` 和 `MKL_NUM_THREADS=1`，四併發加 `--concurrency 4`，Faiss 對照加 `--compare-ann`。

## Stage 5｜跨平台整合與回歸

- Windows CPython 3.10 用目前原始碼搭配既有相容原生元件，完整 pytest 786 項通過。首次整合抓到文件投影與向量儲存的依賴方向，移回文件處理與集合層後重跑全套。語意索引寫入中斷、回退和重試另外以故障注入測試通過。完整回條為 `stage-5-windows-final.txt`。
- WSL CPython 3.12 用離線 wheel 執行 136 項可攜測試，含新增與既有搜尋、過濾、引用、工具、架構和增量測試，全數通過。首次執行卡在 WSL ext4 日誌寫入。相同測試換到 RAM 暫存後完成，原程序已中斷。回條為 `stage-5-linux-ram.json`。
- MCP stdio 實際呼叫通過單文件條件搜尋、Collection 分組及跨語言混合搜尋。Function calling 的工具定義與相同的候選擴充也通過。回條為 `stage-5-mcp-function.json`。
- 工作樹最終版的 PCB 和雙語各 10 輪取證完成，既有結果一致。實際向量模型的 60 題重跑仍是 20.0%→91.7% Evidence Recall@10。40 對可比樣本的首筆證據 p95 11.90→39.18 ms。回條為 `stage-5-pcb-replay.json`、`stage-5-bilingual-replay.json`、`stage-5-semantic.json`。
- 最終 Collection 基準重跑 1k、10k、100k 文件，每層新增、更新、移除各 1%，清潔重建後各 10 題結果與排序相同。單次規模量測見 `stage-5-scale.json`。逐查詢對照同時檢查九個結果摘要，全部相符。對單次重跑出現的系統延遲波動，另外固定目前索引交錯量測三對，四個待確認的詞彙形態均在各自的配對容許量內。回條為 `stage-5-query.json`、`stage-5-paired-*.json`。
- 100k 文件詞彙搜尋另在同一程序、同一索引交錯基線與候選，每輪 30 題各 5 次。三輪 p95 為 21.57→20.22、19.83→19.19、17.39→17.17 ms，並逐次比對完整結果。分程序量測出現跨程序延遲漂移，因此規模下的版本比較以這組交錯結果為準。回條為 `stage-5-scale-query-paired.json`。

## Stage 6｜使用文件與交付

- [Collection 與本機語意檢索](../../documa/collection-retrievers.md) 說明建置詞彙索引、設定本機模型、切換檢索器和詞彙回退。
- [單文件 sidecar](../../documa/metadata-and-filtering.md#去重索引新鮮度與可重建-sidecar) 說明可從既有 IR 重建索引。實跑文件命令通過 v5 重建、頁碼查詢、40 段向量建置、跨語言混合與單文件索引回讀。回條為 `stage-6-doc-command-smoke.json`。
- 專案文件一致性、白話禁語、規格與指南連結、Ruff 和 `git diff --check` 通過。以離線建置依賴驗證 `.[vectors]` 的隔離套件 metadata，未安裝或發布套件。回條為 `stage-6-package-metadata.json`。
