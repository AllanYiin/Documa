# CodeGraph 建圖與題目查詢速度

本機 Windows x64、CPython 3.10.10、SQLite 3.39.4。對照組使用修改前的 CodeGraph（`3b95b1e`）。程式與測量資料分開，兩版共用同一固定目錄、同一題庫與相同限制。未使用 LLM 或語意向量。[Python 用法](../documa/code-graph.md) · [量測資料](codegraph-latency.json)

## 既有 12 題

語料固定為本輪開始時的 Documa `src/documa` 和題庫指定的兩份宿主 Markdown。172 個 Python 檔，共 44,021 行。圖譜世代 `9a1c7353cb394d7a4921558d`，2,306 個節點、16,480 條邊。每版各建三個全新資料庫，每輪各方法依序查 12 題。時間從 Python 呼叫到回傳物件，預先載入本機 tokenizer，不含啟動 Python、MCP 傳輸或模型回答。建圖取三輪中位數，查詢取 36 次中位數。兩版分別執行，作業系統檔案快取及主機負載會造成波動。

| 操作 | 舊版 ms | 本版 ms | 倍率 |
| --- | ---: | ---: | ---: |
| 空資料庫完整建圖 | 4067.35 | 3257.17 | 1.25× |
| 未改檔再同步 | 276.27 | 176.75 | 1.56× |
| lookup | 67.99 | 2.71 | 25.06× |
| explore 逐題驗證 | 388.73 | 176.98 | 2.20× |
| code_context 探索、讀原文、限制回覆長度 | 419.56 | 213.13 | 1.97× |
| 已開啟快照的 query，相對於舊版 explore | 388.73 | 1.43 | 272.12× |
| 已開啟快照的 context，相對於舊版 code_context | 419.56 | 37.63 | 11.15× |

快照開啟中位數 266.99 ms。各輪將開啟耗時和 12 次查詢加總再取中位數，純圖查詢從 4543.99 降至 286.36 ms（15.87×），含證據為 4929.96 降至 733.17 ms（6.72×）。單一問題若要立即驗證全庫，使用預設介面即可。快照在開啟時驗證整庫，導航可讀取舊世代，取證時仍會核對所讀來源。

比對 12 張 SQLite 資料表的所有邏輯列，僅排除 `metadata.updated_at`。三種既有呼叫每題比對完整 JSON 雜湊。快照導航只將兩個明示快照狀態的欄位正規化後再比對。上述結果一致。快照 context 另查狀態與 token 預算，路徑及狀態字串可能影響截斷位置，未計入逐字等價驗收。這些對照驗證相容性，並未判定每題的答案正確性。

## 連續 200 題

從函式、方法和類別的 docstring 首行選取至少五個空白分隔詞的文字，去重、排序，以固定種子 20261223 抽出 200 個不同查詢。各查一次，不提供精確符號。這是取自原始碼的詞彙工作負載，與使用者自行提出的問題可能有差異。

從已建好索引開始計時，包含開啟、逐題產生圖譜結果、序列化為 UTF-8 JSON 及關閉。舊版逐題驗證共 86.091 秒，本版單次快照共 0.611 秒（含開啟 0.272 秒），**整批 140.87×**。200 題都回傳節點，僅排除兩個查核時點欄位後，完整輸出雜湊一致。這項單輪量測未讀取證據原文。若工作樹在查詢期間變動，兩種模式的查核時點不同，不能用此數字估算即時重驗。

## 建圖與規模限制

原有合成規模腳本各跑一次。1,000,001 行、1,001 檔、3,004 節點、7,002 邊。首次建圖 16.66 → 7.66 秒（2.18×），無變動同步 0.554 → 0.507 秒，改一檔 1.522 → 1.444 秒。兩次都通過原有門檻，分別重解析 0 和 1 檔。峰值工作集約 59.9 → 68.2 MiB。合成程式符號密度低，不能據此推估所有大型專案。

完整建圖仍未達 100×。真實語料的目標為 40.67 ms，僅對已在記憶體中的 172 個 Python 檔逐一執行 `ast.parse(type_comments=True)`，五輪中位數就需 180.80 ms，尚未計算檔案讀取、跨檔解析及寫入。本版縮小匯入走訪範圍、批次寫入、串流解析引用及在 SQLite 內建立初版差異。後續若要大幅縮短冷建時間，需另評估原生平行解析與批量建庫，沿用同一資料表及查詢等價驗收。

## 重跑

先在獨立且固定的 Git 工作目錄準備語料。兩版使用同一絕對路徑，避免 workspace ID 和符號 ID 改變。原始工作區另有開發中的變更，重建語料時請以實際 generation 為準。將下列路徑替換為本機位置，兩次均使用新版提供的量測腳本。

```powershell
$env:PYTHONPATH = "D:\before\src"
python scripts/benchmark_code_graph_latency.py D:\corpus build/cg-speed/baseline.json
$env:PYTHONPATH = (Resolve-Path src).Path
python scripts/benchmark_code_graph_latency.py D:\corpus build/cg-speed/optimized.json --baseline build/cg-speed/baseline.json
python scripts/benchmark_code_graph.py --report-only
```

長序列對照需要同一工作區的兩份已建好索引。各版本用相同的 `sync_code_graph` 選項分別寫入下列 store，使用回傳的 workspace_id。

```powershell
$env:PYTHONPATH = "D:\before\src"
python scripts/benchmark_code_graph_sequence.py $workspace D:\store-before build/cg-speed/sequence-before.json
$env:PYTHONPATH = (Resolve-Path src).Path
python scripts/benchmark_code_graph_sequence.py $workspace D:\store-after build/cg-speed/sequence-after.json --baseline build/cg-speed/sequence-before.json
```
